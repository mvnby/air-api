"""One saved MCP contract feeds the same Manager documents, without issuing over MCP."""

from base64 import b64decode
from copy import deepcopy
from io import BytesIO

import pytest
from docx import Document
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from core.config import settings
from models import OrderDocument, OrderProductLink, OrderServiceLink
from models.order_site import OrderSite
from modules.documents.application import ManagedDocumentService, NativeTemplateVersionService
from modules.documents.application.native_template_discovery import discover_native_placeholder_contract
from services.connector_auth_policy import TN2_DRAFT_SCOPE
from tests.integration.test_connector_mcp_maintenance import call, client_for, grant, success
from tests.integration.test_managed_document_lifecycle import FakePdfConverter, _seed, _template_docx


@pytest.fixture
async def db(db_engine, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_LOCAL_DIR", str(tmp_path / "private-documents"))
    async with AsyncSession(db_engine, expire_on_commit=False) as session:
        yield session


async def _template(db, scope, issuer, storage, scenario=None):
    template = await NativeTemplateVersionService.create_template(
        db, tenant_scope=scope, legal_entity_id=issuer.id, doc_type="contract" if scenario else "act",
        name=scenario or "Акт работ", contract_scenario=scenario,
    )
    doc = Document(BytesIO(_template_docx()))
    if scenario:
        doc.add_paragraph("{{ payment.summary }}")
        doc.add_paragraph("{{#if contract.has_funding_source}}")
        doc.add_paragraph("Источник финансирования — {{ contract.funding_source }}")
        doc.add_paragraph("{{/if contract.has_funding_source}}")
        if scenario == "repair":
            doc.add_paragraph("{{#if warranty.work.present}}")
            doc.add_paragraph("{{ warranty.work.months }} мес. {{ warranty.repair.standard }} {{ warranty.work.terms }}")
            doc.add_paragraph("{{/if warranty.work.present}}")
    else:
        doc.add_paragraph("{{ order.object_address }} {{ basis.number }}")
    buffer = BytesIO()
    doc.save(buffer)
    source = buffer.getvalue()
    version = await NativeTemplateVersionService.upload_native_docx_version(
        db, tenant_scope=scope, legal_entity_id=issuer.id, template_id=template.id,
        filename="test.docx", content=source, storage=storage,
        placeholder_contract=discover_native_placeholder_contract(source),
    )
    await NativeTemplateVersionService.activate_version(
        db, tenant_scope=scope, legal_entity_id=issuer.id, template_id=template.id, version_id=version.id,
    )
    return template.id


async def _preview_docx(client, target, saved):
    result = await call(client, "preview_equipment_contract_or_act", {
        **target, "document_id": saved["document_id"], "document_revision": saved["document_revision"],
    })
    success(result)
    blob = next(item["resource"]["blob"] for item in result["content"] if item["type"] == "resource")
    doc = Document(BytesIO(b64decode(blob)))
    return "\n".join(p.text for p in doc.paragraphs)


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["republican_budget", "own"])
async def test_mcp_repair_funding_and_schedule_are_independent(db, tmp_path, source):
    scope, order, issuer, storage, artifacts = await _seed(db, tmp_path, document_type="tn2")
    template_id = await _template(db, scope, issuer, storage, "repair")
    product = await db.scalar(select(OrderProductLink).where(OrderProductLink.order_id == order.id))
    target = dict(order_id=order.id, proposal_id=product.proposal_id)
    await db.delete(product)
    order.workflow_type = "repair"
    work = OrderServiceLink(**target, title="Ремонт", quantity=1, price=200)
    db.add(work)
    await db.commit()
    token, *_ = await grant(db, scopes="kitlane:read kitlane:orders:write kitlane:contracts:drafts:write")
    async with client_for(db, token) as client:
        catalog = success(await call(client, "preview_contract_payments", target))
        assert catalog["profiles"]["budget_postpay"]["funding_source"] == "republican_budget"
        stage = {"share_percent": 100, "due_event": "after_act"}
        terms = dict(contract_scenario="repair", subject="Ремонт компрессора", funding_source=source,
                     payment_profile="budget_postpay" if source == "republican_budget" else "postpay",
                     payment_schedule=[stage], work_warranty_terms="Проверенное условие")
        args = dict(**target, equipment_contract_terms=terms, template_id=template_id, legal_entity_id=issuer.id,
                    expected_version=catalog["proposal_version"], idempotency_key="repair-payment-create", issue_date="2026-10-01")
        saved = success(await call(client, "prepare_service_order_contract", args))["result"]
        assert saved["payer_name"] == catalog["payer_name"] and "Клиент" in saved["payer_name"]
        expected = "республиканского бюджета" if source == "republican_budget" else "собственные средства"
        assert expected in saved["funding_label"]
        printed = await _preview_docx(client, target, saved)
        assert expected in printed and "после подписания акта" in printed and "рабоч" not in saved["payment_terms"]
        assert saved["payment_terms"] in printed and "до начала работ" not in printed
        read_args = {"document_id": saved["document_id"]}
        assert success(await call(client, "get_service_order_contract", read_args)) == saved
        update = dict(**read_args, expected_document_revision=saved["document_revision"],
                      business_terms={"payment_schedule": [dict(stage, due_days=5, due_day_kind="working")]},
                      idempotency_key="repair-payment-days")
        changed = success(await call(client, "update_service_order_contract", update))["result"]
        assert "5 рабоч" in changed["payment_terms"] and changed["funding_label"] == saved["funding_label"]
        assert changed["document_revision"] != saved["document_revision"]
        unchanged = success(await call(client, "update_service_order_contract", {
            **update, "expected_document_revision": changed["document_revision"], "idempotency_key": "repair-payment-repeat",
        }))["result"]
        assert unchanged == changed
        assert success(await call(client, "update_service_order_contract", update)) == {"replayed": True, "result": changed}
        stale = await call(client, "update_service_order_contract", {**update, "idempotency_key": "repair-payment-old"})
        assert stale["isError"] and stale["structuredContent"]["error"]["status"] == 409
        manual = success(await call(client, "update_service_order_contract", dict(
            **read_args, expected_document_revision=changed["document_revision"], idempotency_key="repair-payment-manual",
            business_terms={"funding_source": "manual", "funding_text": "Целевые поступления"},
        )))["result"]
        assert manual["payment_terms"] == changed["payment_terms"] and manual["payer_name"] == saved["payer_name"]
        assert "Целевые поступления" in await _preview_docx(client, target, manual)
        work.price = 213
        await db.commit()
        current = success(await call(client, "get_service_order_contract", read_args))
        assert current["stale"]
        refresh = dict(**read_args, expected_document_revision=manual["document_revision"],
                       expected_version=saved["proposal_version"], idempotency_key="repair-payment-refresh")
        stale = await call(client, "update_service_order_contract", refresh)
        assert stale["isError"] and stale["structuredContent"]["error"]["status"] == 409
        fresh = success(await call(client, "update_service_order_contract", {
            **refresh, "expected_version": current["current_proposal_version"],
        }))["result"]
        assert fresh["total_byn"] == "213.00" and not fresh["stale"]
        assert fresh["business_terms"] == manual["business_terms"]
        await ManagedDocumentService.issue(
            db, tenant_scope=scope, document_id=fresh["document_id"], template_storage=storage,
            artifact_storage=artifacts, pdf_converter=FakePdfConverter(),
        )
        original = await db.get(OrderDocument, fresh["document_id"])
        frozen = deepcopy(original.render_snapshot)
        issued = success(await call(client, "get_service_order_contract", read_args))
        replacement = success(await call(client, "prepare_service_order_contract", dict(
            **target, legal_entity_id=issuer.id, template_id=template_id, issue_date="2026-10-02",
            replaces_document_id=original.id, expected_document_revision=issued["document_revision"],
            expected_version=issued["current_proposal_version"], idempotency_key="repair-payment-revision",
        )))["result"]
        assert replacement["document_id"] != original.id and replacement["business_terms"] == fresh["business_terms"]
        assert "Целевые поступления" in await _preview_docx(client, target, replacement)
        await db.refresh(original)
        assert original.status == "issued" and original.render_snapshot == frozen


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["fixed", "category"])
async def test_mcp_goods_and_work_with_one_issued_basis(db, tmp_path, mode):
    scope, order, issuer, storage, artifacts = await _seed(db, tmp_path, document_type="tn2")
    await _template(db, scope, issuer, storage, "supply_installation")
    await _template(db, scope, issuer, storage)
    product = await db.scalar(select(OrderProductLink).where(OrderProductLink.order_id == order.id))
    product.price = 466
    order.total_amount = 666
    target = dict(order_id=order.id, proposal_id=product.proposal_id)
    work = OrderServiceLink(**target, title="Монтаж", quantity=1, price=200)
    site = OrderSite(order_id=order.id, customer_id=order.customer_id, title="Офис", address="Тестовая 1")
    db.add_all([work, site])
    await db.commit()
    token, *_ = await grant(db, scopes=f"kitlane:read kitlane:orders:write kitlane:contracts:drafts:write {TN2_DRAFT_SCOPE}")
    async with client_for(db, token) as client:
        terms = dict(contract_scenario="supply_installation", subject="Поставка и монтаж", payment_mode=mode,
                     payment_schedule=[
                         dict(due_event="before_supply", note="По заявке", **(
                             {"amount": "466.00"} if mode == "fixed" else {"category": "equipment", "line_ids": [f"product:{product.id}"]})),
                         dict(due_event="after_act", due_day_kind="working", due_days=5,
                              **({"amount": "200.00"} if mode == "fixed" else {"category": "work"})),
                     ])
        preview = success(await call(client, "preview_contract_payments", {**target, "business_terms": terms}))
        assert preview["amounts"] == ["466.00", "200.00"] and preview["remaining"] == "0.00"
        args = dict(**target, legal_entity_id=issuer.id, issue_date="2026-11-05", expected_version=preview["proposal_version"],
                    equipment_contract_terms=terms, idempotency_key="installation-payment-create")
        saved = success(await call(client, "prepare_service_order_contract", args))["result"]
        assert saved["total_byn"] == "666.00" and saved["payment_terms"] == preview["summary"]
        assert "%" not in saved["payment_terms"] and "По заявке" in saved["payment_terms"]
        assert saved["payment_terms"] in await _preview_docx(client, target, saved)
        wrong = await call(client, "preview_contract_payments", {
            **target, "proposal_id": product.proposal_id + 1, "document_id": saved["document_id"],
        })
        assert wrong["isError"] and wrong["structuredContent"]["error"]["status"] == 404
        product.price = 480
        await db.commit()
        changed = success(await call(client, "preview_contract_payments", {
            **target, "document_id": saved["document_id"], "refresh_proposal": True, "business_terms": terms,
        }))
        assert changed["total"] == "680.00"
        if mode == "fixed":
            assert changed["remaining"] == "14.00" and "14.00" in changed["error"]
            denied = await call(client, "update_service_order_contract", {
                "document_id": saved["document_id"], "expected_document_revision": saved["document_revision"],
                "expected_version": changed["proposal_version"], "idempotency_key": "payment-unbalanced",
            })
            assert denied["isError"] and "14.00" in denied["structuredContent"]["error"]["message"]
        else:
            assert changed["amounts"] == ["480.00", "200.00"] and changed["remaining"] == "0.00"
        product.price = 466
        await db.commit()
        await ManagedDocumentService.issue(
            db, tenant_scope=scope, document_id=saved["document_id"], template_storage=storage,
            artifact_storage=artifacts, pdf_converter=FakePdfConverter(),
        )
        contract = await db.get(OrderDocument, saved["document_id"])
        frozen = deepcopy(contract.render_snapshot)
        denied = await call(client, "update_service_order_contract", {
            "document_id": contract.id, "expected_document_revision": saved["document_revision"],
            "business_terms": {"subject": "Изменение выпуска"}, "idempotency_key": "payment-after-issue",
        })
        assert denied["isError"] and denied["structuredContent"]["error"]["status"] == 409
        source = success(await call(client, "get_order_waybill_composition", target))
        proposal = success(await call(client, "get_order_proposals", target))
        basis = dict(**target, legal_entity_id=issuer.id, base_document_id=contract.id, issue_date="2026-11-06",
                     expected_proposal_version=proposal["proposal"]["proposal_version"])
        waybill = success(await call(client, "prepare_order_tn2_draft", dict(
            **basis, order_product_line_id=product.id, expected_proposals_version=proposal["proposals_version"],
            source_revision=source["source_revision"], idempotency_key="contract-payment-tn2",
        )))["result"]
        act = success(await call(client, "prepare_order_completion_act", dict(
            **basis, site_ids=[site.id], scope_service_line_ids=[work.id], scope_product_line_ids=[],
            act_terms={"claims_status": "none"}, idempotency_key="contract-payment-act",
        )))["result"]
        for result, amount in ((waybill, "466.00"), (act, "200.00")):
            draft = await db.get(OrderDocument, result["document_id"])
            assert draft.base_document_id == contract.id and draft.render_snapshot["values"]["totals.amount"] == amount
            assert [r["line.amount"] for r in draft.render_snapshot["table_rows"]["lines"]] == [amount]
        await db.refresh(contract)
        assert contract.status == "issued" and contract.render_snapshot == frozen
        if mode == "category":
            issued = success(await call(client, "get_service_order_contract", {"document_id": contract.id}))
            preview = success(await call(client, "preview_contract_payments", {
                **target, "business_terms": issued["business_terms"],
            }))
            revision = dict(
                **target, legal_entity_id=issuer.id, issue_date="2026-11-07", replaces_document_id=contract.id,
                expected_document_revision=issued["document_revision"], expected_version=preview["proposal_version"],
                idempotency_key="category-contract-revision",
            )
            rejected = await call(client, "prepare_service_order_contract", {
                **revision, "expected_version": issued["current_proposal_version"],
            })
            assert rejected["isError"] and rejected["structuredContent"]["error"]["status"] == 409
            replacement = success(await call(client, "prepare_service_order_contract", revision))["result"]
            assert replacement["payment_terms"] == saved["payment_terms"]
