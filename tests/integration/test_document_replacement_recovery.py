import asyncio
from copy import deepcopy
from datetime import datetime, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from core.command_actor import CommandActor
from core.config import settings
from models import DocumentNumberReservation, OrderDocument
from models.tenant_commerce import TenantAuditEvent
from modules.documents.application import ManagedDocumentGenerationError, ManagedDocumentService
from modules.documents.application.errors import DocumentRevisionConflictError
from modules.documents.application.lifecycle_commands import execute_document_lifecycle_command
from modules.documents.application.replacement_guard import DependentReplacementDraftError
from modules.documents.infrastructure.numbering_repository import DocumentNumberingRepository
from tests.integration.test_connector_mcp_maintenance import call, client_for, grant, success
from tests.integration.test_managed_document_lifecycle import FakePdfConverter, FailingPdfConverter
from tests.integration.test_manager_document_system_api import BASE, _staff_headers
from tests.integration.test_repair_offer_workflow import seed_repair_offer


OFFER_SCOPES = "kitlane:read kitlane:contracts:drafts:write"


async def _prepare_pair(db, client, scope, payload, storage, artifacts):
    source_id = success(await call(client, "prepare_service_order_offer", payload))["result"]["document_id"]
    await ManagedDocumentService.issue(
        db, tenant_scope=scope, document_id=source_id, template_storage=storage,
        artifact_storage=artifacts, pdf_converter=FakePdfConverter(),
    )
    source = success(await call(client, "get_service_order_offer", {"document_id": source_id}))
    replacement = success(await call(client, "prepare_service_order_offer", {
        **{key: value for key, value in payload.items() if key != "offer_details"},
        "issue_date": "2026-12-01",
        "replaces_document_id": source_id,
        "expected_document_revision": source["document_revision"],
        "idempotency_key": "test-offer-replacement-prepare",
    }))["result"]
    return source, replacement


async def _simulate_legacy_void(db, scope, source_id):
    row = await db.get(OrderDocument, source_id)
    row.status = "void"
    row.voided_at = datetime.now(timezone.utc)
    row.void_reason = "Аннулировано до проверки зависимости"
    await DocumentNumberingRepository.mark_void(db, tenant_id=scope.tenant_id, document_id=source_id)
    await db.commit()
    return row


@pytest.mark.asyncio
async def test_void_preflight_discard_and_readiness(async_client, db, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_LOCAL_DIR", str(tmp_path / "private-documents"))
    scope, payload, storage, artifacts, _ = await seed_repair_offer(db, tmp_path)
    token, staff, _, _ = await grant(db, scopes=OFFER_SCOPES)
    async with client_for(db, token) as client:
        source, draft = await _prepare_pair(db, client, scope, payload, storage, artifacts)
        source_id, draft_id = source["document_id"], draft["document_id"]
        headers = _staff_headers(staff)
        documents = await async_client.get(f"{BASE}/orders/{payload['order_id']}/documents", headers=headers)
        assert documents.status_code == 200, documents.text
        rows = {item["id"]: item for item in documents.json()["items"]}
        assert rows[source_id]["replacement_draft_id"] == draft_id
        void_args = {
            "reason": "Сделка изменилась", "expected_document_revision": rows[source_id]["revision"],
            "idempotency_key": "test-void-dependent-offer",
        }
        source_url = f"{BASE}/documents/{source_id}"
        refused = await async_client.post(f"{source_url}/void", json=void_args, headers=headers)
        assert refused.status_code == 409, refused.text
        assert refused.json()["detail"]["replacement_draft_id"] == draft_id

        with pytest.raises(ManagedDocumentGenerationError):
            await ManagedDocumentService.issue(
                db, tenant_scope=scope, document_id=draft_id, template_storage=storage,
                artifact_storage=artifacts, pdf_converter=FailingPdfConverter(),
            )
        current = success(await call(client, "get_service_order_offer", {"document_id": draft_id}))
        assert current["document_revision"] != draft["document_revision"]
        discard_args = {
            "expected_document_revision": current["document_revision"],
            "idempotency_key": "test-discard-reserved-offer",
        }
        draft_url = f"{BASE}/documents/{draft_id}"
        first = await async_client.post(f"{draft_url}/discard", json=discard_args, headers=headers)
        repeat = await async_client.post(f"{draft_url}/discard", json=discard_args, headers=headers)
        assert first.status_code == 200, first.text
        assert first.json() == repeat.json()
        assert first.json()["status"] == "discarded"
        ready = await async_client.get(f"{draft_url}/readiness", headers=headers)
        assert ready.status_code == 200 and not ready.json()["can_issue"]
        source_row = await db.get(OrderDocument, source_id, populate_existing=True)
        assert source_row.status == "issued"
        reservation = await db.scalar(select(DocumentNumberReservation).where(
            DocumentNumberReservation.document_id == draft_id,
        ))
        assert reservation.status == "void"
        assert (await async_client.post(f"{source_url}/void", json=void_args, headers=headers)).status_code == 200


@pytest.mark.asyncio
async def test_legacy_recovery_preserves_snapshot_and_receipt_after_issue(db_engine, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_LOCAL_DIR", str(tmp_path / "private-documents"))
    async with AsyncSession(db_engine, expire_on_commit=False) as db:
        scope, payload, storage, artifacts, _ = await seed_repair_offer(db, tmp_path)
        token, staff, _, _ = await grant(db, scopes=OFFER_SCOPES)
        async with client_for(db, token) as client:
            source, draft = await _prepare_pair(db, client, scope, payload, storage, artifacts)
            source_id, draft_id = source["document_id"], draft["document_id"]
            original = await _simulate_legacy_void(db, scope, source_id)
            original_snapshot = deepcopy(original.render_snapshot)
            original_files = [item.checksum_sha256 for item in await ManagedDocumentService.list_artifacts(
                db, tenant_scope=scope, document_id=source_id,
            )]
            row = await db.get(OrderDocument, draft_id)
            before = deepcopy(row.render_snapshot)
            saved_identity = row.date, row.template_version_id, row.proposal_id, row.legal_entity_id
            blocked = success(await call(client, "get_service_order_offer", {"document_id": draft_id}))
            assert not blocked["readiness"]["can_issue"]
            conflict = blocked["readiness"]["replacement_conflict"]
            assert conflict["source_document_id"] == source_id and conflict["can_detach"]
            args = {
                "document_id": draft_id, "expected_document_revision": "0" * 64,
                "idempotency_key": "test-detach-legacy-replacement",
            }
            stale = (await call(client, "detach_order_offer_replacement", args))["structuredContent"]
            assert stale["error"]["status"] == 409
            assert stale["current_revision"] == blocked["document_revision"]
            args["expected_document_revision"] = blocked["document_revision"]
            saved = success(await call(client, "detach_order_offer_replacement", args))["result"]
            assert saved["previous_source_document_id"] == source_id
            assert saved["revision"] != blocked["document_revision"]
            await db.refresh(row)
            assert row.render_snapshot == before
            assert (row.date, row.template_version_id, row.proposal_id, row.legal_entity_id) == saved_identity
            ready = success(await call(client, "get_service_order_offer", {"document_id": draft_id}))
            assert ready["readiness"]["can_issue"] and ready["replaces_document_id"] is None
            assert ready["lines"] == draft["lines"] and ready["offer_terms"] == draft["offer_terms"]

            issued = await ManagedDocumentService.issue(
                db, tenant_scope=scope, document_id=draft_id, template_storage=storage,
                artifact_storage=artifacts, pdf_converter=FakePdfConverter(),
            )
            replay = success(await call(client, "detach_order_offer_replacement", args))
            assert replay["replayed"] and replay["result"] == saved
            await db.refresh(original)
            assert original.status == "void" and original.official_number != issued.document.official_number
            assert original.render_snapshot == original_snapshot
            assert [item.checksum_sha256 for item in await ManagedDocumentService.list_artifacts(
                db, tenant_scope=scope, document_id=source_id,
            )] == original_files
        event = (await db.execute(select(TenantAuditEvent).where(
            TenantAuditEvent.entity_id == draft_id,
            TenantAuditEvent.action == "document.detach_replacement",
        ))).scalar_one()
        assert event.actor_staff_user_id == staff.id
        assert event.change_set["replaces_document_id"] == {"before": source_id, "after": None}


@pytest.mark.asyncio
async def test_void_during_issue_and_competing_recovery_commands(db_engine, tmp_path, monkeypatch):
    import modules.documents.application.lifecycle_service as lifecycle

    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_LOCAL_DIR", str(tmp_path / "private-documents"))
    async with AsyncSession(db_engine, expire_on_commit=False) as db:
        scope, payload, storage, artifacts, _ = await seed_repair_offer(db, tmp_path)
        token, staff, _, _ = await grant(db, scopes=OFFER_SCOPES)
        async with client_for(db, token) as client:
            source, draft = await _prepare_pair(db, client, scope, payload, storage, artifacts)
            rendering = asyncio.Event()
            release = asyncio.Event()
            render = lifecycle.render_and_store_issued_artifacts

            async def paused(**kwargs):
                rendering.set()
                await asyncio.wait_for(release.wait(), timeout=10)
                return await render(**kwargs)

            async def issue():
                async with AsyncSession(db_engine, expire_on_commit=False) as write:
                    return await ManagedDocumentService.issue(
                        write, tenant_scope=scope, document_id=draft["document_id"], template_storage=storage,
                        artifact_storage=artifacts, pdf_converter=FakePdfConverter(),
                    )

            with monkeypatch.context() as patch:
                patch.setattr(lifecycle, "render_and_store_issued_artifacts", paused)
                issuance = asyncio.create_task(issue())
                try:
                    await asyncio.wait_for(rendering.wait(), timeout=10)
                    async with AsyncSession(db_engine, expire_on_commit=False) as write:
                        with pytest.raises(DependentReplacementDraftError):
                            await asyncio.wait_for(ManagedDocumentService.void(
                                write, tenant_scope=scope, document_id=source["document_id"], reason="Проверка гонки",
                            ), timeout=5)
                finally:
                    release.set()
                    assert (await asyncio.wait_for(issuance, timeout=10)).document.status == "issued"
            original = await db.get(OrderDocument, source["document_id"], populate_existing=True)
            assert original.status == "replaced"

            current = success(await call(client, "get_service_order_offer", {"document_id": draft["document_id"]}))
            blocked = success(await call(client, "prepare_service_order_offer", {
                **{key: value for key, value in payload.items() if key != "offer_details"},
                "replaces_document_id": current["document_id"],
                "expected_document_revision": current["document_revision"],
                "idempotency_key": "test-second-offer-replacement",
            }))["result"]
            await _simulate_legacy_void(db, scope, current["document_id"])
        actor = CommandActor(staff.id, staff.username, scope)

        async def change(action):
            async with AsyncSession(db_engine, expire_on_commit=False) as write:
                return await execute_document_lifecycle_command(
                    write, actor=actor, document_id=blocked["document_id"],
                    action=action, expected_revision=blocked["document_revision"],
                    idempotency_key=f"test-concurrent-{action}",
                )

        outcomes = await asyncio.wait_for(asyncio.gather(
            change("detach_replacement"), change("discard_draft"), return_exceptions=True,
        ), timeout=10)
        assert len([item for item in outcomes if isinstance(item, DocumentRevisionConflictError)]) == 1
        assert len([item for item in outcomes if not isinstance(item, Exception)]) == 1
