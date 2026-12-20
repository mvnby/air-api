"""Exercise the mail-only journal against PostgreSQL and the real Manager API."""
import asyncio
import csv
from datetime import datetime
from decimal import Decimal
from email.message import EmailMessage
from io import StringIO

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import settings
from models import BankMailOperation, BankReceipt, Customer, IncomingMail, Order, OrderServiceLink, Payment
from models.bank_mail_operation import BankExpenseCategory
from schemas_bank_operations import BankExpenseCategoryChange
from services.bank_email_parser_service import BankEmailParserService as Bank
from services.bank_journal_service import BankJournalFilter, BankJournalService, ExpenseCategoryConflict
from services.bank_mail_archive import BankMailArchive
from services.bank_mail_operation_parser import DEBIT_PREFIX, parse_operation
from services.bank_receipt_service import BankReceiptService
from services.incoming_mail_service import IncomingMailService
from services.mail_imap_service import MailImapService


URL = "/api/manager/mail/bank-operations"
NOW = datetime(2026, 12, 1, 8, 15)
EXPENSE = """С Вашего банковского счета №BY1 01.12.26 08:15 списаны денежные средства в размере
100,01 BYN в пользу Supplier, УНП 123456789 на счет №BY3.
Реквизиты платежного документа: 1 № 00023, назначение: Материалы; доставка.
Остаток по счету после списания составил 400.30 BYN."""
INCOME = """На Ваш банковский счет №BY1 01.12.26 12:30 поступили денежные средства в размере
100,01 BYN от Client, УНП 123456789 со счета №BY2.
Реквизиты платежного документа: 1 № 00321, назначение: Монтаж.
Остаток по счету после зачисления составляет 500.31 BYN."""


@pytest.fixture
async def headers(async_client):
    login = await async_client.post("/login/access-token", data={
        "username": settings.ADMIN_USERNAME, "password": settings.ADMIN_PASSWORD,
    })
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def email_message(body, subject=DEBIT_PREFIX, message_id="1"):
    msg = EmailMessage()
    msg["From"] = Bank.BANK_SENDER
    msg["Subject"] = subject
    msg["Message-ID"] = f"<{message_id}@bank.test>"
    msg["Date"] = "Tue, 01 Dec 2026 08:18:00 +0300"
    msg.set_content(body)
    return msg


async def seed_matching_order(db):
    payer = Customer(name="Client", phone="000", inn="123456789", tenant_id=1)
    db.add(payer)
    await db.flush()
    order = Order(tenant_id=1, storefront_id=1, customer_id=payer.id, status="execution")
    db.add(order)
    await db.flush()
    db.add(OrderServiceLink(order_id=order.id, title="Service", quantity=1, price=100.01, cost=0))
    await db.commit()
    return order.id


async def test_mixed_imap_preserves_payment_matching_and_only_notifies_for_income(
    db, async_client, headers, monkeypatch, tenant_scope,
):
    order_id = await seed_matching_order(db)
    expense = email_message(EXPENSE)
    messages = [expense, email_message("summary", "Мини-выписка по счетам", "summary")]
    notified = []

    class Inbox:
        def select(self, folder, readonly):
            return "OK", []

        def search(self, *args):
            return "OK", [b" ".join(str(i).encode() for i in range(len(messages)))]

        def fetch(self, i, mode):
            assert mode == "(BODY.PEEK[])"
            return "OK", [(b"BODY[]", messages[int(i)].as_bytes())]

        def close(self):
            pass

        def logout(self):
            pass

    async def notify(session, ids, **kwargs):
        notified.extend(ids)

    monkeypatch.setattr(settings, "MAIL_IMAP_PROCESSED_FOLDER", "")
    monkeypatch.setattr(MailImapService, "_connect", Inbox)
    monkeypatch.setattr("routers.manager_mail.NotificationService.notify_admins_bank_receipts_imported", notify)
    url = "/api/manager/mail/bank-receipts/import"
    first = await async_client.post(url, headers=headers)
    assert first.status_code == 200 and first.json()["expenses"] == 1
    assert first.json()["created"] == 0 and not first.json()["receipt_ids"]
    assert not notified
    assert await db.scalar(select(func.count(BankReceipt.id))) == 0
    assert await db.scalar(select(func.count(Payment.id))) == 0

    messages.append(email_message(INCOME, Bank.SUBJECT_PREFIX, "2"))
    second = (await async_client.post(url, headers=headers)).json()
    assert second["created"] == second["journal_created"] == 1
    assert second["expenses"] == 0 and notified == second["receipt_ids"]
    third = (await async_client.post(url, headers=headers)).json()
    assert third["journal_created"] == third["created"] == third["expenses"] == 0
    assert third["duplicates"] == 2 and len(notified) == 1
    assert (await db.scalars(select(Payment.order_id))).all() == [order_id]
    assert (await db.get(Order, order_id, populate_existing=True)).is_paid
    assert (await async_client.get("/api/manager/mail/bank-receipts", headers=headers)).json()["total"] == 1

    # Inbox sync may see the same message in a different order than the payment poller.
    for msg in messages:
        await IncomingMailService.capture(db, tenant_scope=tenant_scope, message=msg, raw_email=msg.as_bytes())
    await db.commit()
    assert await db.scalar(select(func.count(BankMailOperation.id))) == 2
    listing = (await async_client.get(URL, headers=headers)).json()
    assert listing["total"] == 2 and listing["totals"][0]["net"] == "0.00"
    assert listing["items"][0]["matched_order_id"] == order_id
    assert listing["items"][1]["matched_order_id"] is None
    assert listing["items"][1]["receipt_id"] is None

    receipt_id = listing["items"][0]["receipt_id"]
    await BankReceiptService.update_receipt_status(db, receipt_id=receipt_id, status="void")
    await BankReceiptService.delete_receipt(db, receipt_id=receipt_id)
    repeat = (await async_client.post(url, headers=headers)).json()
    assert repeat["created"] == 0 and not repeat["receipt_ids"]
    assert len(notified) == 1 and await db.scalar(select(func.count(Payment.id))) == 0
    assert (await async_client.get(URL, headers=headers)).json()["totals"][0]["net"] == "-100.01"


async def test_archive_preview_commit_replay_and_new_mail_only_index(db, async_client, headers, tenant_scope):
    order_id = await seed_matching_order(db)
    for i, (subject, body) in enumerate((
        (DEBIT_PREFIX, EXPENSE), (DEBIT_PREFIX, EXPENSE), (DEBIT_PREFIX, "broken"),
        (Bank.SUBJECT_PREFIX, INCOME), ("Мини-выписка", INCOME),
    )):
        db.add(IncomingMail(tenant_id=1, source_key=str(i), subject=subject, body_text=body,
                            received_at=NOW, sender_email=Bank.BANK_SENDER, message_id=f"<{i}@example.test>"))
    db.add(IncomingMail(tenant_id=1, account_id="another", source_key="foreign", subject=DEBIT_PREFIX,
                        body_text="private", sender_email=Bank.BANK_SENDER))
    await db.commit()
    url = URL + "/import-archive"
    preview = await async_client.post(url, headers=headers)
    assert preview.json() == {"processed": 4, "created": 3, "duplicates": 1, "failed": 1, "dry_run": True}
    assert await db.scalar(select(func.count(BankMailOperation.id))) == 0
    saved = await async_client.post(url, headers=headers, params={"dry_run": "false"})
    assert saved.json() == {**preview.json(), "dry_run": False}
    replay = (await async_client.post(url, headers=headers, params={"dry_run": "false"})).json()
    assert replay["created"] == replay["failed"] == 0 and replay["duplicates"] == 4
    fresh = email_message(EXPENSE.replace("400.30", "300.29"), message_id="fresh")
    await IncomingMailService.capture(db, tenant_scope=tenant_scope, message=fresh, raw_email=fresh.as_bytes())
    await db.commit()
    result = (await async_client.get(URL, headers=headers)).json()
    assert result["total"] == 4 and result["excluded_count"] == 1
    assert result["totals"] == [{"account": "BY1", "currency": "BYN", "income": "100.01",
                                "expense": "200.02", "net": "-100.01", "count": 3}]
    assert next(item for item in result["items"] if item["status"] == "parse_failed")["amount"] is None
    assert await db.scalar(select(func.count(BankReceipt.id))) == 0
    assert await db.scalar(select(func.count(Payment.id))) == 0
    assert not (await db.get(Order, order_id, populate_existing=True)).is_paid


async def test_concurrent_capture_uses_both_identities(db_engine):
    async def insert(body, message_id):
        entry = parse_operation(sender_email=Bank.BANK_SENDER, subject=DEBIT_PREFIX, raw_body=body,
                                message_id=message_id, email_date=NOW)
        async with AsyncSession(db_engine) as session:
            created = await BankMailArchive.record(session, entry)
            await session.commit()
            return created

    assert sorted(await asyncio.gather(insert(EXPENSE, "one"), insert(EXPENSE, "one"))) == [False, True]
    assert not await insert(EXPENSE.replace("400.30", "300.29"), "one")
    assert not await insert(EXPENSE, "different")
    assert await insert(EXPENSE.replace("400.30", "300.29"), "different")


def debit(key, *, amount="10.02", currency="BYN", account="BY1", name="Supplier", when=NOW):
    return BankMailOperation(
        direction="expense", occurred_at=when, account=account, currency=currency,
        amount=Decimal(amount), counterparty=name, counterparty_unp="123456789",
        counterparty_account="BY0002", purpose='Крепёж; "Гайки" 100%', document_number="00017",
        fingerprint=f"mail-{key}",
    )


def credit(key, status, *, sender=Bank.BANK_SENDER):
    return BankReceipt(
        sender_email=sender, subject=Bank.SUBJECT_PREFIX, fingerprint=f"receipt-{key}",
        received_at=NOW, amount=40, our_account="BY1", status=status, raw_body="private",
        payer_name="Customer", payment_purpose="Монтаж",
    )


async def test_manual_category_persists_across_duplicates_and_only_edits_the_debit(db, async_client, headers):
    db.add(IncomingMail(tenant_id=1, source_key="bill", subject=DEBIT_PREFIX, body_text=EXPENSE,
                        received_at=NOW, sender_email=Bank.BANK_SENDER))
    await db.commit()
    archive = URL + "/import-archive?dry_run=false"
    assert (await async_client.post(archive, headers=headers)).json()["created"] == 1
    before = (await async_client.get(URL, headers=headers)).json()
    row = before["items"][0]
    assert row["expense_category"] is None
    assert {item["code"] for item in before["expense_categories"]} == {item.value for item in BankExpenseCategory}
    path = f"{URL}/{row['key']}/expense-category"

    async def set_category(previous, category):
        response = await async_client.put(path, headers=headers, json={
            "expected_category": previous, "category": category,
        })
        return response.status_code

    assert await set_category(None, "equipment") == 204
    assert await set_category(None, "equipment") == 204  # safe retry after lost response
    assert await set_category(None, "taxes") == 409
    assert (await async_client.post(archive, headers=headers)).json()["duplicates"] == 1
    after = (await async_client.get(URL, headers=headers)).json()
    assert after["items"] == [{**row, "expense_category": "equipment"}]
    assert after["totals"] == before["totals"]
    assert after["category_totals"] == [dict(category="equipment", currency="BYN", amount="100.01", count=1)]
    assert await set_category("equipment", "internal_transfer") == 204
    assert (await async_client.get(URL, headers=headers)).json()["totals"] == before["totals"]
    assert await set_category("internal_transfer", None) == 204
    assert (await async_client.get(URL, headers=headers)).json() == before
    assert await db.scalar(select(func.count(Payment.id))) == 0
    assert await db.scalar(select(func.count(BankReceipt.id))) == 0


@pytest.mark.parametrize(("code", "label"), [
    ("fuel", "Топливо"), ("fszn", "Взносы ФСЗН"), ("owner_draw", "Вывод дохода ИП"),
])
async def test_additional_expense_categories_round_trip(db, async_client, headers, code, label):
    entry = debit(1)
    db.add_all([entry, debit(2)])
    await db.commit()
    path = f"{URL}/mail:{entry.id}/expense-category"
    response = await async_client.put(path, headers=headers, json={"expected_category": None, "category": code})
    assert response.status_code == 204
    params = {"category": code}
    report = (await async_client.get(URL, headers=headers, params=params)).json()
    assert {"code": code, "label": label} in report["expense_categories"]
    assert [row["key"] for row in report["items"]] == [f"mail:{entry.id}"]
    assert report["category_totals"] == [dict(category=code, currency="BYN", amount="10.02", count=1)]
    download = await async_client.get(URL + "/export", headers=headers, params=params)
    rows = csv.DictReader(StringIO(download.content.decode("utf-8-sig")), delimiter=";")
    assert [r["Категория расхода"] for r in rows] == [label]


async def test_concurrent_categories_cannot_silently_overwrite_each_other(db_engine):
    async with AsyncSession(db_engine, expire_on_commit=False) as session:
        entry = debit("race")
        session.add(entry)
        await session.commit()

    async def choose(category):
        async with AsyncSession(db_engine) as session:
            change = BankExpenseCategoryChange(category=category, expected_category=None)
            try:
                assert await BankJournalService.set_expense_category(session, f"mail:{entry.id}", change)
                return category
            except ExpenseCategoryConflict:
                return None

    results = await asyncio.gather(choose("taxes"), choose("equipment"))
    assert results.count(None) == 1
    async with AsyncSession(db_engine) as session:
        saved = await session.get(BankMailOperation, entry.id)
        assert saved.expense_category == next(code for code in results if code)


async def test_report_and_page_share_one_snapshot_during_category_change(db_engine, monkeypatch):
    async with AsyncSession(db_engine, expire_on_commit=False) as writer, AsyncSession(db_engine) as reader:
        entry = debit("snapshot", amount="9007199254740993.05")
        writer.add(entry)
        await writer.commit()
        original = reader.execute
        changed = False

        async def change_after_first_read(*args, **kwargs):
            nonlocal changed
            result = await original(*args, **kwargs)
            if not changed:
                changed = True
                assert await BankJournalService.set_expense_category(
                    writer, f"mail:{entry.id}", BankExpenseCategoryChange(category="rent", expected_category=None),
                )
            return result

        monkeypatch.setattr(reader, "execute", change_after_first_read)
        filters = BankJournalFilter(category="uncategorized")
        report = await BankJournalService.list_operations(reader, filters, page=1, limit=1)
        assert changed
        assert report.total == len(report.items) == len(report.category_totals) == 1
        assert report.items[0].expense_category is report.category_totals[0].category is None
        assert report.items[0].amount == report.category_totals[0].amount == "9007199254740993.05"
        assert report.totals[0].expense == report.top_recipients[0].amount == "9007199254740993.05"
        fresh = await BankJournalService.list_operations(reader, filters, page=1, limit=1)
        assert fresh.total == 0 and not fresh.category_totals and not fresh.items


async def test_expense_tag_rejects_non_debits_invalid_categories_and_other_fields(db, async_client, headers):
    bad = BankMailOperation(direction="expense", occurred_at=NOW, fingerprint="error", parse_error="invalid")
    incoming = parse_operation(sender_email=Bank.BANK_SENDER, subject=Bank.SUBJECT_PREFIX, raw_body=INCOME,
                               message_id="in", email_date=NOW)
    void = debit("void")
    void.voided = True
    valid = debit("new")
    db.add_all([valid, incoming, bad, void])
    await db.commit()
    body = {"category": "taxes", "expected_category": None}
    for key in [f"mail:{entry.id}" for entry in (bad, incoming, void)] + ["mail:9999999999"]:
        response = await async_client.put(f"{URL}/{key}/expense-category", headers=headers, json=body)
        assert response.status_code == 404
    response = await async_client.put(f"{URL}/receipt:{valid.id}/expense-category", headers=headers, json=body)
    assert response.status_code == 422
    for invalid in ({"category": "taxes"}, {"expected_category": None}, {**body, "category": "uncategorized"},
                    {**body, "amount": "1.01"}, {**body, "category": "anything"}):
        assert (await async_client.put(f"{URL}/mail:{valid.id}/expense-category",
                                       headers=headers, json=invalid)).status_code == 422
    data = (await async_client.get(URL, headers=headers, params={"category": "uncategorized"})).json()
    assert data["total"] == 1 and data["items"][0]["key"] == f"mail:{valid.id}"
    assert data["category_totals"] == [dict(category=None, currency="BYN", amount="10.02", count=1)]


async def test_category_filters_totals_and_export_share_the_full_selection(db, async_client, headers):
    expenses = [debit(1), debit(2, amount="0.07", account="BY9"), debit(3, currency="USD"),
                debit(4, name="Different"), debit(5)]
    for entry in expenses[:4]:
        entry.expense_category = "materials"
    db.add_all([*expenses, credit(1, "matched")])
    await db.commit()
    params = {"q": "supplier", "category": "materials"}
    report = (await async_client.get(URL, params={**params, "limit": 1}, headers=headers)).json()
    assert len(report["items"]) == 1 and report["total"] == 3
    assert report["category_totals"] == [
        dict(category="materials", currency="BYN", amount="10.09", count=2),
        dict(category="materials", currency="USD", amount="10.02", count=1),
    ]
    assert [r["amount"] for r in report["top_recipients"]] == ["10.09", "10.02"]
    assert all(r["income"] == "0.00" for r in report["totals"])
    for path in (URL, URL + "/export"):
        assert (await async_client.get(path, headers=headers, params={"category": "invalid"})).status_code == 422

    async def exported(filters):
        download = await async_client.get(URL + "/export", headers=headers, params=filters)
        return list(csv.DictReader(StringIO(download.content.decode("utf-8-sig")), delimiter=";"))

    assert [r["Категория расхода"] for r in await exported(params)] == ["Материалы"] * 3
    untagged = await exported({"category": "uncategorized"})
    assert len(untagged) == 1 and untagged[0]["Категория расхода"] == "Без категории"
    assert [r["Категория расхода"] for r in await exported({"direction": "income"})] == [""]


async def test_reports_use_whole_selection_and_keep_accounts_currencies_and_exclusions_separate(
    db, async_client, headers,
):
    db.add_all([
        debit(1), debit(2, amount="10.03"), debit(3, account="BY4"), debit(4, currency="USD"),
        debit(5, when=datetime(2026, 12, 1, 23, 59, 59, 999999), amount="1.00", name="Other"),
        debit(6, when=datetime(2026, 12, 2, 0, 0)),
        credit(1, "non_order_income"), credit(2, "void"), credit(3, "parse_failed"),
        credit(4, "matched", sender="bank-statement@local"),
    ])
    await db.commit()
    params = {"date_from": "2026-12-01", "date_to": "2026-12-01", "limit": 1}
    response = await async_client.get(URL, headers=headers, params=params)
    assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
    report = response.json()
    assert report["total"] == 8 and report["excluded_count"] == 2
    assert len(report["items"]) == 1 and report["items"][0]["counterparty"] == "Other"
    assert report["totals"] == [
        dict(account="BY1", currency="BYN", income="40.00", expense="21.05", net="18.95", count=4),
        dict(account="BY4", currency="BYN", income="0.00", expense="10.02", net="-10.02", count=1),
        dict(account="BY1", currency="USD", income="0.00", expense="10.02", net="-10.02", count=1),
    ]
    assert [(r["currency"], r["counterparty"], r["amount"]) for r in report["top_recipients"]] == [
        ("BYN", "Supplier", "30.07"), ("BYN", "Other", "1.00"), ("USD", "Supplier", "10.02"),
    ]
    assert "private" not in response.text
    for term in ("Supplier", "123456789", "BY0002", "00017", "Крепёж", "крепеж", "ГАЙКИ", "100%"):
        filtered = (await async_client.get(URL, headers=headers, params={
            **params, "direction": "expense", "q": term, "currency": "byn",
        })).json()
        assert filtered["total"] == (3 if term == "Supplier" else 4)
        assert not any(float(r["income"]) for r in filtered["totals"])
    assert (await async_client.get(URL, headers=headers, params={"q": "_"})).json()["total"] == 0
    income = (await async_client.get(URL, headers=headers, params={"direction": "income"})).json()
    assert income["total"] == 3 and not income["top_recipients"]
    assert income["totals"][0]["income"] == "40.00"
    assert (await async_client.get(URL, headers=headers, params={"limit": 101})).status_code == 422
    for path in (URL, URL + "/export"):
        assert (await async_client.get(path, headers=headers, params={
            "date_from": "2026-12-02", "date_to": "2026-12-01",
        })).status_code == 400
        assert (await async_client.get(path, headers=headers, params={"currency": "BYN1"})).status_code == 422


async def test_csv_all_pages_utf8_filtering_and_spreadsheet_safety(db, async_client, headers):
    db.add_all([debit(i) for i in range(251)])
    db.add_all([debit("formula", name="  =1+1"), debit("foreign", currency="USD"),
                credit("zero", "void"), credit("bad", "parse_failed")])
    await db.commit()
    params = {"direction": "expense", "currency": "byn", "q": "Гайки"}
    report = (await async_client.get(URL, headers=headers, params=params)).json()
    assert report["total"] == 252 and len(report["items"]) == 50
    result = await async_client.get(URL + "/export", headers=headers, params=params)
    assert result.status_code == 200 and result.headers["content-type"].startswith("text/csv")
    assert result.content.startswith(b"\xef\xbb\xbf") and "no-store" in result.headers["cache-control"]
    records = list(csv.DictReader(StringIO(result.content.decode("utf-8-sig")), delimiter=";"))
    assert len(records) == len({row["Запись"] for row in records}) == 252
    assert records[0]["Запись"] == report["items"][0]["key"]
    assert all(row["Назначение"] == 'Крепёж; "Гайки" 100%' for row in records)
    assert all(row["Приход"] == "" and row["Расход"] == "10,02" for row in records)
    assert any(row["Контрагент"] == "'  =1+1" for row in records)
    raw = await async_client.get(URL + "/export", headers=headers, params={"direction": "income"})
    excluded = list(csv.DictReader(StringIO(raw.content.decode("utf-8-sig")), delimiter=";"))
    assert len(excluded) == 2 and not any(row["Приход"] or row["Расход"] for row in excluded)
    empty = await async_client.get(URL + "/export", headers=headers, params={"q": "no-such-payee"})
    assert len(empty.text.splitlines()) == 1


async def test_same_minute_credits_on_different_accounts_and_balances_survive_linking(db, headers, async_client):
    variants = [
        INCOME, INCOME.replace("№BY1 ", "№BY9 "), INCOME.replace("500.31", "600.32"),
        INCOME.replace("BYN", "USD"),
    ]
    for i, body in enumerate(variants):
        db.add(IncomingMail(tenant_id=1, source_key=str(i), subject=Bank.SUBJECT_PREFIX, body_text=body,
                            received_at=NOW, sender_email=Bank.BANK_SENDER, message_id=f"<{i}@example.test>"))
    await db.commit()
    receipt, _ = await BankReceiptService.process_email(
        db, sender_email=Bank.BANK_SENDER, subject=Bank.SUBJECT_PREFIX, raw_body=INCOME, message_id=None,
    )
    saved = await async_client.post(URL + "/import-archive?dry_run=false", headers=headers)
    assert saved.json()["created"] == 4
    result = (await async_client.get(URL, headers=headers)).json()
    assert result["total"] == 4
    assert [row["income"] for row in result["totals"]] == ["200.02", "100.01", "100.01"]
    assert sum(row["receipt_id"] == receipt.id for row in result["items"]) == 1
    assert (await async_client.post(URL + "/import-archive", headers=headers)).json()["created"] == 0


@pytest.mark.parametrize("archive_first", [False, True])
async def test_deleting_void_receipt_does_not_restore_turnover(db, headers, async_client, archive_first):
    db.add(IncomingMail(tenant_id=1, source_key="1", subject=Bank.SUBJECT_PREFIX, body_text=INCOME,
                        received_at=NOW, sender_email=Bank.BANK_SENDER, message_id="<1@example.test>"))
    await db.commit()
    receipt, _ = await BankReceiptService.process_email(
        db, sender_email=Bank.BANK_SENDER, subject=Bank.SUBJECT_PREFIX, raw_body=INCOME, message_id="<1@example.test>",
    )
    archive = URL + "/import-archive?dry_run=false"
    if archive_first:
        await async_client.post(archive, headers=headers)
    await BankReceiptService.update_receipt_status(db, receipt_id=receipt.id, status="void")
    assert not (await async_client.get(URL, headers=headers)).json()["totals"]
    await BankReceiptService.delete_receipt(db, receipt_id=receipt.id)
    await async_client.post(archive, headers=headers)
    result = (await async_client.get(URL, headers=headers)).json()
    assert not result["totals"] and result["items"][0]["status"] == "void"
    assert result["excluded_count"] == result["total"] == 1


async def test_archive_preview_counts_duplicates_across_batches_and_limits_recipients(db, async_client, headers):
    for i in range(102):
        body = EXPENSE.replace("Supplier", f"Party-{i % 7}").replace("00023", str(i))
        db.add(IncomingMail(
            tenant_id=1, source_key=str(i), subject=DEBIT_PREFIX, body_text=body if i else EXPENSE,
            received_at=NOW, sender_email=Bank.BANK_SENDER,
        ))
    db.add(IncomingMail(tenant_id=1, source_key="copy", subject=DEBIT_PREFIX, body_text=EXPENSE,
                        received_at=NOW, sender_email=Bank.BANK_SENDER))
    await db.commit()
    url = URL + "/import-archive"
    preview = (await async_client.post(url, headers=headers)).json()
    saved = (await async_client.post(url + "?dry_run=false", headers=headers)).json()
    assert preview["created"] == 102 and preview["duplicates"] == 1
    assert {**preview, "dry_run": False} == saved
    report = (await async_client.get(URL, headers=headers)).json()
    assert report["total"] == 102 and len(report["top_recipients"]) == 5
    assert report["totals"][0]["expense"] == "10201.02"
