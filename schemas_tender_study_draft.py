"""The draft stores partial form values. Only source-apply validates a business decision."""
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from schemas_belzakupki_enrichment import ManagerOrderSourcePreview
from schemas_manager_tender_evidence import ManagerTenderEvidenceInput, TenderStudyState


class TenderStudyDraftResponse(BaseModel):
    order_id: int
    version: int
    preview: ManagerOrderSourcePreview | None = None
    values: dict[str, Any] = Field(default_factory=dict)
    status: Literal["new", "ready", "analyzing", "uncertain", "failed"]
    error: str | None = None
    study: TenderStudyState | None = None


class _Partial(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Equipment(_Partial):
    brand: str | None = None
    model: str | None = None
    quantity: float | Literal[""] | None = None


class _Object(_Partial):
    address: str
    equipment: list[_Equipment]


class _Values(_Partial):
    # Allow incomplete requisites and transient numeric input while typing.
    customer_action: Literal["skip", "create", "existing"] = "skip"
    customer_id: int | None = None
    selected_customer_name: str | None = None
    customer: dict[Literal["name", "inn", "type", "phone", "email", "legal_address",
                           "bank_name", "bic", "iban"], str | None] = Field(default_factory=dict)
    related_customer_selected: bool = False
    document_ids: list[str] = Field(default_factory=list)
    scenario_key: str = ""
    scenario_changed: bool = False
    work_summary: str = ""
    equipment_details: str = ""
    objects: list[_Object] = Field(default_factory=list)
    submission: dict[Literal["method", "email", "url", "source", "evidence"], str | None] = Field(default_factory=dict)
    analyzed_document_ids: list[str] = Field(default_factory=list)
    analysis_source: Literal["source", "ai", "reviewed"] = "source"
    drafts_changed: bool = False
    edited_fields: list[str] = Field(default_factory=list)


class TenderDraftSave(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=0)
    values: dict[str, Any]

    @field_validator("values")
    @classmethod
    def bounded(cls, values):
        if len(json.dumps(values, ensure_ascii=False, allow_nan=False).encode()) > 256 * 1024:
            raise ValueError("Черновик слишком большой")
        _Values.model_validate(values)
        return values


class TenderDraftAnalyze(ManagerTenderEvidenceInput):
    expected_version: int = Field(ge=0)
    force: bool = False
