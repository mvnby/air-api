from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from core.security import AuthenticatedUser, get_current_auth_context
from core.tenant_scope import get_public_tenant_scope
from main import app
from models import Order, OrderStatus, TenantAuditEvent
from models.tenancy import TenantScope
from services import installation_showcase as showcase
from services.installation_case_source import InstallationCaseSource

PUBLIC = "/api/v1/content/installation-showcase"
MANAGER = "/api/manager/storefront-settings/installation-showcase"
EMPTY = {"dates": [], "cases": []}


def login(role="owner", tenant=1, storefront=1):
    app.dependency_overrides[get_current_auth_context] = lambda: AuthenticatedUser(
        username="tester", auth_source="test", tenant_id=tenant, storefront_id=storefront,
        role=role, is_system_tenant=tenant == 1,
    )


@pytest.mark.asyncio
async def test_dates_are_explicit_and_never_reservations(db, async_client, monkeypatch):
    today = date(2027, 1, 1)
    monkeypatch.setattr(showcase, "_today", lambda: today)
    response = await async_client.get(PUBLIC)
    assert response.json() == EMPTY
    assert "no-store" in response.headers["cache-control"]
    assert (await async_client.get(MANAGER)).status_code in (401, 403)
    for args in [("manager", 1, 1), ("owner", 2, 1), ("owner", 1, 2)]:
        login(*args)
        assert (await async_client.get(MANAGER)).status_code == 403
        assert (await async_client.put(MANAGER, json=dict(EMPTY, version=0))).status_code == 403
    login()
    assert (await async_client.get(MANAGER)).json()["version"] == 0
    payload = {"version": 0, "dates": ["2027-01-02", "2027-01-31"], "cases": []}
    for bad in [["2027-01-01"], ["2027-02-01"], ["2027-01-02"] * 2]:
        assert (await async_client.put(MANAGER, json=dict(payload, dates=bad))).status_code == 422
    saved = await async_client.put(MANAGER, json=payload)
    assert saved.status_code == 200, saved.text
    assert (await async_client.put(MANAGER, json=payload)).status_code == 409
    assert (await async_client.get(PUBLIC)).json()["dates"] == payload["dates"]
    db.add(Order(tenant_id=1, storefront_id=1, status=OrderStatus.EXECUTION,
                 installation_date=datetime(2027, 1, 2, 14), measurement_date=datetime(2027, 1, 4, 17)))
    await db.flush()
    assert (await async_client.get(PUBLIC)).json() == {"dates": ["2027-01-31"], "cases": []}
    assert (await async_client.put(MANAGER, json=dict(payload, version=1, dates=["2027-01-04"]))).status_code == 409
    monkeypatch.setattr(showcase, "_today", lambda: today + timedelta(days=30))
    assert (await async_client.get(PUBLIC)).json() == EMPTY
    assert (await db.scalar(select(TenantAuditEvent).where(
        TenantAuditEvent.action == "storefront.installation.updated"))).actor_username == "tester"


@pytest.mark.asyncio
async def test_only_confirmed_current_act_is_public(async_client, monkeypatch):
    login()
    source = InstallationCaseSource(72, date(2025, 6, 10), Decimal("620.50"))

    async def resolve(session, scope, order_id):
        return source if order_id == 42 else None

    monkeypatch.setattr(showcase, "read_installation_case", resolve)
    assert (await async_client.get(f"{MANAGER}/orders/43")).status_code == 404
    preview = (await async_client.get(f"{MANAGER}/orders/42")).json()
    case = dict(preview, example="haier-indoor", confirmed=True)
    payload = dict(EMPTY, cases=[case], version=0)
    for change, code in [({"price_byn": 5}, 409), ({"confirmed": False}, 422),
                         ({"document_id": 88}, 409), ({"customer": "private"}, 422)]:
        assert (await async_client.put(MANAGER, json=dict(payload, cases=[dict(case, **change)]))).status_code == code
    assert (await async_client.put(MANAGER, json=payload)).status_code == 200
    assert (await async_client.get(PUBLIC)).json() == {
        "dates": [], "cases": [{"example": "haier-indoor", "price_byn": 620.5, "completed_on": "2025-06-10"}],
    }
    app.dependency_overrides[get_public_tenant_scope] = lambda: TenantScope(2, 2)
    assert (await async_client.get(PUBLIC)).json() == EMPTY
    del app.dependency_overrides[get_public_tenant_scope]
    source = None
    assert (await async_client.get(PUBLIC)).json() == EMPTY
    assert (await async_client.get(MANAGER)).json()["hidden_examples"] == ["haier-indoor"]
    assert (await async_client.put(MANAGER, json=dict(EMPTY, version=1))).status_code == 200
    assert (await async_client.get(MANAGER)).json()["cases"] == []
