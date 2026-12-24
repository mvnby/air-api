import pytest

from core.config import settings
from models import OrderDocument
from tests.integration.test_managed_document_lifecycle import _seed
from tests.integration.test_manager_document_system_api import BASE, _legacy_owner_headers
from tests.integration.test_manager_repair_contract_warranty import create_repair_template


@pytest.mark.asyncio
async def test_selected_funding_on_legacy_draft_blocks_issue_before_numbering(
    db, async_client, tmp_path, monkeypatch,
):
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_STORAGE_PROVIDER", "local")
    monkeypatch.setattr(settings, "SERVICE_ATTACHMENT_LOCAL_DIR", str(tmp_path / "private-documents"))
    scope, order, issuer, storage, _ = await _seed(db, tmp_path)
    template = await create_repair_template(db, scope, issuer, storage)
    headers = await _legacy_owner_headers(async_client)
    response = await async_client.post(f"{BASE}/orders/{order.id}/documents/drafts", headers=headers, json={
        "legal_entity_id": issuer.id, "template_id": template.id,
        "document_type": "contract", "issue_date": "2026-06-02",
        "business_terms": {
            "contract_scenario": "repair",
            "payment_schedule": [{"share_percent": 100, "due_event": "before_work"}],
        },
    })
    assert response.status_code == 200, response.text
    assert response.json()["customer_readiness"]["can_issue"]
    document_id = response.json()["id"]
    url = f"{BASE}/documents/{document_id}"
    params_url = f"{url}/draft/parameters"
    params = (await async_client.get(params_url, headers=headers)).json()
    params["business_terms"].update(
        funding_source="republican_budget", payment_profile="budget_postpay",
        payment_schedule=[{"share_percent": 100, "due_event": "after_act"}],
    )
    changed = await async_client.patch(params_url, headers=headers, json={
        "expected_revision": params["revision"], "business_terms": params["business_terms"],
    })
    assert changed.status_code == 200, changed.text
    readiness = (await async_client.get(f"{url}/readiness", headers=headers)).json()
    assert not readiness["can_issue"]
    assert "contract.funding_source" in readiness["issue_blocked_reason"]
    blocked = await async_client.post(f"{url}/issue", headers=headers)
    assert blocked.status_code == 409, blocked.text
    assert "contract.funding_source" in blocked.text
    draft = await db.get(OrderDocument, document_id)
    assert draft.status == "draft" and draft.official_number is None
