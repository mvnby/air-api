"""MCP contracts for the order proposal set and its commercial lines."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, StringConstraints, model_validator

from schemas_connector_mcp import ConnectorInput, OrderIdInput, WriteInput
from services.service_estimate_money import exact_money


Version = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
ProposalName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
LineTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
LineUnit = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Quantity = Annotated[int, Field(gt=0, le=1000000)]
ProductPrice = Annotated[int, Field(ge=0, le=2147483647)]
ServicePrice = Annotated[
    Decimal, Field(ge=0, max_digits=14, decimal_places=2), AfterValidator(exact_money)
]


class OrderProposalsInput(OrderIdInput):
    proposal_id: int | None = Field(default=None, gt=0)


class ProposalSetWriteInput(OrderIdInput, WriteInput):
    expected_proposals_version: Version


class ProposalCreateInput(ProposalSetWriteInput):
    name: ProposalName | None = None


class ProposalTargetWriteInput(ProposalSetWriteInput):
    proposal_id: int = Field(gt=0)


class ProposalDuplicateInput(ProposalTargetWriteInput):
    expected_proposal_version: Version
    name: ProposalName | None = None


class ProposalRenameInput(ProposalTargetWriteInput):
    name: ProposalName


class ProductLineAdd(ConnectorInput):
    action: Literal["add_product"]
    product_id: int | None = Field(default=None, gt=0)
    title: LineTitle | None = None
    description: str | None = Field(default=None, max_length=2000)
    quantity: Quantity
    price: ProductPrice | None = None
    use_catalog_price: bool = False

    @model_validator(mode="after")
    def check_product(self):
        if (self.product_id is None) == (self.title is None):
            raise ValueError("Choose a catalog product_id or a manual product title")
        if (self.price is not None) == self.use_catalog_price:
            raise ValueError("Supply the agreed price or request the current catalog price")
        if self.use_catalog_price and self.product_id is None:
            raise ValueError("A manual product needs an explicit price")
        return self


class ProductLineUpdate(ConnectorInput):
    action: Literal["update_product"]
    line_id: int = Field(gt=0)
    title: LineTitle | None = None
    description: str | None = Field(default=None, max_length=2000)
    quantity: Quantity | None = None
    price: ProductPrice | None = None
    use_catalog_price: bool = False

    @model_validator(mode="after")
    def check_patch(self):
        if self.price is not None and self.use_catalog_price:
            raise ValueError("Choose either an agreed price or the catalog price")
        if not ("description" in self.model_fields_set or any(
            value is not None for value in (self.title, self.quantity, self.price)
        ) or self.use_catalog_price):
            raise ValueError("Supply at least one product line change")
        return self


class ServiceLineAdd(ConnectorInput):
    action: Literal["add_service"]
    service_id: int | None = Field(default=None, gt=0)
    title: LineTitle
    description: str | None = Field(default=None, max_length=10000)
    unit: LineUnit
    quantity: Quantity
    price: ServicePrice


class ServiceLineUpdate(ConnectorInput):
    action: Literal["update_service"]
    line_id: int = Field(gt=0)
    title: LineTitle | None = None
    description: str | None = Field(default=None, max_length=10000)
    unit: LineUnit | None = None
    quantity: Quantity | None = None
    price: ServicePrice | None = None

    @model_validator(mode="after")
    def check_patch(self):
        if "description" not in self.model_fields_set and all(
            value is None for value in (self.title, self.unit, self.quantity, self.price)
        ):
            raise ValueError("Supply at least one service line change")
        return self


class LineDelete(ConnectorInput):
    action: Literal["delete_product", "delete_service"]
    line_id: int = Field(gt=0)


LineChange = Annotated[
    ProductLineAdd | ProductLineUpdate | ServiceLineAdd | ServiceLineUpdate | LineDelete,
    Field(discriminator="action"),
]


class ProposalLinePreviewInput(OrderIdInput):
    proposal_id: int = Field(gt=0)
    expected_proposals_version: Version
    expected_proposal_version: Version
    changes: list[LineChange] = Field(min_length=1, max_length=20)


class ProposalLinePatchInput(ProposalLinePreviewInput, WriteInput):
    expected_preview_fingerprint: Version | None = None


ProposalAction = Literal["duplicate", "rename", "select", "archive", "edit_lines"]


class ProposalActionAvailability(BaseModel):
    allowed: bool
    reason: str | None = None


class ProposalSummary(BaseModel):
    id: int
    name: str
    status: str
    is_selected: bool
    is_archived: bool
    sort_order: int
    archive_selects_proposal_id: int | None = None
    actions: dict[ProposalAction, ProposalActionAvailability]


class ProposalLineSnapshot(BaseModel):
    id: int | None = None
    product_id: int | None = None
    service_id: int | None = None
    title: str
    description: str | None = None
    unit: str
    quantity: int
    price_byn: Decimal
    line_total_byn: Decimal
    installation_estimate_revision_id: int | None = None
    installation_included: bool = False


class ConnectorProposalDetail(ProposalSummary):
    proposal_version: Version
    products: list[ProposalLineSnapshot]
    services: list[ProposalLineSnapshot]
    total_byn: Decimal


class OrderProposalsResult(BaseModel):
    order_id: int
    order_status: str
    workflow_type: str
    service_type: str | None
    selected_proposal_id: int | None
    proposals_version: Version
    create: ProposalActionAvailability
    proposals: list[ProposalSummary]
    proposal: ConnectorProposalDetail | None = None
    manager_url: str


class ProposalLineDiff(BaseModel):
    action: str
    before: ProposalLineSnapshot | None
    after: ProposalLineSnapshot | None
    price_source: Literal["negotiated", "shared_product", "tenant_offer"] | None = None


class ProposalLinePreview(BaseModel):
    order_id: int
    proposal_id: int
    proposals_version: Version
    proposal_version: Version
    preview_fingerprint: Version
    previous_total_byn: Decimal
    total_byn: Decimal
    changes: list[ProposalLineDiff]


class ProposalCommandResult(BaseModel):
    action: Literal["create", "duplicate", "rename", "select", "archive", "edit_lines"]
    order_id: int
    proposal_id: int
    proposal_status: str
    selected_proposal_id: int | None
    proposals_version: Version
    proposal_version: Version
    total_byn: Decimal
    manager_url: str
