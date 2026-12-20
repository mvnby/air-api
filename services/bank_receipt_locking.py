"""Transaction-scoped coordination for payments originating in bank receipts.

Single-receipt writers share a gate, then lock the receipt and all affected
orders in ascending ID order. A statement import or hard order deletion can
touch multiple receipts in one transaction, so it takes the gate exclusively
before touching any rows. An ordinary payment addition only locks its order.
"""

from collections.abc import Iterable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from models import BankReceipt, Customer, Order, Payment
from services.tenant_entity_access_service import TenantEntityAccessService as Access
from services.tenant_scope_service import TenantScope


async def enter_receipt_write(session: AsyncSession, *, batch: bool = False) -> None:
    if session.get_bind().dialect.name != "postgresql":
        return
    lock = "pg_advisory_xact_lock" if batch else "pg_advisory_xact_lock_shared"
    await session.execute(text(f"SELECT {lock}(hashtextextended('kitlane:bank-receipt-writes', 0))"))


async def lock_receipt(session: AsyncSession, receipt_id: int) -> BankReceipt:
    await enter_receipt_write(session)
    receipt = await session.get(BankReceipt, receipt_id, with_for_update=True, populate_existing=True)
    if receipt is None:
        raise ValueError("Bank receipt not found")
    return receipt


async def lock_order_ids(
    session: AsyncSession,
    order_ids: Iterable[int],
    *,
    scope: TenantScope | None = None,
) -> None:
    ids = set(order_ids)
    if not ids:
        return
    statement = select(Order.id).where(Order.id.in_(ids))
    if scope is not None:
        statement = statement.outerjoin(Customer, Customer.id == Order.customer_id).where(
            Access.order_clause(scope), Access.order_customer_clause(scope),
        )
    locked = await session.scalars(statement.order_by(Order.id).with_for_update(of=Order))
    if scope is not None and set(locked) != ids:
        raise ValueError("Bank receipt spans a tenant boundary")


async def lock_payment_receipt(
    session: AsyncSession, *, order_id: int, payment_id: int, scope: TenantScope,
) -> BankReceipt | None:
    """Discover the receipt only through an accessible order. Recheck the
    payment after locking, since another command may have replaced it.
    """
    await enter_receipt_write(session)
    statement = (
        select(BankReceipt)
        .join(Payment, Payment.bank_receipt_id == BankReceipt.id)
        .join(Order, Order.id == Payment.order_id)
        .outerjoin(Customer, Customer.id == Order.customer_id)
        .where(
            Payment.id == payment_id, Order.id == order_id,
            Access.order_clause(scope), Access.order_customer_clause(scope),
        )
        .with_for_update(of=BankReceipt)
        .execution_options(populate_existing=True)
    )
    receipt = await session.scalar(statement)
    if receipt is not None:
        linked_ids = await session.scalars(select(Payment.order_id).where(Payment.bank_receipt_id == receipt.id))
        await lock_order_ids(session, {order_id, *linked_ids}, scope=scope)
    return receipt
