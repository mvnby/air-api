"""Bank notices with an optional manual tag. Only BankReceipt may fund a Payment."""
from datetime import datetime
from decimal import Decimal
from enum import Enum

from sqlalchemy import CheckConstraint, Column, Numeric
from sqlmodel import Field, SQLModel


class BankExpenseCategory(str, Enum):
    TAXES = "taxes"
    EQUIPMENT = "equipment"
    MATERIALS = "materials"
    ADVERTISING = "advertising"
    LOGISTICS = "logistics"
    FUEL = "fuel"
    RENT = "rent"
    SERVICES = "services"
    PAYROLL = "payroll"
    BANK_FEES = "bank_fees"
    FSZN = "fszn"
    OWNER_DRAW = "owner_draw"
    INTERNAL_TRANSFER = "internal_transfer"
    OTHER = "other"


class BankMailOperation(SQLModel, table=True):
    __tablename__ = "bank_mail_operation"
    __table_args__ = (
        CheckConstraint("direction IN ('income','expense')", name="ck_bank_mail_direction"),
        CheckConstraint(
            "(parse_error IS NOT NULL AND amount IS NULL) OR "
            "(parse_error IS NULL AND amount IS NOT NULL AND amount > 0 AND currency IS NOT NULL)",
            name="ck_bank_mail_amount",
        ),
        CheckConstraint(
            "expense_category IS NULL OR (direction = 'expense' AND NOT voided AND parse_error IS NULL "
            f"AND expense_category IN {tuple(item.value for item in BankExpenseCategory)})",
            name="ck_bank_mail_expense_category",
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    fingerprint: str = Field(unique=True)
    receipt_fingerprint: str | None = None
    voided: bool = False
    message_id: str | None = Field(default=None, unique=True)
    direction: str
    expense_category: str | None = None
    occurred_at: datetime = Field(index=True)
    account: str | None = None
    amount: Decimal | None = Field(default=None, sa_column=Column(Numeric(20, 2)))
    currency: str | None = None
    counterparty: str | None = None
    counterparty_unp: str | None = None
    counterparty_account: str | None = None
    document_number: str | None = None
    purpose: str | None = None
    balance_after: Decimal | None = Field(default=None, sa_column=Column(Numeric(20, 2)))
    parse_error: str | None = None
    created_at: datetime = Field(default_factory=datetime.now)
