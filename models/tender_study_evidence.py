"""Private evidence for an incoming order, separate from the public market."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Column, DateTime, Index, String
from sqlmodel import Field, SQLModel


class TenderStudyEvidence(SQLModel, table=True):
    __tablename__ = "tender_study_evidence"
    __table_args__ = (Index("ix_tender_study_evidence_lease", "lease_until"),)

    tenant_id: int = Field(primary_key=True)
    storefront_id: int = Field(primary_key=True)
    order_id: int = Field(primary_key=True, foreign_key="order.id", ondelete="CASCADE")
    source_key: str = Field(primary_key=True, max_length=64)
    status: str = Field(default="unknown", max_length=16)
    checked_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    processed: int = 0
    total: int = 0
    headline: str | None = Field(default=None, sa_column=Column(String(240)))
    job_id: str | None = Field(default=None, sa_column=Column(String(32)))
    lease_until: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    # Last attempt and observed inventory can change independently of the last good report.
    attempt: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    inventory: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    changes: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    result: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    requests: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
