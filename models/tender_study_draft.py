"""Private, editable source preview, separate from approved CRM fields."""
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Column, DateTime
from sqlmodel import Field, SQLModel

from models.tenancy import utc_now


class TenderStudyDraft(SQLModel, table=True):
    __tablename__ = "tender_study_draft"

    tenant_id: int = Field(primary_key=True)
    storefront_id: int = Field(primary_key=True)
    order_id: int = Field(primary_key=True, foreign_key="order.id", ondelete="CASCADE")
    version: int = 0
    source_key: str = Field(max_length=64)
    preview: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON, nullable=True))
    hashes: dict[str, str] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    fields: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    status: str = Field(default="ready", max_length=16)
    token: str | None = Field(default=None, max_length=32)
    fingerprint: str | None = Field(default=None, max_length=64)
    error: str | None = Field(default=None, max_length=500)
    updated_at: datetime = Field(default_factory=utc_now, sa_column=Column(DateTime(timezone=True), nullable=False))
