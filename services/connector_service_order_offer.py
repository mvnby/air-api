"""Kitlane commands and projections for an existing service proposal's native quote."""

import base64
import hashlib
import json

from mcp.types import BlobResourceContents, CallToolResult, EmbeddedResource, TextContent
from pydantic import BaseModel

from models import OrderProposal
from modules.documents.application import DocumentContextSelection, ManagedDocumentService
from modules.documents.application.customer_readiness import check_saved_document_readiness
from modules.documents.application.draft_mutations import ManagedDocumentDraftMutationService
from modules.documents.application.draft_parameters import draft_revision
from modules.documents.application.errors import ManagedDocumentConflictError, ManagedDocumentNotFoundError
from modules.documents.application.offer_files import get_native_offer, read_offer_file
from modules.documents.application.offer_refresh import offer_lines, offer_refresh_candidate, offer_refresh_diff, refresh_offer_draft, snapshot_fingerprint
from schemas_connector_service_order_offer import (
    ServiceOfferFileResult, ServiceOfferRefreshPreview, ServiceOfferResult,
)
from services.authenticated_command_service import AuthenticatedCommandService
from services.connector_order_documents import document_manager_url
from services.connector_service_order_document import _issuer, _storage
from services.customer_party import is_business_customer_type
from services.order_proposal_command_service import OrderProposalCommandService
from services.order_proposal_version import proposal_version
from services.public_write_idempotency_service import PublicWriteCommandResponse
from services.tenant_entity_access_service import TenantEntityAccessService


class _OfferReceipt(BaseModel):
    document_id: int


async def _proposal_state(session, document):
    if document.proposal_id is None:
        return None
    proposal = await session.get(OrderProposal, document.proposal_id)
    if proposal is None or proposal.order_id != document.order_id:
        return None
    return await proposal_version(session, document.order_id, document.proposal_id)


async def _offer_result(session, scope, document, *, template_storage):
    snap = document.render_snapshot
    meta, values = snap["meta"], snap["values"]
    saved_version = meta.get("offer_proposal_version")
    current = await _proposal_state(session, document)
    order = await TenantEntityAccessService.get_order(session, document.order_id, tenant_scope=scope)
    customer_changed = meta.get("customer_id") != order.customer_id
    stale = True if customer_changed else (saved_version != current if saved_version is not None else None)
    artifacts = await ManagedDocumentService.list_artifacts(session, tenant_scope=scope, document_id=document.id)
    readiness = meta.get("customer_readiness") if document.status not in {"draft", "discarded"} else None
    if readiness is None:
        readiness = await check_saved_document_readiness(
            session, tenant_scope=scope, document=document, template_storage=template_storage,
        )
    return ServiceOfferResult(
        order_id=document.order_id, proposal_id=document.proposal_id, document_id=document.id,
        customer_id=meta.get("customer_id"), legal_entity_id=document.legal_entity_id,
        template_id=document.document_template_id, template_version_id=document.template_version_id,
        status=document.status, issue_date=document.official_date or document.date.date(), number=document.number,
        replaces_document_id=document.replaces_document_id, proposal_version=saved_version, current_proposal_version=current,
        document_revision=draft_revision(document, artifacts), stale=stale, readiness=readiness,
        total_byn=str(values.get("totals.amount", "")), vat_label=str(values.get("totals.vat_label", "")),
        lines=offer_lines(snap), offer_terms=meta.get("offer_terms"), offer_details=meta.get("offer_details"),
        manager_url=document_manager_url(document.order_id, document_id=document.id, proposal_id=document.proposal_id),
    )


async def _prepare(session, scope, inputs, *, template_storage):
    try:
        order = await OrderProposalCommandService._load_order_for_write(session, inputs.order_id, tenant_scope=scope)
    except ValueError as exc:
        raise ManagedDocumentNotFoundError("Заказ не найден") from exc
    if order.workflow_type not in {"repair", "service_work", "maintenance"}:
        raise ManagedDocumentConflictError("Выберите заказ на ремонт, сервис или обслуживание")
    proposal = next((p for p in order.proposals if p.id == inputs.proposal_id and not p.is_archived), None)
    if proposal is None:
        raise ManagedDocumentNotFoundError("Предложение не найдено в заказе")
    customer = await TenantEntityAccessService.get_customer(session, order.customer_id, tenant_scope=scope) if order.customer_id else None
    if inputs.replaces_document_id is None:
        if customer is None or customer.is_archived or not is_business_customer_type(customer.type):
            raise ManagedDocumentConflictError("Выберите действующую организацию или ИП в карточке заказа")
        if not any(line.proposal_id == proposal.id for line in order.service_links):
            raise ManagedDocumentConflictError("Добавьте работы и цену в сохранённое предложение")
    source = await get_native_offer(session, scope, inputs.replaces_document_id) if inputs.replaces_document_id else None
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
    if name == "get_service_order_offer_file":
        return await _file(session, scope, inputs)
    if name == "get_service_order_offer":
        document = await get_native_offer(session, scope, inputs.document_id)
        return await _offer_result(session, scope, document, template_storage=storage)
    if name == "preview_service_order_offer_refresh":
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
        if name == "prepare_service_order_offer":
            document = await _prepare(session, scope, inputs, template_storage=storage)
        elif name == "update_service_order_offer":
            await get_native_offer(session, scope, inputs.document_id)
            document = await ManagedDocumentDraftMutationService.update(
                session, tenant_scope=scope, document_id=inputs.document_id,
                changes={"offer_terms": inputs.offer_terms.model_dump(mode="json", exclude_unset=True)},
                expected_revision=inputs.expected_document_revision,
                reset_editable_copy=inputs.reset_editable_copy, commit=False,
            )
        else:
            document = await refresh_offer_draft(session, scope, storage, document_id=inputs.document_id,
                expected_revision=inputs.expected_document_revision, proposal_version=inputs.expected_version,
                refresh_version=inputs.expected_refresh_version, details=inputs.offer_details,
                refresh_default_terms=inputs.refresh_default_terms,
                reset_editable_copy=inputs.reset_editable_copy)
        return PublicWriteCommandResponse(_OfferReceipt(document_id=document.id),
            resource_type="order_document", resource_id=document.id)

    outcome = await AuthenticatedCommandService.execute(
        session, actor=actor, command_name=name, idempotency_key=inputs.idempotency_key,
        payload=inputs.model_dump(mode="json", exclude={"idempotency_key"}, exclude_unset=True),
        response_model=_OfferReceipt, operation=operation,
    )
    document = await get_native_offer(session, scope, outcome.value.document_id)
    result = await _offer_result(session, scope, document, template_storage=storage)
    return {"result": result, "replayed": outcome.replayed}
