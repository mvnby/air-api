"""Contract payment preview and explicit refresh of the commercial part of a draft."""

from decimal import Decimal

from services.order_proposal_version import proposal_version
from services.installation_estimate_projection import frozen_installation_descriptions
from .business_context import payment_summary
from .commercial_rows import line_rows
from .draft_parameters import saved_total
from .errors import ManagedDocumentConflictError, ManagedDocumentNotFoundError
from .payment_schedule import (
    allocate,
    funding_label,
    payment_lines,
    payment_version,
    BusinessDocumentContextError,
)
from .value_formatters import amount_in_words, money, number_in_words, quantity


def payment_profiles():
    postpay = [{"share_percent": "100", "due_event": "after_act"}]
    presets = {
        "budget_postpay": dict(funding_source="republican_budget", payment_schedule=postpay),
        "postpay": dict(payment_schedule=postpay),
        "prepay": dict(payment_schedule=[{"share_percent": "100", "due_event": "before_work"}]),
        "mixed": dict(payment_schedule=[]),
        "supply_installation": dict(
            payment_mode="category",
            payment_schedule=[
                {"category": "equipment", "due_event": "before_supply"},
                {"category": "work", "due_event": "after_act", "due_days": 5, "due_day_kind": "working"},
            ],
        ),
    }
    return {
        key: {"payment_profile": key, "payment_mode": "percent", **terms} for key, terms in presets.items()
    }


async def _current_lines(
    session,
    tenant_scope,
    order_id,
    proposal_id,
    *,
    document=None,
    service_ids=(),
    service_quantities=None,
    product_ids=None,
):
    from .context_builder import DocumentContextBuilder
    from models import Order
    from sqlmodel import select

    # Writers take this same order lock. Read the variant and its fingerprint together.
    locked = await session.scalar(
        select(Order.id)
        .where(
            Order.id == order_id,
            Order.tenant_id == tenant_scope.tenant_id,
            Order.storefront_id == tenant_scope.storefront_id,
        )
        .with_for_update(read=True)
    )
    if locked is None:
        raise ManagedDocumentNotFoundError("Заказ не найден")
    order = await DocumentContextBuilder._load_order(session, order_id=order_id, tenant_scope=tenant_scope)
    customer = order.customer
    payer = (customer.full_legal_name or customer.name) if customer else ""
    if document:
        scope = document.scope_meta or {}
        service_ids = scope.get("service_line_ids") or ()
        service_quantities = {int(k): v for k, v in (scope.get("service_line_quantities") or {}).items()}
        product_ids = scope.get("product_line_ids")
        if document.render_snapshot["meta"].get("customer_id") != order.customer_id:
            raise ManagedDocumentConflictError("Заказчик изменился. Создайте новый договор")
        payer = document.render_snapshot["values"].get("customer.full_name", "")
        proposal_id = document.proposal_id
    variant, products, services = DocumentContextBuilder._select_proposal_lines(order, proposal_id, for_contract=True)
    products, services = DocumentContextBuilder._apply_line_scope(
        products,
        services,
        document_type="contract",
        service_ids=service_ids,
        product_ids=product_ids,
        service_quantities=service_quantities or {},
    )
    descriptions = await frozen_installation_descriptions(session, [link for link, _ in services])
    rows = line_rows(products, services, descriptions)
    lines = payment_lines(products, services, rows)
    version = await proposal_version(session, order_id, variant) if variant else None
    return rows, lines, version, payer or ""


def _total(lines):
    return sum((Decimal(line["amount"]) for line in lines), Decimal(0))


async def preview_contract_payments(
    session, tenant_scope, order_id, proposal_id, terms, *, document_id=None, refresh_proposal=False, **scope
):
    from .draft_mutations import ManagedDocumentDraftMutationService

    document = None
    if document_id is not None:
        document, _ = await ManagedDocumentDraftMutationService._load(
            session, tenant_scope=tenant_scope, document_id=document_id
        )
        if (
            document.order_id != order_id
            or document.doc_type != "contract"
            or (proposal_id is not None and document.proposal_id != proposal_id)
        ):
            raise ManagedDocumentNotFoundError("Черновик договора не найден")
    if document and not refresh_proposal:
        snapshot = document.render_snapshot
        lines = snapshot["meta"].get("payment_lines", [])
        version = snapshot["meta"].get("contract_proposal_version")
        total = saved_total(snapshot)
        payer = snapshot["values"].get("customer.full_name", "")
    else:
        _, lines, version, payer = await _current_lines(
            session, tenant_scope, order_id, proposal_id, document=document, **scope
        )
        total = _total(lines)
    result = dict(
        total=money(total),
        remaining=money(total),
        amounts=[],
        lines=lines,
        proposal_version=payment_version(version, terms.payment_mode, lines),
        profiles=payment_profiles(),
        summary="",
        payer_name=payer,
        funding_label="",
        error=None,
    )
    try:
        allocation = allocate(terms, total, lines)
        result.update(
            amounts=list(map(money, allocation.amounts)),
            remaining=money(allocation.remaining),
            error=allocation.error,
            summary=payment_summary(terms.payment_schedule, allocation.amounts),
        )
        result["funding_label"] = funding_label(terms)
    except BusinessDocumentContextError as exc:
        result["error"] = str(exc)
    return result


async def refresh_contract_lines(session, tenant_scope, document, snapshot, expected_version, mode):
    rows, lines, version, _ = await _current_lines(
        session, tenant_scope, document.order_id, document.proposal_id, document=document
    )
    if payment_version(version, mode, lines) != expected_version:
        raise ManagedDocumentConflictError("Предложение изменилось. Проверьте состав и цены ещё раз")
    if not rows:
        raise ManagedDocumentConflictError("В предложении отсутствуют строки для договора")
    values, meta = snapshot["values"], snapshot["meta"]
    total = _total(lines)
    count = sum(Decimal(row["line.quantity_raw"]) for row in rows)
    values.update(
        {
            "totals.amount": money(total),
            "totals.amount_in_words": amount_in_words(total),
            "totals.quantity": quantity(count),
            "totals.quantity_in_words": number_in_words(count),
        }
    )
    for row in rows:
        row["line.vat_label"] = values["totals.vat_label"]
    snapshot["table_rows"]["lines"] = [
        {key: value for key, value in row.items() if not key.endswith("_raw")} for row in rows
    ]
    meta.update(payment_lines=lines, contract_proposal_version=version)
    if "connector_proposal_version" in meta:
        meta["connector_proposal_version"] = version
