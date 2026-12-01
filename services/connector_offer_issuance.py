"""Versioned issuance of one native offer through the connector."""

from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from core.command_actor import CommandActor
from models import DocumentLegalEntity, OrderStatus
from modules.documents.application.draft_parameters import draft_revision
from modules.documents.application.draft_source_context import offer_source_state
from modules.documents.application.errors import (
    DocumentRevisionConflictError,
    ManagedDocumentConflictError,
    ManagedDocumentGenerationError,
    ManagedDocumentNotFoundError,
)
from modules.documents.application.lifecycle_service import ManagedDocumentService
from modules.documents.application.replacement_guard import REPLACEABLE_STATUSES
from modules.documents.infrastructure.artifact_storage import PrivateDocumentArtifactStorage
from modules.documents.infrastructure.configured_pdf import configured_pdf_converter
from modules.documents.infrastructure.renderers import UnavailablePdfConverter
from modules.documents.infrastructure.template_source_storage import PrivateTemplateSourceStorage
from schemas_connector_mcp import ConnectorWriteResult
from services.authenticated_command_service import AuthenticatedCommandService
from services.connector_offer_lifecycle import ConnectorOfferDraftActionInput
from services.connector_order_documents import document_manager_url
from services.private_attachment_storage_service import get_private_attachment_storage
from services.public_write_idempotency_service import PublicWriteCommandResponse


class _OfferIssueReservation(BaseModel):
    document_id: int
    revision: str
    official_number: str
    replaces_document_id: int | None


class ConnectorOfferIssued(BaseModel):
    document_id: int
    order_id: int
    status: Literal["issued"] = "issued"
    official_number: str
    document_revision: str
    replaced_document_id: int | None
    manager_url: str


def offer_order_issue_block(order) -> str | None:
    if order.status == OrderStatus.NEW_LEAD:
        return "Переведите входящее обращение в заказ перед выпуском КП"
    if order.status == OrderStatus.CLOSED:
        return "В закрытом заказе документы доступны для просмотра"
    return None


def _official_number(document) -> str | None:
    return (document.render_snapshot.get("values") or {}).get("document.official_full_number")


async def connector_offer_issue_block(session, document, *, order, artifacts, lock_issuer=False) -> str | None:
    if document.status != "draft":
        return "Выпуск доступен только для черновика КП"
    if order_block := offer_order_issue_block(order):
        return order_block
    if document.google_file_id or document.google_edit_url or any(item.kind == "source_docx" for item in artifacts):
        return "Черновик редактировался в Google Docs. Проверьте синхронизацию и выпустите его в Manager"
    if artifacts:
        return "У черновика есть файлы выпуска. Проверьте его состояние в Manager"
    issuer = await session.get(
        DocumentLegalEntity, document.legal_entity_id, populate_existing=True,
        with_for_update=lock_issuer,
    )
    if issuer is None or issuer.tenant_id != document.tenant_id or issuer.status != "active":
        return "Юридическое лицо КП недоступно или больше не активно"
    return None


async def _locked_offer(session, scope, document_id):
    document = await ManagedDocumentService._get_scoped_document(
        session, tenant_scope=scope, document_id=document_id, for_update=True,
    )
    if (document is None or document.doc_type != "offer" or not document.document_template_id
            or not document.template_version_id or not document.internal_reference
            or not document.legal_entity_id or not document.render_snapshot):
        raise ManagedDocumentNotFoundError("Нативное КП не найдено")
    order = await ManagedDocumentService._get_mutable_scoped_order(
        session, tenant_scope=scope, order_id=document.order_id, require_mutable=False,
    )
    artifacts = await ManagedDocumentService.list_artifacts(session, tenant_scope=scope, document_id=document.id)
    return document, order, artifacts


async def issue_connector_order_offer(
    session: AsyncSession, actor: CommandActor, inputs: ConnectorOfferDraftActionInput,
) -> ConnectorWriteResult[ConnectorOfferIssued]:
    scope = actor.tenant_scope
    payload = inputs.model_dump(exclude={"idempotency_key"})

    async def issue(document, order, artifacts, *, reserve_only=False):
        reason = await connector_offer_issue_block(
            session, document, order=order, artifacts=artifacts, lock_issuer=True,
        )
        if reason is not None:
            raise ManagedDocumentConflictError(reason)
        source = await offer_source_state(session, document, order=order)
        if source.issue_block:
            raise ManagedDocumentConflictError(source.issue_block)
        converter = configured_pdf_converter()
        if isinstance(converter, UnavailablePdfConverter):
            raise HTTPException(503, "Сервис подготовки PDF недоступен. Повторите выпуск позже.")
        private = get_private_attachment_storage()
        try:
            return await ManagedDocumentService.issue(
                session, tenant_scope=scope, document_id=document.id,
                template_storage=PrivateTemplateSourceStorage(private),
                artifact_storage=PrivateDocumentArtifactStorage(private),
                pdf_converter=converter, commit=False, reserve_only=reserve_only,
            )
        except ManagedDocumentGenerationError as exc:
            raise HTTPException(503, f"{exc}. Используйте прежний ключ повтора.") from exc

    async def reserve():
        document, order, artifacts = await _locked_offer(session, scope, inputs.document_id)
        current = draft_revision(document, artifacts)
        if current != inputs.expected_document_revision:
            raise DocumentRevisionConflictError(
                document_id=document.id, revision=current, status=document.status,
            )
        issued = await issue(document, order, artifacts, reserve_only=True)
        document = issued.document
        official_number = _official_number(document)
        if not official_number:
            raise ManagedDocumentConflictError("Не удалось подтвердить официальный номер КП")
        receipt = _OfferIssueReservation(
            document_id=document.id, revision=draft_revision(document, artifacts),
            official_number=official_number, replaces_document_id=document.replaces_document_id,
        )
        return PublicWriteCommandResponse(value=receipt, resource_type="order_document", resource_id=document.id)

    reservation = (await AuthenticatedCommandService.execute(
        session, actor=actor, command_name="order_offer.reserve_issue",
        idempotency_key=inputs.idempotency_key, payload=payload,
        response_model=_OfferIssueReservation, operation=reserve,
    )).value

    async def finalize():
        document, order, artifacts = await _locked_offer(session, scope, reservation.document_id)
        if (_official_number(document) != reservation.official_number
                or document.replaces_document_id != reservation.replaces_document_id):
            raise ManagedDocumentConflictError("Резерв номера или источник КП изменился. Откройте актуальную редакцию")
        if document.status not in REPLACEABLE_STATUSES:
            current = draft_revision(document, artifacts)
            if current != reservation.revision:
                raise DocumentRevisionConflictError(
                    document_id=document.id, revision=current, status=document.status,
                )
            issued = await issue(document, order, artifacts)
            document, artifacts = issued.document, issued.artifacts
        result = ConnectorOfferIssued(
            document_id=document.id, order_id=document.order_id,
            official_number=reservation.official_number, replaced_document_id=document.replaces_document_id,
            document_revision=draft_revision(document, artifacts),
            manager_url=document_manager_url(document.order_id, document_id=document.id, proposal_id=document.proposal_id),
        )
        return PublicWriteCommandResponse(value=result, resource_type="order_document", resource_id=document.id)

    outcome = await AuthenticatedCommandService.execute(
        session, actor=actor, command_name="order_offer.finalize_issue",
        idempotency_key=inputs.idempotency_key, payload=payload,
        response_model=ConnectorOfferIssued, operation=finalize,
    )
    return ConnectorWriteResult(result=outcome.value, replayed=outcome.replayed)
