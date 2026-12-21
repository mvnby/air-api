"""Hosted Linux proof with synthetic SQL and the real bounded restore and cleanup."""

from __future__ import annotations

import os
from pathlib import Path
import secrets
import subprocess
import tempfile


HA = Path(__file__).resolve().parents[1] / "ha"
FIXTURE = """
POSTGRES_USER=postgres
POSTGRES_DB=restore_test
live_database_bytes=1048576
sizing_options=(--disk-backed)
ensure_postgres_image
{
  echo 'CREATE TABLE product (id int); INSERT INTO product VALUES (1);'
  echo 'CREATE TABLE "order" (id int); INSERT INTO "order" VALUES (1);'
  echo 'CREATE TABLE payment (id int);'
  for i in {1..64}; do echo "CREATE TABLE sample_$i (id int);"; done
} >"$drill_dir/latest.sql"
"""


def main() -> None:
    if os.geteuid() != 0:
        raise SystemExit("CI fixture needs root")
    # Never recursively remove a tree that might still contain a mount.
    root = Path(tempfile.mkdtemp(prefix="logical-proof-", dir="/var/tmp"))
    operation = secrets.token_hex(16)
    cleanup = root / "cleanup"
    module = root / "cleanup.py"
    paths = {
        "/var/lib/mvn-postgres-pitr/logical-restore-drills": root,
        "/usr/local/sbin/mvn_postgres_pitr_operation_cleanup.py": module,
        "/usr/local/sbin/mvn-logical-restore-resource-sizer": HA / "calculate_logical_restore_resources.py",
    }

    def source(name: str) -> str:
        text = (HA / name).read_text()
        for original, replacement in paths.items():
            text = text.replace(original, str(replacement))
        return text

    module.write_text(source("pitr_operation_cleanup.py"))
    cleanup.write_text(source("cleanup_restore_drill_runtime.sh"))
    cleanup.chmod(0o700)
    # Substitute only production inputs (host attestation, live probe, Drive).
    # Run the installed script's real sizing, mount, Docker checks, SQL and trap.
    script = source("restore_drill_latest_db.sh")
    script = (
        script[:script.index("(( EUID == 0 ))")]
        + script[script.index('run_id="'):script.index('db_container="')]
        + FIXTURE
        + script[script.index('if [[ -f "${drill_dir}/latest.sql.gz"'):]
    )
    subprocess.run(
        ["bash", "-seu"], input=script, text=True, check=True,
        env={
            "PATH": "/usr/sbin:/usr/bin:/sbin:/bin:/usr/local/bin",
            "HOME": "/root", "PROJECT_DIR": "/opt/air-api",
            "DRILL_ROOT": str(root), "PITR_OPERATION_ID": operation,
            "RESTORE_DRILL_CLEANUP_SCRIPT": str(cleanup),
        },
    )
    module.unlink()
    cleanup.unlink()
    root.rmdir()
    print("Logical restore passed and fixture directory removed")


if __name__ == "__main__":
    main()
