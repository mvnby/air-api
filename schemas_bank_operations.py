"""Owner-only bank mail journal. Monetary values are exact decimal strings."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from models.bank_mail_operation import BankExpenseCategory

BankDirection = Literal["income", "expense"]
BankExpenseFilter = BankExpenseCategory | Literal["uncategorized"]


class BankExpenseCategoryChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: BankExpenseCategory | None
    expected_category: BankExpenseCategory | None


class BankExpenseCategoryOption(BaseModel):
    code: BankExpenseCategory
    label: str


class BankExpenseCategoryTotal(BaseModel):
    category: BankExpenseCategory | None
    currency: str
    amount: str
    count: int


class BankOperationResponse(BaseModel):
    key: str
    direction: BankDirection
    expense_category: BankExpenseCategory | None
    occurred_at: datetime
    account: str | None
    amount: str | None
    currency: str | None
    counterparty: str | None
    counterparty_unp: str | None
    counterparty_account: str | None
    document_number: str | None
    purpose: str | None
    balance_after: str | None
    status: Literal["posted", "parse_failed", "void"]
    receipt_id: int | None
    matched_order_id: int | None
    parse_error: str | None


class BankOperationTotals(BaseModel):
    account: str | None
    currency: str
    income: str
    expense: str
    net: str
    count: int


class BankOperationRecipient(BaseModel):
    counterparty: str
    counterparty_unp: str | None
    currency: str
    amount: str
    count: int


class BankOperationListResponse(BaseModel):
    items: list[BankOperationResponse]
    total: int
    page: int
    limit: int
    totals: list[BankOperationTotals]
    top_recipients: list[BankOperationRecipient]
    expense_categories: list[BankExpenseCategoryOption]
    category_totals: list[BankExpenseCategoryTotal]
    excluded_count: int


class BankArchiveImportResponse(BaseModel):
    processed: int
    created: int
    duplicates: int
    failed: int
    dry_run: bool
