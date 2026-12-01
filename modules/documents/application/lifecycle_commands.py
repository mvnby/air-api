"""Versioned, audited lifecycle actions shared by Manager and Kitlane."""

from typing import Literal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from core.command_actor import CommandActor
from core.public_write_key import public_write_idempotency_key_sha256
from models.tenant_commerce import TenantAuditEvent
from modules.documents.domain import DocumentStatus, transition_document
from modules.documents.infrastructure.numbering_repository import DocumentNumberingRepository
from services.authenticated_command_service import AuthenticatedCommandService
from services.public_write_idempotency_service import PublicWriteCommandOutcome, PublicWriteCommandResponse

from .draft_parameters import draft_revision
from .errors import DocumentRevisionConflictError, ManagedDocumentConflictError, ManagedDocumentNotFoundError
from .lifecycle_service import ManagedDocumentService
from .replacement_guard import REPLACEABLE_STATUSES, replacement_source


DocumentAction = Literal["detach_replacement", "discard_draft", "void"]


class ManagedDocumentLifecycleReceipt(BaseModel):
    document_id: int
    status: str
    revision: str
    previous_source_document_id: int | None = None


async def execute_document_lifecycle_command(
    session: AsyncSession, *, actor: CommandActor, document_id: int,
    action: DocumentAction, expected_revision: str, idempotency_key: str,
    reason: str | None = None,
) -> PublicWriteCommandOutcome[ManagedDocumentLifecycleReceipt]:
    scope = actor.tenant_scope

    async def apply() -> PublicWriteCommandResponse[ManagedDocumentLifecycleReceipt]:
        document = await ManagedDocumentService._get_scoped_document(
            session, tenant_scope=scope, document_id=document_id, for_update=True,
        )
        if document is None or document.status is None or (
            (action != "void" or actor.channel != "manager") and document.doc_type != "offer"
        ):
            raise ManagedDocumentNotFoundError("Документ не найден")
        await ManagedDocumentService._get_mutable_scoped_order(
            session, tenant_scope=scope, order_id=document.order_id, require_mutable=True,
        )
        artifacts = await ManagedDocumentService.list_artifacts(
            session, tenant_scope=scope, document_id=document_id,
        )
        current_revision = draft_revision(document, artifacts)
        if expected_revision != current_revision:
            raise DocumentRevisionConflictError(
                document_id=document_id, revision=current_revision, status=document.status,
            )
        before_status = document.status
        before_source = document.replaces_document_id
        if action == "void":
            if document.status not in REPLACEABLE_STATUSES:
                raise ManagedDocumentConflictError("Аннулировать можно только действующий выпущенный документ")
            document = await ManagedDocumentService.void(
                session, tenant_scope=scope, document_id=document_id, reason=reason or "", commit=False,
            )
        else:
            if (document.status != DocumentStatus.DRAFT or not document.internal_reference
                    or not document.template_version_id or not document.render_snapshot
                    or document.issued_at or any(item.kind != "source_docx" for item in artifacts)):
                raise ManagedDocumentConflictError("Действие доступно для нативного черновика КП до выпуска")
            if action == "detach_replacement":
                source = await replacement_source(
                    session, tenant_scope=scope, order_id=document.order_id,
                    document_id=before_source, lock=True,
                ) if before_source is not None else None
                if source is None or source.doc_type != "offer" or source.status != DocumentStatus.VOID:
                    raise ManagedDocumentConflictError("Самостоятельным можно сделать черновик замены аннулированного КП")
                document.replaces_document_id = None
            else:
                state = transition_document(
                    ManagedDocumentService._lifecycle_state(document), DocumentStatus.DISCARDED,
                )
                ManagedDocumentService._apply_lifecycle(document, state)
                await DocumentNumberingRepository.mark_void(
                    session, tenant_id=scope.tenant_id, document_id=document_id,
                )
            session.add(document)

        session.add(TenantAuditEvent(
            tenant_id=scope.tenant_id, storefront_id=scope.storefront_id,
            actor_staff_user_id=actor.staff_user_id, actor_username=actor.username,
            action=f"document.{action}", entity_type="order_document", entity_id=document_id,
            request_id=public_write_idempotency_key_sha256(idempotency_key),
            change_set={
                "status": {"before": before_status, "after": document.status},
                "replaces_document_id": {"before": before_source, "after": document.replaces_document_id},
                **({"reason": document.void_reason} if action == "void" else {}),
            },
        ))
        return PublicWriteCommandResponse(
            value=ManagedDocumentLifecycleReceipt(
                document_id=document_id, status=document.status,
                revision=draft_revision(document, artifacts),
                previous_source_document_id=before_source if action == "detach_replacement" else None,
            ),
            resource_type="order_document", resource_id=document_id,
        )

    outcome = await AuthenticatedCommandService.execute(
        session, actor=actor, command_name=f"order_document.{action}",
        idempotency_key=idempotency_key,
        payload={
            "document_id": document_id, "expected_document_revision": expected_revision,
            **({"reason": reason} if action == "void" else {}),
        },
        response_model=ManagedDocumentLifecycleReceipt, operation=apply,
    )
    if outcome.replayed:
        await ManagedDocumentService.get_document(
            session, tenant_scope=scope, document_id=outcome.value.document_id,
        )
    return outcome
