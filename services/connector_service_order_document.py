"""Prepare and inspect native drafts for explicitly selected service proposals.

The caller owns the transaction and idempotency receipt. Changes to an existing
draft use the same guarded mutation service as Manager.
"""

from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func
from sqlmodel import select

from core.config import settings
from models import DocumentLegalEntity, OrderDocument
from modules.documents.application import DocumentContextSelection, ManagedDocumentService
from modules.documents.application.replacement_guard import ACTIVE_REPLACEMENT_STATUSES
from modules.documents.application.customer_readiness import check_saved_document_readiness
from modules.documents.application.errors import ManagedDocumentConflictError, ManagedDocumentNotFoundError
from modules.documents.domain.business_terms import BusinessDocumentTerms, PaymentScheduleItem
from modules.documents.domain import B2C_NATIVE_DOCUMENT_TYPES, ConsumerDocumentTerms
from modules.documents.application.draft_mutations import ManagedDocumentDraftMutationService, domain_terms
from modules.documents.application.draft_parameters import read_draft_parameters, draft_revision
from modules.documents.infrastructure.template_source_storage import PrivateTemplateSourceStorage
from schemas_connector_service_order_document import (
    ConsumerDocumentSummary, ConsumerDocumentsListResult, ServiceOrderContractResult,
)
from services.order_proposal_version import proposal_version
from services.order_proposal_command_service import OrderProposalCommandService
from services.order_service import OrderService
from services.private_attachment_storage_service import get_private_attachment_storage
from services.tenant_entity_access_service import TenantEntityAccessService


def _storage():
    return PrivateTemplateSourceStorage(get_private_attachment_storage())


def _url(order_id, proposal_id, document_id):
    return f"{settings.MANAGER_BASE_URL.rstrip('/')}/orders/{order_id}?proposalId={proposal_id}&section=documents&documentId={document_id}"


async def list_order_consumer_documents(session, ctx, data):
    """Discover saved act IDs from an order, without exposing files or live defaults."""
    order = await TenantEntityAccessService.get_order(session, data.order_id, tenant_scope=ctx.tenant_scope)
    if order is None:
        raise HTTPException(404, "Order not found")
    filters = (
        OrderDocument.order_id == order.id,
        OrderDocument.tenant_id == ctx.tenant_scope.tenant_id,
        OrderDocument.doc_type.in_(B2C_NATIVE_DOCUMENT_TYPES),
        OrderDocument.template_version_id.is_not(None),
    )
    total = int(await session.scalar(select(func.count()).select_from(OrderDocument).where(*filters)) or 0)
    documents = (await session.execute(select(OrderDocument).where(*filters)
        .order_by(OrderDocument.created_at.desc(), OrderDocument.id.desc())
        .offset(data.offset).limit(data.limit))).scalars().all()
    return ConsumerDocumentsListResult(items=[ConsumerDocumentSummary(
        document_id=document.id, order_id=document.order_id, proposal_id=document.proposal_id,
        legal_entity_id=document.legal_entity_id, document_type=document.doc_type, status=document.status,
        issue_date=document.official_date or document.date.date(),
        replaces_document_id=document.replaces_document_id,
        manager_url=_url(document.order_id, document.proposal_id, document.id),
    ) for document in documents], total=total, has_more=data.offset + len(documents) < total)


async def _issuer(session, scope, requested):
    query = (
        select(DocumentLegalEntity)
        .where(
            DocumentLegalEntity.tenant_id == scope.tenant_id,
            DocumentLegalEntity.status == "active",
        )
        .order_by(DocumentLegalEntity.id)
    )
    entities = list((await session.execute(query)).scalars().all())
    if requested is not None:
        issuer = next((item for item in entities if item.id == requested), None)
        if issuer is None:
            raise HTTPException(404, "Active document issuer not found")
        return issuer
    defaults = [item for item in entities if item.is_default]
    if len(defaults) == 1:
        return defaults[0]
    if len(entities) == 1:
        return entities[0]
    choices = ", ".join(f"{item.id}: {item.display_name}" for item in entities) or "none"
    raise HTTPException(
        409, f"Choose an active document issuer (legal_entity_id) in Manager; available: {choices}"
    )


async def _result(session, ctx, document, *, template_storage=None):
    order = await TenantEntityAccessService.get_order(session, document.order_id, tenant_scope=ctx.tenant_scope)
    if order is None:
        raise HTTPException(404, "Order not found")
    snapshot = document.render_snapshot or {}
    meta = snapshot.get("meta") or {}
    version = meta.get("connector_proposal_version")
    if (document.doc_type not in {"contract", "invoice", *B2C_NATIVE_DOCUMENT_TYPES} or not document.proposal_id
            or (version is None and document.doc_type not in B2C_NATIVE_DOCUMENT_TYPES)):
        raise HTTPException(404, "Service-order draft not found")
    await _issuer(session, ctx.tenant_scope, document.legal_entity_id)
    current = await proposal_version(session, document.order_id, document.proposal_id)
    readiness = await check_saved_document_readiness(
        session,
        tenant_scope=ctx.tenant_scope,
        document=document,
        template_storage=template_storage or _storage(),
    )
    inherits_source = document.doc_type in B2C_NATIVE_DOCUMENT_TYPES and document.replaces_document_id is not None
    stale = version != current and not inherits_source
    values = snapshot.get("values") or {}
    parameters = read_draft_parameters(document)
    consumer = parameters.get("consumer_terms")
    artifacts = await ManagedDocumentService.list_artifacts(session, tenant_scope=ctx.tenant_scope, document_id=document.id)
    return ServiceOrderContractResult(
        order_id=document.order_id,
        proposal_id=document.proposal_id,
        document_id=document.id,
        legal_entity_id=document.legal_entity_id,
        document_type=document.doc_type,
        business_role=document.business_role,
        status=document.status,
        proposal_version=version,
        current_proposal_version=current,
        stale=stale,
        customer_ready_and_current=document.status == "draft"
        and not stale
        and readiness.get("can_issue", False),
        readiness=readiness,
        total_byn=str(values.get("totals.amount", "")),
        vat_label=str(values.get("totals.vat_label", "")),
        manager_url=_url(document.order_id, document.proposal_id, document.id),
        payment_terms=values.get("payment.summary") or None,
        business_terms=parameters.get("business_terms") if document.doc_type == "contract" else None,
        payer_name=values.get("customer.full_name") if document.doc_type == "contract" else None,
        funding_label=values.get("contract.funding_source") or None,
        consumer_terms=consumer,
        equipment_id=(consumer or {}).get("equipment_id"),
        document_revision=draft_revision(document, artifacts),
        inherits_source_snapshot=inherits_source,
    )


class ExistingEquipmentContractError(ManagedDocumentConflictError):
    def __init__(self, document, artifacts):
        self.document_id = document.id
        self.legal_entity_id = document.legal_entity_id
        self.document_status = document.status
        self.document_revision = draft_revision(document, artifacts)
        self.manager_url = _url(document.order_id, document.proposal_id, document.id)
        if document.status == "draft":
            self.next_step = "preview_equipment_contract_or_act"
            action = "Покажите его предпросмотр и уточните, какие изменения нужны."
        else:
            self.next_step = "list_contract_amendment_bases"
            action = "Для изменения выберите основание и уточните, нужна ли редакция или допсоглашение."
        super().__init__(f"Для этого варианта уже есть договор №{document.id} ({document.status}). {action}")


async def _check_existing_equipment_contract(session, scope, order_id, proposal_id, issuer_id):
    # The command holds the order lock across this check and creation, including
    # concurrent calls with different idempotency keys.
    existing = await session.scalar(select(OrderDocument).where(
        OrderDocument.tenant_id == scope.tenant_id,
        OrderDocument.order_id == order_id,
        OrderDocument.proposal_id == proposal_id,
        OrderDocument.doc_type == "contract",
        OrderDocument.legal_entity_id == issuer_id,
        OrderDocument.origin.is_distinct_from("external_upload"),
        OrderDocument.status.in_(ACTIVE_REPLACEMENT_STATUSES),
    ).order_by((OrderDocument.status == "draft").desc(), OrderDocument.id.desc()).limit(1))
    if existing is not None:
        artifacts = await ManagedDocumentService.list_artifacts(session, tenant_scope=scope, document_id=existing.id)
        raise ExistingEquipmentContractError(existing, artifacts)


def _equipment_contract_terms(proposal, products, services, terms):
    if proposal.status == "rejected":
        raise ManagedDocumentConflictError("Выберите действующее предложение или восстановите отклонённый вариант")
    if terms.contract_scenario in {"supply", "supply_installation"}:
        if not products or any(line.quantity <= 0 or line.price <= 0 for line in products):
            raise ManagedDocumentConflictError("Для поставки укажите товары с количеством и согласованной ценой")
        if services and terms.contract_scenario != "supply_installation":
            raise ManagedDocumentConflictError("Для отдельной строки монтажа выберите поставку с монтажом")
    elif not any(line.quantity > 0 for line in services):
        raise ManagedDocumentConflictError("Для договора на работы выберите вариант с согласованной строкой работ")
    return domain_terms("business_terms", terms.model_dump(mode="json"))


async def preview_service_order_payments(session, actor, inputs):
    from modules.documents.application.contract_payments import preview_contract_payments

    terms = domain_terms("business_terms", inputs.business_terms.model_dump(mode="json"))
    return await preview_contract_payments(
        session, actor.tenant_scope, inputs.order_id, inputs.proposal_id, terms,
        document_id=inputs.document_id, refresh_proposal=inputs.refresh_proposal,
    )


async def update_service_order_contract(session, actor, inputs):
    scope = actor.tenant_scope
    document = await ManagedDocumentService.get_document(session, tenant_scope=scope, document_id=inputs.document_id)
    meta = (document.render_snapshot or {}).get("meta") or {}
    if document.doc_type != "contract" or not meta.get("connector_proposal_version") or not document.proposal_id:
        raise HTTPException(404, "Service-order contract not found")
    changes = {"business_terms": inputs.business_terms.model_dump(mode="json", exclude_unset=True)}
    if inputs.expected_version is not None:
        changes["expected_proposal_version"] = inputs.expected_version
    updated = await ManagedDocumentDraftMutationService.update(
        session, tenant_scope=scope, document_id=document.id, expected_revision=inputs.expected_document_revision,
        changes=changes,
        commit=False,
    )
    return await _result(session, actor, updated)


async def prepare_service_order_contract(session, ctx, data, *, template_storage=None):
    scope = ctx.tenant_scope
    equipment_terms = data.equipment_contract_terms
    contract_revision = data.document_type == "contract" and data.replaces_document_id is not None
    load_order = (
        OrderProposalCommandService.load_order if equipment_terms is not None or contract_revision
        else OrderProposalCommandService._load_order_for_write
    )
    try:
        order = await load_order(session, data.order_id, tenant_scope=scope)
    except ValueError as exc:
        raise HTTPException(404, "Order not found") from exc
    status = OrderService._status_value(order.status)
    if equipment_terms is not None or contract_revision:
        if data.document_type != "contract" or data.legal_entity_id is None:
            raise ManagedDocumentConflictError(
                "Для договора B2B выберите тип contract и действующее юрлицо (legal_entity_id)"
            )
        if status not in {"negotiation", "execution"}:
            raise ManagedDocumentConflictError(
                "Черновик доступен на стадиях «Переговоры» и «Исполнение». Проверьте состояние выбранного заказа."
            )
    else:
        if status != "negotiation" and data.replaces_document_id is None:
            raise ManagedDocumentConflictError("Document drafts require an order in negotiation")
        if order.workflow_type not in {"repair", "service_work", "maintenance"} and not (
            data.document_type == "b2c_supply_installation_act" and order.workflow_type in {"sales_installation", "sales"}
        ):
            raise HTTPException(409, "Choose a repair, maintenance or service order in Manager")
    customer = (
        await TenantEntityAccessService.get_customer(session, order.customer_id, tenant_scope=scope)
        if order.customer_id
        else None
    )
    party_type = str(getattr(customer.type, "value", customer.type)) if customer else None
    consumer_document = data.document_type in B2C_NATIVE_DOCUMENT_TYPES
    allowed_parties = {"individual"} if consumer_document else {"company", "individual_entrepreneur"}
    if customer is None or customer.is_archived or party_type not in allowed_parties:
        raise HTTPException(
            409,
            "Choose an active customer and a document type matching its party type in Manager",
        )
    proposal = next((p for p in order.proposals if p.id == data.proposal_id and not p.is_archived), None)
    if proposal is None:
        raise HTTPException(404, "Proposal not found")
    terms = None
    if equipment_terms is not None:
        # proposal_version refreshes the parent row; retain the loaded lines under its lock.
        products = [line for line in order.product_links if line.proposal_id == proposal.id]
        services = [line for line in order.service_links if line.proposal_id == proposal.id]
    else:
        if data.replaces_document_id is None and not any(line.proposal_id == proposal.id for line in order.service_links):
            raise ManagedDocumentConflictError("Add at least one service to the selected proposal")
        if data.document_type == "contract" and not contract_revision:
            terms = BusinessDocumentTerms(
                contract_scenario="installation" if order.workflow_type == "service_work" else order.workflow_type,
                payment_schedule=(PaymentScheduleItem(
                    share_percent=Decimal("100"), due_event="before_work", due_day_kind="banking",
                ),),
            )
    version = await proposal_version(session, order.id, proposal.id)
    # The lifecycle validates the reviewed payment preview for new B2B drafts
    # and revisions. Category previews also bind the product classifications.
    if equipment_terms is None and not contract_revision and version != data.expected_version:
        raise ManagedDocumentConflictError(
            "Proposal changed; read its current version before preparing the draft"
        )
    source = None
    if data.replaces_document_id is not None and equipment_terms is None:
        source = await ManagedDocumentService.get_document(session, tenant_scope=scope, document_id=data.replaces_document_id)
        artifacts = await ManagedDocumentService.list_artifacts(session, tenant_scope=scope, document_id=source.id)
        if draft_revision(source, artifacts) != data.expected_document_revision:
            raise ManagedDocumentConflictError("Source document changed; read its current revision")
    issuer = await _issuer(session, scope, data.legal_entity_id)
    if contract_revision and source is not None:
        if proposal.status == "rejected":
            raise ManagedDocumentConflictError("Для редакции выберите действующее предложение")
        source_meta = (source.render_snapshot or {}).get("meta") or {}
        if (source.doc_type != "contract" or source.order_id != order.id or source.proposal_id != proposal.id
                or source.legal_entity_id != issuer.id or source_meta.get("customer_id") != order.customer_id
                or not source_meta.get("connector_proposal_version")):
            raise ManagedDocumentConflictError(
                "Для редакции выберите исходный договор MCP того же заказа, варианта, заказчика и юрлица"
            )
        terms = domain_terms("business_terms", read_draft_parameters(source)["business_terms"])
    if equipment_terms is not None:
        await _check_existing_equipment_contract(session, scope, order.id, proposal.id, issuer.id)
        if data.replaces_document_id is not None or data.expected_document_revision is not None:
            raise ManagedDocumentConflictError(
                "Это создание нового договора. Найдите исходный договор через list_order_documents, "
                "уточните редакцию или выберите основание для допсоглашения."
            )
        terms = _equipment_contract_terms(proposal, products, services, equipment_terms)
    selection = DocumentContextSelection(
        order_id=order.id,
        proposal_id=proposal.id,
        legal_entity_id=issuer.id,
        document_type=data.document_type,
        issue_date=data.issue_date,
        business_terms=terms,
        business_role=data.business_role,
        scope_product_line_ids=() if data.document_type in {"b2c_customer_equipment_installation_act", "b2c_maintenance_repair_act"} else None,
        consumer_terms=(ConsumerDocumentTerms(**data.consumer_terms.model_dump()) if data.consumer_terms is not None else None),
        consumer_terms_fields=(frozenset(data.consumer_terms.model_fields_set) if data.consumer_terms is not None else None),
    )
    storage = template_storage or _storage()
    try:
        document = await ManagedDocumentService.create_draft(
            session,
            tenant_scope=scope,
            selection=selection,
            template_id=data.template_id,
            template_storage=storage,
            commit=False,
            replaces_document_id=data.replaces_document_id,
            expected_document_revision=data.expected_document_revision if contract_revision else None,
            expected_proposal_version=data.expected_version if equipment_terms is not None or contract_revision else None,
        )
    except ManagedDocumentNotFoundError as exc:
        raise HTTPException(
            409, f"{exc}. Выберите подходящий активный шаблон DOCX в настройках документов Manager."
        ) from exc
    snapshot = dict(document.render_snapshot)
    meta = dict(snapshot.get("meta") or {})
    if source and not contract_revision:
        version = (source.render_snapshot or {}).get("meta", {}).get("connector_proposal_version") or version
    meta["connector_proposal_version"] = version
    snapshot["meta"] = meta
    document.render_snapshot = snapshot
    session.add(document)
    await session.flush()
    return await _result(session, ctx, document, template_storage=storage)


async def get_service_order_contract(session, ctx, data, *, template_storage=None):
    document = await ManagedDocumentService.get_document(
        session, tenant_scope=ctx.tenant_scope, document_id=data.document_id
    )
    return await _result(session, ctx, document, template_storage=template_storage)
