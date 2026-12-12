"""Interleave real bank/payment commands in independent PostgreSQL transactions."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from models import BankReceipt, Customer, Order, OrderServiceLink, Payment, Storefront
from schemas_manager_orders import PaymentCreatePayload
from services.bank_receipt_allocation_service import BankReceiptAllocationService as Allocations
from services.bank_receipt_service import BankReceiptService as Receipts
from services.bank_statement_csv_service import BankStatementCsvService
from services.order_delete_command_service import OrderDeleteCommandService
from services.order_payment_command_service import OrderPaymentCommandService as Payments
from services.order_service import OrderService


@pytest.fixture
async def records(db_engine):
    async with AsyncSession(db_engine, expire_on_commit=False) as session:
        payer = Customer(tenant_id=1, name="Synthetic", phone="000", inn="123456789")
        session.add(payer)
        await session.flush()
        orders = [
            Order(tenant_id=1, storefront_id=1, customer_id=payer.id, status="execution")
            for _ in range(2)
        ]
        receipts = [
            BankReceipt(
                sender_email="bank@example.test", subject="Synthetic", fingerprint=f"payment-{i}", payment_document_number=str(i + 1),
                received_at=datetime(2026, 11, 1), amount=100, payer_unp=payer.inn,
                payment_purpose="Service payment", raw_body="test",
            )
            for i in range(2)
        ]
        session.add_all([*orders, *receipts])
        await session.flush()
        session.add_all([
            OrderServiceLink(order_id=o.id, title="Service", quantity=1, price=100, cost=0)
            for o in orders
        ])
        await session.commit()
        return [r.id for r in receipts], [o.id for o in orders]


@asynccontextmanager
async def overlap(engine, first, second):
    """Hold the first command just before commit until PostgreSQL reports a waiter."""
    async with AsyncSession(engine, expire_on_commit=False) as owner, AsyncSession(
        engine, expire_on_commit=False
    ) as waiter:
        owner_pid = await owner.scalar(text("select pg_backend_pid()"))
        waiter_pid = await waiter.scalar(text("select pg_backend_pid()"))
        reached_commit = asyncio.get_running_loop().create_future()
        release = asyncio.Event()
        commit = owner.commit

        async def hold_commit():
            await owner.flush()
            reached_commit.set_result(None)
            await release.wait()
            await commit()

        owner.commit = hold_commit
        tasks = [asyncio.create_task(first(owner))]
        try:
            async with asyncio.timeout(12):
                done, _ = await asyncio.wait([reached_commit, tasks[0]], return_when=asyncio.FIRST_COMPLETED)
                if tasks[0] in done:
                    await tasks[0]
                    pytest.fail("First writer did not reach commit")
                tasks.append(asyncio.create_task(second(waiter)))
                async with engine.connect() as observer:
                    while not await observer.scalar(
                        text("SELECT :owner = ANY(pg_blocking_pids(:waiter))"),
                        {"owner": owner_pid, "waiter": waiter_pid},
                    ):
                        if tasks[1].done():
                            await tasks[1]
                            pytest.fail("Second writer completed before the pending commit")
                        await asyncio.sleep(0.01)
                release.set()
                await tasks[0]
                yield tasks[1]
        finally:
            release.set()
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


def allocate(receipt_id, *order_ids):
    return lambda session: Allocations.replace(
        session, receipt_id=receipt_id,
        allocations=[{"order_id": oid, "amount": 100 / len(order_ids)} for oid in order_ids],
    )


def void(receipt_id):
    return lambda session: Receipts.update_receipt_status(session, receipt_id=receipt_id, status="void")


async def test_void_waits_for_group_and_reverses_all_allocations(db_engine, records):
    (receipt_id, _), orders = records
    async with overlap(db_engine, allocate(receipt_id, *reversed(orders)), void(receipt_id)) as pending:
        await pending
    async with AsyncSession(db_engine) as check:
        receipt = await check.get(BankReceipt, receipt_id)
        assert receipt.status == "void"
        assert receipt.match_meta["previous_status"] == "matched"
        assert len(receipt.match_meta["previous_matched_payment_ids"]) == 2
        assert not (await check.scalars(select(Payment.id))).all()
        for order_id in orders:
            order = await check.get(Order, order_id)
            assert (order.total_payments, order.balance_due, order.is_paid) == (0, 100, False)


async def test_void_is_not_overwritten_by_waiting_allocation_with_stale_receipt(db_engine, records):
    (receipt_id, _), (order_id, _) = records

    async def cached_allocation(session):
        cached = await session.get(BankReceipt, receipt_id)
        assert cached.status == "new"
        return await allocate(receipt_id, order_id)(session)

    async with overlap(db_engine, void(receipt_id), cached_allocation) as pending:
        with pytest.raises(ValueError, match="current status"):
            await pending
    async with AsyncSession(db_engine) as check:
        assert (await check.get(BankReceipt, receipt_id)).status == "void"
        assert not (await check.scalars(select(Payment.id))).all()


@pytest.mark.parametrize("auto_match", [False, True])
async def test_manual_payment_is_counted_before_allocating_or_matching(db_engine, records, tenant_scope, auto_match):
    (receipt_id, _), (order_id, other) = records
    async with AsyncSession(db_engine) as setup:
        second = await setup.get(Order, other)
        second.status = "closed"
        await setup.commit()

    async def add(session):
        return await Payments.add_payment(
            session, order_id, PaymentCreatePayload(amount=30, type="postpayment"), tenant_scope=tenant_scope,
        )

    async def assign(session):
        if not auto_match:
            return await allocate(receipt_id, order_id)(session)
        receipt = await Receipts.match_receipt(session, await session.get(BankReceipt, receipt_id))
        await session.commit()
        return receipt

    async with overlap(db_engine, add, assign) as pending:
        if auto_match:
            assert (await pending).status == "requires_review"
        else:
            with pytest.raises(ValueError, match="exceeds its debt"):
                await pending
    async with AsyncSession(db_engine) as check:
        order = await check.get(Order, order_id)
        receipt = await check.get(BankReceipt, receipt_id)
        assert receipt.status == ("requires_review" if auto_match else "new")
        assert (order.total_payments, order.balance_due) == (30, 70)
        assert (await check.scalars(select(Payment.amount))).all() == [30]


async def test_receipt_detail_refreshes_cached_orders_without_per_order_queries(db_engine, records, tenant_scope):
    (receipt_id, _), (first, second) = records

    async def detail(session):
        statements = []

        def capture(conn, cursor, statement, params, context, executemany):
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append(statement)

        connection = (await session.connection()).sync_connection
        event.listen(connection, "before_cursor_execute", capture)
        try:
            result = await Allocations.get_detail(session, receipt_id=receipt_id)
        finally:
            event.remove(connection, "before_cursor_execute", capture)
        return {row["order_id"]: row["resulting_balance_due"] for row in result["orders"]}, len(statements)

    async with AsyncSession(db_engine) as reader:
        cached = await reader.get(Order, first)
        assert not cached.payments
        async with AsyncSession(db_engine, expire_on_commit=False) as writer:
            await Payments.add_payment(
                writer, first, PaymentCreatePayload(amount=30, type="postpayment"), tenant_scope=tenant_scope,
            )
        balances, both_count = await detail(reader)
        assert balances == {first: 70, second: 100}

    async with AsyncSession(db_engine) as writer:
        other = await writer.get(Order, second)
        other.status = "closed"
        await writer.commit()
    async with AsyncSession(db_engine) as reader:
        balances, single_count = await detail(reader)
        assert balances == {first: 70}
        assert both_count == single_count


async def test_group_delete_waits_for_replacement_and_rechecks_selected_payment(db_engine, records, tenant_scope):
    (receipt_id, _), (first, second) = records
    async with AsyncSession(db_engine, expire_on_commit=False) as setup:
        original = await allocate(receipt_id, first, second)(setup)
        payment_id = original.matched_payment_id

    async def delete(session):
        stale = await session.get(Payment, payment_id)
        assert stale.order_id == first
        return await Payments.delete_payment(session, first, payment_id, tenant_scope=tenant_scope)

    async with overlap(db_engine, allocate(receipt_id, second), delete) as pending:
        with pytest.raises(ValueError, match="Payment not found"):
            await pending
    async with AsyncSession(db_engine) as check:
        receipt = await check.get(BankReceipt, receipt_id)
        assert (receipt.status, receipt.matched_order_id) == ("matched", second)
        assert (await check.get(Order, first)).total_payments == 0
        assert (await check.get(Order, second)).total_payments == 100
        assert (await check.scalars(select(Payment.order_id))).all() == [second]


async def test_two_receipts_for_reversed_order_sets_keep_both_payments(db_engine, records):
    (one, two), orders = records
    async with overlap(db_engine, allocate(one, *orders), allocate(two, *reversed(orders))) as pending:
        await pending
    async with AsyncSession(db_engine) as check:
        for order_id in orders:
            order = await check.get(Order, order_id)
            assert (order.total_payments, order.balance_due, order.is_paid) == (100, 0, True)
            assert {p.bank_receipt_id for p in order.payments} == {one, two}


async def test_delete_group_payment_waits_for_manual_payment_on_other_order(db_engine, records, tenant_scope):
    (receipt_id, _), (first, second) = records
    async with AsyncSession(db_engine, expire_on_commit=False) as setup:
        original = await allocate(receipt_id, first, second)(setup)
        payment_id = original.matched_payment_id

    async def add(session):
        return await Payments.add_payment(
            session, second, PaymentCreatePayload(amount=30, type="postpayment"), tenant_scope=tenant_scope,
        )

    async def delete(session):
        return await Payments.delete_payment(session, first, payment_id, tenant_scope=tenant_scope)

    async with overlap(db_engine, add, delete) as pending:
        await pending
    async with AsyncSession(db_engine) as check:
        assert (await check.get(BankReceipt, receipt_id)).status == "requires_review"
        assert (await check.get(Order, first)).total_payments == 0
        assert (await check.get(Order, second)).total_payments == 30
        assert (await check.scalars(select(Payment.amount))).all() == [30]


async def test_delete_group_payment_cannot_span_storefronts(db_engine, records, tenant_scope):
    (receipt_id, _), (first, second) = records
    async with AsyncSession(db_engine, expire_on_commit=False) as session:
        site = Storefront(tenant_id=1, slug="other", display_name="Other", status="active")
        session.add(site)
        await session.flush()
        (await session.get(Order, second)).storefront_id = site.id
        await session.commit()
        receipt = await allocate(receipt_id, first, second)(session)
        with pytest.raises(ValueError, match="tenant boundary"):
            await Payments.delete_payment(session, first, receipt.matched_payment_id, tenant_scope=tenant_scope)
        await session.rollback()
    async with AsyncSession(db_engine) as check:
        assert (await check.get(BankReceipt, receipt_id)).status == "matched"
        assert set(await check.scalars(select(Payment.order_id))) == {first, second}


async def test_statement_reconciliation_keeps_concurrent_allocation_metadata(db_engine, records):
    (receipt_id, _), (order_id, _) = records
    csv = (
        "Код банка;Счет-корреспондент;Номер документа;Обороты: дебет;Обороты: кредит;"
        "Дата операции;Назначение;Наименование контрагента;УНП контрагента\r\n"
        "TEST;BY00TEST;1;;100,00;01.11.2026;Service payment;Synthetic;123456789\r\n"
    ).encode("cp1251")

    async def reconcile(session):
        cached = await session.get(BankReceipt, receipt_id)
        assert not cached.match_meta
        return await BankStatementCsvService.import_statement(session, csv)

    async with overlap(db_engine, allocate(receipt_id, order_id), reconcile) as pending:
        assert (await pending).matched_existing == 1
    async with AsyncSession(db_engine) as check:
        receipt = await check.get(BankReceipt, receipt_id)
        assert receipt.match_meta["statement_seen"] is True
        assert receipt.match_meta["group_payment_ids"] == [receipt.matched_payment_id]


async def test_hard_delete_detaches_pending_receipt_after_commit(db_engine, records, tenant_scope):
    (receipt_id, _), (order_id, _) = records

    async def delete(session):
        return await OrderDeleteCommandService.delete_order(session, order_id, tenant_scope=tenant_scope)

    async with overlap(db_engine, allocate(receipt_id, order_id), delete) as pending:
        assert await pending
    async with AsyncSession(db_engine) as check:
        receipt = await check.get(BankReceipt, receipt_id)
        assert receipt.status == "requires_review" and receipt.matched_order_id is None
        assert not (await check.scalars(select(Payment.id))).all()
        assert await check.get(Order, order_id) is None


async def test_independent_receipts_and_orders_can_progress_in_parallel(db_engine, records):
    (one, two), (first, second) = records
    async with AsyncSession(db_engine, expire_on_commit=False) as owner, AsyncSession(
        db_engine, expire_on_commit=False
    ) as other:
        original_commit = owner.commit
        owner.commit = owner.flush
        await allocate(one, first)(owner)
        assert (await asyncio.wait_for(allocate(two, second)(other), timeout=5)).status == "matched"
        await original_commit()


async def test_failed_group_reversal_rolls_back_both_payments_and_releases_locks(
    db_engine, records, monkeypatch,
):
    (receipt_id, _), orders = records
    async with AsyncSession(db_engine, expire_on_commit=False) as writer:
        await allocate(receipt_id, *orders)(writer)
        refresh = OrderService._refresh_order_financials
        calls = []

        async def fail_second(session, order):
            await refresh(session, order)
            calls.append(order.id)
            if len(calls) == 2:
                raise RuntimeError("test rollback")

        with monkeypatch.context() as patch:
            patch.setattr(OrderService, "_refresh_order_financials", fail_second)
            with pytest.raises(RuntimeError, match="test rollback"):
                await void(receipt_id)(writer)
            await writer.rollback()

        async with AsyncSession(db_engine, expire_on_commit=False) as retry:
            assert (await retry.get(BankReceipt, receipt_id)).status == "matched"
            assert set(await retry.scalars(select(Payment.order_id))) == set(orders)
            for order_id in orders:
                assert (await retry.get(Order, order_id)).total_payments == 50
            assert (await asyncio.wait_for(void(receipt_id)(retry), timeout=5)).status == "void"
