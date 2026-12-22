from copy import deepcopy
from io import BytesIO

import pytest
from docx import Document
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import settings
from models import OrderDocument
from modules.documents.application import NativeTemplateVersionService
from modules.documents.application.native_template_discovery import discover_native_placeholder_contract
from tests.integration.test_managed_document_lifecycle import _seed, _template_docx
from tests.integration.test_manager_document_system_api import BASE, _legacy_owner_headers


@pytest.fixture
async def db(db_engine):
    async with AsyncSession(db_engine, expire_on_commit=False) as session:
        yield session


async def create_repair_template(db, scope, issuer, storage):
    template = await NativeTemplateVersionService.create_template(
        db, tenant_scope=scope, legal_entity_id=issuer.id, doc_type="contract",
        name="Диагностика и ремонт", contract_scenario="repair",
    )
    doc = Document(BytesIO(_template_docx()))
    doc.add_paragraph("{{#if warranty.work.present}}")
    doc.add_paragraph("Гарантия {{ warranty.work.months }} мес. {{ warranty.repair.standard }} {{ warranty.work.terms }}")
    doc.add_paragraph("{{/if warranty.work.present}}")
    doc.add_paragraph("{{ payment.summary }}")
    content = BytesIO()
    doc.save(content)
    data = content.getvalue()
    version = await NativeTemplateVersionService.upload_native_docx_version(
        db, tenant_scope=scope, legal_entity_id=issuer.id, template_id=template.id,
        filename="repair.docx", content=data, storage=storage,
        placeholder_contract=discover_native_placeholder_contract(data),
    )
    await NativeTemplateVersionService.activate_version(
        db, tenant_scope=scope, legal_entity_id=issuer.id, template_id=template.id, version_id=version.id,
    )
    return template


@pytest.mark.asyncio
async def test_manager_repair_contract_defaults_and_manual_revision_preview(db, async_client, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_LOCAL_DIR", str(tmp_path / "private-documents"))
    scope, order, issuer, storage, _ = await _seed(db, tmp_path)
    template = await create_repair_template(db, scope, issuer, storage)
    headers = await _legacy_owner_headers(async_client)
    response = await async_client.post(f"{BASE}/orders/{order.id}/documents/drafts", headers=headers, json={
        "legal_entity_id": issuer.id, "template_id": template.id, "document_type": "contract", "issue_date": "2026-06-02",
        "business_terms": {"contract_scenario": "repair", "payment_schedule": [{"share_percent": 100, "due_event": "before_work"}]},
    })
    assert response.status_code == 200, response.text
    url = f"{BASE}/documents/{response.json()['id']}"

    async def preview():
        response = await async_client.get(f"{url}/preview?format=docx", headers=headers)
        assert response.status_code == 200, response.text
        return "\n".join(p.text for p in Document(BytesIO(response.content)).paragraphs)

    assert "Гарантия 12 мес. С даты подписания акта выполненных работ" in await preview()
    parameters_url = f"{url}/draft/parameters"
    params = (await async_client.get(parameters_url, headers=headers)).json()
    assert response.json()["customer_readiness"]["can_issue"]
    assert params["business_terms"]["work_warranty_months"] == 12
    assert params["business_terms"]["work_warranty_terms"] is None
    params["business_terms"].update(work_warranty_months=18, work_warranty_terms="Согласованное условие")
    changed = await async_client.patch(parameters_url, headers=headers, json={
        "expected_revision": params["revision"], "business_terms": params["business_terms"],
    })
    assert changed.status_code == 200, changed.text
    fresh = (await async_client.get(parameters_url, headers=headers)).json()
    assert fresh["business_terms"]["work_warranty_months"] == 18
    text = await preview()
    assert "Гарантия 18 мес. С даты подписания" in text
    assert text.count("Согласованное условие") == 1


    # A revision created before the standard existed retains its saved wording during edits and preview.
    original = await db.get(OrderDocument, response.json()["id"])
    historical = deepcopy(original.render_snapshot)
    historical["meta"].pop("repair_warranty_standard")
    original.render_snapshot = historical
    await db.commit()
    old = (await async_client.get(parameters_url, headers=headers)).json()
    changed = await async_client.patch(parameters_url, headers=headers, json={
        "expected_revision": old["revision"], "issue_date": "2026-06-04",
    })
    assert changed.status_code == 200
    historical_preview = await preview()
    assert "Гарантия 18 мес. Согласованное условие" in " ".join(historical_preview.split())
    assert "С даты подписания" not in historical_preview

    saved = (await async_client.get(parameters_url, headers=headers)).json()
    saved["business_terms"]["work_warranty_months"] = 21
    edited = await async_client.patch(parameters_url, headers=headers, json={
        "expected_revision": saved["revision"], "business_terms": saved["business_terms"],
    })
    assert edited.status_code == 200, edited.text
    text = await preview()
    assert "Гарантия 21 мес. С даты подписания" in text
    assert text.count("Согласованное условие") == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("on_create", [True, False])
async def test_legacy_repair_replacement_opts_in_on_warranty_edit(db, async_client, tmp_path, monkeypatch, on_create):
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_LOCAL_DIR", str(tmp_path / "private-documents"))
    scope, order, issuer, storage, _ = await _seed(db, tmp_path)
    template = await create_repair_template(db, scope, issuer, storage)
    headers = await _legacy_owner_headers(async_client)
    create_url = f"{BASE}/orders/{order.id}/documents/drafts"
    terms = {"contract_scenario": "repair", "payment_schedule": [{"share_percent": 100, "due_event": "before_work"}]}
    payload = {"legal_entity_id": issuer.id, "template_id": template.id, "document_type": "contract",
               "issue_date": "2026-06-02", "business_terms": terms}
    result = await async_client.post(create_url, headers=headers, json=payload)
    assert result.status_code == 200, result.text
    original = await db.get(OrderDocument, result.json()["id"])
    frozen = deepcopy(original.render_snapshot)
    del frozen["meta"]["repair_warranty_standard"]
    frozen["meta"]["draft_parameters"]["business_terms"]["work_warranty_months"] = None
    frozen["values"]["warranty.work.months"] = ""
    frozen["conditions"]["warranty.work.present"] = False
    original.render_snapshot = frozen
    original.status = "issued"
    await db.commit()

    edits = {"work_warranty_months": 18 if on_create else 12, "work_warranty_terms": "Ручное дополнение."}
    result = await async_client.post(create_url, headers=headers, json={
        **payload, "replaces_document_id": original.id, "business_terms": {**terms, **(edits if on_create else {})},
    })
    assert result.status_code == 200, result.text
    url = f"{BASE}/documents/{result.json()['id']}"
    if not on_create:
        preview = await async_client.get(f"{url}/preview?format=docx", headers=headers)
        assert preview.status_code == 200, preview.text
        assert all("Гарантия" not in p.text for p in Document(BytesIO(preview.content)).paragraphs)
        params = (await async_client.get(f"{url}/draft/parameters", headers=headers)).json()
        assert params["business_terms"]["work_warranty_months"] is None
        edited = await async_client.patch(f"{url}/draft/parameters", headers=headers, json={
            "expected_revision": params["revision"], "business_terms": {**params["business_terms"], **edits},
        })
        assert edited.status_code == 200, edited.text
    preview = await async_client.get(f"{url}/preview?format=docx", headers=headers)
    assert preview.status_code == 200, preview.text
    text = "\n".join(p.text for p in Document(BytesIO(preview.content)).paragraphs)
    assert f"Гарантия {edits['work_warranty_months']} мес." in text
    for wording in ("правил эксплуатации", "предоставленные и установленные", edits["work_warranty_terms"]):
        assert text.count(wording) == 1
    await db.refresh(original)
    assert original.render_snapshot == frozen
