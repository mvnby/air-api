"""Revalidate the system owner before exchanging a Google Drive OAuth code."""

from sqlalchemy.ext.asyncio import AsyncSession

from core.security import OWNER_ACCESS_ROLES
from crud.tenancy import TenancyDAO
from services.legacy_owner_auth_guard import LegacyOwnerAuthGuard
from services.staff_user_service import StaffUserService


async def oauth_owner_binding_is_active(
    session: AsyncSession,
    pending: dict[str, object],
) -> bool:
    auth_source = str(pending.get("auth_source") or "")
    username = str(pending.get("username") or "")
    staff_user_id = pending.get("staff_user_id")

    if auth_source == "legacy":
        if not LegacyOwnerAuthGuard.configured_username_matches(username):
            return False
        state = await LegacyOwnerAuthGuard.state(session)
        return LegacyOwnerAuthGuard.allows_legacy_token(
            state,
            token_version=pending.get("auth_version"),
        )
    if staff_user_id is None:
        return False
    try:
        staff_user = await StaffUserService.get_by_id(session, int(staff_user_id))
    except (TypeError, ValueError):
        return False
    if staff_user is None or not StaffUserService.is_active(staff_user):
        return False
    try:
        pending_auth_version = int(pending.get("auth_version"))
    except (TypeError, ValueError):
        return False
    if pending_auth_version != int(staff_user.auth_version):
        return False
    if LegacyOwnerAuthGuard.configured_username_matches(username):
        state = await LegacyOwnerAuthGuard.state(session)
        if not LegacyOwnerAuthGuard.allows_bound_staff(
            state,
            staff_user_id=int(staff_user.id or 0),
        ):
            return False
    if StaffUserService.primary_role(staff_user).strip().lower() not in OWNER_ACCESS_ROLES:
        return False

    try:
        membership_id = int(pending.get("tenant_membership_id"))
        tenant_id = int(pending.get("tenant_id"))
    except (TypeError, ValueError):
        return False
    if membership_id <= 0 or tenant_id <= 0:
        return False

    row = await TenancyDAO.membership_with_tenant(
        session, membership_id=membership_id, staff_user_id=int(staff_user_id), tenant_id=tenant_id,
    )
    if row is None:
        return False
    membership, tenant = row
    return (
        str(membership.status or "").strip().lower() == "active"
        and str(membership.role or "").strip().lower() in OWNER_ACCESS_ROLES
        and str(tenant.status or "").strip().lower() == "active"
        and bool(tenant.is_system)
    )
