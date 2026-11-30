from pydantic import BaseModel, Field

from schemas_connector_mcp import WriteInput


class CustomerChangeInput(WriteInput):
    customer_id: int = Field(gt=0)
    expected_customer_id: int | None = Field(gt=0, description="Previous saved ID, or null for an unassigned request")
    expected_version: int = Field(ge=0)


class OrderCustomerChangeInput(CustomerChangeInput):
    order_id: int = Field(gt=0)


class IncomingCustomerChangeInput(CustomerChangeInput):
    lead_id: int = Field(gt=0)


class CustomerChangeResult(BaseModel):
    order_id: int | None = None
    lead_id: int | None = None
    customer_id: int
    customer_name: str
    version: int
    stale_draft_ids: list[int] = Field(default_factory=list)
    manager_url: str
