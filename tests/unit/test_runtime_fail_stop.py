import subprocess
import sys

import pytest


@pytest.mark.parametrize(
    "entrypoint",
    [
        "from core.app_lifespan import _scheduler_runtime_fail_stop as stop",
        "from services.communications.runtime_supervisor import CommunicationRuntimeSupervisor\n"
        "stop = CommunicationRuntimeSupervisor._kill_process",
    ],
    ids=["scheduler", "communications"],
)
def test_fail_stop_exits_even_when_self_signal_is_ignored(entrypoint):
    # Model a container PID 1 that survives its own signal. Run the actual
    # termination path in a child so it cannot kill the pytest worker.
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            f"""
import os
{entrypoint}
os.kill = lambda pid, sig: None
try:
    stop()
finally:
    raise SystemExit("fail-stop unwound into cleanup")
""",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 137, result.stderr
