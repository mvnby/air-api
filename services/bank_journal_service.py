"""One filtered projection for the Manager journal, its analysis and accounting CSV."""
import csv
import json
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from io import StringIO

from sqlalchemy import Numeric, String, and_, case, cast, func, literal, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from models import BankMailOperation as Mail, BankReceipt as Receipt
from models.bank_mail_operation import BankExpenseCategory as Category
from schemas_bank_operations import (
    BankDirection, BankExpenseCategoryChange, BankExpenseCategoryOption, BankExpenseCategoryTotal,
    BankExpenseFilter, BankOperationListResponse, BankOperationRecipient, BankOperationResponse, BankOperationTotals,
)
from services.bank_email_parser_service import BankEmailParserService

_CYRILLIC = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯІЎё"
_CATEGORY_LABELS = {
    Category.TAXES: "Налоги",
    Category.EQUIPMENT: "Оборудование",
    Category.MATERIALS: "Материалы",
    Category.ADVERTISING: "Реклама",
    Category.LOGISTICS: "Логистика",
    Category.FUEL: "Топливо",
    Category.RENT: "Аренда",
    Category.SERVICES: "Услуги",
    Category.PAYROLL: "Зарплата",
    Category.BANK_FEES: "Комиссия банка",
    Category.FSZN: "Взносы ФСЗН",
    Category.OWNER_DRAW: "Вывод дохода ИП",
    Category.INTERNAL_TRANSFER: "Внутренний перевод",
    Category.OTHER: "Другое",
}


class ExpenseCategoryConflict(Exception):
    """Another session changed this debit after the journal was loaded."""


@dataclass(frozen=True)
class BankJournalFilter:
    date_from: date | None = None
    date_to: date | None = None
    direction: BankDirection | None = None
    currency: str | None = None
    q: str = ""
    category: BankExpenseFilter | None = None


def _movements(filters: BankJournalFilter):
    # Existing email receipts are visible immediately, including their current
    # order/void state. An archive copy must never double-count the same income.
    bank = and_(Receipt.sender_email == BankEmailParserService.BANK_SENDER,
                Receipt.operation_type == "incoming_funds")
    receipts = select(
        (literal("receipt:") + cast(Receipt.id, String)).label("key"),
        literal("income").label("direction"),
        func.coalesce(Receipt.received_at, Receipt.email_date, Receipt.created_at).label("occurred_at"),
        Receipt.our_account.label("account"), cast(Receipt.amount, Numeric(20, 2)).label("amount"),
        Receipt.currency, Receipt.payer_name.label("counterparty"), Receipt.payer_unp.label("counterparty_unp"),
        Receipt.payer_account.label("counterparty_account"), Receipt.payment_document_number.label("document_number"),
        Receipt.payment_purpose.label("purpose"),
        cast(Receipt.account_balance_after, Numeric(20, 2)).label("balance_after"),
        case((Receipt.status == "void", "void"),
             (or_(Receipt.status == "parse_failed", Receipt.amount <= 0), "parse_failed"),
             else_="posted").label("status"),
        Receipt.id.label("receipt_id"), Receipt.matched_order_id,
        literal(None, String).label("expense_category"),
    ).where(bank)
    same_receipt = and_(
        Receipt.fingerprint == Mail.receipt_fingerprint,
        or_(Mail.parse_error.is_not(None), and_(
            Receipt.our_account == Mail.account, Receipt.currency == Mail.currency,
            Receipt.payer_account == Mail.counterparty_account,
            cast(Receipt.account_balance_after, Numeric(20, 2)) == Mail.balance_after,
        )),
    )
    already_linked = select(Receipt.id).where(
        bank, or_(same_receipt, Receipt.message_id == Mail.message_id),
    ).exists()
    indexed = select(
        literal("mail:") + cast(Mail.id, String), Mail.direction, Mail.occurred_at, Mail.account, Mail.amount,
        Mail.currency, Mail.counterparty, Mail.counterparty_unp, Mail.counterparty_account, Mail.document_number,
        Mail.purpose, Mail.balance_after,
        case((Mail.voided, "void"), (Mail.parse_error.is_not(None), "parse_failed"), else_="posted"),
        literal(None), literal(None), Mail.expense_category,
    ).where(or_(Mail.direction == "expense", ~already_linked))
    source = union_all(receipts, indexed).subquery()
    c = source.c
    query = select(source)
    if filters.date_from:
        query = query.where(c.occurred_at >= datetime.combine(filters.date_from, time.min))
    if filters.date_to:
        query = query.where(c.occurred_at <= datetime.combine(filters.date_to, time.max))
    if filters.direction:
        query = query.where(c.direction == filters.direction)
    if filters.currency:
        query = query.where(c.currency == filters.currency)
    if filters.category:
        query = query.where(
            c.direction == "expense", c.status == "posted",
            c.expense_category.is_(None) if filters.category == "uncategorized"
            else c.expense_category == filters.category.value,
        )
    if filters.q:
        # PostgreSQL with LC_CTYPE=C only lowercases ASCII. Use the same
        # Cyrillic folding for the query and stored text on every installation.
        term = filters.q.lower().replace("ё", "е")
        columns = (c.account, c.counterparty, c.counterparty_unp, c.counterparty_account, c.purpose, c.document_number)
        query = query.where(or_(*(
            func.lower(func.translate(column, _CYRILLIC, _CYRILLIC.lower().replace("ё", "е"))).contains(
                term, autoescape=True,
            ) for column in columns
        )))
    return query


def _ordered(source):
    return select(source).order_by(source.c.occurred_at.desc(), source.c.key.desc())


def _row_set(statement):
    # Only the bounded page and grouped results are serialized. Read raw JSON
    # text so the default JSON decoder never rounds a Numeric to a float.
    rows = statement.subquery()
    return select(cast(func.json_agg(rows.table_valued()), String)).scalar_subquery()


def _report_query(filters: BankJournalFilter, page: int, limit: int):
    # Reuse the filtered source in one PostgreSQL statement. Under READ COMMITTED
    # separate reads could lose a debit between counting it and loading the page.
    source = _movements(filters).cte("movements")
    c = source.c
    posted = c.status == "posted"
    expenses = and_(posted, c.direction == "expense")
    accounts = select(
        c.account, c.currency, func.count().label("size"), func.count().filter(posted).label("included"),
        func.sum(c.amount).filter(posted, c.direction == "income").label("income"),
        func.sum(c.amount).filter(expenses).label("expense"),
    ).group_by(c.account, c.currency).order_by(c.currency, c.account)
    categories = select(
        c.currency, c.expense_category.label("category"), func.sum(c.amount).label("amount"),
        func.count().label("count"),
    ).where(expenses).group_by(c.currency, c.expense_category).order_by(
        c.currency, func.sum(c.amount).desc(), c.expense_category,
    )
    rank = func.row_number().over(
        partition_by=c.currency, order_by=(func.sum(c.amount).desc(), c.counterparty, c.counterparty_unp),
    )
    ranked = select(
        c.currency, c.counterparty, c.counterparty_unp, func.sum(c.amount).label("amount"),
        func.count().label("count"), rank.label("rank"),
    ).where(expenses).group_by(c.currency, c.counterparty, c.counterparty_unp).subquery()
    top = select(
        ranked.c.currency, ranked.c.counterparty, ranked.c.counterparty_unp, ranked.c.amount, ranked.c.count,
    ).where(ranked.c.rank <= 5).order_by(ranked.c.currency, ranked.c.rank)
    items = _ordered(source).offset((page - 1) * limit).limit(limit)
    return select(_row_set(accounts), _row_set(categories), _row_set(top), _row_set(items))


def _money(amount: Decimal) -> str:
    return format(amount, ".2f")


def _item(row) -> BankOperationResponse:
    error = row["status"] == "parse_failed"
    return BankOperationResponse(**{
        **row, "amount": None if error or row["amount"] is None else _money(row["amount"]),
        "currency": None if error else row["currency"],
        "balance_after": _money(row["balance_after"]) if row["balance_after"] is not None and not error else None,
        "parse_error": "Не удалось разобрать уведомление банка. Проверьте исходное письмо." if error else None,
    })


def _cell(value: str | None) -> str:
    # Treat free text from an email as data, including after a leading space.
    text = (value or "").replace("\r", " ").replace("\n", " ").replace("\t", " ")
    return "'" + text if text.lstrip(" \ufeff").startswith(("=", "+", "-", "@")) else text


_CSV_HEADER = (
    "Дата и время (Минск)", "Операция", "Наш счёт", "Валюта", "Приход", "Расход", "Контрагент",
    "УНП", "Счёт контрагента", "Назначение", "Номер документа", "Остаток после операции",
    "Заказ", "Статус", "Запись", "Категория расхода",
)


def _csv_item(row):
    posted = row.status == "posted"
    income = row.direction == "income"
    amount = _money(row.amount).replace(".", ",") if posted else ""
    return (
        row.occurred_at.strftime("%d.%m.%Y %H:%M"), "Приход" if income else "Расход", _cell(row.account),
        _cell(row.currency) if row.status != "parse_failed" else "", amount if income else "", "" if income else amount,
        _cell(row.counterparty), _cell(row.counterparty_unp), _cell(row.counterparty_account),
        _cell(row.purpose), _cell(row.document_number),
        _money(row.balance_after).replace(".", ",") if posted and row.balance_after is not None else "",
        row.matched_order_id or "", {"void": "Аннулировано", "parse_failed": "Ошибка разбора",
                                    "posted": "Учтено"}[row.status], row.key,
        _CATEGORY_LABELS.get(row.expense_category, "Без категории") if posted and not income else "",
    )


class BankJournalService:
    @staticmethod
    async def set_expense_category(session: AsyncSession, operation_key: str,
                                   change: BankExpenseCategoryChange) -> bool:
        # Journal keys are namespaced. An unrelated receipt can have the same numeric id.
        operation_id = int(operation_key.removeprefix("mail:"))
        if operation_id > 2_147_483_647:
            return False
        entry = await session.scalar(select(Mail).where(
            Mail.id == operation_id, Mail.direction == "expense", Mail.parse_error.is_(None), ~Mail.voided,
        ).with_for_update().execution_options(populate_existing=True))
        if entry is None:
            return False
        target = change.category.value if change.category else None
        if entry.expense_category != target:
            if entry.expense_category != change.expected_category:
                raise ExpenseCategoryConflict
            entry.expense_category = target
        await session.commit()
        return True

    @staticmethod
    async def list_operations(session: AsyncSession, filters: BankJournalFilter, *,
                              page: int, limit: int) -> BankOperationListResponse:
        snapshot = (await session.execute(_report_query(filters, page, limit))).one()
        groups, categories, recipients, rows = (
            json.loads(data, parse_float=Decimal) if data else [] for data in snapshot
        )
        totals = []
        for group in groups:
            if group["included"]:
                income = group["income"] or Decimal(0)
                expense = group["expense"] or Decimal(0)
                totals.append(BankOperationTotals(
                    account=group["account"], currency=group["currency"], count=group["included"],
                    income=_money(income), expense=_money(expense), net=_money(income - expense),
                ))

        return BankOperationListResponse(
            items=[_item(row) for row in rows], total=sum(group["size"] for group in groups), page=page, limit=limit,
            totals=totals,
            top_recipients=[BankOperationRecipient(**{**row, "amount": _money(row["amount"])})
                            for row in recipients],
            expense_categories=[BankExpenseCategoryOption(code=code, label=label)
                                for code, label in _CATEGORY_LABELS.items()],
            category_totals=[BankExpenseCategoryTotal(**{**row, "amount": _money(row["amount"])})
                             for row in categories],
            excluded_count=sum(group["size"] - group["included"] for group in groups),
        )

    @staticmethod
    async def csv_rows(session: AsyncSession, filters: BankJournalFilter):
        result = await session.stream(_ordered(_movements(filters).subquery()).execution_options(yield_per=250))
        try:
            buffer = StringIO(newline="")
            writer = csv.writer(buffer, delimiter=";")
            buffer.write("\ufeff")
            writer.writerow(_CSV_HEADER)
            async for partition in result.partitions(250):
                writer.writerows(map(_csv_item, partition))
                yield buffer.getvalue()
                buffer.seek(0)
                buffer.truncate()
            if buffer.tell():
                yield buffer.getvalue()
        finally:
            await result.close()
