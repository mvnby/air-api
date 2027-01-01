"""Calendar veto for explicitly offered installation days, never a capacity estimate."""

from datetime import date, datetime, time, timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from models import Customer, Order, OrderStageStatus, OrderStatus, OrderWorkStage
from models.tenancy import TenantScope
from services.tenant_entity_access_service import TenantEntityAccessService


async def busy_installation_days(
    session: AsyncSession,
    tenant_scope: TenantScope,
    start: date,
    end: date,
) -> set[date]:
    """Return occupied Minsk dates in [start, end] for one Manager calendar.

    Manager stores local wall times without a timezone. A scheduled visit blocks
    its day even before a worker is assigned. Maintenance reminders and customer
    preferences are not bookings. Read dates only, never the CRM event payload.
    """
    if start > end:
        raise ValueError("Invalid calendar range")

    first = datetime.combine(start, time.min)
    last = datetime.combine(end, time.max)
    stage = OrderWorkStage
    statement = (
        select(Order.measurement_date, Order.installation_date, stage.start_time, stage.end_time)
        .select_from(Order)
        .outerjoin(Customer, Customer.id == Order.customer_id)
        .outerjoin(
            stage,
            and_(
                stage.order_id == Order.id,
                stage.status.notin_([OrderStageStatus.COMPLETED, OrderStageStatus.CANCELED]),
                stage.start_time <= last,
                or_(stage.start_time >= first, stage.end_time > first),
            ),
        )
        .where(
            TenantEntityAccessService.order_clause(tenant_scope),
            TenantEntityAccessService.order_customer_clause(tenant_scope),
            Order.status != OrderStatus.CLOSED,
            or_(
                Order.measurement_date.between(first, last),
                Order.installation_date.between(first, last),
                stage.start_time.is_not(None),
            ),
        )
    )
    busy: set[date] = set()
    for measurement, installation, begins, ends in await session.execute(statement):
        for visit in (measurement, installation):
            if visit and first <= visit <= last:
                busy.add(visit.date())
        if begins:
            # Treat a timed stage as [start, end). Midnight frees the next day.
            # Missing or inconsistent ends still reserve the start day.
            through = ends - timedelta(microseconds=1) if ends and ends > begins else begins
            low, high = max(start, begins.date()), min(end, through.date())
            busy.update(low + timedelta(days=i) for i in range((high - low).days + 1))
    return busy
