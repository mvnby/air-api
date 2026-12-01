"""Commercial line reconciliation for Manager order updates."""

from collections import Counter
from dataclasses import dataclass

from sqlalchemy import delete
from sqlmodel import select

from models import OrderMultiSplitConfiguration, OrderServiceLink, Product, Service
from services.installation_estimate_confirmation_service import InstallationEstimateConfirmationService
from services.order_product_line_service import OrderProductLineService
from services.order_proposal_lifecycle import (
    PROPOSAL_STATUS_APPROVED,
    PROPOSAL_STATUS_SENT,
    normalize_proposal_status,
)
from services.order_service import OrderService
from services.order_service_description import service_line_description
from services.installation_estimate_projection import frozen_installation_presentations
from services.service_catalog_scope import service_catalog_scope_clause
from services.service_estimate_money import exact_money, writable_service_money
from services.order_update.context import OrderUpdateContext


@dataclass(frozen=True)
class CommercialLinePatch:
    """Keep rows omitted from a targeted commercial update."""

    remove_product_ids: frozenset[int]
    remove_service_ids: frozenset[int]


async def apply_commercial_lines(
    context: OrderUpdateContext, *, reconcile_unchanged_payments: bool = True,
    patch: CommercialLinePatch | None = None,
) -> None:
    if "products" not in context.fields_set and "services" not in context.fields_set:
        if context.currency_fields_changed:
            await context.session.flush()
            await OrderService._refresh_order_financials(
                context.session,
                context.order,
            )
        elif reconcile_unchanged_payments:
            OrderService._apply_payment_state(context.order)
        return

    await context.session.refresh(
        context.order,
        attribute_names=[
            "proposals",
            "product_links",
            "service_links",
            "payments",
            "installers",
        ],
    )
    if patch is None:
        selected = await OrderService.ensure_default_proposal(context.session, context.order)
        target_proposal_id = _resolve_target_proposal_id(context, selected.id)
    else:
        target_proposal_id = context.payload.line_proposal_id
    target_proposal = next(
        (
            proposal
            for proposal in context.order.proposals
            if proposal.id == target_proposal_id and not proposal.is_archived
        ),
        None,
    )
    if not target_proposal:
        raise ValueError("Proposal not found")
    from services.maintenance_commercial_guard import guard_lines
    await guard_lines(context.session, context.order_id, target_proposal_id)
    if normalize_proposal_status(target_proposal.status) in {
        PROPOSAL_STATUS_SENT,
        PROPOSAL_STATUS_APPROVED,
    }:
        raise ValueError(
            "Sent or accepted proposal cannot be edited. "
            "Return it to draft or create a copy"
        )

    replaces_products = "products" in context.fields_set and context.payload.products is not None
    replaces_services = "services" in context.fields_set and context.payload.services is not None
    if replaces_products:
        configuration = (await context.session.execute(
            select(OrderMultiSplitConfiguration).where(OrderMultiSplitConfiguration.proposal_id == target_proposal_id)
        )).scalar_one_or_none()
        if configuration:
            saved_components = Counter({
                int(item["product_id"]): int(item["quantity"])
                for item in configuration.component_snapshot
            })
            submitted_components = Counter()
            for line in context.payload.products:
                submitted_components[int(line.product_id or 0)] += int(line.quantity)
            if patch is not None:
                amended_ids = {line.link_id for line in context.payload.products}
                for link in context.order.product_links:
                    if (
                        link.proposal_id == target_proposal_id
                        and link.id not in amended_ids
                        and link.id not in patch.remove_product_ids
                    ):
                        submitted_components[int(link.product_id or 0)] += link.quantity
            if submitted_components != saved_components:
                raise ValueError("Состав мультисплита сохранён как единое решение. Создайте новый вариант конфигурации.")
        await _replace_product_lines(
            context, target_proposal_id,
            remove_link_ids=patch.remove_product_ids if patch else None,
        )
    if replaces_services:
        await _replace_service_lines(
            context, target_proposal_id,
            remove_link_ids=patch.remove_service_ids if patch else None,
        )

    await context.session.flush()
    await InstallationEstimateConfirmationService.validate_attached_claims(
        context.session, context.order_id, target_proposal_id,
    )
    if patch is None:
        await OrderService._refresh_order_financials(context.session, context.order)
    else:
        await OrderService._refresh_order_financials(
            context.session, context.order, reconcile_payment_state=False,
        )


def _resolve_target_proposal_id(
    context: OrderUpdateContext,
    default_proposal_id: int,
) -> int:
    payload_proposal_ids = {
        int(line.proposal_id)
        for line in list(context.payload.products or [])
        + list(context.payload.services or [])
        if getattr(line, "proposal_id", None)
    }
    if len(payload_proposal_ids) > 1:
        raise ValueError("Only one proposal can be updated at a time")

    explicit_proposal_id = getattr(context.payload, "line_proposal_id", None)
    if explicit_proposal_id is not None:
        explicit_proposal_id = int(explicit_proposal_id)
        if payload_proposal_ids and payload_proposal_ids != {explicit_proposal_id}:
            raise ValueError("Line proposal scope must match every line proposal_id")
        return explicit_proposal_id

    return next(iter(payload_proposal_ids), None) or int(default_proposal_id)


async def _replace_product_lines(
    context: OrderUpdateContext,
    proposal_id: int,
    *,
    remove_link_ids: frozenset[int] | None = None,
) -> None:
    product_lines = list(context.payload.products)
    for line in product_lines:
        if line.quantity <= 0:
            raise ValueError("Product quantity must be > 0")
        if line.price < 0:
            raise ValueError("Product price cannot be negative")
        if line.cost is not None and line.cost < 0:
            raise ValueError("Product cost cannot be negative")

    for line in product_lines:
        if line.product_id is None and not str(line.title or "").strip():
            raise ValueError("Для ручного товара укажите название")
    product_ids = {int(line.product_id) for line in product_lines if line.product_id is not None}
    if product_ids:
        result = await context.session.execute(
            select(Product.id).where(Product.id.in_(product_ids))
        )
        existing_product_ids = {int(product_id) for product_id in result.scalars()}
        missing_product_ids = sorted(product_ids - existing_product_ids)
        if missing_product_ids:
            raise ValueError(f"Product not found: {missing_product_ids[0]}")

    cost_defaults = await OrderService._build_product_line_cost_defaults(
        context.session,
        product_lines,
    )
    values = []
    for line in product_lines:
        value = {
            "link_id": line.link_id,
            "product_id": line.product_id,
            "title": str(line.title or "").strip() if line.product_id is None else None,
            "quantity": line.quantity,
            "price": line.price,
            "cost": (
                line.cost
                if line.cost is not None
                else cost_defaults.get(int(line.product_id or 0), 0)
            ),
        }
        if remove_link_ids is None:
            logistics_components = OrderService._serialize_order_logistics_components(
                line.logistics_components
            )
            await OrderService._backfill_product_logistics_template(
                context.session, line.product_id, logistics_components,
            )
            value["logistics_components"] = logistics_components
        fields_set = getattr(line, "model_fields_set", None)
        if fields_set is None:
            fields_set = getattr(line, "__fields_set__", set())
        if "client_description" in fields_set:
            value["client_description"] = line.client_description
        values.append(value)
    await OrderProductLineService.reconcile(
        context.session,
        order_id=context.order_id,
        proposal_id=proposal_id,
        lines=values,
        remove_link_ids=remove_link_ids,
    )


async def _replace_service_lines(
    context: OrderUpdateContext,
    proposal_id: int,
    *,
    remove_link_ids: frozenset[int] | None = None,
) -> None:
    service_lines = list(context.payload.services)
    for line in service_lines:
        if line.quantity <= 0:
            raise ValueError("Service quantity must be > 0")
        if line.price < 0:
            raise ValueError("Service price cannot be negative")
        if line.cost is not None and line.cost < 0:
            raise ValueError("Service cost cannot be negative")
        if not line.title and (remove_link_ids is None or line.link_id is None):
            raise ValueError("Service title is required")
        writable_service_money(line.price)
        if line.cost is not None:
            writable_service_money(line.cost)

    service_ids = {
        int(line.service_id)
        for line in service_lines
        if line.service_id is not None
    }
    if service_ids:
        result = await context.session.execute(
            select(Service.id).where(
                Service.id.in_(service_ids),
                service_catalog_scope_clause(Service, context.tenant_scope),
            )
        )
        existing_service_ids = {int(service_id) for service_id in result.scalars()}
        missing_service_ids = sorted(service_ids - existing_service_ids)
        if missing_service_ids:
            raise ValueError(f"Service not found: {missing_service_ids[0]}")

    cost_defaults = await OrderService._build_service_line_cost_defaults(
        context.session,
        service_lines,
        tenant_scope=context.tenant_scope,
    )
    existing = list((await context.session.execute(select(OrderServiceLink).where(
        OrderServiceLink.order_id == context.order_id,
        OrderServiceLink.proposal_id == proposal_id,
    ))).scalars())
    by_id = {int(link.id): link for link in existing}
    incoming_ids = [int(line.link_id) for line in service_lines if line.link_id is not None]
    if len(incoming_ids) != len(set(incoming_ids)) or any(link_id not in by_id for link_id in incoming_ids):
        raise ValueError("Service line does not belong to the target proposal")
    incoming_by_id = {int(line.link_id): line for line in service_lines if line.link_id is not None}
    if remove_link_ids is None:
        removed = set(by_id) - set(incoming_by_id)
    else:
        removed = set(remove_link_ids)
        if not removed <= set(by_id) or removed & set(incoming_by_id):
            raise ValueError("Invalid service lines to remove from the selected proposal")
    attached = [link for link in existing if link.installation_estimate_revision_id is not None]
    presentations = await frozen_installation_presentations(context.session, attached)
    detached_revisions = set()
    for link in existing:
        if link.installation_estimate_revision_id is None:
            continue
        incoming = incoming_by_id.get(int(link.id))
        if incoming is None and link.id not in removed:
            continue
        description_changed = incoming is not None and "description" in incoming.model_fields_set and \
            incoming.description != service_line_description(link, presentations.get(link.id))
        if incoming is None or incoming.service_id != link.service_id or incoming.title != link.title \
           or incoming.quantity != link.quantity or exact_money(incoming.price) != exact_money(link.price) \
           or exact_money(incoming.cost if incoming.cost is not None else link.cost) != exact_money(link.cost) \
           or description_changed or ("unit" in incoming.model_fields_set and incoming.unit != link.unit):
            detached_revisions.add(link.installation_estimate_revision_id)
    for link in attached:
        if link.installation_estimate_revision_id not in detached_revisions:
            continue
        link.description = service_line_description(link, presentations.get(link.id))
        link.installation_estimate_revision_id = None
        link.installation_line_index = None
        link.installation_projection_mode = None
        context.session.add(link)
    if removed:
        await context.session.execute(delete(OrderServiceLink).where(OrderServiceLink.id.in_(removed)))
    for line in service_lines:
        if line.link_id is not None and by_id[int(line.link_id)].installation_estimate_revision_id is not None:
            continue
        link = by_id[int(line.link_id)] if line.link_id is not None else OrderServiceLink(
            order_id=context.order_id, proposal_id=proposal_id,
        )
        link.service_id = line.service_id
        link.title = line.title
        if "description" in line.model_fields_set:
            link.description = line.description
        if "unit" in line.model_fields_set:
            link.unit = line.unit
        link.quantity = line.quantity
        link.price = writable_service_money(line.price)
        link.cost = (
            writable_service_money(line.cost)
            if line.cost is not None
            else cost_defaults.get(int(line.service_id), 0)
            if line.service_id is not None
            else 0
        )
        context.session.add(link)
