from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import update

from models import StaffUser, StorefrontDomain, TenantMembership
from routers import manager_analytics_connections
from services.analytics_oauth_state import ANALYTICS_GOOGLE_OAUTH_SESSION_KEY
from services.google_oauth_owner import oauth_owner_binding_is_active


async def test_drive_callback_rechecks_exact_membership_even_if_loaded(db):
    staff = StaffUser(display_name="OAuth", primary_role="owner", roles=["owner"])
    db.add(staff)
    await db.flush()
    membership = TenantMembership(tenant_id=1, staff_user_id=staff.id, role="owner")
    db.add(membership)
    await db.flush()
    pending = {
        "auth_source": "staff_password", "username": "oauth-user",
        "staff_user_id": staff.id, "auth_version": staff.auth_version,
        "tenant_membership_id": membership.id, "tenant_id": 1,
    }

    assert await oauth_owner_binding_is_active(db, pending)
    assert not await oauth_owner_binding_is_active(db, {**pending, "tenant_id": 2})
    assert not await oauth_owner_binding_is_active(db, {**pending, "tenant_membership_id": membership.id + 1})
    await db.execute(
        update(TenantMembership).where(TenantMembership.id == membership.id)
        .values(status="suspended").execution_options(synchronize_session=False)
    )
    assert membership.status == "active"
    assert not await oauth_owner_binding_is_active(db, pending)


async def test_search_console_requires_active_primary_before_creating_state(db, tenant_scope, monkeypatch):
    domain = StorefrontDomain(storefront_id=1, hostname="analytics.invalid", is_primary=True, status="pending")
    db.add_all([domain, StorefrontDomain(storefront_id=1, hostname="alias.invalid", status="active")])
    await db.flush()
    request = SimpleNamespace(session={}, url_for=lambda name: "https://manager.invalid/callback")
    auth = SimpleNamespace(
        tenant_scope=lambda: tenant_scope, auth_source="staff", auth_version=1,
        staff_user_id=1, username="oauth-user", tenant_membership_id=1, access_kind="membership",
    )
    start = manager_analytics_connections.start_manager_google_search_console_authorization
    with pytest.raises(HTTPException) as error:
        await start(request, session=db, auth=auth)
    assert error.value.status_code == 422
    assert error.value.detail["error_code"] == "storefront_domain_unavailable"
    assert not request.session

    domain.status = "active"
    await db.flush()
    monkeypatch.setattr(manager_analytics_connections, "build_authorization_url", lambda *_: "https://oauth.invalid")
    await start(request, session=db, auth=auth)
    state = request.session[ANALYTICS_GOOGLE_OAUTH_SESSION_KEY]
    assert state["public_config"] == {"primary_hostname": "analytics.invalid"}
