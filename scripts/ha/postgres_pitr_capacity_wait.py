"""Read-only admission checks for scheduled physical restore drills."""

from __future__ import annotations

import re
import subprocess
import tempfile
import time
from pathlib import Path


MAX_ATTEMPTS = 3
RETRY_SECONDS = 600
MEMINFO_COMMAND = "exec /usr/bin/grep -E '^(MemAvailable|SwapTotal|SwapFree):' /proc/meminfo"
_LOW_CAPACITY = re.compile(
    r"\[deploy-capacity\]\[error\] insufficient "
    r"(?:memory headroom: available|free swap reserve: free)=[0-9]+KiB required=[0-9]+KiB"
)


def _capacity_deficit(meminfo: str, recovery_memory_mib: int) -> str | None:
    # Evaluate the checked-out guard on the Actions runner. The remote host
    # supplies only data. Never forward a deployment environment or relief hook.
    directory = Path(__file__).resolve().parent
    with tempfile.NamedTemporaryFile(mode="w") as snapshot:
        snapshot.write(meminfo)
        snapshot.flush()
        try:
            result = subprocess.run(
                [
                    "/bin/bash", "-ec",
                    'source "$1"; require_drill_capacity "$2" "$3" "$4"',
                    "capacity-preflight",
                    str(directory / "restore_postgres_pitr_drill.sh"),
                    str(recovery_memory_mib),
                    str(directory / "require_deploy_capacity.sh"),
                    snapshot.name,
                ],
                env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=10,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("local physical restore capacity check timed out") from exc
    if result.returncode == 0:
        return None
    detail = result.stderr.strip()
    if result.returncode == 1 and _LOW_CAPACITY.fullmatch(detail):
        return detail
    raise RuntimeError(f"invalid physical restore capacity proof: {detail}")


def wait_if_capacity_low(
    probe: subprocess.CompletedProcess[str], *, recovery_memory_mib: int, attempt: int
) -> bool:
    """Return True only after a retryable shortage and a bounded local wait."""
    if probe.returncode:
        raise RuntimeError(f"primary memory probe failed with status {probe.returncode}")
    deficit = _capacity_deficit(probe.stdout, recovery_memory_mib)
    if deficit is None:
        return False
    if attempt >= MAX_ATTEMPTS:
        raise RuntimeError(f"physical restore capacity unavailable after {attempt} checks: {deficit}")
    print(
        f"[pitr-workflow][capacity] attempt={attempt}/{MAX_ATTEMPTS} "
        f"retry_seconds={RETRY_SECONDS} {deficit}",
        flush=True,
    )
    time.sleep(RETRY_SECONDS)
    return True
