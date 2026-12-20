import asyncio
from dataclasses import replace
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

import services.communications.runtime as runtime_module
from models import (
    CommunicationRuntimeState,
    CommunicationWebsiteCanaryRun,
    IntegrationOutboxEvent,
)
from services.communications.processing_scope import CommunicationProcessingScope
from services.communications.runtime import (
    CommunicationRuntimeConfig,
    CommunicationRuntimeLockLost,
    CommunicationRuntimeSupervisor,
)
from services.communications.runtime_state import (
    CommunicationRuntimeControlConflict,
    CommunicationRuntimeMode,
    CommunicationRuntimeStateService,
)
from services.runtime_lock_service import RuntimeLockService


async def _wait_until(predicate, *, timeout=3.0):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.01)


async def _instant_fencing(stop_event: asyncio.Event, _seconds: float) -> bool:
    return stop_event.is_set()


RUN_ID_A = "123e4567-e89b-42d3-a456-426614174000"
RUN_ID_B = "123e4567-e89b-42d3-a456-426614174001"


@pytest_asyncio.fixture
async def runtime_postgres_engine(test_database_url):
    schema_name = f"communication_runtime_{uuid4().hex}"
    admin_engine = create_async_engine(test_database_url)
    async with admin_engine.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA "{schema_name}"'))
    engine = create_async_engine(
        test_database_url,
        connect_args={"server_settings": {"search_path": schema_name}},
    )
    async with engine.begin() as connection:
        await connection.run_sync(IntegrationOutboxEvent.__table__.create)
        await connection.run_sync(CommunicationWebsiteCanaryRun.__table__.create)
        await connection.run_sync(CommunicationRuntimeState.__table__.create)
    try:
        yield engine
    finally:
        await engine.dispose()
        async with admin_engine.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{schema_name}" CASCADE'))
        await admin_engine.dispose()


@pytest.mark.asyncio
async def test_postgres_runtime_advisory_lock_serializes_two_processes(
    runtime_postgres_engine,
    monkeypatch,
):
    assert runtime_postgres_engine.dialect.name == "postgresql"
    monkeypatch.setattr(
        runtime_module.settings,
        "RUNTIME_DB_LOCKS_ENABLED",
        True,
        raising=False,
    )
    session_factory = sessionmaker(
        bind=runtime_postgres_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    async with session_factory() as session:
        await CommunicationRuntimeStateService.set_mode(
            session,
            channel="telegram",
            mode=CommunicationRuntimeMode.OFF,
        )
        await session.commit()

    lock_name = f"mvn:test:communications-runtime:{uuid4()}"
    base_config = CommunicationRuntimeConfig(
        enabled=True,
        app_role="primary",
        instance_id="runtime-one",
        lock_name=lock_name,
        poll_seconds=0.01,
        heartbeat_seconds=0.05,
        lock_retry_seconds=0.02,
        lock_check_seconds=0.02,
        db_probe_timeout_seconds=0.5,
        fencing_seconds=4.2,
        shutdown_seconds=1,
        provider_timeout_seconds=1,
        provider_close_seconds=0.1,
        lease_seconds=30,
    )
    active = 0
    maximum_active = 0
    started = {"runtime-one": asyncio.Event(), "runtime-two": asyncio.Event()}

    class HoldingPipeline:
        def __init__(self, instance_id):
            self.instance_id = instance_id

        async def run(self, stop_event):
            nonlocal active, maximum_active
            active += 1
            maximum_active = max(maximum_active, active)
            started[self.instance_id].set()
            try:
                await stop_event.wait()
            finally:
                active -= 1

    first_stop = asyncio.Event()
    second_stop = asyncio.Event()
    first = CommunicationRuntimeSupervisor(
        config=base_config,
        session_factory=session_factory,
        pipeline_factory=lambda _safety_check: HoldingPipeline("runtime-one"),
        fencing_wait=_instant_fencing,
    )
    second_config = replace(base_config, instance_id="runtime-two")
    second = CommunicationRuntimeSupervisor(
        config=second_config,
        session_factory=session_factory,
        pipeline_factory=lambda _safety_check: HoldingPipeline("runtime-two"),
        fencing_wait=_instant_fencing,
    )
    first_task = asyncio.create_task(first.run(first_stop))
    second_task = None
    try:
        await asyncio.wait_for(started["runtime-one"].wait(), timeout=2)
        second_task = asyncio.create_task(second.run(second_stop))
        await asyncio.sleep(0.12)
        assert started["runtime-two"].is_set() is False
        assert active == 1

        first_stop.set()
        await asyncio.wait_for(first_task, timeout=2)
        await asyncio.wait_for(started["runtime-two"].wait(), timeout=2)
        assert active == 1
        assert maximum_active == 1

        second_stop.set()
        await asyncio.wait_for(second_task, timeout=2)
        await _wait_until(lambda: active == 0)
        async with session_factory() as session:
            state = await session.get(CommunicationRuntimeState, "telegram")
            assert state is not None
            assert state.instance_id == "runtime-two"
            assert state.status == "stopped"
            assert state.mode == "off"
    finally:
        first_stop.set()
        second_stop.set()
        tasks = [first_task]
        if second_task is not None:
            tasks.append(second_task)
        await asyncio.gather(*tasks, return_exceptions=True)


@pytest.mark.asyncio
async def test_postgres_concurrent_first_arm_creates_one_fenced_runtime_scope(
    runtime_postgres_engine,
):
    """The unseeded-row fallback must not poison either outer transaction."""

    session_factory = sessionmaker(
        bind=runtime_postgres_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    release = asyncio.Event()
    ready = 0
    both_ready = asyncio.Event()

    async def arm(run_id: str):
        nonlocal ready
        async with session_factory() as session:
            ready += 1
            if ready == 2:
                both_ready.set()
            await release.wait()
            try:
                control = await CommunicationRuntimeStateService.arm_canary_from_off(
                    session,
                    channel="telegram",
                    run_id=run_id,
                )
            except CommunicationRuntimeControlConflict as exc:
                await session.rollback()
                return exc.error_code
            await session.commit()
            return control

    first = asyncio.create_task(arm(RUN_ID_A))
    second = asyncio.create_task(arm(RUN_ID_B))
    await asyncio.wait_for(both_ready.wait(), timeout=1)
    release.set()
    results = await asyncio.wait_for(
        asyncio.gather(first, second),
        timeout=3,
    )

    controls = [item for item in results if not isinstance(item, str)]
    conflicts = [item for item in results if isinstance(item, str)]
    assert len(controls) == 1
    assert conflicts == ["canary_runtime_not_off"]
    assert controls[0].mode == CommunicationRuntimeMode.CANARY
    assert controls[0].canary_run_id in {RUN_ID_A, RUN_ID_B}
    assert controls[0].control_revision == 1

    async with session_factory() as session:
        stored = await session.get(CommunicationRuntimeState, "telegram")
        assert stored is not None
        assert stored.mode == "canary"
        assert stored.canary_run_id == controls[0].canary_run_id
        assert stored.control_revision == 1


@pytest.mark.asyncio
async def test_postgres_failover_never_overlaps_provider_calls(
    runtime_postgres_engine,
    monkeypatch,
):
    monkeypatch.setattr(
        runtime_module.settings,
        "RUNTIME_DB_LOCKS_ENABLED",
        True,
        raising=False,
    )
    session_factory = sessionmaker(
        bind=runtime_postgres_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    async with session_factory() as session:
        state = await CommunicationRuntimeStateService.ensure_state(
            session,
            channel="telegram",
        )
        watermark = await CommunicationRuntimeStateService.database_now(session)
        CommunicationRuntimeStateService._apply_control(
            state,
            mode=CommunicationRuntimeMode.ALL,
            canary_run_id=None,
            now=watermark,
            installation_estimate_watermark_at=watermark,
        )
        await session.flush()
        control = CommunicationRuntimeStateService._to_control(state)
        await session.commit()
    expected_scope = CommunicationProcessingScope.all(
        control_revision=control.control_revision,
        event_created_at_watermark=(
            control.installation_estimate_watermark_at
        ),
    )

    first_pid = None
    standby_contended = asyncio.Event()

    class CapturingLockService:
        @classmethod
        async def try_acquire(cls, *args, **kwargs):
            nonlocal first_pid
            runtime_lock = await RuntimeLockService.try_acquire(*args, **kwargs)
            if not runtime_lock.acquired:
                standby_contended.set()
            elif first_pid is None:
                # Read before the ownership monitor starts using this connection.
                try:
                    assert runtime_lock.connection is not None
                    first_pid = await runtime_lock.connection.scalar(
                        text("SELECT pg_backend_pid()")
                    )
                except BaseException:
                    await runtime_lock.release()
                    raise
            return runtime_lock

    lock_name = f"mvn:test:communications-failover:{uuid4()}"
    base_config = CommunicationRuntimeConfig(
        enabled=True,
        app_role="primary",
        allow_all_mode=True,
        instance_id="failover-one",
        lock_name=lock_name,
        poll_seconds=0.01,
        heartbeat_seconds=0.05,
        lock_retry_seconds=0.02,
        lock_check_seconds=0.02,
        # Allow a real database round trip under CI load and retain the full
        # handoff window validated by CommunicationRuntimeConfig.
        db_probe_timeout_seconds=1,
        fencing_seconds=6,
        shutdown_seconds=0.4,
        provider_timeout_seconds=1,
        provider_close_seconds=0.05,
        lease_seconds=30,
    )
    active_provider_calls = 0
    maximum_provider_calls = 0
    started = {
        "failover-one": asyncio.Event(),
        "failover-two": asyncio.Event(),
    }
    first_provider_cancelled = asyncio.Event()

    async def wait_for_signal(task, signal):
        # Startup includes fencing and several independent database checks.
        # Surface an early supervisor failure instead of hiding it in cleanup.
        await _wait_until(
            lambda: signal.is_set() or task.done(),
            timeout=base_config.fencing_seconds + 10 * base_config.db_probe_timeout_seconds,
        )
        if task.done():
            await task
            pytest.fail("Supervisor stopped before the expected failover signal")

    class ProviderPipeline:
        def __init__(self, instance_id, safety_check):
            self.instance_id = instance_id
            self.safety_check = safety_check

        async def run(self, stop_event):
            nonlocal active_provider_calls, maximum_provider_calls
            await self.safety_check(expected_scope)
            active_provider_calls += 1
            maximum_provider_calls = max(
                maximum_provider_calls,
                active_provider_calls,
            )
            started[self.instance_id].set()
            try:
                await stop_event.wait()
            except asyncio.CancelledError:
                # Model bounded provider cancellation/cleanup after ownership
                # loss. The replacement must remain fenced throughout it.
                if self.instance_id == "failover-one":
                    first_provider_cancelled.set()
                await asyncio.sleep(0.1)
                raise
            finally:
                active_provider_calls -= 1

    first_stop = asyncio.Event()
    second_stop = asyncio.Event()
    first = CommunicationRuntimeSupervisor(
        config=base_config,
        session_factory=session_factory,
        pipeline_factory=lambda safety_check: ProviderPipeline(
            "failover-one",
            safety_check,
        ),
        lock_service=CapturingLockService,
    )
    second = CommunicationRuntimeSupervisor(
        config=replace(base_config, instance_id="failover-two"),
        session_factory=session_factory,
        pipeline_factory=lambda safety_check: ProviderPipeline(
            "failover-two",
            safety_check,
        ),
        lock_service=CapturingLockService,
    )
    first_task = asyncio.create_task(first.run(first_stop))
    second_task = None
    try:
        await wait_for_signal(first_task, started["failover-one"])
        assert first_pid is not None
        second_task = asyncio.create_task(second.run(second_stop))
        await wait_for_signal(second_task, standby_contended)
        assert not started["failover-two"].is_set()
        assert active_provider_calls == 1
        async with runtime_postgres_engine.connect() as observer:
            observer = await observer.execution_options(isolation_level="AUTOCOMMIT")
            assert (
                await observer.execute(
                    text("SELECT pg_terminate_backend(:pid)"),
                    {"pid": first_pid},
                )
            ).scalar_one() is True

        await wait_for_signal(second_task, started["failover-two"])
        first_result = await asyncio.gather(first_task, return_exceptions=True)
        assert isinstance(first_result[0], CommunicationRuntimeLockLost)
        assert first_provider_cancelled.is_set() is True
        assert active_provider_calls == 1
        assert maximum_provider_calls == 1

        second_stop.set()
        await asyncio.wait_for(second_task, timeout=2)
        await _wait_until(lambda: active_provider_calls == 0)
    finally:
        first_stop.set()
        second_stop.set()
        tasks = [first_task]
        if second_task is not None:
            tasks.append(second_task)
        await asyncio.gather(*tasks, return_exceptions=True)
