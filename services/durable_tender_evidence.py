"""One private, durable Manager study per scoped order and verified source.

The order row serializes starts even before the first receipt exists. A random
job ID fences late workers. Never recover uncertain provider calls on a GET.
"""

import asyncio
from datetime import timedelta
import logging
from uuid import uuid4

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import async_session_maker
from models import Customer, InboxTriageState, LeadSource, Order, OrderStatus, TenderStudyDraft, TenderStudyEvidence as Receipt
from models.tenancy import TenantScope, utc_now
from schemas_belzakupki_enrichment import ManagerOrderSourcePreview
from schemas_manager_tender_evidence import (
    ManagerTenderEvidenceJob, TenderStudyFile, TenderStudyState, TenderStudySummary,
)
from services.belzakupki_canonical_identity import canonical_procurement_url
from services.belzakupki_enrichment_service import _source_identity
from services.belzakupki_source_analysis import TenderAnalysisBusy
from services.inbox_eligibility import require_unarchived_inbox
from services.tenant_entity_access_service import TenantEntityAccessService as Access
from services.tender_study_check import ANALYZE_SECONDS, READ_SECONDS, StudyError, check_changes, study
from services.tender_study_snapshot import Inventory, StudyResult, source_key

logger = logging.getLogger(__name__)
_LEASE = timedelta(seconds=READ_SECONDS + ANALYZE_SECONDS + 30)
_UNCERTAIN = "Связь прервалась после отправки в ИИ. Ответ неизвестен. Подтвердите повторный анализ отдельно."
_INTERRUPTED = "Чтение прервалось. Повторите проверку выбранных файлов."
_UNAVAILABLE = "Не удалось сверить оригиналы с источником. Попробуйте позже."
_tasks: set[asyncio.Task] = set()


class _Superseded(Exception):
    """The worker lost the lease or the order changed source."""


async def _load(session: AsyncSession, order_id: int, scope: TenantScope, *, lock=False) -> tuple[Order, Receipt]:
    order = await Access.get_order(session, order_id, tenant_scope=scope, for_update=lock, populate_existing=True)
    if not order or order.status == OrderStatus.CLOSED or order.lead_source != LeadSource.BELZAKUPKI:
        raise LookupError("Order not found")
    try:
        await require_unarchived_inbox(session, "order", order_id)
    except ValueError as exc:
        raise LookupError("Order not found") from exc
    _source_identity(order)
    key = dict(tenant_id=scope.tenant_id, storefront_id=scope.storefront_id, order_id=order_id, source_key=source_key(order))
    row = await session.get(Receipt, key, populate_existing=True)
    return order, row or Receipt(**key)


def _expired(row) -> bool:
    return row.lease_until is not None and row.lease_until <= utc_now()


def _summary(row) -> TenderStudySummary:
    return TenderStudySummary(
        status="failed" if _expired(row) else row.status, checked_at=row.checked_at,
        processed=row.processed, total=row.total, headline=row.headline, job_id=row.job_id,
    )


def _result(row: Receipt) -> StudyResult | None:
    return StudyResult.model_validate(row.result) if row.result else None


def _job(row: Receipt) -> ManagerTenderEvidenceJob | None:
    if not row.attempt:
        return None
    job = ManagerTenderEvidenceJob.model_validate(row.attempt["job"])
    if _expired(row):
        job.error = _UNCERTAIN if job.status == "analyzing" else _INTERRUPTED
        job.status = "failed"
    if job.status == "completed" and row.result:
        job.report = _result(row).report
    return job


def _state(row: Receipt) -> TenderStudyState:
    inventory = Inventory.model_validate(row.inventory)
    result = _result(row)
    job = _job(row)
    pending = set(row.attempt["pending"]) if row.attempt else set()
    if job and job.status == "analyzing":
        pending.difference_update(row.attempt["selection"])
    return TenderStudyState(
        order_id=row.order_id, summary=(
            _summary(row) if row.status != "unread" and (row.inventory or row.job_id or row.changes) else None
        ),
        report=result.report if result else None, report_at=result.checked_at if result else None,
        job=job, documents=inventory.documents, pending_ids=sorted(pending),
        selected_ids=row.attempt["selection"] if row.attempt else [],
        document_inventory_complete=inventory.complete, changes=row.changes, source_url=inventory.source_url,
    )


def _record(row: Receipt, job: ManagerTenderEvidenceJob, selection: list[str]) -> None:
    row.job_id = job.job_id
    # Persist the risk BEFORE provider I/O. Starting a disjoint batch must
    # never erase an uncertain earlier submission.
    pending = set((row.attempt or {}).get("pending", []))
    if job.status == "analyzing":
        pending.update(selection)
    elif job.status == "completed":
        pending.difference_update(selection)
    row.attempt = {
        "job": job.model_dump(mode="json", exclude={"report"}), "selection": selection, "pending": sorted(pending),
    }
    row.status = job.status
    if job.status in {"reading", "analyzing"}:
        row.processed, row.total = job.processed, job.total
    else:
        row.lease_until = None


def _set_inventory(row: Receipt, inventory: Inventory, result: StudyResult | None) -> None:
    row.inventory = inventory.model_dump(mode="json")
    row.total = len(inventory.documents)
    row.processed = 0
    if result:
        row.processed = sum(
            file.status == "complete" and file.origin == "source" for file in result.report.documents
        )
        row.headline = result.headline
        row.status = result.status
    else:
        row.status = "unread" if inventory.documents else ("empty" if inventory.complete else "unknown")


async def _reserve_slot(session: AsyncSession) -> None:
    # Admission and release are separate from the long-running network calls.
    await session.execute(select(func.pg_advisory_xact_lock(1395, 1)))
    running = await session.scalar(select(func.count()).select_from(Receipt).where(Receipt.lease_until > utc_now()))
    if running >= 2:
        raise TenderAnalysisBusy("Сейчас выполняются две проверки оригиналов. Повторите чуть позже.")


class DurableTenderEvidence:
    @staticmethod
    async def current(session: AsyncSession, *, order_id: int, scope: TenantScope) -> TenderStudyState:
        _, row = await _load(session, order_id, scope)
        return _state(row)

    @staticmethod
    async def get(
        session: AsyncSession, *, order_id: int, scope: TenantScope, job_id: str,
    ) -> ManagerTenderEvidenceJob | None:
        _, row = await _load(session, order_id, scope)
        return _job(row) if row.job_id == job_id else None

    @staticmethod
    async def summaries(
        session: AsyncSession, *, order_ids: list[int], scope: TenantScope,
    ) -> dict[int, TenderStudySummary]:
        if not order_ids:
            return {}
        # No report, citations, inventory, draft or N+1 relationship loads.
        provider = Order.technical_meta["belzakupki"]
        query = (
            select(
                Receipt.order_id, Receipt.source_key, Receipt.status, Receipt.checked_at, Receipt.processed,
                Receipt.total, Receipt.headline, Receipt.job_id, Receipt.lease_until,
                provider["source"].as_string().label("source"),
                provider["external_tender_id"].as_string().label("external_tender_id"),
                provider["canonical_url"].as_string().label("canonical_url"),
                provider["tender"]["source"].as_string().label("tender_source"),
                provider["tender"]["external_id"].as_string().label("external_id"),
            ).join(Order, Order.id == Receipt.order_id).outerjoin(Customer, Order.customer_id == Customer.id)
            .where(
                Receipt.tenant_id == scope.tenant_id, Receipt.storefront_id == scope.storefront_id,
                Receipt.order_id.in_(order_ids), Receipt.status != "unread",
                Access.order_clause(scope), Access.order_customer_clause(scope),
                Order.status != OrderStatus.CLOSED, Order.lead_source == LeadSource.BELZAKUPKI,
                ~select(InboxTriageState.entity_id).where(
                    InboxTriageState.entity_kind == "order", InboxTriageState.entity_id == Order.id,
                    InboxTriageState.archived_at.is_not(None),
                ).exists(),
            )
        )
        output = {}
        for row in (await session.execute(query)).all():
            try:
                key = source_key(Order(lead_source=LeadSource.BELZAKUPKI, technical_meta={"belzakupki": {
                    "source": row.source, "external_tender_id": row.external_tender_id,
                    "canonical_url": row.canonical_url,
                    "tender": {"source": row.tender_source, "external_id": row.external_id},
                }}))
            except (KeyError, ValueError):
                continue
            if row.source_key == key:
                output[row.order_id] = _summary(row)
        return output

    @staticmethod
    async def seed(
        session: AsyncSession, *, order_id: int, scope: TenantScope, preview: ManagerOrderSourcePreview,
    ) -> None:
        order, row = await _load(session, order_id, scope, lock=True)
        if preview.order_id != order_id or (preview.source_code, preview.external_id) != _source_identity(order):
            raise ValueError("Источник заявки изменился.")
        if row.inventory or row.job_id:
            return
        inventory = Inventory(
            documents=[TenderStudyFile(id=doc.id, name=doc.name[:500]) for doc in preview.documents],
            complete=preview.document_inventory_complete,
            source_url=canonical_procurement_url(preview.documents_source_url or preview.source_url),
        )
        _set_inventory(row, inventory, None)
        row.checked_at = utc_now()
        session.add(row)

    @staticmethod
    async def refresh(session: AsyncSession, *, order_id: int, scope: TenantScope) -> TenderStudyState:
        order, row = await _load(session, order_id, scope)
        if row.lease_until and not _expired(row):
            return _state(row)
        result = _result(row)
        baseline = result.inventory if result else Inventory.model_validate(row.inventory)
        draft = await session.get(TenderStudyDraft, (scope.tenant_id, scope.storefront_id, order_id))
        if draft and draft.source_key == row.source_key:
            for file in baseline.documents:
                if not file.sha256 or not result:
                    file.sha256 = draft.hashes.get(file.id, file.sha256)
        version = row.source_key, row.job_id, row.checked_at
        await session.commit()
        try:
            inventory = await check_changes(order, baseline)
        except (httpx.HTTPError, LookupError, RuntimeError, ValueError, TimeoutError):
            inventory = None
        _, row = await _load(session, order_id, scope, lock=True)
        if version == (row.source_key, row.job_id, row.checked_at):
            if _expired(row):
                _record(row, _job(row), row.attempt["selection"])
            if inventory is None or (not inventory.complete and baseline.files.keys() - inventory.files.keys()):
                row.status = "unknown"
                row.changes = [_UNAVAILABLE]
            else:
                changes = inventory.compare(baseline) if result or row.inventory else []
                _set_inventory(row, inventory, result)
                row.changes = changes
                if changes:
                    row.status = "changed"
                    if result:
                        reusable = result.reusable(inventory)
                        row.processed = sum(
                            file.status == "complete" and file.document_id in reusable for file in result.report.documents
                        )
                elif not inventory.complete:
                    row.status = "unknown"
                    row.changes = ["Не удалось подтвердить полный перечень оригиналов."]
                if inventory.complete:
                    row.checked_at = utc_now()
            if row.attempt and row.attempt["job"]["status"] == "failed" and row.status == "unread":
                row.status = "failed"
            session.add(row)
        state = _state(row)
        await session.commit()
        return state

    @staticmethod
    async def start(
        session: AsyncSession, *, order_id: int, scope: TenantScope, document_ids: list[str],
        force: bool = False, request_id: str | None = None,
    ) -> ManagerTenderEvidenceJob:
        if force and not request_id:
            raise ValueError("Для повторного анализа укажите уникальный идентификатор запроса.")
        selection = sorted(set(document_ids))
        if not 1 <= len(selection) <= 8:
            raise ValueError("Выберите от одного до восьми оригиналов")
        order, row = await _load(session, order_id, scope, lock=True)
        job = _job(row)
        if job:
            active = job.status in {"reading", "analyzing"}
            if active and selection != row.attempt["selection"]:
                raise TenderAnalysisBusy("Уже проверяем другую группу оригиналов этой заявки.")
            replay = request_id and request_id in row.requests
            cached = job.report and row.status in {"completed", "partial"} and set(selection).issubset(
                file.document_id for file in job.report.documents
            )
            uncertain = not set(selection).isdisjoint(row.attempt["pending"])
            if active or replay or (not force and (cached or (uncertain and job.error == _UNCERTAIN))):
                if active and request_id and not replay:
                    row.requests = [*row.requests, request_id]
                await session.commit()
                return job
            if uncertain and not force:
                raise ValueError(_UNCERTAIN)
        await _reserve_slot(session)
        job = ManagerTenderEvidenceJob(job_id=uuid4().hex, status="reading", processed=0, total=len(selection))
        if request_id:
            row.requests = [*row.requests, request_id]
        _record(row, job, selection)
        row.lease_until = utc_now() + _LEASE
        session.add(row)
        previous = _result(row)
        await session.commit()
        task = asyncio.create_task(_run(order, scope, job.model_copy(), selection, previous, force))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
        return job


async def _run(
    order: Order, scope: TenantScope, job: ManagerTenderEvidenceJob, selection: list[str],
    previous: StudyResult | None, force: bool,
) -> None:
    async def write(result: StudyResult | None = None):
        async with async_session_maker() as session:
            _, row = await _load(session, order.id, scope, lock=True)
            if row.job_id != job.job_id or not row.lease_until or _expired(row):
                raise _Superseded
            _record(row, job, selection)
            if result:
                row.result = result.model_dump(mode="json")
                row.checked_at = result.checked_at
                row.changes = []
                _set_inventory(row, result.inventory, result)
            elif job.status == "failed" and previous:
                _set_inventory(row, Inventory.model_validate(row.inventory), previous)
                row.status = "failed"
            await session.commit()

    async def progress(processed: int, analyzing: bool):
        job.processed = processed
        if analyzing:
            job.status = "analyzing"
        await write()

    try:
        try:
            result = await study(order, scope, selection, previous, progress, force=force)
        except _Superseded:
            return
        except StudyError as exc:
            job.error = str(exc)
        except Exception as exc:
            logger.warning("Tender study failed order=%s job=%s phase=%s error=%s",
                           order.id, job.job_id, job.status, type(exc).__name__)
            job.error = _UNCERTAIN if job.status == "analyzing" else _UNAVAILABLE
        else:
            job.status = "completed"
            await write(result)
            return
        job.status = "failed"
        await write()
    except _Superseded:
        return
    except Exception as exc:
        # Keep the lease marker. A crash here must never resubmit a paid call.
        logger.warning("Tender study could not settle job=%s error=%s", job.job_id, type(exc).__name__)
