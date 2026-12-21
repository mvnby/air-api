from __future__ import annotations

import os
from pathlib import Path

import pytest

from scripts.ha import pitr_operation_cleanup as cleanup


OPERATION_ID = "a" * 32
ACTIVE_ID = "b" * 32


@pytest.fixture
def isolated_cleanup(tmp_path, monkeypatch):
    roots = [tmp_path / "physical", tmp_path / "logical", tmp_path / "basebackup"]
    for root in roots:
        root.mkdir(mode=0o700)
    monkeypatch.setattr(cleanup, "PHYSICAL_ROOT", roots[0])
    monkeypatch.setattr(cleanup, "LOGICAL_ROOT", roots[1])
    monkeypatch.setattr(cleanup, "BASEBACKUP_ROOT", roots[2])
    monkeypatch.setattr(cleanup, "RECONCILE_LOCK", tmp_path / "cleanup.lock")
    monkeypatch.setattr(cleanup, "ROOT_UID", os.geteuid())
    monkeypatch.setattr(cleanup, "ROOT_GID", os.getegid())
    monkeypatch.setattr(cleanup, "POSTGRES_UID", os.geteuid())
    monkeypatch.setattr(cleanup, "POSTGRES_GID", os.getegid())
    monkeypatch.setattr(cleanup, "_validate_containers", lambda _operation_id: ([], []))
    monkeypatch.setattr(cleanup, "_validate_volumes", lambda _operation_id: ([], []))
    monkeypatch.setattr(cleanup, "_remove_containers", lambda _items, _query: None)
    monkeypatch.setattr(cleanup, "_remove_volumes", lambda _items, _query: None)
    return roots


def _operation(root: Path, operation_id: str = OPERATION_ID) -> Path:
    path = root / operation_id
    path.mkdir(mode=0o700)
    return path


def _file(path: Path, payload: bytes = b"artifact") -> None:
    path.write_bytes(payload)
    path.chmod(0o600)


def test_cleans_physical_logical_and_basebackup_operation_trees(isolated_cleanup):
    physical_root, logical_root, basebackup_root = isolated_cleanup
    physical = _operation(physical_root)
    _file(physical / "prepare.log")
    _file(physical / "pg_verifybackup.log")
    restore = physical / "restore"
    restore.mkdir(mode=0o700)
    data = restore / "data"
    data.mkdir(mode=0o700)
    _file(data / "PG_VERSION", b"15\n")
    logical = _operation(logical_root)
    for name in ("latest.sql", "restore.normalized.sql", "container.env"):
        _file(logical / name)
    basebackup = _operation(basebackup_root)
    for name in ("base.tar.gz", "pg_wal.tar.gz", "backup_manifest", "metadata.json"):
        _file(basebackup / name)

    cleanup.cleanup_operation_artifacts(OPERATION_ID)

    assert not physical.exists()
    assert not logical.exists()
    assert not basebackup.exists()


def test_rejects_unknown_or_linked_state_without_partial_deletion(isolated_cleanup):
    physical_root, logical_root, _ = isolated_cleanup
    physical = _operation(physical_root)
    _file(physical / "prepare.log")
    _file(physical / "unknown")
    logical = _operation(logical_root)
    target = logical / "latest.sql"
    _file(target)
    (logical / "restore.log").symlink_to(target)

    with pytest.raises(RuntimeError, match="unknown entry"):
        cleanup.cleanup_operation_artifacts(OPERATION_ID)

    assert (physical / "prepare.log").exists()
    assert (physical / "unknown").exists()
    assert logical.exists()


def test_unknown_logical_artifact_does_not_partially_delete_valid_physical_state(
    isolated_cleanup,
):
    physical_root, logical_root, _ = isolated_cleanup
    physical = _operation(physical_root)
    _file(physical / "prepare.log")
    logical = _operation(logical_root)
    _file(logical / "unexpected.sql")

    with pytest.raises(RuntimeError, match="unknown entry"):
        cleanup.cleanup_operation_artifacts(OPERATION_ID)

    assert (physical / "prepare.log").exists()
    assert (logical / "unexpected.sql").exists()


def test_invalid_state_is_rejected_before_any_runtime_asset_is_removed(
    isolated_cleanup,
    monkeypatch,
):
    _, logical_root, _ = isolated_cleanup
    logical = _operation(logical_root)
    _file(logical / "unexpected.sql")
    removed: list[str] = []
    monkeypatch.setattr(
        cleanup,
        "_validate_containers",
        lambda _operation_id: (["f" * 64], ["container-query"]),
    )
    monkeypatch.setattr(
        cleanup,
        "_remove_containers",
        lambda _items, _query: removed.append("container"),
    )

    with pytest.raises(RuntimeError, match="unknown entry"):
        cleanup.cleanup_operation_artifacts(OPERATION_ID)

    assert removed == []


def test_reconcile_removes_only_stale_operation_directories(isolated_cleanup):
    physical_root, logical_root, _ = isolated_cleanup
    stale = _operation(physical_root)
    _file(stale / "prepare.log")
    active = _operation(logical_root, ACTIVE_ID)
    _file(active / "restore.log")

    removed = cleanup.reconcile_orphan_artifacts({ACTIVE_ID})

    assert removed == [OPERATION_ID]
    assert not stale.exists()
    assert active.exists()


def test_reconcile_fails_closed_on_unbound_legacy_directory(isolated_cleanup):
    physical_root, _, _ = isolated_cleanup
    (physical_root / "20260714T120000Z-123").mkdir(mode=0o700)

    with pytest.raises(RuntimeError, match="unbound entry"):
        cleanup.reconcile_orphan_artifacts(set())


def _disk_fixture(isolated_cleanup, monkeypatch, *, mounted):
    directory = _operation(isolated_cleanup[1])
    image = directory / "pgdata.img"
    _file(image)
    mount = directory / "pgdata"
    mount.mkdir(mode=0o700)
    dev = mount.stat().st_dev
    number = f"{os.major(dev)}:{os.minor(dev)}"
    records = {
        "/proc/self/mountinfo": (
            f"201 10 {number} / {mount} rw,nosuid,nodev,noexec - ext4 /dev/loop9 rw\n"
            if mounted else ""
        ),
        f"/sys/dev/block/{number}/loop/backing_file": f"{image}\n",
    }
    original = Path.read_text
    monkeypatch.setattr(
        Path, "read_text",
        lambda path: records[str(path)] if str(path) in records else original(path),
    )
    return directory, mount, records


@pytest.mark.parametrize("mounted", [True, False])
def test_logical_orphan_after_mount_or_reboot(isolated_cleanup, monkeypatch, mounted):
    directory, mount, _ = _disk_fixture(isolated_cleanup, monkeypatch, mounted=mounted)
    commands = []

    def run(args, **kwargs):
        import subprocess
        assert (directory / "pgdata.img").exists()
        commands.append(args)
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(cleanup, "_run", run)
    cleanup.cleanup_operation_artifacts(OPERATION_ID)
    assert commands == ([["umount", "--", str(mount)]] if mounted else [])
    assert not directory.exists()


@pytest.mark.parametrize("failure", ["wrong_device", "nested", "foreign_files", "symlink"])
def test_foreign_logical_disk_preserved(isolated_cleanup, monkeypatch, failure):
    directory, mount, records = _disk_fixture(
        isolated_cleanup, monkeypatch, mounted=failure in {"wrong_device", "nested"},
    )
    if failure == "wrong_device":
        records[next(key for key in records if key.startswith("/sys/"))] = "/foreign.img"
    elif failure == "nested":
        records["/proc/self/mountinfo"] += f"202 201 8:7 / {mount}/db rw - ext4 /dev/sda7 rw\n"
    elif failure == "foreign_files":
        _file(mount / "unexpected")
    else:
        mount.rmdir()
        mount.symlink_to(directory)
    with pytest.raises(RuntimeError, match="logical restore"):
        cleanup.cleanup_operation_artifacts(OPERATION_ID)
    assert (directory / "pgdata.img").exists()
