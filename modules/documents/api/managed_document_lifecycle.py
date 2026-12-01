"""Manager actions for resolving native offer drafts."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from core.command_actor import CommandActor
from core.database import get_session
from core.manager_api_errors import manager_http_error
from core.security import AuthenticatedUser, require_manager_access
from modules.documents.application.errors import DocumentRevisionConflictError, ManagedDocumentNotFoundError
from modules.documents.application.lifecycle_commands import (
    DocumentAction,
    ManagedDocumentLifecycleReceipt,
    execute_document_lifecycle_command,
)
from modules.documents.application.replacement_guard import DependentReplacementDraftError
from routers.manager_operation_ids import (
    DETACH_MANAGER_MANAGED_DOCUMENT_REPLACEMENT,
    DISCARD_MANAGER_MANAGED_DOCUMENT_DRAFT,
)
from routers.manager_permission_policy import ManagerPermissionRoute
from services.public_write_idempotency_service import PublicWriteIdempotencyUnavailable

from .schemas import ManagedDocumentRevisionCommand


router = APIRouter(
    prefix="/api/manager/document-system",
    tags=["manager-document-system"],
    dependencies=[Depends(require_manager_access)],
    route_class=ManagerPermissionRoute,
)


def lifecycle_http_error(endpoint: str, exc: Exception) -> HTTPException:
    if isinstance(exc, ManagedDocumentNotFoundError):
        status, code = 404, "managed_document_not_found"
    elif isinstance(exc, PublicWriteIdempotencyUnavailable):
        status, code = 503, "managed_document_action_busy"
    elif isinstance(exc, PermissionError):
        status, code = 403, "managed_document_action_forbidden"
    elif isinstance(exc, DependentReplacementDraftError):
        status, code = 409, "replacement_draft_exists"
    elif isinstance(exc, DocumentRevisionConflictError):
        status, code = 409, "managed_document_revision_conflict"
    else:
        status, code = 409, "managed_document_conflict"
    error = manager_http_error(status_code=status, endpoint=endpoint, error_code=code, message=str(exc))
    if isinstance(exc, DependentReplacementDraftError):
        error.detail["replacement_draft_id"] = exc.draft_id
    if isinstance(exc, DocumentRevisionConflictError):
        error.detail.update(document_id=exc.document_id, current_revision=exc.revision, status=exc.status)
    if status == 503:
        error.headers = {"Retry-After": "1"}
    return error


async def _apply(
    session: AsyncSession, auth: AuthenticatedUser, document_id: int,
    payload: ManagedDocumentRevisionCommand, action: DocumentAction, endpoint: str,
) -> ManagedDocumentLifecycleReceipt:
    try:
        outcome = await execute_document_lifecycle_command(
            session, actor=CommandActor.from_auth(auth), document_id=document_id, action=action,
            expected_revision=payload.expected_document_revision, idempotency_key=payload.idempotency_key,
        )
        return outcome.value
    except (ValueError, PermissionError, PublicWriteIdempotencyUnavailable) as exc:
        raise lifecycle_http_error(endpoint, exc) from exc


@router.post(
    "/documents/{document_id}/detach-replacement",
    response_model=ManagedDocumentLifecycleReceipt,
    operation_id=DETACH_MANAGER_MANAGED_DOCUMENT_REPLACEMENT,
)
async def detach_managed_document_replacement(
    document_id: int,
    payload: ManagedDocumentRevisionCommand,
    session: AsyncSession = Depends(get_session),
    auth: AuthenticatedUser = Depends(require_manager_access),
):
    """Make a native offer draft standalone when its original offer was voided.

    Preserves its exact snapshot, template, artifacts and any existing reservation.
    Records the source ID in audit. Requires live Manager membership, the current
    draft revision and an idempotency key. Missing records return 404, changed
    revisions or incompatible state 409, and a busy command can be retried with
    the same payload and key. Issuance remains a separate action.
    """
    return await _apply(
        session, auth, document_id, payload, "detach_replacement",
        DETACH_MANAGER_MANAGED_DOCUMENT_REPLACEMENT,
    )


@router.post(
    "/documents/{document_id}/discard",
    response_model=ManagedDocumentLifecycleReceipt,
    operation_id=DISCARD_MANAGER_MANAGED_DOCUMENT_DRAFT,
)
async def discard_managed_document_draft(
    document_id: int,
    payload: ManagedDocumentRevisionCommand,
    session: AsyncSession = Depends(get_session),
    auth: AuthenticatedUser = Depends(require_manager_access),
):
    """Finish an unused native offer draft while retaining its audit and snapshot.

    The source offer keeps its state. An existing number reservation is kept
    permanently and marked void. Requires live Manager membership, the current
    draft revision and an idempotency key. Missing records return 404, changed
    revisions or incompatible state 409. Repeat the same key and payload on retry.
    """
    return await _apply(
        session, auth, document_id, payload, "discard_draft", DISCARD_MANAGER_MANAGED_DOCUMENT_DRAFT,
    )
