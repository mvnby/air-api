import json
import base64
from datetime import date, datetime, timedelta, timezone
from io import BytesIO

import pytest
from docx import Document
from httpx import AsyncClient
from sqlmodel import select
from PIL import Image

from core.config import settings
from core.security import create_access_token
from models import (
    Customer,
    DocumentArtifact,
    Order,
    OrderStatus,
    StaffUser,
    Storefront,
    Tenant,
    TenantAuditEvent,
    TenantMembership,
)
from services.private_attachment_storage_service import LocalPrivateAttachmentStorage
from modules.documents.infrastructure.external_edit_provider import (
    DOCX_CONTENT_TYPE,
    DownloadedExternalEditFile,
    ExternalEditFileMetadata,
)


DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
BASE = "/api/manager/document-system"


class _FakePdfConverter:
    def health(self):  # pragma: no cover - the issue endpoint does not call it
        raise AssertionError("health is not used while issuing a document")

    def convert_docx(self, content: bytes, *, filename: str = "document.docx") -> bytes:
        assert content.startswith(b"PK")
        assert filename.endswith(".docx")
        return b"%PDF-1.4\napi-document-system-test\n%%EOF"


class _FakeGoogleTemplateEditor:
    provider_name = "google_drive"
    connection_id = "api-connection-1"

    def __init__(self) -> None:
        self.content = _template_docx()
        self.revision = "revision-1"
        self.edit_session_id = ""

    def metadata(self) -> ExternalEditFileMetadata:
        return ExternalEditFileMetadata(
            file_id="api-google-file",
            edit_session_id=self.edit_session_id,
            edit_url="https://docs.google.com/document/d/api-google-file/edit",
            filename="Договор.docx",
            mime_type=DOCX_CONTENT_TYPE,
            revision=self.revision,
            modified_at=datetime(2026, 9, 2, tzinfo=timezone.utc),
        )

    async def ensure_docx(self, **kwargs) -> ExternalEditFileMetadata:
        self.edit_session_id = kwargs["edit_session_id"]
        return self.metadata()

    async def get_metadata(self, _file_id: str) -> ExternalEditFileMetadata:
        return self.metadata()

    async def download_docx(self, _file_id: str) -> DownloadedExternalEditFile:
        return DownloadedExternalEditFile(self.metadata(), self.content)


@pytest.fixture(autouse=True)
def _local_document_storage(monkeypatch, tmp_path):
    """Keep document-system API tests independent of configured S3/R2 clients."""
    import importlib

    document_router = importlib.import_module("modules.documents.api.router")
    private = LocalPrivateAttachmentStorage(tmp_path / "private-document-system-api")
    monkeypatch.setattr(
        document_router, "get_private_attachment_storage", lambda provider=None: private
    )
    return private


async def _legacy_owner_headers(client: AsyncClient) -> dict[str, str]:
    response = await client.post(
        "/login/access-token",
        data={"username": settings.ADMIN_USERNAME, "password": settings.ADMIN_PASSWORD},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def _create_tenant_owner(
    db,
    *,
    slug: str,
    username: str,
    role: str = "owner",
) -> tuple[Tenant, Storefront, StaffUser]:
    tenant = Tenant(
        slug=slug, display_name=slug.title(), status="active", is_system=False
    )
    db.add(tenant)
    await db.flush()
    storefront = Storefront(
        tenant_id=int(tenant.id),
        slug="main",
        display_name=f"{slug.title()} Main",
        status="active",
        is_default=True,
    )
    user = StaffUser(
        display_name=username,
        status="active",
        roles=[role],
        primary_role=role,
        username=username,
    )
    db.add_all([storefront, user])
    await db.flush()
    db.add(
        TenantMembership(
            tenant_id=int(tenant.id),
            staff_user_id=int(user.id),
            role=role,
            status="active",
        )
    )
    await db.commit()
    return tenant, storefront, user


def _staff_headers(user: StaffUser) -> dict[str, str]:
    token = create_access_token(
        {
            "sub": user.username,
            "staff_user_id": user.id,
            "auth_version": user.auth_version,
            "auth_source": "document-system-api-test",
        },
        expires_delta=timedelta(minutes=10),
    )
    return {"Authorization": f"Bearer {token}"}


def _template_docx() -> bytes:
    document = Document()
    document.add_paragraph("Договор № {{ document.official_full_number }}")
    document.add_paragraph("Заказчик: {{ customer.full_name }}")
    document.add_paragraph("{{#if seller.is_individual_entrepreneur}}")
    document.add_paragraph("Продавец действует как ИП")
    document.add_paragraph("{{/if seller.is_individual_entrepreneur}}")
    table = document.add_table(rows=2, cols=3)
    for index, value in enumerate(("Этап", "%", "Сумма")):
        table.rows[0].cells[index].text = value
    for index, value in enumerate(
        (
            "{{ payment_schedule }}{{ payment.number }}",
            "{{ payment.share_percent }}",
            "{{ payment.amount }}",
        )
    ):
        table.rows[1].cells[index].text = value
    output = BytesIO()
    document.save(output)
    return output.getvalue()


async def _create_issuer(
    client: AsyncClient, headers: dict[str, str], *, name: str
) -> int:
    response = await client.post(
        f"{BASE}/legal-entities",
        headers=headers,
        json={"display_name": name, "slug": name.lower().replace(" ", "-")},
    )
    assert response.status_code == 200, response.text
    return int(response.json()["id"])


async def _create_native_template(
    client: AsyncClient,
    headers: dict[str, str],
    *,
    legal_entity_id: int,
    document_type: str = "contract",
    source: bytes | None = None,
) -> tuple[int, int]:
    created = await client.post(
        f"{BASE}/templates",
        headers=headers,
        json={
            "legal_entity_id": legal_entity_id,
            "name": "Договор поставки",
            "doc_type": document_type,
            "contract_scenario": "services" if document_type == "contract" else None,
        },
    )
    assert created.status_code == 200, created.text
    template_id = int(created.json()["id"])
    uploaded = await client.post(
        f"{BASE}/templates/{template_id}/versions",
        headers=headers,
        data={"legal_entity_id": str(legal_entity_id)},
        files={"file": ("Договор.docx", source or _template_docx(), DOCX_MIME)},
    )
    assert uploaded.status_code == 200, uploaded.text
    version_id = int(uploaded.json()["id"])
    activated = await client.post(
        f"{BASE}/templates/{template_id}/versions/{version_id}/activate",
        headers=headers,
        params={"legal_entity_id": legal_entity_id},
    )
    assert activated.status_code == 200, activated.text
    assert activated.json()["status"] == "active"
    return template_id, version_id


async def _create_native_contract_template(
    client: AsyncClient,
    headers: dict[str, str],
    *,
    legal_entity_id: int,
) -> tuple[int, int]:
    return await _create_native_template(
        client,
        headers,
        legal_entity_id=legal_entity_id,
        document_type="contract",
    )


async def _seed_order(db) -> Order:
    customer = Customer(
        tenant_id=1,
        name="ООО Клиент API",
        full_legal_name="Общество с ограниченной ответственностью Клиент API",
        phone="+375290000101",
    )
    db.add(customer)
    await db.flush()
    order = Order(
        tenant_id=1,
        storefront_id=1,
        customer_id=int(customer.id),
        status=OrderStatus.NEGOTIATION,
        title="Поставка для API",
    )
    db.add(order)
    await db.commit()
    return order


@pytest.mark.asyncio
async def test_document_system_native_template_flow_discovers_catalog_and_activates(
    async_client: AsyncClient,
):
    headers = await _legacy_owner_headers(async_client)

    catalog = await async_client.get(
        f"{BASE}/placeholder-catalog",
        headers=headers,
        params={"doc_type": "contract"},
    )
    assert catalog.status_code == 200
    assert "document.official_full_number" in {
        item["name"] for item in catalog.json()["fields"]
    }
    assert "seller.entity_type_label" in {
        item["name"] for item in catalog.json()["fields"]
    }
    assert "document.issue_city" in {item["name"] for item in catalog.json()["fields"]}
    assert "seller.is_individual_entrepreneur" in {
        item["name"] for item in catalog.json()["conditions"]
    }
    seller_ip_condition = next(
        item
        for item in catalog.json()["conditions"]
        if item["name"] == "seller.is_individual_entrepreneur"
    )
    assert seller_ip_condition["start_syntax"] == (
        "{{#if seller.is_individual_entrepreneur}}"
    )
    assert seller_ip_condition["end_syntax"] == (
        "{{/if seller.is_individual_entrepreneur}}"
    )
    assert [item["anchor_syntax"] for item in catalog.json()["tables"]] == [
        "{{ lines }}",
        "{{ payment_schedule }}",
    ]
    waybill_catalog = await async_client.get(
        f"{BASE}/placeholder-catalog",
        headers=headers,
        params={"doc_type": "tn2"},
    )
    assert waybill_catalog.status_code == 200
    assert "transport.car_number" in {
        item["name"] for item in waybill_catalog.json()["fields"]
    }
    assert "line.country" in {
        item["name"] for item in waybill_catalog.json()["tables"][0]["row_fields"]
    }

    issuer_id = await _create_issuer(async_client, headers, name="ООО API Продавец")
    template_id, version_id = await _create_native_template(
        async_client,
        headers,
        legal_entity_id=issuer_id,
    )
    updated_template = await async_client.patch(
        f"{BASE}/templates/{template_id}",
        headers=headers,
        json={
            "legal_entity_id": issuer_id,
            "name": "Договор услуг API",
            "description": "Исправленная карточка без повторной загрузки",
            "contract_scenario": "services",
            "business_role": None,
        },
    )
    assert updated_template.status_code == 200, updated_template.text
    assert updated_template.json()["name"] == "Договор услуг API"
    assert updated_template.json()["contract_scenario"] == "services"
    wrong_role = await async_client.patch(
        f"{BASE}/templates/{template_id}",
        headers=headers,
        json={
            "legal_entity_id": issuer_id,
            "name": "Договор услуг API",
            "business_role": "offer",
        },
    )
    assert wrong_role.status_code == 400
    versions = await async_client.get(
        f"{BASE}/templates/{template_id}/versions",
        headers=headers,
        params={"legal_entity_id": issuer_id},
    )
    assert versions.status_code == 200, versions.text
    assert len(versions.json()["items"]) == 1
    version = versions.json()["items"][0]
    assert version["id"] == version_id
    assert version["version"] == 1
    assert version["status"] == "active"
    assert version["renderer"] == "docx"
    assert version["placeholder_schema"] == {
        "fields": ["customer.full_name", "document.official_full_number"],
        "conditions": ["seller.is_individual_entrepreneur"],
        "tables": [
            {
                "name": "payment_schedule",
                "row_fields": [
                    "payment.amount",
                    "payment.category",
                    "payment.due_day_kind",
                    "payment.due_days",
                    "payment.due_event",
                    "payment.note",
                    "payment.number",
                    "payment.share_percent",
                ],
            }
        ],
    }
    source = await async_client.get(
        f"{BASE}/templates/{template_id}/versions/{version_id}/source",
        headers=headers,
        params={"legal_entity_id": issuer_id},
    )
    assert source.status_code == 200, source.text
    assert source.content.startswith(b"PK")
    assert source.headers["cache-control"] == "private, no-store"
    assert "filename*=UTF-8''" in source.headers["content-disposition"]

    manual_schema = {
        "fields": ["customer.full_name", "document.official_full_number"],
        "conditions": ["seller.is_individual_entrepreneur"],
        "tables": [
            {
                "name": "payment_schedule",
                "row_fields": [
                    "payment.amount",
                    "payment.number",
                    "payment.share_percent",
                ],
            }
        ],
    }
    manually_uploaded = await async_client.post(
        f"{BASE}/templates/{template_id}/versions",
        headers=headers,
        data={
            "legal_entity_id": str(issuer_id),
            "placeholder_schema": json.dumps(manual_schema),
        },
        files={"file": ("Договор-2.docx", _template_docx(), DOCX_MIME)},
    )
    assert manually_uploaded.status_code == 200, manually_uploaded.text
    assert manually_uploaded.json()["placeholder_schema"] == manual_schema


@pytest.mark.asyncio
async def test_native_template_google_round_trip_creates_unactivated_revision(
    async_client: AsyncClient,
    db,
    monkeypatch,
):
    import importlib

    headers = await _legacy_owner_headers(async_client)
    issuer_id = await _create_issuer(async_client, headers, name="ООО Google Редактор")
    template_id, version_id = await _create_native_template(
        async_client,
        headers,
        legal_entity_id=issuer_id,
    )
    provider = _FakeGoogleTemplateEditor()
    document_router = importlib.import_module("modules.documents.api.router")

    async def _provider(**_kwargs):
        return provider

    monkeypatch.setattr(
        document_router,
        "get_google_document_edit_provider",
        _provider,
    )
    edit_path = (
        f"{BASE}/templates/{template_id}/versions/{version_id}/google-edit-session"
    )
    opened = await async_client.post(
        edit_path,
        headers=headers,
        params={"legal_entity_id": issuer_id},
    )
    assert opened.status_code == 200, opened.text
    assert opened.json()["status"] == "ready"
    assert opened.json()["can_edit"] is True

    edited = Document(BytesIO(_template_docx()))
    edited.add_paragraph("Email: {{ customer.email }}")
    output = BytesIO()
    edited.save(output)
    provider.content = output.getvalue()
    provider.revision = "revision-2"

    status = await async_client.get(
        edit_path,
        headers=headers,
        params={"legal_entity_id": issuer_id},
    )
    assert status.status_code == 200, status.text
    assert status.json()["status"] == "changed"

    sync_payload = {
        "expected_base_checksum_sha256": status.json()["base_checksum_sha256"],
        "expected_remote_revision": status.json()["remote_revision"],
        "idempotency_key": "api-sync-1",
    }
    synced = await async_client.post(
        f"{edit_path}/sync",
        headers=headers,
        params={"legal_entity_id": issuer_id},
        json=sync_payload,
    )
    assert synced.status_code == 200, synced.text
    assert synced.json()["session"]["status"] == "ready"
    assert synced.json()["new_template_version"]["version"] == 2
    assert synced.json()["new_template_version"]["status"] == "draft"

    repeated = await async_client.post(
        f"{edit_path}/sync",
        headers=headers,
        params={"legal_entity_id": issuer_id},
        json=sync_payload,
    )
    assert repeated.status_code == 200, repeated.text
    assert (
        repeated.json()["new_template_version"]["id"]
        == synced.json()["new_template_version"]["id"]
    )
    audit_events = (
        await db.execute(
            select(TenantAuditEvent).where(
                TenantAuditEvent.action == "document_template.google_sync"
            )
        )
    ).scalars().all()
    assert len(audit_events) == 1
    assert audit_events[0].entity_id == template_id
    assert (
        audit_events[0].change_set["new_template_version_id"]
        == synced.json()["new_template_version"]["id"]
    )

    versions = await async_client.get(
        f"{BASE}/templates/{template_id}/versions",
        headers=headers,
        params={"legal_entity_id": issuer_id},
    )
    assert versions.status_code == 200, versions.text
    assert [(item["version"], item["status"]) for item in versions.json()["items"]] == [
        (2, "draft"),
        (1, "active"),
    ]


@pytest.mark.asyncio
async def test_document_system_persists_seller_entity_type(async_client: AsyncClient):
    headers = await _legacy_owner_headers(async_client)

    created = await async_client.post(
        f"{BASE}/legal-entities",
        headers=headers,
        json={
            "display_name": "ИП API Продавец",
            "entity_type": "individual_entrepreneur",
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["entity_type"] == "individual_entrepreneur"

    updated = await async_client.patch(
        f"{BASE}/legal-entities/{created.json()['id']}",
        headers=headers,
        json={"entity_type": "organization"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["entity_type"] == "organization"


@pytest.mark.asyncio
async def test_issuer_envelope_branding_roundtrip_and_tenant_isolation(async_client: AsyncClient, db):
    _, _, owner = await _create_tenant_owner(db, slug='envelope-owner', username='envelope-owner')
    _, _, other_owner = await _create_tenant_owner(db, slug='envelope-other', username='envelope-other')
    headers = _staff_headers(owner)
    other_headers = _staff_headers(other_owner)
    image = BytesIO()
    Image.new('RGB', (80, 30), 'blue').save(image, format='PNG')
    logo = 'data:image/png;base64,' + base64.b64encode(image.getvalue()).decode()
    branding = {'name': 'Наша марка', 'logo_data_url': logo}
    created = await async_client.post(f'{BASE}/legal-entities', headers=headers, json={
        'display_name': 'Наш отправитель', 'envelope_branding': branding, 'requisites': {'city': 'Минск'},
    })
    assert created.status_code == 200, created.text
    assert created.json()['envelope_branding'] == branding
    entity_id = created.json()['id']
    listing = await async_client.get(f'{BASE}/legal-entities', headers=headers)
    assert listing.json()['items'][0]['envelope_branding'] == branding
    other_listing = await async_client.get(f'{BASE}/legal-entities', headers=other_headers)
    assert other_listing.json()['items'] == []
    url = f'{BASE}/legal-entities/{entity_id}'
    hidden = await async_client.patch(url, headers=other_headers, json={'envelope_branding': {'name': 'Чужая марка'}})
    assert hidden.status_code == 404
    updated = await async_client.patch(url, headers=headers, json={'envelope_branding': {'name': 'Новое название'}})
    assert updated.status_code == 200, updated.text
    assert updated.json()['envelope_branding'] == {**branding, 'name': 'Новое название'}
    assert updated.json()['requisites']['city'] == 'Минск'
    invalid = await async_client.patch(url, headers=headers, json={'envelope_branding': {'logo_data_url': 'data:image/png;base64,bm90LWFuLWltYWdl'}})
    assert invalid.status_code == 400
    cleared = await async_client.patch(url, headers=headers, json={'envelope_branding': {'logo_data_url': None}})
    assert cleared.status_code == 200
    assert cleared.json()['envelope_branding'] == {'name': 'Новое название', 'logo_data_url': None}


@pytest.mark.asyncio
async def test_issuer_tax_profile_roundtrips_through_requisites_updates(async_client: AsyncClient):
    headers = await _legacy_owner_headers(async_client)
    profile = {
        "regime": "Основная система налогообложения",
        "vat_basis": "Без НДС: пункт 6 статьи 130 НК",
        "effective_from": "2026-11-11",
        "verified_at": "2026-11-11",
        "official_source": "https://example.by/tax",
        "confirmation_basis": "Подтверждено пользователем на текущую дату; дата начала режима неизвестна.",
    }
    created = await async_client.post(
        f"{BASE}/legal-entities",
        headers=headers,
        json={"display_name": "Профиль налогов", "requisites": {"city": "Минск", "tax_profile": profile}},
    )
    assert created.status_code == 200, created.text
    assert created.json()["requisites"]["tax_profile"] == profile

    entity_id = created.json()["id"]
    updated = await async_client.patch(
        f"{BASE}/legal-entities/{entity_id}",
        headers=headers,
        json={"requisites": {"phone": "+375291111111"}},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["requisites"]["tax_profile"] == profile
    assert updated.json()["requisites"]["phone"] == "+375291111111"

    partial = await async_client.patch(
        f"{BASE}/legal-entities/{entity_id}",
        headers=headers,
        json={"requisites": {"tax_profile": {"vat_basis": "Другое основание"}}},
    )
    assert partial.status_code == 200, partial.text
    assert partial.json()["requisites"]["tax_profile"] == {
        **profile,
        "vat_basis": "Другое основание",
    }

    cleared = await async_client.patch(
        f"{BASE}/legal-entities/{entity_id}",
        headers=headers,
        json={"requisites": {"tax_profile": {}}},
    )
    assert cleared.status_code == 200, cleared.text
    assert "tax_profile" not in cleared.json()["requisites"]
    assert cleared.json()["requisites"]["phone"] == "+375291111111"

    invalid = await async_client.patch(
        f"{BASE}/legal-entities/{entity_id}",
        headers=headers,
        json={"requisites": {"tax_profile": {"official_source": "http://example.by"}}},
    )
    assert invalid.status_code == 422


@pytest.mark.asyncio
async def test_document_system_settings_mutations_require_owner(
    async_client: AsyncClient,
    db,
):
    _tenant, _storefront, manager = await _create_tenant_owner(
        db,
        slug="document-manager",
        username="document-manager",
        role="manager",
    )
    headers = _staff_headers(manager)

    read_catalog = await async_client.get(
        f"{BASE}/placeholder-catalog",
        headers=headers,
        params={"doc_type": "invoice"},
    )
    write_template = await async_client.post(
        f"{BASE}/templates",
        headers=headers,
        json={"legal_entity_id": 999, "name": "Недоступный", "doc_type": "contract"},
    )
    write_issuer = await async_client.post(
        f"{BASE}/legal-entities",
        headers=headers,
        json={"display_name": "Недоступное юридическое лицо"},
    )
    write_branding = await async_client.patch(
        f'{BASE}/legal-entities/999', headers=headers,
        json={'envelope_branding': {'name': 'Нет прав'}},
    )

    assert read_catalog.status_code == 200
    assert write_template.status_code == 403
    assert write_issuer.status_code == 403
    assert write_branding.status_code == 403


@pytest.mark.asyncio
async def test_document_system_draft_issue_is_idempotent_and_artifacts_are_tenant_isolated(
    async_client: AsyncClient,
    db,
    tmp_path,
    monkeypatch,
):
    import importlib

    document_router = importlib.import_module("modules.documents.api.router")
    monkeypatch.setattr(document_router, "_pdf_converter", lambda: _FakePdfConverter())

    headers = await _legacy_owner_headers(async_client)
    issuer_id = await _create_issuer(async_client, headers, name="ООО Выпуск API")
    template_id, _version_id = await _create_native_template(
        async_client,
        headers,
        legal_entity_id=issuer_id,
    )
    order = await _seed_order(db)
    draft = await async_client.post(
        f"{BASE}/orders/{order.id}/documents/drafts",
        headers=headers,
        json={
            "legal_entity_id": issuer_id,
            "document_type": "contract",
            "issue_date": "2026-08-26",
            "issue_city": "Минск",
            "template_id": template_id,
            "business_terms": {
                "contract_scenario": "services",
                "payment_schedule": [
                    {"share_percent": 100, "due_event": "before_work"}
                ],
            },
        },
    )
    assert draft.status_code == 200, draft.text
    document_id = int(draft.json()["id"])
    assert draft.json()["status"] == "draft"
    assert draft.json()["official_number"] is None
    assert draft.json()["issue_city"] == "Минск"

    issued = await async_client.post(
        f"{BASE}/documents/{document_id}/issue", headers=headers
    )
    repeated = await async_client.post(
        f"{BASE}/documents/{document_id}/issue", headers=headers
    )
    assert issued.status_code == repeated.status_code == 200
    assert (
        issued.json()["official_full_number"]
        == repeated.json()["official_full_number"]
        == "Д-2026-001"
    )
    assert {artifact["kind"] for artifact in issued.json()["artifacts"]} == {
        "pdf",
        "rendered_docx",
    }
    artifact_id = issued.json()["artifacts"][0]["id"]
    own_download = await async_client.get(
        f"{BASE}/artifacts/{artifact_id}/download",
        headers=headers,
    )
    assert own_download.status_code == 200
    assert own_download.headers["cache-control"] == "private, no-store"

    artifact = await db.get(DocumentArtifact, artifact_id)
    assert artifact is not None
    artifact.checksum_sha256 = "0" * 64
    db.add(artifact)
    await db.commit()
    corrupted = await async_client.get(
        f"{BASE}/artifacts/{artifact_id}/download",
        headers=headers,
    )
    assert corrupted.status_code == 409
    assert corrupted.json()["detail"]["error_code"] == (
        "document_artifact_integrity_failed"
    )

    _tenant_b, _storefront_b, owner_b = await _create_tenant_owner(
        db,
        slug="document-artifact-other",
        username="document-artifact-other-owner",
    )
    denied = await async_client.get(
        f"{BASE}/artifacts/{artifact_id}/download",
        headers=_staff_headers(owner_b),
    )
    assert denied.status_code == 404


@pytest.mark.asyncio
async def test_document_system_deletes_only_unissued_native_draft(
    async_client: AsyncClient,
    db,
    monkeypatch,
):
    import importlib

    document_router = importlib.import_module("modules.documents.api.router")
    monkeypatch.setattr(document_router, "_pdf_converter", lambda: _FakePdfConverter())

    headers = await _legacy_owner_headers(async_client)
    issuer_id = await _create_issuer(async_client, headers, name="ООО Черновики API")
    template_id, _version_id = await _create_native_template(
        async_client,
        headers,
        legal_entity_id=issuer_id,
    )
    order = await _seed_order(db)

    async def create_draft():
        response = await async_client.post(
            f"{BASE}/orders/{order.id}/documents/drafts",
            headers=headers,
            json={
                "legal_entity_id": issuer_id,
                "document_type": "contract",
                "issue_date": "2026-08-31",
                "template_id": template_id,
                "business_terms": {
                    "contract_scenario": "services",
                    "payment_schedule": [
                        {"share_percent": 100, "due_event": "before_work"}
                    ],
                },
            },
        )
        assert response.status_code == 200, response.text
        return int(response.json()["id"])

    removable_id = await create_draft()
    removed = await async_client.delete(
        f"{BASE}/documents/{removable_id}/draft",
        headers=headers,
    )
    assert removed.status_code == 204, removed.text
    listed = await async_client.get(
        f"{BASE}/orders/{order.id}/documents",
        headers=headers,
    )
    assert removable_id not in {item["id"] for item in listed.json()["items"]}

    issued_id = await create_draft()
    issued = await async_client.post(
        f"{BASE}/documents/{issued_id}/issue",
        headers=headers,
    )
    assert issued.status_code == 200, issued.text
    protected = await async_client.delete(
        f"{BASE}/documents/{issued_id}/draft",
        headers=headers,
    )
    assert protected.status_code == 409
    assert protected.json()["detail"]["error_code"] == "managed_document_immutable"


@pytest.mark.asyncio
async def test_document_system_templates_are_hidden_from_another_tenant(
    async_client: AsyncClient,
    db,
):
    headers_a = await _legacy_owner_headers(async_client)
    issuer_a = await _create_issuer(async_client, headers_a, name="ООО Tenant A")
    template_id, _version_id = await _create_native_template(
        async_client,
        headers_a,
        legal_entity_id=issuer_a,
    )
    _tenant_b, _storefront_b, owner_b = await _create_tenant_owner(
        db,
        slug="document-template-other",
        username="document-template-other-owner",
    )
    headers_b = _staff_headers(owner_b)
    issuer_b = await _create_issuer(async_client, headers_b, name="ООО Tenant B")

    foreign_list = await async_client.get(
        f"{BASE}/templates/{template_id}/versions",
        headers=headers_b,
        params={"legal_entity_id": issuer_b},
    )
    foreign_template_list = await async_client.get(
        f"{BASE}/templates",
        headers=headers_b,
        params={"legal_entity_id": issuer_a},
    )

    assert foreign_list.status_code == 404
    assert foreign_template_list.status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("document_type", ["contract", "act"])
async def test_selected_customer_readiness_reports_advice_and_existing_draft_can_issue(
    async_client, db, monkeypatch, document_type
):
    import importlib
    from copy import deepcopy
    from models import OrderDocument, DocumentNumberReservation

    document_router = importlib.import_module("modules.documents.api.router")
    headers = await _legacy_owner_headers(async_client)
    issuer_id = await _create_issuer(async_client, headers, name="ООО Readiness API")
    template_id, version_id = await _create_native_template(
        async_client, headers, legal_entity_id=issuer_id, document_type=document_type
    )
    order = await _seed_order(db)
    customer = await db.get(Customer, order.customer_id)
    # The shared seed defaults to an individual despite its company-like name.
    # This regression exercises company fields and labels explicitly.
    customer.type = "company"
    db.add(customer)
    await db.commit()
    if document_type == "act":
        db.add(
            OrderDocument(
                tenant_id=1,
                legal_entity_id=issuer_id,
                order_id=order.id,
                doc_type="contract",
                status="issued",
                number="Д-001",
                internal_reference="readiness-api-act-basis",
                official_date=date(2026, 8, 20),
                render_snapshot={"meta": {"document_role_type": "executor_payer"}},
                google_file_id=None,
                google_edit_url=None,
            )
        )
        await db.commit()
    payload = {
        "legal_entity_id": issuer_id,
        "document_type": document_type,
        "issue_date": "2026-08-26",
        "template_id": template_id,
        "business_terms": {
            "contract_scenario": "services",
            "payment_schedule": [{"share_percent": 100, "due_event": "before_work"}],
        }
        if document_type == "contract"
        else None,
        "act_terms": {"claims_status": "none"} if document_type == "act" else None,
    }
    preflight = await async_client.post(
        f"{BASE}/orders/{order.id}/documents/readiness", headers=headers, json=payload
    )
    assert preflight.status_code == 200 and preflight.json()["can_issue"]
    assert preflight.json()["template_version_id"] == version_id
    assert (
        not (
            await db.execute(
                select(OrderDocument).where(OrderDocument.doc_type == document_type)
            )
        )
        .scalars()
        .all()
    )
    customer = await db.get(Customer, order.customer_id)
    customer.name = customer.full_legal_name = ""
    db.add(customer)
    await db.commit()
    missing = await async_client.post(
        f"{BASE}/orders/{order.id}/documents/readiness", headers=headers, json=payload
    )
    assert missing.status_code == 200 and missing.json()["can_issue"]
    advice = missing.json()["missing_fields"]
    assert advice == [{"field": "customer.full_name", "label": "Полное наименование клиента", "critical": False}]
    draft = await async_client.post(
        f"{BASE}/orders/{order.id}/documents/drafts", headers=headers, json=payload
    )
    assert draft.status_code == 200, draft.text
    assert draft.json()["customer_readiness"]["missing_fields"] == advice
    doc_id = draft.json()["id"]
    saved = await db.get(OrderDocument, doc_id)
    patched = deepcopy(saved.render_snapshot)
    patched["meta"]["customer_readiness"] = {
        "checked": True, "can_issue": False, "missing_fields": [{**advice[0], "critical": True}]
    }
    saved.render_snapshot = patched
    db.add(saved)
    await db.commit()
    listing = await async_client.get(
        f"{BASE}/orders/{order.id}/documents", headers=headers
    )
    assert listing.status_code == 200
    listed = next(item for item in listing.json()["items"] if item["id"] == doc_id)
    assert listed["customer_readiness"] == {"checked": True, "can_issue": True, "missing_fields": advice}
    checked = await async_client.get(f"{BASE}/documents/{doc_id}/readiness", headers=headers)
    assert checked.status_code == 200 and checked.json() == listed["customer_readiness"]
    monkeypatch.setattr(document_router, "_pdf_converter", lambda: _FakePdfConverter())
    issue = await async_client.post(f"{BASE}/documents/{doc_id}/issue", headers=headers)
    assert issue.status_code == 200, issue.text
    assert issue.json()["status"] == "issued"
    assert issue.json()["customer_readiness"] == listed["customer_readiness"]
    assert len((await db.execute(select(DocumentNumberReservation))).scalars().all()) == 1
    assert {a.kind for a in (await db.execute(select(DocumentArtifact))).scalars()} == {"rendered_docx", "pdf"}
    other_tenant, _storefront, user = await _create_tenant_owner(
        db, slug="readiness-other", username="readiness-other-owner"
    )
    forbidden = await async_client.get(
        f"{BASE}/documents/{doc_id}/readiness", headers=_staff_headers(user)
    )
    assert forbidden.status_code == 404

@pytest.mark.asyncio
async def test_ambiguous_role_blocks_selection_readiness_and_draft_before_save(async_client, db):
    from io import BytesIO
    from docx import Document
    from models import OrderDocument

    headers = await _legacy_owner_headers(async_client)
    issuer = await _create_issuer(async_client, headers, name="ООО Проверка ролей")
    source = Document(BytesIO(_template_docx()))
    source.add_paragraph('далее — “Исполнитель”, далее — “Заказчик”. Работу принимает Заказчик.')
    output = BytesIO()
    source.save(output)
    template_id, _ = await _create_native_template(async_client, headers, legal_entity_id=issuer, source=output.getvalue())
    order = await _seed_order(db)
    payload = {"legal_entity_id": issuer, "template_id": template_id, "document_type": "contract",
               "issue_date": "2026-08-26", "document_role_type": "seller_payer",
               "business_terms": {"contract_scenario": "services",
                                  "payment_schedule": [{"share_percent": 100, "due_event": "before_work"}]}}
    for action in ("readiness", "drafts"):
        response = await async_client.post(f"{BASE}/orders/{order.id}/documents/{action}", headers=headers, json=payload)
        assert response.status_code == 409, response.text
        assert "Выберите шаблон" in response.text
    assert not (await db.execute(select(OrderDocument).where(OrderDocument.order_id == order.id))).scalars().all()


@pytest.mark.asyncio
async def test_historical_frozen_role_conflict_only_blocks_template_rendering(
    async_client, db, _local_document_storage,
):
    from models import OrderDocument
    from modules.documents.application.artifact_helpers import artifact_row
    from modules.documents.infrastructure.artifact_storage import PrivateDocumentArtifactStorage

    headers = await _legacy_owner_headers(async_client)
    issuer = await _create_issuer(async_client, headers, name="ООО Исторический договор")
    source = Document(BytesIO(_template_docx()))
    source.add_paragraph('далее — “Исполнитель”, далее — “Заказчик”. Работу принимает Заказчик.')
    output = BytesIO()
    source.save(output)
    template_id, _ = await _create_native_template(
        async_client, headers, legal_entity_id=issuer, source=output.getvalue()
    )
    order = await _seed_order(db)
    response = await async_client.post(f"{BASE}/orders/{order.id}/documents/drafts", headers=headers, json={
        "legal_entity_id": issuer, "template_id": template_id, "document_type": "contract",
        "issue_date": "2026-08-26", "document_role_type": "executor_customer",
        "business_terms": {"contract_scenario": "services",
                           "payment_schedule": [{"share_percent": 100, "due_event": "before_work"}]},
    })
    assert response.status_code == 200, response.text
    draft = await db.get(OrderDocument, response.json()["id"])
    # This snapshot predates the creation-time check for conflicting role declarations.
    draft.render_snapshot = {**draft.render_snapshot, "meta": {
        **draft.render_snapshot["meta"], "document_role_type": "seller_payer",
    }}
    await db.commit()
    url = f"{BASE}/documents/{draft.id}"
    for action in ("readiness", "preview?format=docx", "preview?format=pdf"):
        result = await async_client.get(f"{url}/{action}", headers=headers)
        assert result.status_code == 409, result.text
        assert "Выберите шаблон" in result.text

    editable = Document()
    editable.add_paragraph("Сохранённая редакция № {{ document.official_full_number }}")
    output = BytesIO()
    editable.save(output)
    storage = PrivateDocumentArtifactStorage(_local_document_storage)
    stored = await storage.save(tenant_id=draft.tenant_id, document_id=draft.id, kind="source_docx",
                                filename="stored.docx", content_type=DOCX_MIME, content=output.getvalue())
    artifact = artifact_row(stored)
    db.add(artifact)
    await db.commit()
    preview = await async_client.get(f"{url}/preview?format=docx", headers=headers)
    assert preview.status_code == 200, preview.text[:200]
    assert "Сохранённая редакция" in Document(BytesIO(preview.content)).paragraphs[0].text
    download = await async_client.get(f"{BASE}/artifacts/{artifact.id}/download", headers=headers)
    assert download.status_code == 200
    assert download.content == await storage.read(stored) == output.getvalue()
    assert draft.official_number is None
