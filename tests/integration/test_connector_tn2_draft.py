from datetime import date, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import func, select

from core.config import settings
from models import CustomerContract, OrderDocument, OrderProductLink, OrderStatus
from routers.connector_consent_pages import consent_page
from services.connector_auth_policy import TN2_DRAFT_SCOPE
from tests.integration.test_connector_mcp_maintenance import call, client_for, grant, success
from tests.integration.test_managed_document_lifecycle import _seed


def test_waybill_draft_scope_requires_explicit_opt_in():
    pending = SimpleNamespace(id="tn2-consent", scopes=["kitlane:read", TN2_DRAFT_SCOPE])
    page = consent_page(user_name="Сотрудник", company_name="Компания", storefront_name="Филиал",
                        pending=pending, nonce="local-test")
    assert f'name="scope:{TN2_DRAFT_SCOPE}" value="allow">' in page


@pytest.mark.asyncio
@pytest.mark.parametrize(("stage", "basis_field"), [
    (OrderStatus.NEGOTIATION, "base_document_id"),
    (OrderStatus.EXECUTION, "base_document_id"),
    (OrderStatus.EXECUTION, "base_customer_contract_id"),
])
async def test_single_product_waybill_through_mcp(db_engine, tmp_path, monkeypatch, stage, basis_field):
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_LOCAL_DIR", str(tmp_path / "private-documents"))
    async with AsyncSession(db_engine, expire_on_commit=False) as db:
        _, order, issuer, *_ = await _seed(db, tmp_path, document_type="tn2")
        line = await db.scalar(select(OrderProductLink).where(OrderProductLink.order_id == order.id))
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
                official_date=date(2026, 6, 1),
            )
        db.add(basis)
        await db.commit()
        scopes = "kitlane:read kitlane:orders:write kitlane:contracts:drafts:write"
        token, *_ = await grant(db, scopes=f"{scopes} {TN2_DRAFT_SCOPE}")
        async with client_for(db, token) as client:
            target = dict(order_id=order.id, proposal_id=line.proposal_id)
            detail = success(await call(client, "get_order_proposals", target))
            source = success(await call(client, "get_order_waybill_composition", target))
            args = dict(
                **target, **{basis_field: basis.id}, legal_entity_id=issuer.id, issue_date="2026-06-02",
                order_product_line_id=line.id, expected_proposals_version=detail["proposals_version"],
                expected_proposal_version=detail["proposal"]["proposal_version"],
                source_revision=source["source_revision"], idempotency_key="single-product-tn2-0001",
            )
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
            replay = success(await call(client, "prepare_order_tn2_draft", args))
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
            assert len(row.render_snapshot["table_rows"]["lines"]) == 1
            assert row.render_snapshot["table_rows"]["lines"][0]["line.amount"] == "3100.00"
            await db.refresh(order)
            await db.refresh(basis)
            assert order.status == stage
            assert basis.status == ("active" if basis_field == "base_customer_contract_id" else "signed")
            order.status = OrderStatus.CLOSED
            await db.commit()
            denied = await call(client, "prepare_order_tn2_draft", {**args, "idempotency_key": "single-product-tn2-0002"})
            assert denied["isError"]
