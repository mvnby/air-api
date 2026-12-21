import io
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
import yaml

from scripts.ha import postgres_pitr_capacity_wait as capacity
from scripts.ha import run_postgres_pitr_workflow as workflow
from tests.unit.test_postgres_pitr_workflow_runner import (
    ABSENT_MARKER,
    IDENTITY,
    _active_marker_payload,
    _is_maintenance_probe,
    _topology,
)


def meminfo(available=1310720, free=262144, total=524288):
    return f"MemAvailable: {available} kB\nSwapTotal: {total} kB\nSwapFree: {free} kB\n"


def test_wait_only_selected_on_schedule():
    path = Path(__file__).resolve().parents[2] / ".github/workflows/postgres-pitr-restore-drill.yml"
    job = yaml.load(path.read_text(), Loader=yaml.BaseLoader)["jobs"]["pitr-restore-drill"]
    run = next(s["run"] for s in job["steps"] if s["name"] == "Run PostgreSQL PITR Restore Drill")
    scheduled = run.split('if [ "${GITHUB_EVENT_NAME}" = "schedule" ]; then')[1].split("fi")[0]
    assert run.count("--wait-for-capacity") == 1
    assert "args+=(--wait-for-capacity)" in scheduled
    assert int(job["timeout-minutes"]) >= 150 + 2 * 10
    assert workflow.parse_args(
        ["--phase", "restore-drill", "--wait-for-capacity", "--allow-maintenance-skip"]
    ).wait_for_capacity
    for args in (
        ["--phase", "verify", "--allow-maintenance-skip"],
        ["--phase", "logical-restore-drill", "--allow-maintenance-skip"],
        ["--phase", "restore-drill"],
    ):
        with pytest.raises(SystemExit) as error:
            workflow.parse_args([*args, "--wait-for-capacity"])
        assert error.value.code == 64


def test_local_guard_uses_actual_cap_no_swap_and_sanitized_environment(monkeypatch, tmp_path):
    unsafe_hook = tmp_path / "bash-env"
    unsafe_hook.write_text("exit 66")
    monkeypatch.setenv("BASH_ENV", str(unsafe_hook))
    monkeypatch.setenv("API_DEPLOY_MEMINFO_FILE", "/nonexistent")
    monkeypatch.setenv("API_DEPLOY_MIN_AVAILABLE_MEMORY_KIB", "1")
    assert capacity._capacity_deficit(meminfo(free=0, total=0), 768) is None
    assert "required=1572864KiB" in capacity._capacity_deficit(meminfo(), 1024)


@pytest.fixture
def preflight(tmp_path, monkeypatch):
    sleeps = Mock()
    # subprocess.wait also calls time.sleep while polling on Linux.
    monkeypatch.setattr(capacity, "time", SimpleNamespace(sleep=sleeps))
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    monkeypatch.setattr(workflow, "validate_effective_config", lambda *_: None)
    monkeypatch.setattr(workflow, "_expected_release_sha256", lambda _: "f" * 64)
    proofs = Mock(return_value=_topology(primary_index=1))
    monkeypatch.setattr(workflow, "discover_cluster_topology", proofs)
    commands = []

    def execute(snapshots, *, operation_status=0, maintenance=False, wait=True):
        snapshots = iter(snapshots)

        def runner(args, stdin):
            commands.append(args[-1])
            if _is_maintenance_probe(args):
                assert stdin == workflow.REMOTE_PROBE
                marker = _active_marker_payload() if sleeps.called and maintenance else ABSENT_MARKER
                return subprocess.CompletedProcess(args, 0, marker, "")
            assert args[-2] == "zakup"
            assert stdin is None
            if args[-1] == capacity.MEMINFO_COMMAND:
                observation = next(snapshots)
                if observation is None:
                    return subprocess.CompletedProcess(args, 255, "", "SSH failure")
                return subprocess.CompletedProcess(args, 0, observation, "")
            assert args[-1].startswith("exec " + workflow.MANUAL_RUNNER)
            # Even a remote capacity error can follow side effects.
            return subprocess.CompletedProcess(
                args, operation_status, "",
                "[deploy-capacity][error] insufficient memory headroom: available=0KiB required=1310720KiB"
                if operation_status else "",
            )

        try:
            workflow.execute(
                phase="restore-drill", backup_id="", target_time="",
                allow_maintenance_skip=wait, wait_for_capacity=wait,
                identity_stream=io.BytesIO(IDENTITY), runner=runner,
            )
        finally:
            assert not list(tmp_path.iterdir())

    return execute, sleeps, proofs, commands


def test_rechecks_maintenance_topology_and_memory_before_single_operation(preflight):
    execute, sleeps, proofs, commands = preflight
    execute([meminfo(1213936), meminfo(free=262143), meminfo()])
    assert sleeps.call_args_list == [call(600), call(600)]
    assert proofs.call_count == 4  # Three fresh preflights and one final topology proof.
    observation = ["exec /usr/bin/python3 -I -"] * 2 + [capacity.MEMINFO_COMMAND]
    assert commands[:-1] == observation * 3
    assert workflow.MANUAL_RUNNER in commands[-1]


def test_shortage_exhausts_before_operation(preflight):
    execute, sleeps, proofs, commands = preflight
    with pytest.raises(RuntimeError, match="after 3 checks"):
        execute([meminfo(0)] * 3)
    assert sleeps.call_count == 2 and proofs.call_count == 3
    assert not any(workflow.MANUAL_RUNNER in cmd for cmd in commands)


@pytest.mark.parametrize("observation", [None, "", meminfo(0) + meminfo(), meminfo(free=999999)])
def test_invalid_or_unreachable_probe_never_retried(preflight, observation):
    execute, sleeps, _, commands = preflight
    with pytest.raises(RuntimeError, match="probe failed|invalid physical"):
        execute([observation])
    sleeps.assert_not_called()
    assert not any(workflow.MANUAL_RUNNER in cmd for cmd in commands)


def test_role_change_during_wait_fails_closed(preflight):
    execute, sleeps, proofs, commands = preflight
    proofs.side_effect = [_topology(primary_index=1), _topology(primary_index=0, timeline=10)]
    with pytest.raises(RuntimeError, match="topology changed"):
        execute([meminfo(0)])
    sleeps.assert_called_once_with(600)
    assert not any(workflow.MANUAL_RUNNER in cmd for cmd in commands)


def test_proven_maintenance_during_wait_skips_without_dispatch(preflight):
    execute, sleeps, proofs, commands = preflight
    execute([meminfo(0)], maintenance=True)
    sleeps.assert_called_once_with(600)
    assert proofs.call_count == 1
    assert not any(workflow.MANUAL_RUNNER in cmd for cmd in commands)


@pytest.mark.parametrize("wait", [True, False])
def test_never_retry_operation_after_dispatch_even_on_capacity_error(preflight, wait):
    execute, sleeps, proofs, commands = preflight
    with pytest.raises(workflow.WorkflowError, match="status 1"):
        execute([meminfo()], operation_status=1, wait=wait)
    sleeps.assert_not_called()
    assert proofs.call_count == 2
    assert commands.count(capacity.MEMINFO_COMMAND) == int(wait)
    assert sum(workflow.MANUAL_RUNNER in cmd for cmd in commands) == 1
