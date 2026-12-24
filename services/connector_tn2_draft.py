"""Explicit single-product TN-2 drafts for sales with installation included."""

from datetime import date
from decimal import Decimal

from fastapi import HTTPException
from pydantic import BaseModel, PositiveInt, model_validator
from sqlmodel import select

from models import OrderDocument

from modules.documents.application import (
    DocumentContextBuilder, DocumentContextSelection, ManagedDocumentConflictError,
    ManagedDocumentNotFoundError, ManagedDocumentService,
)
from modules.documents.application.draft_parameters import draft_revision
from modules.documents.application.open_contract_basis import resolve_native_basis
from modules.documents.domain.transport_terms import TN2Sender, TN2VatRate, TransportTerms
from modules.documents.domain.waybill_composition import Revision, WaybillComposition, WaybillLineSelection
from schemas_connector_mcp import ConnectorWriteResult, WriteInput
from services.authenticated_command_service import AuthenticatedCommandService
from services.connector_auth_policy import TN2_DRAFT_SCOPE
from services.connector_service_order_document import _issuer, _storage, _url
from services.order_proposal_command_service import OrderProposalCommandService
from services.order_proposal_version import proposal_version, proposals_version
from services.public_write_idempotency_service import PublicWriteCommandResponse


class ExistingTN2DraftError(ManagedDocumentConflictError):
    def __init__(self, document, artifacts):
        super().__init__("По этому варианту и основанию уже есть черновик ТН-2. Проверьте его текущую редакцию.")
        self.details = {
            "document_id": document.id, "order_id": document.order_id,
            "proposal_id": document.proposal_id, "document_status": document.status,
            "document_revision": draft_revision(document, artifacts),
            "manager_url": _url(document.order_id, document.proposal_id, document.id),
            "next_step": "preview_order_tn2_draft",
        }


class TN2DraftInput(WriteInput):
    order_id: PositiveInt
    proposal_id: PositiveInt
    legal_entity_id: PositiveInt
    base_document_id: PositiveInt | None = None
    base_customer_contract_id: PositiveInt | None = None
    template_id: PositiveInt | None = None
    issue_date: date
    tn2_sender: TN2Sender | None = None
    tn2_vat_rate: TN2VatRate | None = None
    order_product_line_id: PositiveInt | None = None
    line_selection: WaybillLineSelection | None = None
    source_revision: Revision
    expected_proposals_version: Revision
    expected_proposal_version: Revision

    @model_validator(mode="after")
    def validate_selection(self):
        if (self.base_document_id is None) == (self.base_customer_contract_id is None):
            raise ValueError("Выберите один договор заказа или один открытый договор клиента")
        if self.line_selection is None and self.order_product_line_id is None:
            raise ValueError("Выберите товарную строку и подтвердите её состав для ТН-2")
        if (self.line_selection is not None and self.order_product_line_id is not None
                and self.line_selection.order_product_line_id != self.order_product_line_id):
            raise ValueError("Укажите одну и ту же товарную строку для состава и варианта")
        return self


class TN2DraftReference(BaseModel):
    document_id: int


class TN2DraftResult(TN2DraftReference):
    order_id: int
    proposal_id: int
    legal_entity_id: int
    status: str
    manager_url: str
    document_revision: Revision


TN2_DRAFT_TOOL = (
    "prepare_order_tn2_draft",
    "Create one new TN-2 goods waybill draft for the explicitly chosen sale with installation included "
    "in the price of one product line, without a separate service. Read get_order_proposals "
    "and get_order_waybill_composition first. Choose a valid open customer contract or an issued, sent or signed contract for this "
    "variant, issuer and current customer. Verify legacy contracts without a saved customer ID in Manager. "
    "line_selection.components=null uses the catalog whole product title; "
    "set whole_country only for a confirmed origin. Supply one component with quantity_per_parent=1 and full unit_price "
    "for a whole set with a different supplier name or unit. Supply multiple components for a confirmed split. "
    "Each component specifies shipment title, unit, quantity_per_parent and agreed selling unit_price. "
    "The per-product sum must match the proposal exactly. Confirm actual names and any country of origin; "
    "leave an unknown country blank. Never infer a split, country or price ratio from the catalog. "
    "If components_from_order=true, confirm the saved components or select the catalog whole with components=null. "
    "For an individual entrepreneur, both sender rows default to personal release. "
    "Override via tn2_sender with matching legal_entity_id and personally, using empty strings to clear fields. "
    "For a VAT payer on the calibrated form supply confirmed tn2_vat_rate as percent included in prices. "
    "Retry the same key and inputs after timeout.",
    TN2DraftInput, ConnectorWriteResult[TN2DraftResult], TN2_DRAFT_SCOPE,
)


async def execute_tn2_draft(session, actor, inputs):
    scope = actor.tenant_scope

    async def create():
        try:
            order = await OrderProposalCommandService.load_order(session, inputs.order_id, tenant_scope=scope)
        except ValueError as exc:
            raise HTTPException(404, "Заказ не найден") from exc
        if order.status not in {"negotiation", "execution"}:
            raise ManagedDocumentConflictError("Для черновика ТН-2 нужен открытый заказ в переговорах или исполнении")
        proposal = next((p for p in order.proposals if p.id == inputs.proposal_id and not p.is_archived and p.status != "rejected"), None)
        if proposal is None:
            raise HTTPException(404, "Вариант не найден")
        if proposals_version(order) != inputs.expected_proposals_version or (
            await proposal_version(session, order.id, proposal.id) != inputs.expected_proposal_version
        ):
            raise ManagedDocumentConflictError("Обновите выбранный вариант через get_order_proposals")
        source = await DocumentContextBuilder.waybill_source(
            session, tenant_scope=scope, order_id=order.id, proposal_id=proposal.id,
        )
        if source.source_revision != inputs.source_revision:
            raise ManagedDocumentConflictError("Обновите состав через get_order_waybill_composition")
        _, _, services = DocumentContextBuilder._select_proposal_lines(order, proposal.id)
        line_selection = inputs.line_selection or WaybillLineSelection(order_product_line_id=inputs.order_product_line_id)
        if line_selection.components is None and line_selection.whole_country is None:
            # A catalog country is not a confirmed shipment origin.
            line_selection = line_selection.model_copy(update={"whole_country": ""})
        if services or [line.order_product_line_id for line in source.lines] != [line_selection.order_product_line_id]:
            raise ManagedDocumentConflictError("Выберите вариант с одним товаром и монтажом в его цене")
        if source.lines[0].components_from_order and "components" not in line_selection.model_fields_set:
            raise ManagedDocumentConflictError(
                "В заказе сохранён отгрузочный состав. Прочитайте get_order_waybill_composition и передайте "
                "сохранённые строки в line_selection.components, либо явно выберите товар целиком "
                "под каталожным названием через line_selection с components=null."
            )
        if Decimal(source.lines[0].unit_price) <= 0:
            raise ManagedDocumentConflictError("Укажите согласованную цену товара в выбранном варианте")
        await _issuer(session, scope, inputs.legal_entity_id)
        if inputs.base_document_id:
            basis = await ManagedDocumentService.get_document(session, tenant_scope=scope, document_id=inputs.base_document_id)
            if (basis.order_id, basis.proposal_id, basis.legal_entity_id) != (order.id, proposal.id, inputs.legal_entity_id):
                raise ManagedDocumentConflictError("Выберите основание из того же заказа, варианта и юридического лица")
            if basis.status not in {"issued", "sent", "signed"} or basis.doc_type != "contract":
                raise ManagedDocumentConflictError("Выберите действующий договор поставки из документов заказа")
        base_doc, base_contract = await resolve_native_basis(
            session, order=order, issuer_id=inputs.legal_entity_id, document_type="tn2", issue_date=inputs.issue_date,
            base_document_id=inputs.base_document_id, base_customer_contract_id=inputs.base_customer_contract_id, lock=True,
        )
        # Register entries already verify their customer in resolve_native_basis.
        # A standalone contract may predate a customer change on the same order.
        if base_doc is not None:
            snapshot = base_doc.render_snapshot
            meta = snapshot.get("meta") if isinstance(snapshot, dict) else None
            customer_id = meta.get("customer_id") if isinstance(meta, dict) else None
            if type(customer_id) is not int or customer_id <= 0 or customer_id != order.customer_id:
                raise ManagedDocumentConflictError(
                    "Не удалось подтвердить, что договор оформлен на текущего клиента. "
                    "Сверьте основание ТН-2 в Manager."
                )
        existing = await session.scalar(select(OrderDocument).where(
            OrderDocument.tenant_id == scope.tenant_id, OrderDocument.order_id == order.id,
            OrderDocument.proposal_id == proposal.id, OrderDocument.legal_entity_id == inputs.legal_entity_id,
            OrderDocument.doc_type == "tn2", OrderDocument.status == "draft",
            OrderDocument.base_document_id == (base_doc.id if base_doc else None),
            OrderDocument.base_customer_contract_id == (base_contract.id if base_contract else None),
        ).order_by(OrderDocument.id.desc()).limit(1))
        if existing is not None:
            artifacts = await ManagedDocumentService.list_artifacts(session, tenant_scope=scope, document_id=existing.id)
            raise ExistingTN2DraftError(existing, artifacts)
        selection = DocumentContextSelection(
            order_id=order.id, proposal_id=proposal.id, legal_entity_id=inputs.legal_entity_id,
            document_type="tn2", issue_date=inputs.issue_date, base_document_id=inputs.base_document_id,
            base_customer_contract_id=inputs.base_customer_contract_id,
            transport_terms=TransportTerms(tn2_sender=inputs.tn2_sender, tn2_vat_rate=inputs.tn2_vat_rate),
            waybill_composition=WaybillComposition(
                source_revision=inputs.source_revision,
                lines=[line_selection],
            ),
        )
        try:
            document = await ManagedDocumentService.create_draft(
                session, tenant_scope=scope, selection=selection, template_storage=_storage(), commit=False,
                template_id=inputs.template_id, expected_proposal_version=inputs.expected_proposal_version,
            )
        except ManagedDocumentNotFoundError as exc:
            raise ManagedDocumentConflictError(f"{exc}. Проверьте активный шаблон ТН-2 выбранного юрлица.") from exc
        return PublicWriteCommandResponse(
            TN2DraftReference(document_id=document.id), resource_type="order_document", resource_id=document.id,
        )

    payload = inputs.model_dump(mode="json", exclude={"idempotency_key"})
    # Preserve the fingerprints of receipts written before these optional fields existed.
    for field in ("line_selection", "tn2_sender", "tn2_vat_rate"):
        if payload[field] is None:
            payload.pop(field)
    outcome = await AuthenticatedCommandService.execute(
        session, actor=actor, command_name=TN2_DRAFT_TOOL[0], idempotency_key=inputs.idempotency_key,
        payload=payload, response_model=TN2DraftReference,
        operation=create,
    )
    document = await ManagedDocumentService.get_document(session, tenant_scope=scope, document_id=outcome.value.document_id)
    artifacts = await ManagedDocumentService.list_artifacts(session, tenant_scope=scope, document_id=document.id)
    return {"replayed": outcome.replayed, "result": TN2DraftResult(
        document_id=document.id, order_id=document.order_id, proposal_id=document.proposal_id,
        legal_entity_id=document.legal_entity_id, status=document.status, document_revision=draft_revision(document, artifacts),
        manager_url=_url(document.order_id, document.proposal_id, document.id),
    )}
