from __future__ import annotations

from datetime import date
from typing import Literal, Annotated
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from modules.documents.domain.business_terms import (
    CONTRACT_SCENARIOS,
    PAYMENT_DAY_KINDS,
    PAYMENT_DUE_EVENTS,
)


class PaymentScheduleItemPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: Decimal | None = Field(default=None, gt=0, decimal_places=2, max_digits=16)
    category: Literal["equipment", "materials", "work"] | None = None
    line_ids: list[Annotated[str, Field(pattern=r"^(product|service):[1-9][0-9]*$")]] = Field(default_factory=list, max_length=500)
    share_percent: Decimal | None = Field(default=None, gt=0, le=100, max_digits=5, decimal_places=2)
    due_event: str = Field(pattern="^(" + "|".join(sorted(PAYMENT_DUE_EVENTS)) + ")$")
    due_days: int | None = Field(default=None, ge=1, le=3650)
    due_day_kind: str = Field(
        default="calendar",
        pattern="^(" + "|".join(sorted(PAYMENT_DAY_KINDS)) + ")$",
    )
    note: str | None = Field(default=None, max_length=1000)


class BusinessDocumentTermsPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contract_scenario: str | None = Field(
        default=None,
        pattern="^(" + "|".join(sorted(CONTRACT_SCENARIOS)) + ")$",
    )
    payment_mode: Literal["percent", "fixed", "category"] = "percent"
    payment_profile: Literal["budget_postpay", "prepay", "postpay", "mixed", "supply_installation"] | None = None
    funding_source: Literal["own", "republican_budget", "manual"] | None = None
    funding_text: str | None = Field(default=None, max_length=2000)
    subject: str | None = Field(default=None, max_length=2000)
    delivery_deadline: date | None = None
    performance_deadline: date | None = None
    valid_until: date | None = None
    additional_conditions: str | None = Field(default=None, max_length=8000)
    additional_conditions_overridden: bool = False
    payment_schedule: list[PaymentScheduleItemPayload] = Field(
        default_factory=list, max_length=20
    )
    goods_warranty_months: int | None = Field(default=None, ge=0, le=240)
    goods_warranty_terms: str | None = Field(default=None, max_length=4000)
    work_warranty_months: int | None = Field(default=None, ge=0, le=240)
    work_warranty_terms: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def validate_schedule(self) -> "BusinessDocumentTermsPayload":
        for item in self.payment_schedule:
            if ((item.share_percent is not None) != (self.payment_mode == "percent")
                    or (item.amount is not None) != (self.payment_mode == "fixed")
                    or (item.category is not None) != (self.payment_mode == "category")
                    or (item.line_ids and self.payment_mode != "category")):
                raise ValueError("Этап оплаты не соответствует режиму графика")
        if self.payment_mode == "percent" and self.payment_schedule and sum(
            item.share_percent for item in self.payment_schedule
        ) != Decimal("100"):
            raise ValueError("График оплаты должен составлять ровно 100%")
        return self


class ActTermsPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    result_text: str | None = Field(default=None, max_length=8000)
    claims_status: str = Field(default="none", pattern="^(none|present)$")
    claims_text: str | None = Field(default=None, max_length=8000)
    acceptance_deadline: date | None = None

    @model_validator(mode="after")
    def validate_claims(self) -> "ActTermsPayload":
        if self.claims_status == "present" and not str(self.claims_text or "").strip():
            raise ValueError("При наличии замечаний укажите их текст")
        return self


class ContractPaymentLine(BaseModel):
    id: str
    title: str
    category: str | None
    amount: str


class ContractPaymentPreview(BaseModel):
    total: str
    remaining: str
    amounts: list[str]
    lines: list[ContractPaymentLine]
    proposal_version: str | None
    error: str | None
    profiles: dict[str, BusinessDocumentTermsPayload]
    summary: str
    payer_name: str
    funding_label: str


class ContractPaymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    proposal_id: int | None = Field(default=None, gt=0)
    document_id: int | None = Field(default=None, gt=0)
    refresh_proposal: bool = False
    business_terms: BusinessDocumentTermsPayload = Field(default_factory=BusinessDocumentTermsPayload)
    scope_service_line_ids: list[int] = Field(default_factory=list)
    scope_service_line_quantities: dict[int, int] = Field(default_factory=dict)
    scope_product_line_ids: list[int] | None = None
