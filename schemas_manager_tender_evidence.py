"""Manager background verification of selected source documents."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from schemas_connector_tender_review import AnalyzedTenderFile
from schemas_tender_qualification import TenderExtractionStatus, TenderQualificationFact


class ManagerTenderEvidenceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_ids: list[Annotated[str, Field(min_length=1, max_length=300)]] = Field(min_length=1, max_length=8)


class ManagerTenderEvidenceReport(BaseModel):
    documents: list[AnalyzedTenderFile]
    unselected_count: int
    document_coverage_complete: bool
    analysis_status: TenderExtractionStatus
    findings: list[TenderQualificationFact]


class ManagerTenderEvidenceJob(BaseModel):
    job_id: str
    status: Literal["reading", "analyzing", "completed", "failed"]
    processed: int
    total: int
    report: ManagerTenderEvidenceReport | None = None
    error: str | None = None


class ManagerOrderEvidenceInput(ManagerTenderEvidenceInput):
    force: bool = False
    request_id: str | None = Field(default=None, pattern=r"^[a-fA-F0-9-]{32,36}$")


class TenderStudyFile(BaseModel):
    id: str
    name: str
    sha256: str | None = None


class TenderStudySummary(BaseModel):
    status: Literal["reading", "analyzing", "completed", "partial", "failed", "changed", "empty", "unknown"]
    checked_at: datetime | None = None
    processed: int = 0
    total: int = 0
    headline: str | None = None
    job_id: str | None = None


class TenderStudyState(BaseModel):
    order_id: int
    report_at: datetime | None = None
    summary: TenderStudySummary | None = None
    job: ManagerTenderEvidenceJob | None = None
    report: ManagerTenderEvidenceReport | None = None
    documents: list[TenderStudyFile] = Field(default_factory=list)
    document_inventory_complete: bool = False
    changes: list[str] = Field(default_factory=list)
    source_url: str | None = None
    selected_ids: list[str] = Field(default_factory=list)
    pending_ids: list[str] = Field(default_factory=list)
