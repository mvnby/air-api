import hashlib
import json
from base64 import b64decode
from datetime import date, datetime
from io import BytesIO
from types import SimpleNamespace

import pytest
from docx import Document
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import func, select

from core.config import settings
from models import CustomerContract, DocumentTemplate, OrderDocument, OrderProductLink, OrderStatus, Product
from models.public_write_idempotency import PublicWriteIdempotency
from modules.documents.application import NativeTemplateVersionService
from modules.documents.application.native_template_discovery import discover_native_placeholder_contract
from scripts.prepare_tn2_stock_v2 import prepare
from routers.connector_consent_pages import consent_page
from services.connector_auth_policy import TN2_DRAFT_SCOPE
from tests.integration.test_connector_mcp_maintenance import call, client_for, grant, success
from tests.integration.test_managed_document_lifecycle import _seed


def test_waybill_draft_scope_is_checked_when_requested():
    pending = SimpleNamespace(id="tn2-consent", scopes=["kitlane:read", TN2_DRAFT_SCOPE])
    page = consent_page(user_name="Сотрудник", company_name="Компания", storefront_name="Филиал",
                        pending=pending, nonce="local-test")
    assert f'name="scope:{TN2_DRAFT_SCOPE}" value="allow" checked>' in page


@pytest.mark.asyncio
@pytest.mark.parametrize(("stage", "basis_field"), [
    (OrderStatus.NEGOTIATION, "base_document_id"),
    (OrderStatus.EXECUTION, "base_document_id"),
    (OrderStatus.EXECUTION, "base_customer_contract_id"),
    (OrderStatus.NEGOTIATION, "base_customer_contract_id"),
])
async def test_single_product_waybill_through_mcp(db_engine, tmp_path, monkeypatch, stage, basis_field):
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_LOCAL_DIR", str(tmp_path / "private-documents"))
    async with AsyncSession(db_engine, expire_on_commit=False) as db:
        scope, order, issuer, storage, _ = await _seed(db, tmp_path, document_type="tn2")
        calibrated = stage == OrderStatus.NEGOTIATION and basis_field == "base_customer_contract_id"
        if calibrated:
            issuer.entity_type = "individual_entrepreneur"
            issuer.legal_name = "ИП Образцов Дмитрий Викторович"
            issuer.requisites = {"legal_address": "Минск"}
            template = await db.scalar(select(DocumentTemplate).where(DocumentTemplate.legal_entity_id == issuer.id))
            path = tmp_path / "tn2-v2.docx"
            prepare(path)
            source_bytes = path.read_bytes()
            version = await NativeTemplateVersionService.upload_native_docx_version(
                db, tenant_scope=scope, legal_entity_id=issuer.id, template_id=template.id,
                filename=path.name, content=source_bytes, storage=storage,
                placeholder_contract=discover_native_placeholder_contract(source_bytes),
            )
            await NativeTemplateVersionService.activate_version(
                db, tenant_scope=scope, legal_entity_id=issuer.id, template_id=template.id, version_id=version.id,
            )
        line = await db.scalar(select(OrderProductLink).where(OrderProductLink.order_id == order.id))
        catalog = await db.get(Product, line.product_id)
        catalog.specs = {
            "country": "Страна из каталога",
            "logistics_components": [
                {"title": "Каталожный блок A", "price_weight": 1},
                {"title": "Каталожный блок B", "price_weight": 2},
            ],
        }
        original_specs = catalog.specs.copy()
        saved_components = None
        if basis_field == "base_customer_contract_id":
            saved_components = [
                dict(title="Сплит-система TEST-IN / TEST-OUT", unit="компл.", quantity_per_parent=1,
                     unit_price="3100.00", country="Проверенная страна"),
            ]
            line.logistics_components = saved_components
        line.price = 3100
        line.is_installation_included = False
        line.client_description = "Монтаж включён в стоимость оборудования."
        # The selected basis and proposal determine the document even if the
        # order was originally classified as work.
        order.workflow_type = "service_work" if stage == OrderStatus.EXECUTION else "sales_installation"
        order.status = stage
        if basis_field == "base_customer_contract_id":
            basis = CustomerContract(
                customer_id=order.customer_id, legal_entity_id=issuer.id, number="РД-ТН-1",
                valid_from=datetime(2026, 6, 1), valid_until=datetime(2026, 6, 30), status="active",
            )
        else:
            basis = OrderDocument(
                order_id=order.id, tenant_id=1, legal_entity_id=issuer.id, proposal_id=line.proposal_id,
                doc_type="contract", status="signed", internal_reference="tn2-basis", number="Д-1",
                official_date=date(2026, 6, 1), render_snapshot={"meta": {"customer_id": order.customer_id}},
            )
            unknown_party = OrderDocument(
                order_id=order.id, tenant_id=1, legal_entity_id=issuer.id, proposal_id=line.proposal_id,
                doc_type="contract", status="signed", internal_reference="tn2-no-party", number="Д-2",
                official_date=date(2026, 6, 1),
            )
            db.add(unknown_party)
            mismatched_party = OrderDocument(
                order_id=order.id, tenant_id=1, legal_entity_id=issuer.id, proposal_id=line.proposal_id,
                doc_type="contract", status="signed", internal_reference="tn2-old-party", number="Д-0",
                official_date=date(2026, 6, 1), render_snapshot={"meta": {"customer_id": order.customer_id + 1}},
            )
            db.add(mismatched_party)
        db.add(basis)
        await db.commit()
        scopes = "kitlane:read kitlane:orders:write kitlane:contracts:drafts:write"
        token, *_ = await grant(db, scopes=f"{scopes} {TN2_DRAFT_SCOPE}")
        async with client_for(db, token) as client:
            target = dict(order_id=order.id, proposal_id=line.proposal_id)
            detail = success(await call(client, "get_order_proposals", target))
            source = success(await call(client, "get_order_waybill_composition", target))
            assert source["lines"][0]["components_from_order"] == bool(saved_components)
            if not saved_components:
                assert len(source["lines"][0]["components"]) == 2
            args = dict(
                **target, **{basis_field: basis.id}, legal_entity_id=issuer.id, issue_date="2026-06-02",
                order_product_line_id=line.id, expected_proposals_version=detail["proposals_version"],
                expected_proposal_version=detail["proposal"]["proposal_version"],
                source_revision=source["source_revision"], idempotency_key="single-product-tn2-0001",
            )
            if saved_components:
                ambiguous = await call(client, "prepare_order_tn2_draft", args)
                assert ambiguous["isError"]
                message = ambiguous["structuredContent"]["error"]["message"]
                assert "get_order_waybill_composition" in message and "components=null" in message
                incomplete = await call(client, "prepare_order_tn2_draft", {
                    **args, "line_selection": {"order_product_line_id": line.id},
                })
                assert incomplete["isError"] and "components=null" in incomplete["structuredContent"]["error"]["message"]
            else:
                unknown_customer = await call(client, "prepare_order_tn2_draft", {
                    **args, "base_document_id": unknown_party.id,
                })
                assert unknown_customer["isError"] and "Manager" in unknown_customer["structuredContent"]["error"]["message"]
                wrong_customer = await call(client, "prepare_order_tn2_draft", {
                    **args, "base_document_id": mismatched_party.id,
                })
                assert wrong_customer["isError"] and "клиент" in wrong_customer["structuredContent"]["error"]["message"]
            shipment = None
            if stage == OrderStatus.EXECUTION:
                if basis_field == "base_document_id":
                    shipment = [
                        dict(title="Кондиционер KWH12AUCXB-K6DNA2A/I внутренний блок VIOLA (R32) -25*C",
                             unit="шт.", quantity_per_parent=1, unit_price="1099.95", country=""),
                        dict(title="Кондиционер KWH12AUCXB-K6DNA1A/O наружный блок VIOLA (R32) -25*C",
                             unit="шт.", quantity_per_parent=1, unit_price="2000.05", country=""),
                    ]
                else:
                    shipment = source["lines"][0]["components"]
                args.pop("order_product_line_id")
                args["line_selection"] = {"order_product_line_id": line.id, "components": shipment}
                unbalanced = [{**shipment[0], "unit_price": "0.01"}, *shipment[1:]]
                invalid = await call(client, "prepare_order_tn2_draft", {
                    **args, "line_selection": {"order_product_line_id": line.id, "components": unbalanced},
                })
                assert invalid["isError"] and "3100.00" in invalid["structuredContent"]["error"]["message"]
            elif basis_field == "base_customer_contract_id":
                args["line_selection"] = {"order_product_line_id": line.id, "components": None}
            for change in ({"source_revision": "0"*64}, {"expected_proposals_version": "0"*64},
                           {"expected_proposal_version": "0"*64}, {"legal_entity_id": issuer.id+100},
                           {"order_product_line_id": line.id+1}):
                rejected = await call(client, "prepare_order_tn2_draft", {**args, **change})
                assert rejected["isError"], rejected
            if basis_field == "base_customer_contract_id":
                expired = await call(client, "prepare_order_tn2_draft", {**args, "issue_date": "2026-07-01"})
                assert expired["isError"]
                assert "за срок открытого договора" in expired["structuredContent"]["error"]["message"]
            saved = success(await call(client, "prepare_order_tn2_draft", args))
            if "line_selection" not in args:
                # Previously committed clients serialized both nullable optional fields before hashing.
                old_payload = {"base_customer_contract_id": None, "template_id": None, **args}
                old_payload.pop("idempotency_key")
                old_fingerprint = hashlib.sha256(json.dumps(
                    old_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                ).encode()).hexdigest()
                receipt = await db.scalar(select(PublicWriteIdempotency).where(
                    PublicWriteIdempotency.command_name == "authenticated:prepare_order_tn2_draft",
                    PublicWriteIdempotency.resource_id == saved["result"]["document_id"],
                ))
                assert receipt.request_fingerprint == old_fingerprint
            replay_args = args if "line_selection" in args else {**args, "line_selection": None}
            replay = success(await call(client, "prepare_order_tn2_draft", replay_args))
            assert not saved["replayed"] and replay["replayed"] and replay["result"] == saved["result"]
            duplicate = await call(client, "prepare_order_tn2_draft", {**args, "idempotency_key": "different-key-tn2-0002"})
            assert duplicate["isError"]
            conflict = duplicate["structuredContent"]
            assert conflict["error"]["code"] == "tn2_draft_exists"
            assert conflict["document_revision"] == saved["result"]["document_revision"]
            assert conflict["document_id"] == saved["result"]["document_id"]
            assert conflict["next_step"] == "preview_order_tn2_draft"
            assert await db.scalar(select(func.count()).select_from(OrderDocument).where(
                OrderDocument.order_id == order.id, OrderDocument.doc_type == "tn2",
            )) == 1
            preview_args = {
                **target, "document_id": saved["result"]["document_id"],
                "document_revision": saved["result"]["document_revision"],
            }
            preview = await call(client, "preview_order_tn2_draft", preview_args)
            assert not preview["isError"], preview
            assert preview["structuredContent"]["is_preview"]
            assert preview["structuredContent"]["document_revision"] == saved["result"]["document_revision"]
            stale = await call(client, "preview_order_tn2_draft", {**preview_args, "document_revision": "0"*64})
            assert stale["isError"]
            row = await db.get(OrderDocument, saved["result"]["document_id"])
            assert row.doc_type == "tn2" and row.status == "draft" and not row.official_number
            assert getattr(row, basis_field) == basis.id
            unused_basis = "base_document_id" if basis_field == "base_customer_contract_id" else "base_customer_contract_id"
            assert getattr(row, unused_basis) is None
            values = row.render_snapshot["values"]
            assert values["document.issued_on"] == "02.06.2026"
            assert values["basis.date"] == "01.06.2026"
            assert row.render_snapshot["meta"]["tn2_print_enabled"] == calibrated
            if calibrated:
                assert values["waybill.authorized_name"] == values["waybill.handed_name"] == "Образцов Д. В."
                blob = next(item["resource"]["blob"] for item in preview["content"] if item["type"] == "resource")
                assert Document(BytesIO(b64decode(blob))).element.xpath("//wp:anchor")
            else:
                assert not values["waybill.authorized_name"] and not values["waybill.handed_name"]
            rows = row.render_snapshot["table_rows"]["lines"]
            if shipment:
                assert row.render_snapshot["meta"]["waybill_composition"]["lines"][0]["components"] == shipment
                assert [(r["line.title"], r["line.unit"], r["line.quantity"], r["line.amount"], r["line.country"])
                        for r in rows] == [(c["title"], c["unit"], "1", c["unit_price"], c["country"]) for c in shipment]
                blob = next(item["resource"]["blob"] for item in preview["content"] if item["type"] == "resource")
                document = Document(BytesIO(b64decode(blob)))
                text = " ".join(cell.text for table in document.tables for row_ in table.rows for cell in row_.cells)
                assert all(c["title"] in text for c in shipment)
                changed = [{**shipment[0], "title": "Другое наименование"}, *shipment[1:]]
                conflict = await call(client, "prepare_order_tn2_draft", {
                    **args, "line_selection": {"order_product_line_id": line.id, "components": changed},
                })
                assert conflict["structuredContent"]["error"]["code"] == "idempotency_conflict"
            else:
                assert len(rows) == 1 and rows[0]["line.amount"] == "3100.00"
                assert rows[0]["line.title"] == catalog.title
                assert rows[0]["line.country"] == ""
            await db.refresh(catalog)
            assert catalog.specs == original_specs and catalog.title == "Кондиционер"
            await db.refresh(line)
            assert line.price == 3100 and line.logistics_components == saved_components
            await db.refresh(order)
            await db.refresh(basis)
            assert order.status == stage
            assert basis.status == ("active" if basis_field == "base_customer_contract_id" else "signed")
            if "line_selection" not in args:
                # A receipt recorded before a later saved split must still replay exactly.
                line.logistics_components = [
                    dict(title="Новое имя", unit="компл.", quantity_per_parent=1, unit_price="3100.00"),
                ]
                await db.commit()
                replay_after_change = success(await call(client, "prepare_order_tn2_draft", args))
                assert replay_after_change["replayed"] and replay_after_change["result"] == saved["result"]
            order.status = OrderStatus.CLOSED
            await db.commit()
            denied = await call(client, "prepare_order_tn2_draft", {**args, "idempotency_key": "single-product-tn2-0002"})
            assert denied["isError"]
