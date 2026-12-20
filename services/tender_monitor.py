"""Small persistent health snapshots for the two independent scheduled feeds."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import ValidationError

from core.config import settings
from core.database import async_session_maker
from crud.tender_market import TenderMarketDAO
from models import StaffUser
from schemas_tender_market import TenderImportHealth, TenderSourceHealth
from services.legacy_owner_auth_state_service import LegacyOwnerAuthStateService
from services.legacy_owner_managed_identity_service import LegacyOwnerManagedIdentityService

logger = logging.getLogger(__name__)
_THRESHOLD = 3
_LABELS = {"import": "Приём закупок в Kitlane", "market": "Загрузка ленты закупок"}


def source_snapshot(rows: list[dict], now: datetime) -> list[TenderSourceHealth]:
    sources = {}
    for raw in rows:
        try:
            item = TenderSourceHealth.model_validate(raw)
        except ValidationError:
            continue
        if item.last_success_at and item.last_success_at > now + timedelta(minutes=5):
            item.last_success_at = None
        if item.state == "ok":
            if not item.last_success_at:
                item.state = "unknown"
            elif now - item.last_success_at > timedelta(hours=2):
                item.state = "stale"
        sources[item.source] = item
    return list(sources.values())


def market_health(monitor, scope, now):
    result = {
        "source_health": source_snapshot(monitor.get("sources", []), now),
        "sync_failing": monitor.get("market", {}).get("errors", 0) >= _THRESHOLD,
    }
    incoming = monitor.get("import", {})
    if scope.is_system and incoming.get("scope") == [scope.tenant_id, scope.storefront_id]:
        stamp = incoming.get("last_success_at")
        stale = stamp and now - datetime.fromisoformat(stamp) > timedelta(
            minutes=4 * max(1, settings.BELZAKUPKI_IMPORT_INTERVAL_MINUTES)
        )
        result["import_health"] = TenderImportHealth(
            last_success_at=stamp, failing=incoming.get("errors", 0) >= _THRESHOLD or bool(stale),
        )
    return result


async def _alert(stage: str, failing: bool) -> bool:
    from services.bot_service import BotService

    async with async_session_maker() as db:
        state = await LegacyOwnerAuthStateService.get(db)
        if not state.owner_staff_user_id:
            return False
        user = await db.get(StaffUser, state.owner_staff_user_id)
        if (not user or not user.telegram_id or user.telegram_id <= 0 or not user.telegram_notifications_enabled
                or user.status != "active" or user.merged_into_staff_user_id is not None
                or not await LegacyOwnerManagedIdentityService.exact_bound_staff_identity_allowed(
                    db, state=state, user=user,
                )):
            return False
        destination = user.telegram_id
    message = "Три ошибки подряд. Данные могут устареть." if failing else "Связь восстановлена."
    return await BotService.send_message(destination, f"{_LABELS[stage]}. {message}")


async def _record(stage: str, success: bool, scope: tuple[int, int] | None) -> None:
    now = datetime.now(timezone.utc)
    if stage == "import" and not scope:
        from services.tenant_scope_service import SystemTenantScopeResolver, TenantScopeResolutionError

        async with async_session_maker() as db:
            try:
                recipient = await SystemTenantScopeResolver.resolve(
                    db, tenant_slug=settings.BELZAKUPKI_IMPORT_TENANT_SLUG.strip(),
                    storefront_slug=settings.BELZAKUPKI_IMPORT_STOREFRONT_SLUG.strip(),
                )
                scope = (recipient.tenant_id, recipient.storefront_id)
            except TenantScopeResolutionError:
                pass
    async with async_session_maker() as db, db.begin():
        checkpoint = await TenderMarketDAO.checkpoint(db, lock=True)
        status = dict(checkpoint.monitor.get(stage, {}))
        if scope and status.get("scope") != list(scope):
            status = {"scope": list(scope)}
        previous = status.get("errors", 0)
        status["errors"] = 0 if success else min(_THRESHOLD, previous + 1)
        if success:
            status["last_success_at"] = now.isoformat()
        failing = status["errors"] >= _THRESHOLD
        if failing != (previous >= _THRESHOLD):
            logger.warning("TENDER_FEED_TRANSITION stage=%s failing=%s", stage, failing)
        # A scheduler handover must not post the same alert concurrently.
        notify = (failing != status.get("notified", False)
                  and status.get("lease_until", 0) <= now.timestamp())
        if notify:
            status["lease_until"] = now.timestamp() + 30
        checkpoint.monitor = {**checkpoint.monitor, stage: status}
    if notify and await _alert(stage, failing):
        async with async_session_maker() as db, db.begin():
            checkpoint = await TenderMarketDAO.checkpoint(db, lock=True)
            current = checkpoint.monitor[stage]
            if current.get("lease_until") == status["lease_until"]:
                checkpoint.monitor = {**checkpoint.monitor, stage: {**current, "notified": failing, "lease_until": 0}}


async def record_poll(stage: Literal["import", "market"], success: bool, scope: tuple[int, int] | None = None) -> None:
    try:
        async with asyncio.timeout(10):
            await _record(stage, success, scope)
    except Exception as exc:
        logger.warning("Tender monitor unavailable stage=%s error=%s", stage, type(exc).__name__)
