"""Proposal schemas and permissions on the MCP HTTP surface."""

import pytest
from pydantic import ValidationError

from schemas_connector_order_proposals import ProductLineAdd
from services.connector_order_proposals import ConnectorProposalConflict, ORDER_PROPOSAL_TOOLS
from tests.unit.test_connector_mcp_transport import _rpc, mcp_client


def test_fractional_product_price_is_rejected_without_rounding():
    with pytest.raises(ValidationError, match="fractional"):
        ProductLineAdd(action="add_product", title="Товар", quantity=1, price=100.25)


@pytest.mark.asyncio
async def test_proposal_tools_list_required_versions_and_preserve_scope(mcp_client, monkeypatch):
    client, access, _, _ = mcp_client
    names = {tool["name"]: tool for tool in (await _rpc(client, "tools/list")).json()["result"]["tools"]}
    assert ORDER_PROPOSAL_TOOLS <= names.keys()
    edit = names["edit_order_proposal_lines"]
    assert edit["annotations"]["destructiveHint"]
    assert names["preview_order_proposal_lines"]["annotations"]["readOnlyHint"]
    assert edit["_meta"]["securitySchemes"][0]["scopes"] == ["kitlane:read", "kitlane:orders:write"]
    assert {
        "idempotency_key", "order_id", "proposal_id", "expected_proposals_version", "expected_proposal_version", "changes",
    } == set(edit["inputSchema"]["required"])
    args = {"name": "get_order_proposals", "arguments": {"order_id": 41}}
    denied = (await _rpc(client, "tools/call", args)).json()["result"]
    assert denied["structuredContent"]["error"]["code"] == "insufficient_scope"

    async def conflict(*_args, **_kwargs):
        raise ConnectorProposalConflict(
            "The order changed", code="version_conflict", order_id=41, proposal_id=10,
            proposals_version="a" * 64, proposal_version="b" * 64, selected_proposal_id=12,
            next_step="get_order_proposals",
        )

    monkeypatch.setattr("services.connector_mcp.execute_tool", conflict)
    access["token-one"].add("kitlane:orders:write")
    response = (await _rpc(client, "tools/call", args)).json()["result"]
    assert response["structuredContent"]["error"]["status"] == 409
    assert response["structuredContent"]["selected_proposal_id"] == 12
    assert response["structuredContent"]["next_step"] == "get_order_proposals"
