"""Versioned Kitlane commands for native offers on a saved order proposal."""

import base64
import hashlib
import json

from mcp.types import BlobResourceContents, CallToolResult, EmbeddedResource, TextContent
from pydantic import BaseModel
from sqlalchemy.orm import selectinload

from models import Order
from modules.documents.application import DocumentContextSelection, ManagedDocumentService
from modules.documents.application.customer_readiness import check_saved_document_readiness
from modules.documents.application.draft_mutations import ManagedDocumentDraftMutationService
from modules.documents.application.draft_parameters import draft_revision
from modules.documents.application.draft_source_context import offer_source_state
from modules.documents.application.errors import ManagedDocumentConflictError, ManagedDocumentNotFoundError
from modules.documents.application.offer_files import get_native_offer, read_offer_file
from modules.documents.application.offer_refresh import offer_lines, offer_refresh_candidate, offer_refresh_diff, refresh_offer_draft, snapshot_fingerprint
from modules.documents.application.replacement_guard import REPLACEABLE_STATUSES, find_replacement_draft_id
from schemas_connector_service_order_offer import (
    ServiceOfferFileResult, ServiceOfferRefreshPreview, ServiceOfferResult,
)
from services.authenticated_command_service import AuthenticatedCommandService
from services.connector_offer_issuance import connector_offer_issue_block
from services.connector_order_documents import document_manager_url
from services.connector_service_order_document import _issuer, _storage
from services.order_proposal_version import proposal_version
from services.public_write_idempotency_service import PublicWriteCommandResponse
from services.tenant_entity_access_service import TenantEntityAccessService


OFFER_RECEIPT_MAX_BYTES = 2 * 1024 * 1024


class _OfferReceipt(BaseModel):
    document_id: int
    result: ServiceOfferResult | None = None


class OrderOfferVersionConflict(ManagedDocumentConflictError):
    def __init__(self, message, **current):
        super().__init__(message)
        self.current = current


async def order_offer_result(session, scope, document, *, template_storage):
    snap = document.render_snapshot
    meta, values = snap["meta"], snap["values"]
    order = await TenantEntityAccessService.get_order(
        session, document.order_id, tenant_scope=scope, populate_existing=True,
    )
    if order is None:
        raise ManagedDocumentNotFoundError("Заказ не найден")
    source = await offer_source_state(session, document, order=order)
    artifacts = await ManagedDocumentService.list_artifacts(session, tenant_scope=scope, document_id=document.id)
    readiness = meta.get("customer_readiness") if document.status not in {"draft", "discarded"} else None
    if readiness is None:
        readiness = await check_saved_document_readiness(
            session, tenant_scope=scope, document=document, template_storage=template_storage,
            check_offer_source=False,
        )
    issue_action_block = await connector_offer_issue_block(
        session, document, order=order, artifacts=artifacts,
    ) if document.status == "draft" else None
    if document.status != "draft" or source.issue_block or issue_action_block:
        readiness = {**readiness, "can_issue": False}
    replacement_draft_id = await find_replacement_draft_id(
        session, tenant_scope=scope, source=document,
    ) if document.status in REPLACEABLE_STATUSES else None
    return ServiceOfferResult(
        order_id=document.order_id, proposal_id=document.proposal_id, document_id=document.id,
        customer_id=meta.get("customer_id"), legal_entity_id=document.legal_entity_id,
        template_id=document.document_template_id, template_version_id=document.template_version_id,
        status=document.status, issue_date=document.official_date or document.date.date(),
        number=values.get("document.official_full_number") or document.number,
        replaces_document_id=document.replaces_document_id, proposal_version=source.proposal_version,
        current_proposal_version=source.current_proposal_version,
        document_revision=draft_revision(document, artifacts), stale=source.stale, readiness=readiness,
        source_issue_block=source.issue_block if document.status == "draft" else None,
        issue_action_block=issue_action_block, replacement_draft_id=replacement_draft_id,
        total_byn=str(values.get("totals.amount", "")), vat_label=str(values.get("totals.vat_label", "")),
        lines=offer_lines(snap), offer_terms=meta.get("offer_terms"), offer_details=meta.get("offer_details"),
        manager_url=document_manager_url(document.order_id, document_id=document.id, proposal_id=document.proposal_id),
    )


async def prepare_order_offer_draft(session, scope, order, inputs, *, template_storage):
    """Prepare a scoped, locked proposal passed by either connector workflow."""
    proposal = next((p for p in order.proposals if p.id == inputs.proposal_id and not p.is_archived), None)
    if proposal is None:
        raise ManagedDocumentNotFoundError("Предложение не найдено в заказе")
    current_version = await proposal_version(session, order.id, proposal.id)
    if current_version != inputs.expected_version:
        raise OrderOfferVersionConflict(
            "Предложение изменилось. Откройте актуальный состав и цены",
            current_proposal_version=current_version,
        )
    if inputs.replaces_document_id is None:
        customer = await TenantEntityAccessService.get_customer(
            session, order.customer_id, tenant_scope=scope,
        ) if order.customer_id is not None else None
        if customer is None or customer.is_archived:
            raise ManagedDocumentConflictError("Выберите действующего клиента в карточке заказа")
        if not any(line.proposal_id == proposal.id and line.quantity > 0
                   for line in (*order.product_links, *order.service_links)):
            raise ManagedDocumentConflictError("Добавьте оборудование или работы в выбранное предложение")
    source = await get_native_offer(session, scope, inputs.replaces_document_id) if inputs.replaces_document_id else None
    if source and (source.order_id != order.id or source.proposal_id != proposal.id):
        raise ManagedDocumentNotFoundError("Исходное КП не найдено в выбранном предложении")
    if source is not None:
        artifacts = await ManagedDocumentService.list_artifacts(session, tenant_scope=scope, document_id=source.id)
        current_revision = draft_revision(source, artifacts)
        if current_revision != inputs.expected_document_revision:
            raise OrderOfferVersionConflict(
                "Исходное КП изменилось. Откройте текущую редакцию",
                document_id=source.id, current_document_revision=current_revision,
                current_proposal_version=current_version, next_step="get_order_offer",
            )
    issuer = await _issuer(session, scope, inputs.legal_entity_id or (source.legal_entity_id if source else None))
    selection = DocumentContextSelection(
        order_id=order.id, proposal_id=proposal.id, legal_entity_id=issuer.id, document_type="offer",
        issue_date=inputs.issue_date, offer_terms=inputs.offer_terms, offer_details=inputs.offer_details,
    )
    return await ManagedDocumentService.create_draft(
        session, tenant_scope=scope, selection=selection, template_id=inputs.template_id or (source.document_template_id if source else None),
        replaces_document_id=inputs.replaces_document_id, expected_document_revision=inputs.expected_document_revision,
        expected_proposal_version=inputs.expected_version, template_storage=template_storage, commit=False,
    )


async def _prepare(session, scope, inputs, *, template_storage):
    order = await TenantEntityAccessService.get_order(
        session, inputs.order_id, tenant_scope=scope, for_update=True, populate_existing=True,
        options=(selectinload(Order.proposals), selectinload(Order.product_links), selectinload(Order.service_links)),
    )
    if order is None:
        raise ManagedDocumentNotFoundError("Заказ не найден")
    return await prepare_order_offer_draft(session, scope, order, inputs, template_storage=template_storage)


async def _file(session, scope, inputs):
    document, content, filename, mime_type, is_preview = await read_offer_file(
        session, scope, inputs.document_id, inputs.document_revision, inputs.format,
    )
    result = ServiceOfferFileResult(document_id=document.id, document_revision=inputs.document_revision,
        filename=filename, mime_type=mime_type, size=len(content), sha256=hashlib.sha256(content).hexdigest(),
        is_preview=is_preview, manager_url=document_manager_url(document.order_id, document_id=document.id,
            proposal_id=document.proposal_id))
    value = result.model_dump(mode="json")
    return CallToolResult(structuredContent=value, content=[
        TextContent(type="text", text=json.dumps(value, ensure_ascii=False)),
        EmbeddedResource(type="resource", resource=BlobResourceContents(
            uri=f"kitlane://offers/{document.id}/{inputs.document_revision}/{inputs.format}",
            mimeType=mime_type, blob=base64.b64encode(content).decode(),
        )),
    ])


async def execute_service_offer_tool(session, actor, name, inputs, *, template_storage=None):
    scope = actor.tenant_scope
    storage = template_storage or _storage()
    action = name.replace("_service_order_", "_order_", 1)
    if action == "get_order_offer_file":
        return await _file(session, scope, inputs)
    if action == "get_order_offer":
        document = await get_native_offer(session, scope, inputs.document_id)
        return await order_offer_result(session, scope, document, template_storage=storage)
    if action == "preview_order_offer_refresh":
        document, artifacts = await ManagedDocumentDraftMutationService._load(
            session, tenant_scope=scope, document_id=inputs.document_id,
        )
        candidate = await offer_refresh_candidate(session, scope, document, inputs.offer_details, storage,
            refresh_default_terms=inputs.refresh_default_terms)
        return ServiceOfferRefreshPreview(document_id=document.id,
            document_revision=draft_revision(document, artifacts),
            proposal_version=candidate["meta"]["offer_proposal_version"],
            refresh_version=snapshot_fingerprint(candidate), changes=offer_refresh_diff(document.render_snapshot, candidate))

    async def operation():
        if action == "prepare_order_offer":
            document = await _prepare(session, scope, inputs, template_storage=storage)
        elif action == "update_order_offer":
            await get_native_offer(session, scope, inputs.document_id)
            document = await ManagedDocumentDraftMutationService.update(
                session, tenant_scope=scope, document_id=inputs.document_id,
                changes={"offer_terms": inputs.offer_terms.model_dump(mode="json", exclude_unset=True)},
                expected_revision=inputs.expected_document_revision,
                reset_editable_copy=inputs.reset_editable_copy, commit=False,
            )
        elif action == "refresh_order_offer":
            document = await refresh_offer_draft(session, scope, storage, document_id=inputs.document_id,
                expected_revision=inputs.expected_document_revision, proposal_version=inputs.expected_version,
                refresh_version=inputs.expected_refresh_version, details=inputs.offer_details,
                refresh_default_terms=inputs.refresh_default_terms,
                reset_editable_copy=inputs.reset_editable_copy)
        else:
            raise ValueError(f"Unknown offer tool: {name}")
        result = await order_offer_result(session, scope, document, template_storage=storage)
        return PublicWriteCommandResponse(_OfferReceipt(document_id=document.id, result=result),
            resource_type="order_document", resource_id=document.id, response_max_bytes=OFFER_RECEIPT_MAX_BYTES)

    try:
        outcome = await AuthenticatedCommandService.execute(
            session, actor=actor, command_name=name, idempotency_key=inputs.idempotency_key,
            payload=inputs.model_dump(mode="json", exclude={"idempotency_key"}, exclude_unset=True),
            response_model=_OfferReceipt, operation=operation,
        )
    except ManagedDocumentConflictError as exc:
        if action not in {"update_order_offer", "refresh_order_offer"}:
            raise
        document = await get_native_offer(session, scope, inputs.document_id)
        artifacts = await ManagedDocumentService.list_artifacts(session, tenant_scope=scope, document_id=document.id)
        source = await offer_source_state(session, document)
        raise OrderOfferVersionConflict(
            str(exc), current_document_revision=draft_revision(document, artifacts),
            current_proposal_version=source.current_proposal_version,
            next_step="preview_order_offer_refresh" if action == "refresh_order_offer" and document.status == "draft"
            else "get_order_offer",
        ) from exc
    result = outcome.value.result
    if outcome.replayed:
        document = await get_native_offer(session, scope, outcome.value.document_id)
        if result is None:  # Receipts written before the result was part of the receipt.
            result = await order_offer_result(session, scope, document, template_storage=storage)
    return {"result": result, "replayed": outcome.replayed}
