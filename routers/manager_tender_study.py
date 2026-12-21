"""Private, explicitly initiated tender work in the Manager order workspace."""
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import get_session
from core.security import require_system_manager_tenant_scope
from models.tenancy import TenantScope
from routers import manager_operation_ids as ids
from routers.manager_belzakupki_enrichment import _error
from schemas_manager_tender_evidence import TenderStudyState
from schemas_tender_study_draft import TenderDraftAnalyze, TenderDraftSave, TenderStudyDraftResponse
from services.durable_tender_evidence import DurableTenderEvidence
from services.tender_study_draft_service import TenderDraftService


async def private_scope(response: Response, scope: TenantScope = Depends(require_system_manager_tenant_scope)):
    if scope.demo_read_only:
        raise HTTPException(403, "Недоступно в демонстрационном режиме")
    response.headers["Cache-Control"] = "private, no-store"
    return scope


router = APIRouter(prefix="/api/manager/orders", tags=["manager-orders"])
Scope = Annotated[TenantScope, Depends(private_scope)]
Session = Annotated[AsyncSession, Depends(get_session)]


async def _call(action, session, order_id, scope, **kwargs):
    try:
        return await action(session, order_id=order_id, scope=scope, **kwargs)
    except (LookupError, ValueError, RuntimeError, httpx.HTTPError, TimeoutError) as exc:
        await session.rollback()
        raise _error(exc) from exc


@router.get("/{order_id}/source-study", operation_id=ids.GET_MANAGER_ORDER_TENDER_STUDY)
async def get_manager_order_tender_study(order_id: int, scope: Scope, session: Session) -> TenderStudyState:
    """Read the saved report, inventory and current attempt for the platform owner in the
    system tenant and selected storefront. Repeated reads never fetch originals or call AI.
    Missing or inaccessible orders return 404. No report yet is a successful empty state.
    """
    return await _call(DurableTenderEvidence.current, session, order_id, scope)


@router.post("/{order_id}/source-study/check", operation_id=ids.CHECK_MANAGER_ORDER_TENDER_CHANGES)
async def check_manager_order_tender_changes(order_id: int, scope: Scope, session: Session) -> TenderStudyState:
    """Check selected publication metadata and original bytes without AI as platform owner
    in the system tenant and selected storefront. Each request can contact the source.
    Keep the last report on failure and return freshness warnings. Missing orders return 404.
    """
    return await _call(DurableTenderEvidence.refresh, session, order_id, scope)


@router.get("/{order_id}/source-draft", operation_id=ids.GET_MANAGER_ORDER_TENDER_DRAFT)
async def get_manager_order_tender_draft(order_id: int, scope: Scope, session: Session) -> TenderStudyDraftResponse:
    """Read the editable local draft and saved evidence for the live platform owner in
    the system tenant and selected storefront. No external calls or order mutations.
    Missing orders return 404. Version zero indicates that no draft has been saved yet.
    """
    return await _call(TenderDraftService.current, session, order_id, scope)


@router.post("/{order_id}/source-draft/prepare", operation_id=ids.PREPARE_MANAGER_ORDER_TENDER_DRAFT)
async def prepare_manager_order_tender_draft(order_id: int, scope: Scope, session: Session) -> TenderStudyDraftResponse:
    """Initialize a private preview for the platform owner in the system tenant and selected
    storefront. Reuse an existing preview, otherwise request source metadata without AI.
    Does not apply changes. Missing orders return 404 and unavailable sources 502.
    """
    return await _call(TenderDraftService.prepare, session, order_id, scope)


@router.put("/{order_id}/source-draft", operation_id=ids.SAVE_MANAGER_ORDER_TENDER_DRAFT)
async def save_manager_order_tender_draft(
    order_id: int, payload: TenderDraftSave, scope: Scope, session: Session,
) -> TenderStudyDraftResponse:
    """Replace only the editable draft for the platform owner in the system tenant and
    selected storefront. A stale expected_version or active analysis returns 409 and a
    missing order 404. Never applies fields, attaches documents or changes CRM status.
    """
    return await _call(TenderDraftService.save, session, order_id, scope, payload=payload)


@router.post("/{order_id}/source-draft/analyze", operation_id=ids.ANALYZE_MANAGER_ORDER_TENDER_DRAFT)
async def analyze_manager_order_tender_draft(
    order_id: int, payload: TenderDraftAnalyze, scope: Scope, session: Session,
) -> TenderStudyDraftResponse:
    """Explicitly fill the private draft from up to eight documents as platform owner in
    the system tenant and selected storefront. Can incur AI costs. Poll source-draft.
    Reuses matching work. Force confirms a new attempt after uncertain completion.
    Missing orders return 404 and stale versions 409. Never applies changes to CRM.
    """
    return await _call(TenderDraftService.analyze, session, order_id, scope, payload=payload)
