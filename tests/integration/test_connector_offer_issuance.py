import re
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from core.config import settings
from models import DocumentNumberReservation, OrderDocument
from models.command_audit import CommandAuditEvent
from routers.connector_consent_pages import consent_page
from services.connector_auth_policy import OFFER_LIFECYCLE_SCOPE
from tests.integration.test_connector_mcp_maintenance import call, client_for, grant, success
from tests.integration.test_managed_document_lifecycle import FakePdfConverter, FailingPdfConverter
from tests.integration.test_repair_offer_workflow import seed_repair_offer


OFFER_SCOPES = "kitlane:read kitlane:contracts:drafts:write"


def action_args(offer, action):
    return {
        "document_id": offer["document_id"],
        "expected_document_revision": offer["document_revision"],
        "idempotency_key": f"released-offer-{action}-test",
    }


def test_official_offer_scope_is_checked_and_optional_when_requested():
    pending = SimpleNamespace(id="test-consent", scopes=["kitlane:read", OFFER_LIFECYCLE_SCOPE])
    page = consent_page(user_name="Сотрудник", company_name="Компания", storefront_name="Филиал",
                        pending=pending, nonce="local-test")
    field, = re.findall(rf'<input[^>]* name="scope:{OFFER_LIFECYCLE_SCOPE}"[^>]*>', page)
    assert "checked" in field and "disabled" not in field


@pytest.mark.asyncio
async def test_draft_grant_does_not_authorize_issue_or_void(db_engine, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_LOCAL_DIR", str(tmp_path / "private-documents"))
    async with AsyncSession(db_engine, expire_on_commit=False) as db:
        _, payload, _, _, _ = await seed_repair_offer(db, tmp_path)
        token, _, _, _ = await grant(db, scopes=OFFER_SCOPES)
        async with client_for(db, token) as client:
            offer = success(await call(client, "prepare_order_offer", payload))["result"]
            for name in ("issue_order_offer", "void_order_offer"):
                args = action_args(offer, name)
                if name == "void_order_offer":
                    args["reason"] = "Неверная редакция"
                error = await call(client, name, args)
                assert error["isError"] and error["structuredContent"]["error"]["code"] == "insufficient_scope"
                assert OFFER_LIFECYCLE_SCOPE in error["_meta"]["mcp/www_authenticate"][0]
        document = await db.get(OrderDocument, offer["document_id"])
        assert document.status == "draft" and document.official_number is None


@pytest.mark.asyncio
async def test_mcp_replacement_issuance_retries_after_reservation_and_audits_void(
    db_engine, tmp_path, monkeypatch,
):
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_LOCAL_DIR", str(tmp_path / "private-documents"))
    monkeypatch.setattr("services.connector_offer_issuance.configured_pdf_converter", FakePdfConverter)
    async with AsyncSession(db_engine, expire_on_commit=False) as db:
        _, payload, _, _, _ = await seed_repair_offer(db, tmp_path)
        token, staff, _, _ = await grant(db, scopes=f"{OFFER_SCOPES} {OFFER_LIFECYCLE_SCOPE}")
        async with client_for(db, token) as client:
            initial = success(await call(client, "prepare_order_offer", payload))["result"]
            issuance_args = action_args(initial, "issue-source")
            source = success(await call(client, "issue_order_offer", issuance_args))["result"]
            replacement = success(await call(client, "prepare_order_offer", {
                **{key: value for key, value in payload.items() if key != "offer_details"},
                "replaces_document_id": source["document_id"],
                "expected_document_revision": source["document_revision"],
                "idempotency_key": "test-issue-replacement-prepare",
            }))["result"]
            protected = success(await call(client, "get_order_offer", {"document_id": source["document_id"]}))
            assert protected["replacement_draft_id"] == replacement["document_id"]
            blocked = await call(client, "void_order_offer", {
                **action_args(protected, "blocked-void"), "reason": "Проверка зависимости",
            })
            assert blocked["isError"] and blocked["structuredContent"]["replacement_draft_id"] == replacement["document_id"]

            args = action_args(replacement, "issue-replacement")
            with monkeypatch.context() as patch:
                patch.setattr("services.connector_offer_issuance.configured_pdf_converter", FailingPdfConverter)
                failed = await call(client, "issue_order_offer", args)
            assert failed["isError"] and failed["structuredContent"]["error"]["status"] == 503
            original = await db.get(OrderDocument, source["document_id"], populate_existing=True)
            assert original.status == "issued"
            reserved = await db.scalar(select(DocumentNumberReservation).where(
                DocumentNumberReservation.document_id == replacement["document_id"],
            ))
            assert reserved.status == "reserved"

            result = success(await call(client, "issue_order_offer", args))["result"]
            assert result["official_number"] == reserved.number_text
            assert result["replaced_document_id"] == source["document_id"]
            await db.refresh(original)
            assert original.status == "replaced"
            void_args = {**action_args(result, "void-issued"), "reason": "Клиент отказался от этой редакции"}
            voided = success(await call(client, "void_order_offer", void_args))
            assert voided["result"]["status"] == "void"
            assert success(await call(client, "void_order_offer", void_args)) == {
                "replayed": True, "result": voided["result"],
            }
            assert success(await call(client, "issue_order_offer", args)) == {
                "replayed": True, "result": result,
            }
        issues = (await db.execute(select(CommandAuditEvent).where(CommandAuditEvent.resource_id == replacement["document_id"]))).scalars().all()
        assert {item.operation for item in issues} >= {
            "order_offer.reserve_issue", "order_offer.finalize_issue", "order_document.void",
        }
        assert all(item.staff_user_id == staff.id and item.channel == "chatgpt" for item in issues)
