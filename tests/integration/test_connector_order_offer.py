"""Versioned commercial offers on exact CRM proposals over Streamable HTTP."""

import base64
from copy import deepcopy
from datetime import date
from decimal import Decimal
from io import BytesIO

import pytest
from docx import Document
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from core.config import settings
from models import Customer, Order, OrderDocument, OrderProductLink, OrderProposal, OrderServiceLink, OrderStatus
from models.tenancy import Storefront, Tenant
from modules.documents.application import DocumentContextSelection, ManagedDocumentService
from modules.documents.application.customer_readiness import check_saved_document_readiness
from services.order_proposal_version import proposal_version
from tests.integration.test_connector_mcp_maintenance import call, client_for, grant, success
from tests.integration.test_managed_document_lifecycle import FakePdfConverter, _seed
from tests.integration.test_repair_offer_workflow import PAYMENT, PERFORMANCE, seed_repair_offer


OFFER_SCOPES = "kitlane:read kitlane:contracts:drafts:write"


def _configure_storage(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_LOCAL_DIR", str(tmp_path / "private-documents"))
    monkeypatch.setattr("modules.documents.application.offer_files.configured_pdf_converter", lambda: FakePdfConverter())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "workflow,service_type,stage,party,composition,expected_total",
    [
        ("sales_installation", "turnkey", OrderStatus.NEGOTIATION, "individual", "products", "2100.00"),
        ("sales_installation", "turnkey", OrderStatus.NEGOTIATION, "company", "mixed", "2235.50"),
        ("service_work", "install_only", OrderStatus.NEGOTIATION, "individual", "service", "135.50"),
        ("service_work", None, OrderStatus.NEW_LEAD, "company", "service", "135.50"),
        ("repair", "repair", OrderStatus.NEGOTIATION, "individual_entrepreneur", "service", "135.50"),
        ("maintenance", "maintenance", OrderStatus.EXECUTION, "company", "service", "135.50"),
    ],
)
async def test_prepare_exact_alternative_for_each_workflow(
    db_engine, tmp_path, monkeypatch, workflow, service_type, stage, party, composition, expected_total,
):
    _configure_storage(monkeypatch, tmp_path)
    async with AsyncSession(db_engine, expire_on_commit=False) as db:
        _, prepared, _, _, _ = await seed_repair_offer(db, tmp_path)
        order = await db.get(Order, prepared["order_id"])
        order.workflow_type = workflow
        order.status = stage
        order.technical_meta = {"service_type": service_type}
        customer = await db.get(Customer, order.customer_id)
        customer.type = party
        alternative = OrderProposal(order_id=order.id, name="Альтернатива", is_selected=False)
        db.add_all([order, customer, alternative])
        await db.flush()
        if composition in {"products", "mixed"}:
            db.add_all([
                OrderProductLink(order_id=order.id, proposal_id=alternative.id,
                    title_snapshot="Кондиционер", quantity=2, price=950),
                OrderProductLink(order_id=order.id, proposal_id=alternative.id,
                    title_snapshot="Кронштейн", quantity=4, price=50),
            ])
        if composition in {"service", "mixed"}:
            db.add(OrderServiceLink(order_id=order.id, proposal_id=alternative.id,
                title="Монтаж оборудования клиента", quantity=1, unit="компл.", price=Decimal("135.50")))
        await db.commit()
        selected_id = prepared["proposal_id"]
        prepared["proposal_id"] = alternative.id
        prepared["expected_version"] = await proposal_version(db, order.id, alternative.id)
        token, *_ = await grant(db, scopes=OFFER_SCOPES)
        async with client_for(db, token) as client:
            result = success(await call(client, "prepare_order_offer", prepared))["result"]
            assert result["proposal_id"] == alternative.id
            assert result["customer_id"] == customer.id
            assert result["total_byn"] == expected_total
            assert result["stale"] is False
            assert result["readiness"]["can_issue"] == (stage != "new_lead")
            if stage == "new_lead":
                assert result["issue_action_block"]
            kinds = [line["kind"] for line in result["lines"]]
            assert kinds == {"products": ["product", "product"], "mixed": ["product", "product", "service"],
                "service": ["service"]}[composition]
            saved = success(await call(client, "get_service_order_offer", {"document_id": result["document_id"]}))
            assert saved == result
            preview = await call(client, "get_order_offer_file", {
                "document_id": result["document_id"], "document_revision": result["document_revision"], "format": "docx",
            })
            assert success(preview)["is_preview"]
            contents = next(item["resource"]["blob"] for item in preview["content"] if item["type"] == "resource")
            rendered = Document(BytesIO(base64.b64decode(contents)))
            assert PAYMENT in [paragraph.text for paragraph in rendered.paragraphs]
        selected = await db.get(OrderProposal, selected_id, populate_existing=True)
        assert selected.is_selected
        await db.refresh(alternative)
        assert not alternative.is_selected and alternative.status == "draft"


@pytest.mark.asyncio
async def test_replacement_refresh_reviews_latest_order_and_replays_original_receipt(db_engine, tmp_path, monkeypatch):
    _configure_storage(monkeypatch, tmp_path)
    async with AsyncSession(db_engine, expire_on_commit=False) as db:
        scope, args, storage, artifacts, line = await seed_repair_offer(db, tmp_path)
        token, *_ = await grant(db, scopes=OFFER_SCOPES)
        async with client_for(db, token) as client:
            original = success(await call(client, "prepare_order_offer", args))["result"]
            issued = await ManagedDocumentService.issue(db, tenant_scope=scope, document_id=original["document_id"],
                template_storage=storage, artifact_storage=artifacts, pdf_converter=FakePdfConverter())
            source = success(await call(client, "get_order_offer", {"document_id": original["document_id"]}))
            order = await db.get(Order, args["order_id"])
            customer = Customer(tenant_id=1, name="Новый заказчик", phone="+375290000003")
            db.add(customer)
            await db.flush()
            order.customer_id = customer.id
            line.price = Decimal("1515.75")
            db.add_all([order, line])
            await db.commit()
            correction = {**args, "offer_terms": {}, "replaces_document_id": source["document_id"],
                "expected_document_revision": source["document_revision"], "idempotency_key": "offer-correction-key-001"}
            del correction["offer_details"]
            stale = await call(client, "prepare_order_offer", correction)
            detail = stale["structuredContent"]
            assert detail["error"]["status"] == 409 and detail["proposal_id"] == line.proposal_id
            assert detail["current_proposal_version"] != args["expected_version"]
            correction["expected_version"] = detail["current_proposal_version"]
            draft = success(await call(client, "prepare_order_offer", correction))["result"]
            assert draft["customer_id"] == source["customer_id"]
            assert draft["total_byn"] == "1400.00"
            assert draft["offer_terms"] == source["offer_terms"]
            assert draft["stale"] and not draft["readiness"]["can_issue"] and draft["source_issue_block"]
            assert issued.document.status == "issued"
            draft_row = await db.get(OrderDocument, draft["document_id"])
            manager_readiness = await check_saved_document_readiness(
                db, tenant_scope=scope, document=draft_row, template_storage=storage,
            )
            assert not manager_readiness["can_issue"]
            assert manager_readiness["issue_blocked_reason"] == draft["source_issue_block"]

            first = success(await call(client, "preview_order_offer_refresh", {"document_id": draft["document_id"]}))
            changed = {item["field"]: item for item in first["changes"]}
            assert changed["customer_id"]["after"] == str(customer.id)
            assert changed["totals.amount"]["after"] == "1515.75"
            assert changed["lines"]["after"][0]["unit_price"] == "1515.75"
            # A change in the same customer's requisites still invalidates the reviewed diff.
            customer.name = "Уточнённый новый заказчик"
            db.add(customer)
            await db.commit()
            refresh = {"document_id": draft["document_id"], "expected_document_revision": first["document_revision"],
                "expected_version": first["proposal_version"], "expected_refresh_version": first["refresh_version"],
                "idempotency_key": "offer-deliberate-refresh-001"}
            rejected = await call(client, "refresh_order_offer", refresh)
            assert rejected["structuredContent"]["error"]["status"] == 409
            latest = success(await call(client, "preview_order_offer_refresh", {"document_id": draft["document_id"]}))
            refresh["expected_refresh_version"] = latest["refresh_version"]
            updated = success(await call(client, "refresh_order_offer", refresh))["result"]
            assert updated["total_byn"] == "1515.75" and updated["customer_id"] == customer.id
            assert updated["template_version_id"] == draft["template_version_id"]
            assert not updated["stale"] and updated["readiness"]["can_issue"]
            assert updated["offer_terms"] == source["offer_terms"]
            assert updated["offer_terms"]["performance"]["text"] == PERFORMANCE
            assert success(await call(client, "prepare_order_offer", correction)) == {"result": draft, "replayed": True}

            original_snapshot = deepcopy(issued.document.render_snapshot)
            original_checksums = [artifact.checksum_sha256 for artifact in issued.artifacts]
            completed = await ManagedDocumentService.issue(db, tenant_scope=scope, document_id=draft["document_id"],
                template_storage=storage, artifact_storage=artifacts, pdf_converter=FakePdfConverter())
            assert completed.document.status == "issued"
            await db.refresh(issued.document)
            assert issued.document.status == "replaced"
            assert issued.document.render_snapshot == original_snapshot
            assert original_checksums == [artifact.checksum_sha256 for artifact in issued.artifacts]


@pytest.mark.asyncio
async def test_old_offer_without_version_can_refresh_using_its_original_template(db_engine, tmp_path, monkeypatch):
    _configure_storage(monkeypatch, tmp_path)
    async with AsyncSession(db_engine, expire_on_commit=False) as db:
        scope, order, issuer, storage, _ = await _seed(db, tmp_path, document_type="offer")
        proposal = await db.scalar(select(OrderProposal).where(OrderProposal.order_id == order.id))
        draft = await ManagedDocumentService.create_draft(db, tenant_scope=scope, template_storage=storage,
            selection=DocumentContextSelection(order_id=order.id, proposal_id=proposal.id,
                legal_entity_id=issuer.id, document_type="offer", issue_date=date(2026, 11, 30)))
        snapshot = deepcopy(draft.render_snapshot)
        for key in ("offer_proposal_version", "offer_customer_version"):
            del snapshot["meta"][key]
        draft.render_snapshot = snapshot
        db.add(draft)
        await db.commit()
        token, *_ = await grant(db, scopes=OFFER_SCOPES)
        async with client_for(db, token) as client:
            args = {"document_id": draft.id}
            old = success(await call(client, "get_order_offer", args))
            assert old["stale"] is None and old["source_issue_block"] and not old["readiness"]["can_issue"]
            rendered = success(await call(client, "get_order_offer_file", {
                **args, "document_revision": old["document_revision"], "format": "docx",
            }))
            assert rendered["size"] > 0 and rendered["is_preview"]
            preview = success(await call(client, "preview_order_offer_refresh", args))
            fresh = success(await call(client, "refresh_order_offer", {
                **args, "expected_document_revision": preview["document_revision"],
                "expected_version": preview["proposal_version"], "expected_refresh_version": preview["refresh_version"],
                "idempotency_key": "order-offer-verify-legacy-001",
            }))["result"]
            assert fresh["stale"] is False and fresh["source_issue_block"] is None
            assert fresh["template_version_id"] == old["template_version_id"]
            assert fresh["lines"] == old["lines"] and fresh["total_byn"] == old["total_byn"]
            await db.refresh(draft)
            assert draft.render_snapshot["values"]["customer.full_name"] == snapshot["values"]["customer.full_name"]


@pytest.mark.asyncio
async def test_offer_rejects_foreign_ids_and_closed_orders(db_engine, tmp_path, monkeypatch):
    _configure_storage(monkeypatch, tmp_path)
    async with AsyncSession(db_engine, expire_on_commit=False) as db:
        _, prepare, _, _, _ = await seed_repair_offer(db, tmp_path)
        tenant = Tenant(slug="foreign-offer-tenant", display_name="Foreign")
        db.add(tenant)
        await db.flush()
        storefront = Storefront(tenant_id=tenant.id, slug="foreign", display_name="Foreign", status="active", is_default=True)
        db.add(storefront)
        await db.commit()
        ours, *_ = await grant(db, scopes=OFFER_SCOPES)
        foreign, *_ = await grant(db, scopes=OFFER_SCOPES, tenant_id=tenant.id, storefront_id=storefront.id)
        async with client_for(db, ours) as client:
            saved = success(await call(client, "prepare_order_offer", prepare))["result"]
            order = await db.get(Order, prepare["order_id"])
            order.status = OrderStatus.CLOSED
            db.add(order)
            await db.commit()
            rejected = await call(client, "prepare_order_offer", {
                **prepare, "idempotency_key": "closed-order-offer-001",
            })
            assert rejected["structuredContent"]["error"]["status"] == 409
        async with client_for(db, foreign) as client:
            hidden = await call(client, "get_order_offer", {"document_id": saved["document_id"]})
            refused = await call(client, "prepare_order_offer", prepare)
            assert hidden["structuredContent"]["error"]["status"] == 404
            assert refused["structuredContent"]["error"]["status"] == 404
        assert len((await db.scalars(select(OrderDocument))).all()) == 1
