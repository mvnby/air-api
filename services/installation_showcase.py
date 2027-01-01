"""Publish only explicitly approved facts, rechecking live Kitlane data on every read."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.request_context import current_request_id
from crud.storefront_settings import StorefrontSettingsDAO
from models import TenantAuditEvent
from models.storefront_settings import InstallationShowcase
from models.tenancy import TenantScope
from schemas_installation_showcase import (
    ActPreview, ApprovedInstallation, InstallationPublication, InstallationPublicationState,
    PublicInstallationExample, PublicInstallationShowcase,
)
from services.installation_calendar_conflicts import busy_installation_days
from services.installation_case_source import read_installation_case
from services.storefront_settings_service import StorefrontSettingsService
from services.tenant_scope_service import SystemTenantScopeResolver


def _today() -> date:
    return datetime.now(ZoneInfo("Europe/Minsk")).date()


async def _check_scope(session: AsyncSession, scope: TenantScope, *, lock=False):
    if not scope.is_system or scope.demo_read_only or scope.is_canonical_storefront is False:
        raise HTTPException(403, "Только для основной витрины mvn.by")
    canonical = await SystemTenantScopeResolver.resolve(session)
    if (canonical.tenant_id, canonical.storefront_id) != (scope.tenant_id, scope.storefront_id):
        raise HTTPException(403, "Только для основной витрины mvn.by")
    if lock:
        await StorefrontSettingsDAO.get_storefront(session, scope, for_update=True)


async def _load(session: AsyncSession, scope: TenantScope):
    row = (await session.execute(select(InstallationShowcase).where(
        InstallationShowcase.storefront_id == scope.storefront_id,
        InstallationShowcase.tenant_id == scope.tenant_id,
    ))).scalar_one_or_none()
    return row, (InstallationPublication.model_validate(row.publication) if row else
                 InstallationPublication(version=0, dates=[], cases=[]))


async def _preview(session, scope, order_id, today):
    source = await read_installation_case(session, scope, order_id)
    if source is None or source.completed_on > today:
        return None
    return ActPreview(order_id=order_id, document_id=source.document_id,
                      completed_on=source.completed_on, price_byn=float(source.price_byn))


async def preview(session: AsyncSession, scope: TenantScope, order_id: int) -> ActPreview:
    await _check_scope(session, scope)
    result = await _preview(session, scope, order_id, _today())
    if not result:
        raise HTTPException(404, "Не найден закрытый успешный заказ с одним подходящим актом монтажа")
    return result


async def _valid(session, scope, item: ApprovedInstallation, today):
    fresh = await _preview(session, scope, item.order_id, today)
    return fresh is not None and fresh.model_dump() == item.model_dump(exclude={"example", "confirmed"})


async def _enabled(session, scope):
    return await StorefrontSettingsService.is_service_enabled(
        session, tenant_scope=scope, service_kind="installation",
    )


async def public_showcase(session: AsyncSession, scope: TenantScope) -> PublicInstallationShowcase:
    result = PublicInstallationShowcase(dates=[], cases=[])
    if not scope.is_system or not scope.is_canonical_storefront or scope.demo_read_only:
        return result
    _, publication = await _load(session, scope)
    today = _today()
    dates = [d for d in publication.dates if today < d <= today + timedelta(days=30)]
    if not (dates or publication.cases) or not await _enabled(session, scope):
        return result
    if dates:
        busy = await busy_installation_days(session, scope, min(dates), max(dates))
        result.dates = sorted(set(dates) - busy)
    for item in publication.cases:
        if await _valid(session, scope, item, today):
            result.cases.append(PublicInstallationExample(
                example=item.example, completed_on=item.completed_on, price_byn=item.price_byn,
            ))
    return result


async def settings(session: AsyncSession, scope: TenantScope) -> InstallationPublicationState:
    await _check_scope(session, scope)
    _, publication = await _load(session, scope)
    today = _today()
    busy = await busy_installation_days(session, scope, today + timedelta(days=1), today + timedelta(days=30))
    return InstallationPublicationState(
        version=publication.version, today=today, enabled=await _enabled(session, scope),
        dates=[d for d in publication.dates if d > today], busy=sorted(busy), cases=publication.cases,
        hidden_examples=[item.example for item in publication.cases if not await _valid(session, scope, item, today)],
    )


async def save(session: AsyncSession, scope: TenantScope, payload: InstallationPublication, *,
               username: str, staff_user_id: int | None):
    await _check_scope(session, scope, lock=True)
    row, previous = await _load(session, scope)
    if payload.version != previous.version:
        raise HTTPException(409, "Публикация изменена. Обновите данные.")
    today = _today()
    if any(not today < d <= today + timedelta(days=30) for d in payload.dates):
        raise HTTPException(422, "Выберите дни в пределах следующих 30 дней")
    added = set(payload.dates) - set(previous.dates)
    if added and added.intersection(await busy_installation_days(session, scope, min(added), max(added))):
        raise HTTPException(409, "В календаре появился выезд. Обновите даты.")
    for item in payload.cases:
        if item not in previous.cases and not await _valid(session, scope, item, today):
            raise HTTPException(409, "Акт изменился или недоступен. Проверьте заказ ещё раз.")
    after = payload.model_copy(update={"version": previous.version + 1, "dates": sorted(payload.dates)})
    if row is None:
        row = InstallationShowcase(tenant_id=scope.tenant_id, storefront_id=scope.storefront_id)
    row.publication = after.model_dump(mode="json")
    session.add(row)
    session.add(TenantAuditEvent(
        tenant_id=scope.tenant_id, storefront_id=scope.storefront_id, actor_username=username,
        actor_staff_user_id=staff_user_id, action="storefront.installation.updated",
        entity_type="installation_showcase", entity_id=scope.storefront_id, request_id=current_request_id(),
        change_set={"before": previous.model_dump(mode="json"), "after": row.publication},
    ))
    await session.commit()
    return await settings(session, scope)
