from datetime import date, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlmodel import SQLModel

from models import Customer, Order, OrderStageStatus, OrderStatus, OrderWorkStage
from models.tenancy import TenantScope
from services.installation_calendar_conflicts import busy_installation_days


SCOPE = TenantScope(tenant_id=11, storefront_id=21, is_system=True)


@pytest.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite://")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(
                SQLModel.metadata.create_all,
                tables=[Customer.__table__, Order.__table__, OrderWorkStage.__table__],
            )
        async with AsyncSession(engine) as db:
            yield db
    finally:
        await engine.dispose()


async def test_busy_days_only_include_local_bookings_in_the_selected_calendar(session):
    session.add_all([
        Customer(id=1, tenant_id=11, name="Local", phone="+375290000001"),
        Customer(id=2, tenant_id=12, name="Foreign", phone="+375290000002"),
    ])
    await session.flush()
    session.add_all([
        Order(id=1, tenant_id=11, storefront_id=21, status=OrderStatus.NEGOTIATION, customer_id=1,
              measurement_date=datetime(2027, 1, 1), installation_date=datetime(2027, 1, 7, 23, 59, 59, 999999)),
        Order(id=2, tenant_id=11, storefront_id=21, status=OrderStatus.EXECUTION,
              installation_date=datetime(2027, 1, 6), measurement_date=datetime(2026, 12, 31, 23, 59)),
        Order(id=3, tenant_id=11, storefront_id=22, installation_date=datetime(2027, 1, 2)),
        Order(id=4, tenant_id=12, storefront_id=23, installation_date=datetime(2027, 1, 3)),
        Order(id=5, tenant_id=11, storefront_id=21, customer_id=2, measurement_date=datetime(2027, 1, 4)),
        Order(id=6, tenant_id=11, storefront_id=21, status=OrderStatus.CLOSED,
              installation_date=datetime(2027, 1, 5)),
        Order(id=7, tenant_id=11, storefront_id=21, next_followup_date=datetime(2027, 1, 5)),
    ])
    await session.flush()
    session.add_all([
        OrderWorkStage(order_id=3, name="Other site", start_time=datetime(2027, 1, 3)),
        OrderWorkStage(order_id=4, name="Other company", start_time=datetime(2027, 1, 3)),
        OrderWorkStage(order_id=6, name="Closed", start_time=datetime(2027, 1, 2)),
        OrderWorkStage(order_id=1, name="Canceled", status=OrderStageStatus.CANCELED, start_time=datetime(2027, 1, 4)),
        OrderWorkStage(order_id=1, name="Done", status=OrderStageStatus.COMPLETED, start_time=datetime(2027, 1, 5)),
    ])
    await session.flush()
    assert await busy_installation_days(session, SCOPE, date(2027, 1, 1), date(2027, 1, 7)) == {
        date(2027, 1, 1), date(2027, 1, 6), date(2027, 1, 7),
    }


async def test_stages_crossing_boundaries_and_midnight_are_clipped_and_rechecked(session):
    session.add(Order(id=1, tenant_id=11, storefront_id=21, status=OrderStatus.EXECUTION))
    await session.flush()
    stage = OrderWorkStage(order_id=1, name="Multi-day", status=OrderStageStatus.IN_PROGRESS,
                           start_time=datetime(2026, 12, 31, 18), end_time=datetime(2027, 1, 3))
    session.add_all([
        stage,
        OrderWorkStage(order_id=1, name="No end", start_time=datetime(2027, 1, 4, 17)),
        OrderWorkStage(order_id=1, name="Duplicate", start_time=datetime(2027, 1, 4, 18)),
        OrderWorkStage(order_id=1, name="Later", start_time=datetime(2027, 1, 6, 8), end_time=datetime(2027, 1, 10)),
        OrderWorkStage(order_id=1, name="Unscheduled", end_time=datetime(2027, 1, 5)),
    ])
    await session.flush()
    assert await busy_installation_days(session, SCOPE, date(2027, 1, 1), date(2027, 1, 7)) == {
        date(2027, 1, day) for day in (1, 2, 4, 6, 7)
    }
    day = date(2027, 1, 2)
    assert await busy_installation_days(session, SCOPE, day, day) == {day}
    stage.status = OrderStageStatus.CANCELED
    await session.flush()
    assert await busy_installation_days(session, SCOPE, day, day) == set()
    with pytest.raises(ValueError, match="calendar range"):
        await busy_installation_days(session, SCOPE, day, date(2027, 1, 1))
