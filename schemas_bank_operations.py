"""Owner-only bank mail journal. Monetary values are exact decimal strings."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

BankDirection = Literal["income", "expense"]


class BankOperationResponse(BaseModel):
    key: str
    direction: BankDirection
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
    excluded_count: int


class BankArchiveImportResponse(BaseModel):
    processed: int
    created: int
    duplicates: int
    failed: int
    dry_run: bool
