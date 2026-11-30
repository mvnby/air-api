"""Explicitly rebind a scoped order or incoming request to a verified customer."""

from sqlalchemy import or_
from sqlmodel import select

from core.config import settings
from models import CustomerEquipment, EquipmentOrderLink, InboxTriageState, OrderStatus
from modules.documents.application.errors import ManagedDocumentConflictError
from modules.documents.application.lifecycle_service import ManagedDocumentService
from schemas_connector_customer_change import CustomerChangeResult
from schemas_manager_orders import ManagerOrderUpdatePayload
from services.authenticated_command_service import AuthenticatedCommandService
from services.inbox_eligibility import require_unarchived_inbox
from services.order_update.command import OrderUpdateCommandService
from services.public_write_idempotency_service import PublicWriteCommandResponse
from services.tenant_entity_access_service import TenantEntityAccessService as Access


def _require_expected(inputs, previous_customer, version):
    if previous_customer != inputs.expected_customer_id or version != inputs.expected_version:
        raise ManagedDocumentConflictError("Клиент или версия изменились. Откройте актуальную карточку")


async def _change_order(session, scope, inputs, customer):
    order = await Access.get_order(session, inputs.order_id, tenant_scope=scope, for_update=True, populate_existing=True)
    if order is None:
        raise LookupError("Order not found")
    _require_expected(inputs, order.customer_id, order.workflow_revision)
    if order.status == OrderStatus.CLOSED or order.linked_order_id is not None:
        raise ManagedDocumentConflictError("Выберите действующий заказ или связанную с входящей карточку")
    if order.status == OrderStatus.NEW_LEAD:
        await require_unarchived_inbox(session, "order", order.id)
    if order.customer_id != customer.id:
        equipment = await session.scalar(select(CustomerEquipment.id).outerjoin(
            EquipmentOrderLink, EquipmentOrderLink.equipment_id == CustomerEquipment.id,
        ).where(or_(CustomerEquipment.source_order_id == order.id, EquipmentOrderLink.order_id == order.id),
            CustomerEquipment.customer_id != customer.id).limit(1))
        if equipment is not None:
            raise ManagedDocumentConflictError("У заказа есть оборудование прежнего клиента. Проверьте его привязку в Manager")
        previous = await Access.get_customer(session, order.customer_id, tenant_scope=scope) if order.customer_id else None
        if previous is not None and not (order.technical_meta or {}).get("original_request_contact"):
            order.technical_meta = {**(order.technical_meta or {}), "original_request_contact": {
                "name": previous.name, "phone": previous.phone, "email": previous.email,
            }}
        try:
            await OrderUpdateCommandService.update_order_for_manager(session, order.id,
                ManagerOrderUpdatePayload(customer_id=customer.id), tenant_scope=scope,
                repair_legacy_state=False, reconcile_unchanged_payments=False)
        except ValueError as exc:
            raise ManagedDocumentConflictError(str(exc)) from exc
    documents = await ManagedDocumentService.list_for_order(session, tenant_scope=scope, order_id=order.id)
    stale = [document.id for document in documents if document.status == "draft" and document.render_snapshot
        and document.render_snapshot.get("meta", {}).get("customer_id") != customer.id]
    return CustomerChangeResult(order_id=order.id, customer_id=customer.id, customer_name=customer.name,
        version=order.workflow_revision, stale_draft_ids=stale,
        manager_url=f"{settings.MANAGER_BASE_URL.rstrip('/')}/orders/{order.id}")


async def _change_incoming(session, scope, inputs, customer):
    lead = await Access.get_lead(session, inputs.lead_id, tenant_scope=scope, for_update=True, populate_existing=True)
    if lead is None or not lead.intake_meta:
        raise LookupError("Incoming request not found")
    previous = lead.intake_meta.get("customer_id")
    _require_expected(inputs, previous, lead.version)
    state = await session.get(InboxTriageState, ("lead", lead.id), populate_existing=True)
    if lead.converted_order_id or lead.archived_at or lead.status not in {"new", "contacted"} or (state and state.archived_at):
        raise ManagedDocumentConflictError("Откройте действующую входящую или смените клиента в её заказе")
    if previous != customer.id:
        lead.intake_meta = {**lead.intake_meta, "customer_id": customer.id}
        lead.version += 1
        session.add(lead)
    from services.incoming_command_service import IncomingCommandService
    return CustomerChangeResult(lead_id=lead.id, customer_id=customer.id, customer_name=customer.name,
        version=lead.version, manager_url=IncomingCommandService._response(lead).manager_url)


async def execute_customer_change(session, actor, name, inputs):
    scope = actor.tenant_scope
    is_order = name == "change_order_customer"

    async def operation():
        customer = await Access.get_customer(session, inputs.customer_id, tenant_scope=scope)
        if customer is None or customer.is_archived:
            raise LookupError("Active customer not found")
        result = await (_change_order if is_order else _change_incoming)(session, scope, inputs, customer)
        return PublicWriteCommandResponse(result, resource_type="order" if is_order else "lead",
            resource_id=result.order_id or result.lead_id)

    outcome = await AuthenticatedCommandService.execute(session, actor=actor, command_name=name,
        idempotency_key=inputs.idempotency_key, payload=inputs.model_dump(mode="json", exclude={"idempotency_key"}),
        response_model=CustomerChangeResult, operation=operation)
    return {"result": outcome.value, "replayed": outcome.replayed}
