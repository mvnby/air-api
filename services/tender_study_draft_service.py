"""One private working copy per scoped order. Never apply a draft on save."""
import asyncio
from datetime import timedelta
import hashlib
import json
import logging
from urllib.parse import quote
from uuid import uuid4

import httpx
from sqlalchemy import func, select

from core.config import settings
from core.database import async_session_maker
from models import OrderStatus, TenderStudyDraft as Draft
from models.tenancy import utc_now
from schemas_belzakupki_enrichment import (
    ManagerOrderSourceAnalyze, ManagerOrderSourcePreview as Preview, SourceCustomerDraft, SourceDocumentPreview,
)
from schemas_tender_study_draft import TenderStudyDraftResponse as Response
from services.belzakupki_canonical_identity import canonical_procurement_url
from services.belzakupki_enrichment_service import BelzakupkiEnrichmentService as Enrichment, _source_identity, _scenario_draft
from services.belzakupki_source_analysis import TenderAnalysisBusy
from services.durable_tender_evidence import DurableTenderEvidence as Evidence
from services.inbox_eligibility import require_unarchived_inbox
from services.tenant_entity_access_service import TenantEntityAccessService as Access
from services.tender_study_snapshot import source_key

_tasks: set[asyncio.Task] = set()
_LEASE = timedelta(minutes=3)
_UNCERTAIN = "Не удалось подтвердить результат. Перед повторным платным анализом проверьте сохранённый черновик."
_CONFLICT = "Версия изменилась. Откройте актуальный черновик перед сохранением."
logger = logging.getLogger(__name__)


class TenderDraftConflict(RuntimeError):
    pass


def _snapshot(preview):
    data = preview.model_dump(mode="json")
    for key in ("source_url", "documents_source_url"):
        data[key] = canonical_procurement_url(data[key])
    data["submission"]["url"] = canonical_procurement_url(data["submission"]["url"])
    for document in data["documents"]:
        for key in ("source_url", "extracted_text"):
            document.pop(key, None)
        document["download_url"] = _path(preview.order_id, document["id"])
    return data


def _path(order_id, key):
    return f"/api/manager/orders/{order_id}/source-documents/{quote(key, safe='')}"


def _identity(key, url, hashes):
    parts = [key, canonical_procurement_url(url), "draft:2", "reader:2",
             settings.DEEPSEEK_MODEL, settings.DEEPSEEK_API_URL, sorted(hashes.items())]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def _status(row):
    if row.status == "analyzing" and row.updated_at + _LEASE <= utc_now():
        return "uncertain"
    return row.status


async def _load(session, order_id, scope, *, lock=False):
    order = await Access.get_order(session, order_id, tenant_scope=scope, for_update=lock, populate_existing=True)
    if not order or order.status == OrderStatus.CLOSED:
        raise LookupError("Order not found")
    try:
        await require_unarchived_inbox(session, "order", order_id)
    except ValueError as exc:
        raise LookupError("Order not found") from exc
    _source_identity(order)
    key = source_key(order)
    row = await session.get(Draft, (scope.tenant_id, scope.storefront_id, order_id), populate_existing=True)
    if row and row.source_key != key:
        if not lock:
            return order, None
        # Retain the monotonic revision so an old tab cannot write into the new procedure.
        row.source_key = key
        row.version += 1
        row.status = "new"
        row.fields, row.hashes = {}, {}
        row.preview = row.error = row.fingerprint = row.token = None
    return order, row


def _check(row, version):
    if not row or not row.preview or version != row.version or _status(row) == "analyzing":
        raise TenderDraftConflict(_CONFLICT)


async def pending_apply(session, scope, order, version, selected):
    # Caller already holds the scoped order lock.
    row = await session.get(Draft, (scope.tenant_id, scope.storefront_id, order.id), populate_existing=True)
    _check(row, version)
    if row.source_key != source_key(order):
        raise TenderDraftConflict(_CONFLICT)
    study = await Evidence.current(session, order_id=order.id, scope=scope)
    checksums = {file.document_id: file.sha256 for file in study.report.documents if file.sha256} if study.report else {}
    for key in set(selected) & checksums.keys() & row.hashes.keys():
        if checksums[key] != row.hashes[key]:
            raise TenderDraftConflict("Разбор и черновик ссылаются на разные версии файла. Сверьте оба перед подтверждением.")
    return row, {**row.hashes, **checksums}


def verify_original(expected, actual):
    if expected != actual:
        raise TenderDraftConflict("Оригинал отличается от проверенного. Сверьте изменения перед подтверждением.")


def _reviewed(data, enrichment):
    data.update({key: enrichment[key] for key in (
        "work_summary", "equipment_details", "objects", "analyzed_document_ids", "submission", "equipment_prefill",
    ) if key in enrichment and enrichment[key] is not None})
    data["analysis_source"] = "reviewed"


def mark_applied(row, order, payload, enrichment):
    data = dict(row.preview)
    data.update(work_summary=None, equipment_details=None, field_sources={}, warnings=[])
    _reviewed(data, enrichment)
    data["existing_customer_id"] = order.customer_id
    if payload.customer:
        data["customer"] = payload.customer.model_dump()
    if payload.workflow_type:
        scenario = _scenario_draft(payload.workflow_type, payload.service_type)
        data["current_scenario"] = scenario.model_dump() if scenario else None
    row.preview = _snapshot(Preview.model_validate(data))
    row.version += 1
    row.fields, row.hashes = {}, {}
    row.status, row.error, row.token, row.fingerprint = "ready", None, None, None
    row.updated_at = utc_now()


def _local(order, study):
    source, external_id = _source_identity(order)
    meta = order.technical_meta["belzakupki"]
    preview = Preview(order_id=order.id, title=order.title, source_code=source, external_id=external_id,
                      customer=SourceCustomerDraft(), source_url=study.source_url,
                      existing_customer_id=order.customer_id)
    data = _snapshot(preview)
    reviewed = meta.get("enrichment") or {}
    if order.workflow_type:
        scenario = _scenario_draft(order.workflow_type, order.technical_meta.get("service_type"))
        data["current_scenario"] = scenario.model_dump() if scenario else None
    if (reviewed.get("source"), reviewed.get("external_id")) == (source, external_id):
        _reviewed(data, reviewed)
    return Preview.model_validate(data)


def _response(order_id, row, study):
    status = _status(row) if row else "new"
    preview = Preview.model_validate(row.preview) if row and row.preview else None
    if preview and (study.documents or study.document_inventory_complete):
        preview.documents = [SourceDocumentPreview(id=d.id, name=d.name, download_url=_path(order_id, d.id))
                             for d in study.documents]
        preview.document_inventory_complete = study.document_inventory_complete
        if study.report and not study.changes and preview.analysis_source == "source":
            for key, kinds in (("work_summary", {"work_scope", "maintenance_frequency", "maintenance_period"}),
                               ("equipment_details", {"equipment_count", "equipment_models"})):
                values = list(dict.fromkeys(f.value for f in study.report.findings if f.kind in kinds and f.evidence))
                if values and not getattr(preview, key):
                    setattr(preview, key, "\n".join(values)[:10000])
                    preview.field_sources[key] = "Из сохранённого разбора"
        if study.changes:
            preview.warnings.append("Проверьте изменения оригиналов. Поля черновика сохранены в прежней редакции.")
    return Response(
        order_id=order_id, version=row.version if row else 0, preview=preview, values=row.fields if row else {},
        status=status, error=_UNCERTAIN if status == "uncertain" else (row.error if row else None), study=study,
    )


async def _commit(session, row, study):
    row.version += 1
    row.updated_at = utc_now()
    session.add(row)
    result = _response(row.order_id, row, study)
    await session.commit()
    return result


class TenderDraftService:
    @staticmethod
    async def current(session, *, order_id, scope):
        _, row = await _load(session, order_id, scope)
        study = await Evidence.current(session, order_id=order_id, scope=scope)
        return _response(order_id, row, study)

    @staticmethod
    async def prepare(session, *, order_id, scope):
        order, row = await _load(session, order_id, scope)
        study = await Evidence.current(session, order_id=order_id, scope=scope)
        if row and row.preview:
            return _response(order_id, row, study)
        key = source_key(order)
        if study.report or study.documents or study.document_inventory_complete:
            preview = _local(order, study)
        else:
            preview = await Enrichment.preview(session, order_id=order_id, scope=scope)
        order, row = await _load(session, order_id, scope, lock=True)
        if key != source_key(order):
            raise TenderDraftConflict(_CONFLICT)
        if not row:
            row = Draft(tenant_id=scope.tenant_id, storefront_id=scope.storefront_id, order_id=order_id, source_key=key)
        if not row.preview:
            row.preview = _snapshot(preview)
            row.status = "ready"
            await Evidence.seed(session, order_id=order_id, scope=scope, preview=preview)
            await session.flush()
            study = await Evidence.current(session, order_id=order_id, scope=scope)
            return await _commit(session, row, study)
        return _response(order_id, row, study)

    @staticmethod
    async def save(session, *, order_id, scope, payload):
        _, row = await _load(session, order_id, scope, lock=True)
        study = await Evidence.current(session, order_id=order_id, scope=scope)
        if row and payload.expected_version + 1 == row.version and row.fields == payload.values:
            return _response(order_id, row, study)
        _check(row, payload.expected_version)
        row.status = _status(row)
        row.token = None
        row.fields = payload.values
        return await _commit(session, row, study)

    @staticmethod
    async def analyze(session, *, order_id, scope, payload):
        _, row = await _load(session, order_id, scope, lock=True)
        study = await Evidence.current(session, order_id=order_id, scope=scope)
        if row and _status(row) == "analyzing":
            return _response(order_id, row, study)
        selection = sorted(set(payload.document_ids))
        if not set(selection).issubset(d.id for d in study.documents):
            raise ValueError("Обновите перечень документов и проверьте выбор.")
        if row and row.preview and not payload.force:
            files = {d.id: d.sha256 or row.hashes.get(d.id) for d in study.documents if d.id in selection}
            url = study.source_url or row.preview.get("documents_source_url") or row.preview.get("source_url")
            if _status(row) == "uncertain" or row.fingerprint == _identity(row.source_key, url, files):
                return _response(order_id, row, study)
        _check(row, payload.expected_version)
        await session.execute(select(func.pg_advisory_xact_lock(1395, 2)))
        running = await session.scalar(select(func.count()).select_from(Draft).where(
            Draft.status == "analyzing", Draft.updated_at > utc_now() - _LEASE,
        ))
        if running >= 2:
            raise TenderAnalysisBusy("Два черновика уже обрабатываются. Повторите позже.")
        token = uuid4().hex
        row.status, row.token, row.error = "analyzing", token, None
        result = await _commit(session, row, study)
        task = asyncio.create_task(_run(order_id, scope, token, selection, payload.force))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
        return result


def _keep_edits(fields):
    keep = {"customer_action", "customer_id", "selected_customer_name", "customer",
            "related_customer_selected", "document_ids", "scenario_changed"}
    if fields.get("scenario_changed"):
        keep.add("scenario_key")
    values = {key: value for key, value in fields.items() if key in keep}
    values["edited_fields"] = [key for key in fields.get("edited_fields", []) if key.startswith("customer.")]
    return values


async def _run(order_id, scope, token, selection, force):
    hashes = {}
    preview = None
    status, error = "ready", None
    try:
        async with asyncio.timeout(155), async_session_maker() as session:
            async def check_claim():
                _, active = await _load(session, order_id, scope)
                if not active or active.token != token or _status(active) != "analyzing":
                    raise TenderDraftConflict(_CONFLICT)

            await check_claim()
            result = await Enrichment.analyze(
                session, order_id=order_id, scope=scope, original_hashes=hashes, before_analysis=check_claim,
                payload=ManagerOrderSourceAnalyze(document_ids=selection, reuse_result=not force),
            )
            if result.analysis_source != "ai" or set(hashes) != set(selection):
                raise ValueError("Incomplete analysis")
            preview = _snapshot(result)
    except (TimeoutError, httpx.TransportError):
        status, error = "uncertain", _UNCERTAIN
    except Exception:
        status, error = "failed", "Не удалось заполнить поля по оригиналам. Предыдущий черновик сохранён."
    try:
        async with async_session_maker() as session:
            _, row = await _load(session, order_id, scope, lock=True)
            if not row or row.token != token or _status(row) != "analyzing":
                return
            if preview:
                url = preview.get("documents_source_url") or preview.get("source_url")
                row.fingerprint = _identity(row.source_key, url, hashes)
                row.preview, row.hashes, row.fields = preview, hashes, _keep_edits(row.fields)
            row.status, row.error, row.token = status, error, None
            row.version += 1
            row.updated_at = utc_now()
            await session.commit()
    except Exception:
        logger.error("Could not finalize tender draft order=%s", order_id)
