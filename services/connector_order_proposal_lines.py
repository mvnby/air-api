"""Plan precise line changes and turn them into the shared commercial patch."""

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal

from fastapi import HTTPException
from sqlmodel import select

from models import Order, OrderProductLink, OrderServiceLink, Service, Storefront
from schemas_connector_order_proposals import (
    LineDelete,
    ProductLineAdd,
    ProductLineUpdate,
    ProposalLineDiff,
    ProposalLinePreview,
    ProposalLineSnapshot,
)
from schemas_manager_orders import (
    ManagerOrderProductLinePayload,
    ManagerOrderServiceLinePayload,
    ManagerOrderUpdatePayload,
)
from services.installation_estimate_projection import frozen_installation_presentations
from services.order_product_description import normalize_client_description
from services.order_product_line_service import OrderProductLineService
from services.order_service_description import service_line_description
from services.order_update.commercial_lines import CommercialLinePatch
from services.public_catalog_visibility_service import PublicCatalogVisibilityService
from services.service_catalog_scope import service_catalog_scope_clause
from services.service_estimate_money import decimal_value, money, writable_service_money


class _ServicePatchLine(ManagerOrderServiceLinePayload):
    # Historical catalog-backed rows can use the catalog title without storing it.
    title: str | None


@dataclass(frozen=True)
class ProposalLineEditPlan:
    preview: ProposalLinePreview
    payload: ManagerOrderUpdatePayload
    patch: CommercialLinePatch
    needs_preview_confirmation: bool


def _snapshot(*, price, quantity, **values):
    return ProposalLineSnapshot(
        price_byn=decimal_value(price), line_total_byn=money(price) * quantity,
        quantity=quantity, **values,
    )


def _product_snapshot(line: OrderProductLink):
    return _snapshot(
        id=line.id, product_id=line.product_id,
        title=line.title_snapshot or (line.product.title if line.product else "Товар"),
        description=line.client_description, unit="шт.", quantity=line.quantity,
        price=line.price, installation_included=line.is_installation_included,
    )


def _service_snapshot(line: OrderServiceLink, presentation=None):
    return _snapshot(
        id=line.id, service_id=line.service_id,
        title=line.title or (line.service.title if line.service else "Услуга"),
        description=service_line_description(line, presentation), unit=line.unit or "шт.",
        quantity=line.quantity, price=line.price,
        installation_estimate_revision_id=line.installation_estimate_revision_id,
    )


async def proposal_line_snapshots(session, order: Order, proposal_id: int):
    services = sorted(
        (line for line in order.service_links if line.proposal_id == proposal_id), key=lambda line: line.id,
    )
    products = sorted(
        (line for line in order.product_links if line.proposal_id == proposal_id), key=lambda line: line.id,
    )
    presentations = await frozen_installation_presentations(session, services)
    return (
        [_product_snapshot(line) for line in products],
        [_service_snapshot(line, presentations.get(line.id)) for line in services],
    )


def proposal_total(order: Order, proposal_id: int) -> Decimal:
    return sum(
        (money(line.price) * line.quantity for line in [*order.product_links, *order.service_links]
         if line.proposal_id == proposal_id),
        Decimal("0.00"),
    )


async def _visible_product(session, scope, product_id):
    projection = await PublicCatalogVisibilityService.get_visible_product_by_id(
        session, tenant_scope=scope, product_id=product_id,
    )
    if projection is None:
        raise HTTPException(404, "Товар недоступен в каталоге этой витрины")
    return projection


async def _catalog_price(session, scope, product_id, projection):
    if product_id is None:
        raise ValueError("Для ручного товара укажите согласованную цену")
    projection = projection or await _visible_product(session, scope, product_id)
    currency = await session.scalar(select(Storefront.currency).where(
        Storefront.id == scope.storefront_id,
        Storefront.tenant_id == scope.tenant_id,
        Storefront.status == "active",
    ))
    if currency != "BYN" or not projection.price:
        raise ValueError("Нет действующей цены в BYN для этой позиции. Укажите согласованную цену.")
    canonical = await PublicCatalogVisibilityService.is_canonical_scope(session, scope)
    return projection.price, "shared_product" if canonical else "tenant_offer"


async def _product_change(session, scope, change, existing, proposal_id):
    adding = isinstance(change, ProductLineAdd)
    ids = {
        "link_id": existing.id if existing is not None else None,
        "proposal_id": proposal_id,
        "product_id": change.product_id if adding else existing.product_id,
    }
    product_id = ids["product_id"]
    projection = await _visible_product(session, scope, product_id) if adding and product_id else None
    price = change.price
    source = "negotiated" if price is not None else None
    if change.use_catalog_price:
        price, source = await _catalog_price(session, scope, product_id, projection)
    title = change.title
    if title is not None and product_id is not None:
        raise ValueError("Менять название можно у ручного товара. Для каталожного используйте описание.")
    description_supplied = "description" in change.model_fields_set
    if existing is not None:
        title = title or (existing.title_snapshot if product_id is None else None)
    payload = ManagerOrderProductLinePayload(
        **ids, title=title,
        quantity=change.quantity if change.quantity is not None else existing.quantity,
        price=price if price is not None else existing.price,
        cost=existing.cost if existing is not None else None,
    )
    if description_supplied:
        payload.client_description = normalize_client_description(change.description)
    shown_title = title or (
        _product_snapshot(existing).title if existing is not None else projection.product.title
    )
    shown_description = (
        payload.client_description if description_supplied or existing is None
        else existing.client_description
    )
    snapshot = _snapshot(
        id=payload.link_id, product_id=product_id, title=shown_title, description=shown_description,
        unit="шт.", quantity=payload.quantity, price=payload.price,
        installation_included=existing.is_installation_included if existing is not None else False,
    )
    return payload, snapshot, source


async def _service_change(session, scope, change, existing, proposal_id):
    adding = existing is None
    service_id = change.service_id if adding else existing.service_id
    if adding and service_id is not None:
        active_service = await session.scalar(select(Service.id).where(
            Service.id == service_id, Service.is_active.is_(True),
            service_catalog_scope_clause(Service, scope),
        ))
        if active_service is None:
            raise HTTPException(404, "Услуга недоступна в каталоге этой компании")
    title = change.title if change.title is not None else existing.title
    unit_supplied = change.unit is not None
    description_supplied = "description" in change.model_fields_set
    payload = _ServicePatchLine(
        link_id=existing.id if existing is not None else None, proposal_id=proposal_id,
        service_id=service_id, title=title,
        quantity=change.quantity if change.quantity is not None else existing.quantity,
        price=writable_service_money(change.price if change.price is not None else existing.price),
        cost=existing.cost if existing is not None else None,
    )
    if description_supplied:
        payload.description = change.description
    if unit_supplied:
        payload.unit = change.unit
    snapshot = _snapshot(
        id=payload.link_id, service_id=service_id,
        title=title or _service_snapshot(existing).title,
        description=payload.description if description_supplied or adding else existing.description,
        unit=payload.unit if unit_supplied else existing.unit or "шт.",
        quantity=payload.quantity, price=payload.price,
    )
    return payload, snapshot, "negotiated" if change.price is not None else None


async def plan_proposal_line_changes(session, scope, order: Order, inputs) -> ProposalLineEditPlan:
    products = {line.id: line for line in order.product_links if line.proposal_id == inputs.proposal_id}
    services = {line.id: line for line in order.service_links if line.proposal_id == inputs.proposal_id}
    product_updates = []
    service_updates = []
    removed_product_ids = set()
    removed_service_ids = set()
    seen = set()
    changes = []
    original_total = proposal_total(order, inputs.proposal_id)
    total = original_total

    for change in inputs.changes:
        is_product = change.action.endswith("_product")
        line_id = getattr(change, "line_id", None)
        choices = products if is_product else services
        existing = choices.get(line_id)
        if line_id is not None:
            if existing is None:
                raise HTTPException(404, "Строка не найдена в указанном варианте")
            key = is_product, line_id
            if key in seen:
                raise ValueError("Передайте одну операцию для каждой строки")
            seen.add(key)
        if isinstance(existing, OrderServiceLink) and existing.installation_estimate_revision_id is not None:
            raise ValueError("Строка связана с подтверждённой сметой. Измените смету в Manager.")

        before = None
        if existing is not None:
            before = _product_snapshot(existing) if is_product else _service_snapshot(existing)
        after = source = None
        if isinstance(change, LineDelete):
            removed = removed_product_ids if is_product else removed_service_ids
            removed.add(line_id)
        elif is_product:
            payload, after, source = await _product_change(session, scope, change, existing, inputs.proposal_id)
            product_updates.append(payload)
        else:
            payload, after, source = await _service_change(session, scope, change, existing, inputs.proposal_id)
            service_updates.append(payload)
        total += (after.line_total_byn if after else 0) - (before.line_total_byn if before else 0)
        changes.append(ProposalLineDiff(action=change.action, before=before, after=after, price_source=source))

    supply_sensitive_ids = removed_product_ids | {
        line.link_id for line in product_updates
        if line.link_id is not None and products[line.link_id].quantity != line.quantity
    }
    if await OrderProductLineService.supply_referenced_ids(session, supply_sensitive_ids):
        raise ValueError("Сначала проверьте заявку поставщику для изменяемых товарных строк")
    fields = {"line_proposal_id": inputs.proposal_id}
    if product_updates or removed_product_ids:
        fields["products"] = product_updates
    if service_updates or removed_service_ids:
        fields["services"] = service_updates
    preview = {
        "order_id": order.id,
        "proposal_id": inputs.proposal_id,
        "proposals_version": inputs.expected_proposals_version,
        "proposal_version": inputs.expected_proposal_version,
        "previous_total_byn": original_total,
        "total_byn": total,
        "changes": changes,
    }
    fingerprint = hashlib.sha256(json.dumps(
        {**preview, "changes": [change.model_dump(mode="json") for change in changes]},
        sort_keys=True, default=str, ensure_ascii=False,
    ).encode()).hexdigest()
    needs_preview = any(
        change.price_source in {"shared_product", "tenant_offer"}
        or (change.before is not None and change.after is not None
            and change.before.price_byn != change.after.price_byn)
        for change in changes
    )
    return ProposalLineEditPlan(
        preview=ProposalLinePreview(**preview, preview_fingerprint=fingerprint),
        payload=ManagerOrderUpdatePayload(**fields),
        patch=CommercialLinePatch(frozenset(removed_product_ids), frozenset(removed_service_ids)),
        needs_preview_confirmation=needs_preview,
    )
