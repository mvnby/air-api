"""Kitlane contracts for native commercial offers on saved order proposals."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from modules.documents.api.schemas import DocumentCustomerReadiness
from modules.documents.domain.offer_terms import OfferDetails, OfferTermsPatch, SavedOfferDetails, SavedOfferTerms
from schemas_connector_mcp import ConnectorInput, WriteInput


REVISION = "^[a-f0-9]{64}$"


class OfferTermProfilesInput(ConnectorInput):
    legal_entity_id: int = Field(gt=0)


class ServiceOfferReadInput(ConnectorInput):
    document_id: int = Field(gt=0)


class ServiceOfferPrepareInput(WriteInput):
    order_id: int = Field(gt=0)
    proposal_id: int = Field(gt=0)
    expected_version: str = Field(pattern=REVISION, description="Current saved proposal version")
    issue_date: date
    legal_entity_id: int | None = Field(default=None, gt=0)
    template_id: int | None = Field(default=None, gt=0)
    offer_terms: OfferTermsPatch = Field(default_factory=OfferTermsPatch)
    offer_details: OfferDetails | None = None
    replaces_document_id: int | None = Field(default=None, gt=0)
    expected_document_revision: str | None = Field(default=None, pattern=REVISION)

    @model_validator(mode="after")
    def verify_replacement(self):
        if bool(self.replaces_document_id) != bool(self.expected_document_revision):
            raise ValueError("Specify replaces_document_id with expected_document_revision")
        if self.replaces_document_id is not None and self.offer_details is not None:
            raise ValueError("A correction inherits offer_details; preview an explicit refresh to update them")
        return self


class OrderOfferPrepareInput(ServiceOfferPrepareInput):
    offer_terms: OfferTermsPatch | None = Field(
        default=None,
        description="Supply blocks only with a template that supports editable offer terms. Omit to use the template defaults.",
    )


class ServiceOfferUpdateInput(ServiceOfferReadInput, WriteInput):
    expected_document_revision: str = Field(pattern=REVISION)
    offer_terms: OfferTermsPatch
    reset_editable_copy: bool = False


class ServiceOfferRefreshPreviewInput(ServiceOfferReadInput):
    offer_details: OfferDetails | None = Field(default=None,
        description="Omit to reread the same saved equipment IDs. Provide an explicit selection to change equipment or source.")
    refresh_default_terms: bool = Field(default=False,
        description="Preview or apply current reviewed order defaults while retaining custom and hidden blocks")


class ServiceOfferRefreshInput(ServiceOfferRefreshPreviewInput, WriteInput):
    expected_document_revision: str = Field(pattern=REVISION)
    expected_version: str = Field(pattern=REVISION)
    expected_refresh_version: str = Field(pattern=REVISION)
    reset_editable_copy: bool = False


class ServiceOfferFileInput(ServiceOfferReadInput):
    document_revision: str = Field(pattern=REVISION)
    format: Literal["docx", "pdf"]


class ServiceOfferFileResult(BaseModel):
    document_id: int
    document_revision: str
    filename: str
    mime_type: str
    size: int
    sha256: str
    is_preview: bool
    manager_url: str


class ServiceOfferLine(BaseModel):
    kind: str
    title: str
    quantity: str
    unit: str
    unit_price: str
    amount: str


class ServiceOfferResult(BaseModel):
    order_id: int
    proposal_id: int | None
    document_id: int
    document_type: Literal["offer"] = "offer"
    customer_id: int | None
    legal_entity_id: int
    template_id: int
    template_version_id: int
    status: str
    issue_date: date
    number: str
    replaces_document_id: int | None
    proposal_version: str | None
    current_proposal_version: str | None
    document_revision: str
    stale: bool | None
    source_issue_block: str | None = None
    issue_action_block: str | None = None
    replacement_draft_id: int | None = None
    readiness: DocumentCustomerReadiness
    total_byn: str
    vat_label: str
    lines: list[ServiceOfferLine]
    offer_terms: SavedOfferTerms | None
    offer_details: SavedOfferDetails | None
    manager_url: str


class ServiceOfferChange(BaseModel):
    field: str
    before: str | list[ServiceOfferLine] | SavedOfferDetails | None
    after: str | list[ServiceOfferLine] | SavedOfferDetails | None


class ServiceOfferRefreshPreview(BaseModel):
    document_id: int
    document_revision: str
    proposal_version: str
    refresh_version: str
    changes: list[ServiceOfferChange]
