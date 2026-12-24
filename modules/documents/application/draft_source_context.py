"""Validate the source versions frozen by connector document preparation."""

from dataclasses import dataclass

from sqlalchemy.exc import NoResultFound
from sqlmodel import select

from models import Customer, Order, OrderStatus
from modules.documents.domain import B2C_NATIVE_DOCUMENT_TYPES
from services.order_proposal_version import proposal_version
from services.order_sales_context_version import sales_order_context_version

from .errors import ManagedDocumentConflictError
from .payment_schedule import has_contract_payment_selection
from .offer_snapshot import offer_customer_version


@dataclass(frozen=True)
class OfferSourceState:
    proposal_version: str | None
    current_proposal_version: str | None
    stale: bool | None
    issue_block: str | None = None


def offer_order_issue_block(order) -> str | None:
    if order.status == OrderStatus.NEW_LEAD:
        return "Переведите входящее обращение в заказ перед выпуском КП"
    if order.status == OrderStatus.CLOSED:
        return "В закрытом заказе документы доступны для просмотра"
    return None


async def offer_source_state(session, document, *, order=None) -> OfferSourceState:
    meta = (document.render_snapshot or {}).get("meta") or {}
    saved = meta.get("offer_proposal_version") or meta.get("connector_proposal_version")
    current = None
    if document.proposal_id is not None:
        try:
            current = await proposal_version(session, document.order_id, document.proposal_id)
        except NoResultFound:
            pass
    if order is None:
        order = await session.get(Order, document.order_id, populate_existing=True)

    legacy_version = meta.get("connector_proposal_version")
    if (saved is not None and current != saved) or (legacy_version is not None and current != legacy_version):
        return OfferSourceState(saved, current, True,
            "Предложение изменилось. Обновите данные черновика КП перед выпуском.")
    changed = order is not None and "customer_id" in meta and meta["customer_id"] != order.customer_id
    if not changed and order is not None and meta.get("offer_customer_version") is not None:
        customer = await session.scalar(select(Customer).where(
            Customer.id == order.customer_id, Customer.tenant_id == document.tenant_id,
        ).execution_options(populate_existing=True))
        changed = meta["offer_customer_version"] != offer_customer_version(customer)
    if changed:
        return OfferSourceState(saved, current, True,
            "Данные клиента изменились. Обновите черновик КП перед выпуском.")
    sales_version = meta.get("sales_order_context_version")
    if sales_version is not None and current is not None:
        if sales_version != await sales_order_context_version(session, document.order_id, document.proposal_id):
            return OfferSourceState(saved, current, True,
                "Контекст заказа изменился. Обновите данные черновика КП перед выпуском.")
    if saved is None or current is None:
        return OfferSourceState(saved, current, None,
            "Актуальность сохранённых данных КП не подтверждена. Проверьте обновление данных черновика.")
    return OfferSourceState(saved, current, False)


async def validate_draft_source_context(session, document):
    """The issuing caller holds the order lock while comparing versions."""
    meta = (document.render_snapshot or {}).get("meta") or {}
    if document.doc_type == "offer":
        order = await session.get(Order, document.order_id, populate_existing=True)
        if order is not None and (reason := offer_order_issue_block(order)):
            raise ManagedDocumentConflictError(reason)
        source = await offer_source_state(session, document, order=order)
        # Legacy native drafts may have no source fingerprint. Their historical
        # Manager issue path still works, and an explicit refresh can establish one.
        if source.proposal_version is not None and source.stale:
            raise ManagedDocumentConflictError(source.issue_block)
        return
    contract_version = meta.get("contract_proposal_version")
    business = (meta.get("draft_parameters") or {}).get("business_terms") or {}
    check_contract = document.doc_type == "contract" and contract_version and has_contract_payment_selection(business)
    connector_version = meta.get("connector_proposal_version")
    inherits_consumer_snapshot = (
        document.doc_type in B2C_NATIVE_DOCUMENT_TYPES
        and document.replaces_document_id is not None
    )
    if check_contract or (connector_version is not None and not inherits_consumer_snapshot):
        current_version = await proposal_version(session, document.order_id, document.proposal_id)
        if check_contract and contract_version != current_version:
            raise ManagedDocumentConflictError("Предложение изменилось. Обновите состав и график договора")
        if connector_version is not None and connector_version != current_version:
            raise ManagedDocumentConflictError(
                "Предложение изменилось после подготовки документа. Создайте новый черновик по актуальным строкам."
            )
