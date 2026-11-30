"""The №705 commercial scenario on disposable CRM data and the MCP HTTP transport."""

import base64
from copy import deepcopy
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import os

import pytest
from docx import Document
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from core.command_actor import CommandActor
from core.config import settings
from models import Customer, DocumentLegalEntity, DocumentTemplate, OrderDocument
from modules.documents.application import ManagedDocumentService, NativeTemplateVersionService
from modules.documents.application.native_template_discovery import discover_native_placeholder_contract
from modules.documents.application.artifact_helpers import build_render_inputs
from modules.documents.application.template_selection import load_document_template_version
from modules.documents.domain.offer_terms import OFFER_BLOCKS
from modules.documents.infrastructure.renderers import NativeDocxRenderer
from schemas_mail import MailConfirmPayload, MailDraftCreatePayload
from services.connector_file_service import ConnectorFileError, ConnectorFileService
from services.mail_workspace_service import MailWorkspaceService as Mail
from services.order_proposal_version import proposal_version
from tests.integration.test_connector_mcp_maintenance import call, client_for, grant, success
from tests.integration.test_connector_service_order_document import _setup
from tests.integration.test_managed_document_lifecycle import FakePdfConverter
from tests.integration.test_manager_document_system_api import BASE, _legacy_owner_headers
from tests.mail_workspace_test_support import smtp_settings  # noqa: F401


WORK = (
    "Поиск негерметичности опрессовкой сухим азотом и/или совместимым УФ-индикатором; "
    "устранение утечки; повторный контроль герметичности; вакуумирование; полная заправка R410A по массе "
    "согласно документации изготовителя; проверка рабочих параметров, настройка и контроль работы в режиме охлаждения. "
    "В цену включены выезд, транспортные расходы, хладагент и необходимые расходные материалы."
)
PAYMENT = "Условия оплаты: 100% предоплата до начала выполнения работ."
PERFORMANCE = "Срок выполнения работ: 10 рабочих дней при соблюдении указанных ниже температурных условий."
TEMPERATURE = (
    "Работы выполняются только при температуре наружного воздуха выше 0 °C и соблюдении предусмотренных "
    "изготовителем условий эксплуатации оборудования в режиме охлаждения. Это необходимо для проверки рабочих "
    "давлений, настройки оборудования и контроля результата ремонта при устойчивой работе кондиционера в режиме "
    "охлаждения. При несоблюдении указанных условий выполнение работ переносится до наступления подходящих погодных "
    "условий; дата выезда согласовывается с заказчиком дополнительно."
)


def offer_source():
    external_fixture = os.environ.get("MVN_OFFER_QA_TEMPLATE")
    if external_fixture:
        return Path(external_fixture).read_bytes()
    doc = Document()
    doc.add_paragraph("КП {{ customer.full_name }}")
    table = doc.add_table(rows=2, cols=3)
    for cell, text in zip(table.rows[0].cells, ("{{ offer.line_title }}", "Ед.", "Сумма")):
        cell.text = text
    for cell, text in zip(table.rows[1].cells, ("{{ lines }}{{ line.title }}", "{{ line.unit }}", "{{ line.amount }}")):
        cell.text = text
    for name in (*OFFER_BLOCKS, "equipment"):
        doc.add_paragraph(f"{{{{#if offer.has_{name}}}}}")
        doc.add_paragraph(f"{{{{ offer.{name} }}}}")
        doc.add_paragraph(f"{{{{/if offer.has_{name}}}}}")
    stream = BytesIO()
    doc.save(stream)
    return stream.getvalue()


async def seed_repair_offer(db, tmp_path):
    _, inputs, storage, artifacts, line = await _setup(db, tmp_path, document_type="offer")
    template = (await db.execute(select(DocumentTemplate).where(DocumentTemplate.doc_type == "offer"))).scalars().one()
    line.title, line.description, line.price, line.unit = "Комплекс работ по ремонту кондиционера", WORK, Decimal("1400.00"), "компл."
    db.add(line)
    issuer = await db.get(DocumentLegalEntity, inputs.legal_entity_id)
    issuer.requisites = {"legal_address": "220000, г. Минск, ул. Примерная, 1", "phone": "+375 29 000 00 00",
        "email": "office@example.test", "iban": "BY00 TEST 0000 0000 0000 0000 0000", "bank_name": "Тестовый банк, г. Минск",
        "bic": "TESTBY00", "signer_name": "И. И. Иванов"}
    db.add(issuer)
    await db.commit()
    source = offer_source()
    from models.tenancy import TenantScope
    scope = TenantScope(1, 1, is_system=True)
    version = await NativeTemplateVersionService.upload_native_docx_version(db, tenant_scope=scope,
        legal_entity_id=inputs.legal_entity_id, template_id=template.id, filename="КП.docx", content=source,
        placeholder_contract=discover_native_placeholder_contract(source), storage=storage)
    await NativeTemplateVersionService.activate_version(db, tenant_scope=scope, legal_entity_id=inputs.legal_entity_id,
        template_id=template.id, version_id=version.id)
    prepare = {
        "order_id": inputs.order_id, "proposal_id": inputs.proposal_id, "issue_date": "2026-11-30",
        "expected_version": await proposal_version(db, inputs.order_id, inputs.proposal_id),
        "idempotency_key": "repair-705-offer-prepare-01",
        "offer_terms": {"payment": {"mode": "custom", "text": PAYMENT},
            "performance": {"mode": "custom", "text": PERFORMANCE},
            "special": {"mode": "custom", "text": TEMPERATURE}, "introduction": {"mode": "hidden"}},
        "offer_details": {"requirements_source": "Фиксированная копия заявки №705", "equipment_description": "Один кондиционер"},
    }
    return scope, prepare, storage, artifacts, line


@pytest.mark.asyncio
async def test_repair_offer_http_lifecycle_and_mail_recovery(db_engine, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_LOCAL_DIR", str(tmp_path / "private-documents"))
    monkeypatch.setattr("modules.documents.application.offer_files.configured_pdf_converter", lambda: FakePdfConverter())
    monkeypatch.setattr(settings, "CONNECTOR_CHATGPT_FILE_HOSTS", ["files.example"])
    async with AsyncSession(db_engine, expire_on_commit=False) as db:
        scope, prepare, storage, artifacts, line = await seed_repair_offer(db, tmp_path)
        token, staff, _, _ = await grant(db, scopes=("kitlane:read kitlane:orders:write kitlane:contracts:drafts:write "
            "kitlane:mail:read kitlane:mail:drafts:write"))
        actor = CommandActor(staff.id, staff.username, scope, "manager")
        async with client_for(db, token) as client:
            prepared = success(await call(client, "prepare_service_order_offer", prepare))["result"]
            assert prepared["total_byn"] == "1400.00" and prepared["vat_label"] == "без НДС"
            assert prepared["lines"][0]["quantity"] == "1" and prepared["lines"][0]["unit"] == "компл."
            assert prepared["offer_terms"]["introduction"]["text"] is None
            assert prepared["offer_terms"]["delivery"]["text"] is None
            document_id = prepared["document_id"]
            document_revision = prepared["document_revision"]
            original = await call(client, "get_service_order_offer_file", {
                "document_id": document_id, "document_revision": document_revision, "format": "docx",
            })
            docx = base64.b64decode(next(item["resource"]["blob"] for item in original["content"] if item["type"] == "resource"))
            rendered = Document(BytesIO(docx))
            text = "\n".join(p.text for p in rendered.paragraphs)
            assert PAYMENT in text and PERFORMANCE in text and TEMPERATURE in text
            assert "10 банковских дней" not in text and "Срок поставки" not in text
            assert "Наименование работ и услуг" in rendered.tables[0].rows[0].cells[1 if os.environ.get("MVN_OFFER_QA_TEMPLATE") else 0].text
            if output := os.environ.get("MVN_OFFER_QA_OUTPUT"):
                Path(output).write_bytes(docx)
            if output := os.environ.get("MVN_OFFER_QA_LONG_OUTPUT"):
                saved_document = await db.get(OrderDocument, document_id)
                snapshot = deepcopy(saved_document.render_snapshot)
                model_row, = snapshot["table_rows"]["lines"]
                snapshot["table_rows"]["lines"] = [{**model_row, "line.number": str(i),
                    "line.title": f"Объект {i}. " + model_row["line.title"]} for i in range(1, 16)]
                snapshot["values"]["totals.amount"] = "21000.00"
                snapshot["values"]["totals.amount_in_words"] = "Двадцать одна тысяча белорусских рублей 00 копеек"
                template, version = await load_document_template_version(db, tenant_scope=scope, document=saved_document)
                spec, context = build_render_inputs(template=template, version=version, source=offer_source(), snapshot=snapshot)
                Path(output).write_bytes(NativeDocxRenderer().render(spec, context).content)

            message = (await Mail.create_draft(db, actor=actor, payload=MailDraftCreatePayload(
                order_id=prepare["order_id"], to=["customer@example.test"], subject="Ремонт кондиционера",
            ), idempotency_key="fixture-705-mail-001")).value
            attached = {"draft_id": message.id, "expected_version": message.version, "document_id": document_id,
                "document_revision": document_revision, "idempotency_key": "fixture-705-native-attach-001"}
            saved = success(await call(client, "attach_service_order_offer_to_mail", attached))["result"]
            assert saved["attachments"][0]["document_revision"] == document_revision
            assert PAYMENT in saved["body_text"] and saved["offer_body_review"]["requires_review"] is False
            saved_id = saved["attachments"][0]["id"]
            await Mail.confirm(db, actor=actor, draft_id=saved["id"], payload=MailConfirmPayload(
                expected_version=saved["version"], content_hash=saved["content_hash"],
            ), idempotency_key="fixture-705-mail-confirm-001")

            async def unavailable(file):
                raise ConnectorFileError("Invalid fixture file")
            monkeypatch.setattr(ConnectorFileService, "download_attachment", unavailable)
            failed = await call(client, "replace_mail_draft_attachment", {"draft_id": saved["id"],
                "expected_version": saved["version"], "attachment_id": saved_id, "idempotency_key": "fixture-705-upload-001",
                "file": {"file_id": "file-fixture", "download_url": "https://files.example/new.pdf", "file_name": "new.pdf"}})
            assert failed["isError"]
            previous = success(await call(client, "get_mail", {"message_id": saved["id"]}))
            assert previous["confirmed_version"] == saved["version"] and previous["attachments"][0]["id"] == saved_id

            # Change conditions on the same draft, and simulate a lost successful response.
            update = {"document_id": document_id, "expected_document_revision": document_revision,
                "offer_terms": {"payment": {"mode": "custom", "text": "Оплата по факту выполнения работ."}},
                "idempotency_key": "fixture-705-payment-change-001"}
            await call(client, "update_service_order_offer", update)
        async with client_for(db, token) as client:
            listed = success(await call(client, "list_order_documents", {"order_id": prepare["order_id"], "document_type": "offer"}))
            assert listed["total"] == 1 and listed["items"][0]["document_id"] == document_id
            retry = success(await call(client, "update_service_order_offer", update))
            assert retry["replayed"] and retry["result"]["offer_terms"]["performance"]["text"] == PERFORMANCE
            changed = retry["result"]
            assert changed["offer_terms"]["payment"]["text"] == "Оплата по факту выполнения работ."
            stale_edit = await call(client, "update_service_order_offer", {**update, "idempotency_key": "fixture-705-other-change-001"})
            assert stale_edit["isError"]
            reassigned = success(await call(client, "attach_service_order_offer_to_mail", {**attached,
                "expected_version": saved["version"], "replace_attachment_id": saved_id,
                "document_revision": changed["document_revision"], "idempotency_key": "fixture-705-native-replace-001"}))["result"]
            assert len(reassigned["attachments"]) == 1 and reassigned["confirmed_version"] is None
            assert "по факту выполнения" in reassigned["body_text"] and "предоплата" not in reassigned["body_text"]

            line.price = Decimal("1500.00")
            await db.commit()
            stale = success(await call(client, "get_service_order_offer", {"document_id": document_id}))
            assert stale["stale"] and stale["total_byn"] == "1400.00"
            diff = success(await call(client, "preview_service_order_offer_refresh", {"document_id": document_id}))
            assert any(row["field"] == "lines" for row in diff["changes"])
            refreshed = success(await call(client, "refresh_service_order_offer", {"document_id": document_id,
                "expected_document_revision": diff["document_revision"], "expected_version": diff["proposal_version"],
                "expected_refresh_version": diff["refresh_version"], "idempotency_key": "fixture-705-offer-refresh-001"}))["result"]
            assert refreshed["total_byn"] == "1500.00" and not refreshed["stale"] and refreshed["offer_terms"] == changed["offer_terms"]
            reset = success(await call(client, "update_service_order_offer", {"document_id": document_id,
                "expected_document_revision": refreshed["document_revision"], "offer_terms": {"payment": {"mode": "default"}},
                "idempotency_key": "fixture-705-offer-reset-001"}))["result"]
            assert reset["offer_terms"]["payment"]["text"] == PAYMENT

            issued = await ManagedDocumentService.issue(db, tenant_scope=scope, document_id=document_id,
                template_storage=storage, artifact_storage=artifacts, pdf_converter=FakePdfConverter())
            old = success(await call(client, "get_service_order_offer", {"document_id": document_id}))
            correction = {**prepare, "replaces_document_id": document_id, "expected_document_revision": old["document_revision"],
                "expected_version": old["current_proposal_version"], "offer_terms": {}, "idempotency_key": "fixture-705-offer-correct-001"}
            del correction["offer_details"]
            new = success(await call(client, "prepare_service_order_offer", correction))["result"]
            assert new["replaces_document_id"] == document_id and new["offer_terms"] == old["offer_terms"]
            assert new["offer_details"] == old["offer_details"] and issued.document.status == "issued"
            assert {item.kind for item in issued.artifacts} == {"rendered_docx", "pdf"}
            for file_format in ("docx", "pdf"):
                saved_file = success(await call(client, "get_service_order_offer_file", {"document_id": document_id,
                    "document_revision": old["document_revision"], "format": file_format}))
                assert not saved_file["is_preview"] and saved_file["size"] > 0

            order = success(await call(client, "get_order", {"order_id": prepare["order_id"]}))
            replacement_customer = Customer(tenant_id=scope.tenant_id, name="Заказчик тестового ремонта", phone="000")
            db.add(replacement_customer)
            await db.commit()
            linked = success(await call(client, "change_order_customer", {"order_id": order["id"],
                "expected_version": order["workflow_revision"], "expected_customer_id": order["customer_id"],
                "customer_id": replacement_customer.id, "idempotency_key": "fixture-705-customer-change-001"}))["result"]
            assert linked["stale_draft_ids"] == [new["document_id"]]
            assert success(await call(client, "get_service_order_offer", {"document_id": new["document_id"]}))["stale"]
            assert success(await call(client, "get_service_order_offer", {"document_id": document_id}))["customer_id"] == order["customer_id"]


@pytest.mark.asyncio
async def test_manager_saves_offer_blocks_and_validates_null_and_blank(async_client, db, tmp_path, monkeypatch):
    from importlib import import_module

    _, inputs, _, _, _ = await seed_repair_offer(db, tmp_path)
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_LOCAL_DIR", str(tmp_path / "private-documents"))
    monkeypatch.setattr(import_module("modules.documents.api.router"), "_pdf_converter", lambda: FakePdfConverter())
    headers = await _legacy_owner_headers(async_client)
    saved = await async_client.post(f"{BASE}/orders/{inputs['order_id']}/documents/drafts", headers=headers, json={
        "legal_entity_id": (await db.scalar(select(DocumentTemplate.legal_entity_id).where(DocumentTemplate.doc_type == "offer"))),
        "document_type": "offer", "issue_date": inputs["issue_date"], "proposal_id": inputs["proposal_id"],
        "expected_proposal_version": inputs["expected_version"], "offer_terms": inputs["offer_terms"],
    })
    assert saved.status_code == 200, saved.text
    data = saved.json()
    draft = f"{BASE}/documents/{data['id']}"
    parameters = f"{draft}/draft/parameters"
    assert data["offer_terms"]["payment"]["text"] == PAYMENT
    initial = await async_client.get(parameters, headers=headers)
    revision = initial.json()["revision"]
    for invalid in (None, {"payment": None}, {"payment": {"mode": "custom", "text": " "}}):
        reply = await async_client.patch(parameters, headers=headers, json={"expected_revision": revision, "offer_terms": invalid})
        assert reply.status_code == 422, reply.text
    patch = {"expected_revision": revision, "offer_terms": {"payment": {"mode": "custom", "text": "Расчёт по факту."},
        "special": {"mode": "custom", "text": "Первая оговорка.\n\nВторая оговорка."}}}
    reply = await async_client.patch(parameters, headers=headers, json=patch)
    assert reply.status_code == 200, reply.text
    assert reply.json()["offer_terms"]["performance"]["text"] == PERFORMANCE
    assert reply.json()["offer_terms"]["introduction"]["mode"] == "hidden"
    assert (await async_client.patch(parameters, headers=headers, json=patch)).status_code == 409
    docx = await async_client.get(f"{draft}/preview?format=docx", headers=headers)
    paragraphs = [p.text for p in Document(BytesIO(docx.content)).paragraphs]
    assert "Расчёт по факту." in paragraphs and PAYMENT not in paragraphs
    assert "Первая оговорка." in paragraphs and "Вторая оговорка." in paragraphs
    pdf = await async_client.get(f"{draft}/preview", headers=headers)
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
