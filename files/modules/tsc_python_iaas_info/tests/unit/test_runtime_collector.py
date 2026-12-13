"""Tests for runtime collector failure handling."""

from __future__ import annotations

import threading

import pytest

from tsc_iaas_info.services.commands import CommandError, CommandRunner
from tsc_iaas_info.services.degradation import DegradationTracker
from tsc_iaas_info.services.runtime_collector import RuntimeCollector

# These tests intentionally exercise internal collector helpers directly.
# pylint: disable=protected-access


class _FailingRunner(CommandRunner):
    """Runner that simulates a timed-out external command."""

    def run(self, argv: list[str], timeout: int) -> str:
        raise CommandError(f"timeout: {argv[0]}")


def test_free_failure_degrades_instead_of_crashing(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Failing `free` and /proc/meminfo records degradation and returns empty blocks."""
    collector = RuntimeCollector({}, _FailingRunner(), 1)

    def fail() -> tuple[int, int, int, int]:
        raise OSError("meminfo unavailable")

    monkeypatch.setattr(collector, "_meminfo", fail)
    tracker = DegradationTracker()
    result = collector._memory(tracker)
    assert result["ram"]["used_percent"] is None
    assert "required_field_collection_failed" in tracker.as_list()


def test_unwritable_when_not_rw() -> None:
    """Read-only mount options short-circuit to unwritable."""
    collector = RuntimeCollector({}, _FailingRunner(), 1)
    tracker = DegradationTracker()
    assert collector._writable({"options": "ro,relatime"}, "/", tracker) is False
    assert not tracker.as_list()


def test_memory_falls_back_to_meminfo(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """When free fails, /proc/meminfo values are used without degrading."""
    collector = RuntimeCollector({}, _FailingRunner(), 1)
    monkeypatch.setattr(collector, "_meminfo", lambda: (8_000_000_000, 2_000_000_000, 0, 0))
    tracker = DegradationTracker()
    result = collector._memory(tracker)
    assert result["ram"]["used_percent"] == 25.0
    assert not tracker.as_list()


def test_mounts_fallback_without_findmnt_degrades() -> None:
    """No ansible_mounts and no findmnt records a degradation."""
    tracker = DegradationTracker()
    assert not RuntimeCollector({}, _FailingRunner(), 1)._mountpoints(tracker)
    assert "required_field_collection_failed" in tracker.as_list()


def _mount_entry(target: str, device: str, fstype: str) -> dict[str, object]:
    """Build an ansible_mounts entry with full statistics."""
    return {
        "mount": target,
        "device": device,
        "fstype": fstype,
        "options": "ro,relatime",
        "size_total": 100,
        "size_available": 0,
        "inode_total": 100,
        "inode_available": 0,
    }


def test_only_local_storage_mounts_are_collected() -> None:
    """Classification follows the source attribute, not a filesystem blacklist."""
    facts = {
        "ansible_mounts": [
            _mount_entry("/", "/dev/sda1", "ext4"),
            _mount_entry("/srv", "/dev/mapper/vg-srv", "xfs"),
            _mount_entry("/tank", "tank/data", "zfs"),
            _mount_entry("/dm", "none", "ext4"),
            _mount_entry("/data", "nas:/export", "nfs4"),
            _mount_entry("/share", "//nas/share", "cifs"),
            _mount_entry("/remote", "user@host:/home/user", "fuse.sshfs"),
            _mount_entry("/future", "server:/export", "somefuturefs"),
            _mount_entry("/disguised", "nas:/export", "ext4"),
            _mount_entry("/media", "/dev/sr0", "iso9660"),
            _mount_entry("/mnt", "/dev/loop0", "ext4"),
            _mount_entry("/run", "tmpfs", "tmpfs"),
        ]
    }
    tracker = DegradationTracker()
    mounts = RuntimeCollector(facts, _FailingRunner(), 1)._mountpoints(tracker)
    assert [mount["target"] for mount in mounts] == ["/", "/srv", "/tank", "/dm"]
    assert next(m for m in mounts if m["target"] == "/dm")["source"] == "none"
    assert not tracker.as_list()


def test_only_excluded_mounts_yield_empty_without_degradation() -> None:
    """Skipping every mount by policy is not a collection failure."""
    facts = {
        "ansible_mounts": [
            _mount_entry("/data", "nas:/export", "nfs4"),
            _mount_entry("/media", "/dev/sr0", "iso9660"),
        ]
    }
    tracker = DegradationTracker()
    assert not RuntimeCollector(facts, _FailingRunner(), 1)._mountpoints(tracker)
    assert not tracker.as_list()


def test_mount_missing_source_and_filesystem_degrades() -> None:
    """Source and filesystem are required; missing values degrade."""
    facts = {
        "ansible_mounts": [
            {
                "mount": "/tmp",
                "options": "ro",
                "size_total": 100,
                "size_available": 50,
                "inode_total": 10,
                "inode_available": 5,
            }
        ]
    }
    tracker = DegradationTracker()
    mounts = RuntimeCollector(facts, _FailingRunner(), 1)._mountpoints(tracker)
    assert mounts[0]["source"] is None
    assert mounts[0]["filesystem"] is None
    assert "required_field_collection_failed" in tracker.as_list()


def test_inode_unsupported_is_null_without_degradation() -> None:
    """A zero inode total means the filesystem does not support inode stats."""
    facts = {
        "ansible_mounts": [
            {
                "mount": "/boot/efi",
                "device": "/dev/sda1",
                "fstype": "vfat",
                "options": "ro",
                "size_total": 100,
                "size_available": 50,
                "inode_total": 0,
                "inode_available": 0,
            }
        ]
    }
    tracker = DegradationTracker()
    mounts = RuntimeCollector(facts, _FailingRunner(), 1)._mountpoints(tracker)
    assert mounts[0]["inodes"] == {"total": None, "used": None, "used_percent": None}
    assert not tracker.as_list()


def test_inode_supported_but_missing_available_degrades() -> None:
    """A positive inode total with no available count is a collection failure."""
    facts = {
        "ansible_mounts": [
            {
                "mount": "/",
                "device": "/dev/sda2",
                "fstype": "xfs",
                "options": "ro",
                "size_total": 100,
                "size_available": 50,
                "inode_total": 10,
            }
        ]
    }
    tracker = DegradationTracker()
    mounts = RuntimeCollector(facts, _FailingRunner(), 1)._mountpoints(tracker)
    assert mounts[0]["inodes"]["total"] is None
    assert "required_field_collection_failed" in tracker.as_list()


def test_inode_inconsistent_available_degrades() -> None:
    """Available inodes exceeding the total is a calculation failure."""
    facts = {
        "ansible_mounts": [
            {
                "mount": "/",
                "device": "/dev/sda2",
                "fstype": "xfs",
                "options": "ro",
                "size_total": 100,
                "size_available": 50,
                "inode_total": 10,
                "inode_available": 20,
            }
        ]
    }
    tracker = DegradationTracker()
    mounts = RuntimeCollector(facts, _FailingRunner(), 1)._mountpoints(tracker)
    assert mounts[0]["inodes"]["total"] is None
    assert "required_field_collection_failed" in tracker.as_list()


def test_writable_probe_timeout_degrades(monkeypatch: pytest.MonkeyPatch) -> None:
    """A hung writability probe is bounded by the timeout and recorded as degraded."""
    release = threading.Event()
    collector = RuntimeCollector({}, _FailingRunner(), 0)
    monkeypatch.setattr(collector, "_probe_write", lambda path: release.wait(5) or True)
    tracker = DegradationTracker()
    try:
        result = collector._writable({"options": "rw"}, "/", tracker)
    finally:
        release.set()
    assert result is False
    assert "required_field_collection_failed" in tracker.as_list()


def test_mount_missing_options_degrades() -> None:
    """Without mount options writability cannot be determined; degrade."""
    facts = {
        "ansible_mounts": [
            {
                "mount": "/tmp",
                "device": "/dev/sda1",
                "fstype": "xfs",
                "size_total": 100,
                "size_available": 50,
                "inode_total": 10,
                "inode_available": 5,
            }
        ]
    }
    tracker = DegradationTracker()
    mounts = RuntimeCollector(facts, _FailingRunner(), 1)._mountpoints(tracker)
    assert mounts[0]["writable"] is False
    assert "required_field_collection_failed" in tracker.as_list()
