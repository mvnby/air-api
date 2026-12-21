"""Private study persistence across independent PostgreSQL sessions and workers."""

import asyncio
from collections import OrderedDict
from datetime import timedelta
import hashlib
from pathlib import Path
import runpy
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import delete, inspect, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from models import InboxTriageState, LeadSource, Order, OrderStatus, TenderStudyDraft, TenderStudyEvidence
from models.tenancy import TenantScope, utc_now
from schemas_belzakupki_enrichment import ManagerOrderSourcePreview
from services import durable_tender_evidence as durable, tender_document_reader as reader, tender_study_check
from services.belzakupki_enrichment_service import BelzakupkiEnrichmentService as Enrichment
from services.belzakupki_source_analysis import TenderAnalysisBusy
from services.durable_tender_evidence import DurableTenderEvidence as Service

SCOPE = TenantScope(tenant_id=1, storefront_id=1, is_system=True)
TARGET = dict(scope=SCOPE, order_id=9042)
WORK = "Демонтаж и установка существующей сплит-системы."
URL = "https://goszakupki.by/single-source/view/9042"
pytestmark = pytest.mark.asyncio


@pytest.fixture
async def tender(db_engine, monkeypatch):
    sessions = async_sessionmaker(db_engine, expire_on_commit=False)
    async with sessions() as session:
        session.add(Order(
            tenant_id=1, storefront_id=1, id=9042, lead_source=LeadSource.BELZAKUPKI,
            technical_meta={"belzakupki": {"source": "goszakupki_by", "external_tender_id": "9042"}},
        ))
        await session.commit()
    docs = [{"id": "1", "name": "Условия.pdf", "source_url": URL + "?token=private"}]
    versions = {"1": b"first"}
    detail = {
        "source": "goszakupki_by", "external_id": "9042", "source_url": URL,
        "documents": docs, "document_inventory_complete": True,
    }

    async def fetch(source, external_id, document_id=None, *, max_bytes=None):
        assert (source, external_id) == ("goszakupki_by", "9042")
        if document_id is None:
            return httpx.Response(200, json=detail)
        assert max_bytes == reader.MAX_ORIGINAL_BYTES
        return httpx.Response(200, content=b"%PDF-" + versions[document_id])

    fake_fetch = AsyncMock(side_effect=fetch)
    fake_parse = AsyncMock(return_value={
        "status": "complete", "total_chars": len(WORK),
        "fragments": [{"method": "embedded", "page": 2, "fragment": 1, "offset": 0, "text": WORK}],
    })
    provider = AsyncMock(return_value=([{"kind": "work_scope", "fragment": 0, "quote": WORK}], "fixture"))
    monkeypatch.setattr(Enrichment, "_fetch", fake_fetch)
    monkeypatch.setattr(reader, "_extraction_cache", OrderedDict())
    monkeypatch.setattr(reader, "_extract_in_worker", fake_parse)
    monkeypatch.setattr("services.tender_qualification._request_candidates", provider)
    monkeypatch.setattr(durable, "async_session_maker", sessions)
    monkeypatch.setattr(tender_study_check, "async_session_maker", sessions)
    yield SimpleNamespace(
        sessions=sessions, fetch=fake_fetch, parse=fake_parse, provider=provider,
        docs=docs, versions=versions, detail=detail,
    )
    for task in tuple(durable._tasks):
        task.cancel()
    await asyncio.gather(*durable._tasks, return_exceptions=True)


async def _start(tender, *ids, **kwargs):
    if kwargs.get("force"):
        kwargs.setdefault("request_id", uuid4().hex)
    async with tender.sessions() as session:
        return await Service.start(session, **TARGET, document_ids=list(ids or ("1",)), **kwargs)


async def _current(tender):
    async with tender.sessions() as session:
        return await Service.current(session, **TARGET)


async def _done(tender):
    await asyncio.gather(*durable._tasks)
    return await _current(tender)


async def _refresh(tender):
    async with tender.sessions() as session:
        return await Service.refresh(session, **TARGET)


async def test_two_processes_one_read_restart_and_replay(tender, monkeypatch):
    sent, release = asyncio.Event(), asyncio.Event()

    async def paid(*args):
        sent.set()
        await release.wait()
        return tender.provider.return_value

    tender.provider.side_effect = paid
    first_key, second_key = uuid4().hex, uuid4().hex
    a, b = await asyncio.gather(_start(tender, request_id=first_key), _start(tender, request_id=second_key))
    assert a.job_id == b.job_id
    await asyncio.wait_for(sent.wait(), 4)
    assert (await _current(tender)).summary.status == "analyzing"
    with pytest.raises(TenderAnalysisBusy):
        await _start(tender, "2")
    release.set()
    done = await _done(tender)
    assert done.summary.status == "completed" and done.summary.processed == done.summary.total == 1
    assert done.report.findings[0].evidence.location == "стр. 2, фрагмент 1"
    assert done.report.findings[0].evidence.document_sha256 == done.documents[0].sha256
    assert "private" not in done.model_dump_json()
    monkeypatch.setattr(durable, "utc_now", lambda: utc_now() + timedelta(days=1))
    reader._extraction_cache.clear()
    assert await _current(tender) == done
    assert (await _start(tender, force=True, request_id=second_key)).job_id == a.job_id
    assert (await _start(tender)).job_id == a.job_id
    async with tender.sessions() as session:
        assert await Service.get(session, **TARGET, job_id=a.job_id) == done.job
        assert await Service.summaries(session, scope=SCOPE, order_ids=[9042, 9043]) == {9042: done.summary}
        assert (await session.get(Order, 9042)).status == OrderStatus.NEW_LEAD
    assert tender.fetch.await_count == 2 and tender.parse.await_count == tender.provider.await_count == 1


async def test_next_batch_only_new_fragments_and_change_detection_without_ai(tender):
    for i in range(2, 10):
        tender.docs.append({"id": str(i), "name": f"{i}.pdf"})
        tender.versions[str(i)] = f"document-{i}".encode()
    await _start(tender, *map(str, range(1, 9)))
    first = await _done(tender)
    assert first.selected_ids == list(map(str, range(1, 9)))
    assert first.summary.status == "partial" and first.report.unselected_count == 1
    assert first.summary.processed == 8 and first.summary.total == 9
    tender.docs.reverse()
    await _start(tender, "9")
    second = await _done(tender)
    assert second.summary.status == "completed" and second.summary.processed == 9
    assert second.report.document_coverage_complete
    assert tender.parse.await_count == 9 and tender.provider.await_count == 2
    assert [part.document_id for part in tender.provider.await_args.args[1]] == ["9"]
    tender.docs.reverse()
    same = await _refresh(tender)
    assert same.summary.status == "completed" and same.changes == []
    tender.versions["2"] = b"changed-in-place"
    tender.docs.pop()
    tender.docs.append({"id": "10", "name": "new.pdf"})
    changed = await _refresh(tender)
    assert changed.summary.status == "changed" and changed.report == second.report
    assert changed.summary.processed == 7
    assert {change.split()[0] for change in changed.changes} == {"Добавлен", "Заменён", "Удалён"}
    assert tender.parse.await_count == 9 and tender.provider.await_count == 2
    await _start(tender, "2", force=True)
    updated = await _done(tender)
    assert updated.summary.status == "partial" and updated.summary.processed == 8
    assert updated.report.documents[1].sha256 != second.report.documents[-2].sha256
    assert [part.document_id for part in tender.provider.await_args.args[1]] == ["2"]
    assert all(fact.evidence.document_id != "9" for fact in updated.report.findings)


async def test_last_good_survives_source_and_ai_failure(tender):
    await _start(tender)
    good = await _done(tender)
    fetch = tender.fetch.side_effect
    tender.fetch.side_effect = httpx.ConnectError("private source")
    unknown = await _refresh(tender)
    assert unknown.summary.status == "unknown" and unknown.report == good.report
    assert unknown.summary.checked_at == good.summary.checked_at
    assert "private" not in unknown.model_dump_json()
    await _start(tender, force=True)
    failed = await _done(tender)
    assert failed.job.status == "failed" and failed.report == good.report
    tender.fetch.side_effect = fetch
    restored = await _refresh(tender)
    assert restored.summary.status == "completed" and restored.report == good.report
    retry = uuid4().hex
    forced = await _start(tender, force=True, request_id=retry)
    assert (await _done(tender)).report == good.report
    assert (await _start(tender, force=True, request_id=retry)).job_id == forced.job_id
    assert tender.provider.await_count == 2
    tender.versions["1"] = b"replacement"
    tender.provider.side_effect = TimeoutError
    await _start(tender, force=True)
    failed = await _done(tender)
    assert failed.job.status == "failed" and failed.report == good.report
    assert tender.provider.await_count == 3


async def test_expired_paid_call_cannot_overwrite_replacement_or_auto_retry(tender):
    sent, release = asyncio.Event(), asyncio.Event()

    async def hold(*args):
        sent.set()
        await release.wait()
        return tender.provider.return_value

    tender.provider.side_effect = hold
    first = await _start(tender)
    await asyncio.wait_for(sent.wait(), 4)
    async with tender.sessions() as session:
        row = await session.scalar(select(TenderStudyEvidence))
        row.lease_until = utc_now() - timedelta(seconds=1)
        await session.commit()
    interrupted = await _current(tender)
    assert interrupted.job.status == interrupted.summary.status == "failed"
    assert "Ответ неизвестен" in interrupted.job.error
    assert (await _start(tender)).job_id == first.job_id
    assert tender.provider.await_count == 1
    assert (await _refresh(tender)).job.error == interrupted.job.error
    assert (await _start(tender)).job_id == first.job_id
    with pytest.raises(ValueError):
        await _start(tender, force=True, request_id=None)
    old_worker, = durable._tasks
    tender.versions["1"] = b"new"
    tender.provider.side_effect = None
    newer = await _start(tender, force=True)
    await asyncio.gather(*(task for task in durable._tasks if task is not old_worker))
    completed = await _current(tender)
    assert completed.job.job_id == newer.job_id != first.job_id
    assert completed.job.status == "completed"
    release.set()
    assert await _done(tender) == completed


async def test_scope_archive_source_change_and_delete(tender):
    await _start(tender)
    done = await _done(tender)
    async with tender.sessions() as session:
        for scope in (TenantScope(tenant_id=1, storefront_id=2), TenantScope(tenant_id=2, storefront_id=1)):
            with pytest.raises(LookupError):
                await Service.get(session, order_id=9042, scope=scope, job_id=done.job.job_id)
            assert await Service.summaries(session, order_ids=[9042], scope=scope) == {}
        with pytest.raises(LookupError):
            await Service.current(session, order_id=9043, scope=SCOPE)
        triage = InboxTriageState(
            entity_kind="order", entity_id=9042, order_id=9042, tenant_id=1, storefront_id=1, archived_at=utc_now(),
        )
        session.add(triage)
        await session.commit()
        assert await Service.summaries(session, order_ids=[9042], scope=SCOPE) == {}
        with pytest.raises(LookupError):
            await Service.current(session, **TARGET)
        triage.archived_at = None
        await session.commit()
        order = await session.get(Order, 9042)
        order.technical_meta = {"belzakupki": {"source": "goszakupki_by", "external_tender_id": "9043"}}
        await session.commit()
        assert (await Service.current(session, **TARGET)).report is None
        assert await Service.summaries(session, order_ids=[9042], scope=SCOPE) == {}
        order.status = OrderStatus.CLOSED
        await session.commit()
        with pytest.raises(LookupError):
            await Service.current(session, **TARGET)
        await session.execute(delete(Order).where(Order.id == 9042))
        assert await session.scalar(select(TenderStudyEvidence)) is None


async def test_empty_unknown_and_local_facts(tender):
    tender.docs.clear()
    tender.detail["document_inventory_complete"] = False
    assert (await _refresh(tender)).summary.status == "unknown"
    tender.detail["document_inventory_complete"] = True
    assert (await _refresh(tender)).summary.status == "empty"
    tender.docs.append({"id": "1", "name": "Условия.pdf"})
    tender.provider.side_effect = TimeoutError
    await _start(tender)
    local = await _done(tender)
    assert local.report.analysis_status == "local_evidence_only" and local.summary.status == "partial"
    assert (await _start(tender)).job_id == local.job.job_id
    tender.provider.side_effect = None
    await _start(tender, force=True)
    assert (await _done(tender)).summary.status == "completed"


async def test_seed_and_check_draft_hash_without_quick_study(tender):
    preview = ManagerOrderSourcePreview(
        order_id=9042, source_code="goszakupki_by", external_id="9042", source_url=URL,
        customer={}, document_inventory_complete=True,
        documents=[dict(id="1", name="Условия.pdf", download_url="/private?token=redacted")],
    )
    async with tender.sessions() as session:
        await Service.seed(session, **TARGET, preview=preview)
        order = await session.get(Order, 9042)
        session.add(TenderStudyDraft(
            tenant_id=1, storefront_id=1, order_id=9042, source_key=durable.source_key(order),
            hashes={"1": hashlib.sha256(b"%PDF-earlier").hexdigest()},
        ))
        await session.commit()
        assert await Service.summaries(session, order_ids=[9042], scope=SCOPE) == {}
    seeded = await _current(tender)
    assert seeded.summary is None and seeded.documents[0].id == "1"
    assert not tender.fetch.await_count and "redacted" not in seeded.model_dump_json()
    for _ in range(2):
        changed = await _refresh(tender)
        assert changed.summary.status == "changed"
        assert changed.changes == ["Заменён файл «Условия.pdf»."]
        assert changed.report is None
    assert tender.provider.await_count == tender.parse.await_count == 0


async def test_unreadable_scan_never_claims_full_coverage(tender):
    tender.parse.return_value = {"status": "unreadable", "fragments": [], "diagnostics": ["Нечитаемый скан"]}
    await _start(tender)
    scan = await _done(tender)
    assert scan.summary.status == "partial" and scan.summary.processed == 0
    assert not scan.report.document_coverage_complete
    assert scan.report.analysis_status == "not_requested"
    assert scan.report.documents[0].diagnostics == ["Нечитаемый скан"]
    assert tender.provider.await_count == 0


async def test_migration_round_trip_preserves_order(tender, db_engine):
    script = Path(__file__).resolve().parents[2] / "alembic/versions/f6ab2112a395_tender_study.py"
    revision = runpy.run_path(str(script))

    def migrate(connection):
        with Operations.context(MigrationContext.configure(connection)):
            revision["downgrade"]()
            revision["upgrade"]()
            for model in (TenderStudyDraft, TenderStudyEvidence):
                columns = inspect(connection).get_columns(model.__tablename__)
                assert {col["name"]: col["nullable"] for col in columns} == {
                    col.name: col.nullable for col in model.__table__.columns
                }
                foreign, = inspect(connection).get_foreign_keys(model.__tablename__)
                assert foreign["referred_table"] == "order" and foreign["options"]["ondelete"] == "CASCADE"

    async with db_engine.begin() as connection:
        await connection.run_sync(migrate)
    assert (await _current(tender)).summary is None
    await _start(tender)
    assert (await _done(tender)).summary.status == "completed"


async def test_uncertain_job_does_not_prevent_new_files_or_disappear_after_second_job(tender):
    await _refresh(tender)
    sent, release = asyncio.Event(), asyncio.Event()

    async def hold(*args):
        sent.set()
        await release.wait()
        return tender.provider.return_value

    tender.provider.side_effect = hold
    await _start(tender)
    await asyncio.wait_for(sent.wait(), 4)
    worker, = durable._tasks
    worker.cancel()
    await asyncio.gather(worker, return_exceptions=True)
    async with tender.sessions() as session:
        row = await session.scalar(select(TenderStudyEvidence))
        row.lease_until = utc_now() - timedelta(seconds=1)
        await session.commit()
    tender.docs.append({"id": "2", "name": "new.pdf"})
    tender.versions["2"] = b"second"
    tender.provider.side_effect = None
    changed = await _refresh(tender)
    assert changed.summary.status == "changed" and changed.job.status == "failed"
    await _start(tender, "2")
    done = await _done(tender)
    assert done.selected_ids == ["2"] and done.summary.status == "partial" and done.pending_ids == ["1"]
    assert tender.provider.await_count == 2
    with pytest.raises(ValueError, match="Ответ неизвестен"):
        await _start(tender, "1")
    assert tender.provider.await_count == 2
    await _start(tender, "1", force=True)
    assert (await _done(tender)).summary.status == "completed"
    assert tender.provider.await_count == 3
