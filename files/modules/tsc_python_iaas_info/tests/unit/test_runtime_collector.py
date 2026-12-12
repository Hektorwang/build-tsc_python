"""Tests for runtime collector failure handling."""

from __future__ import annotations

from tsc_iaas_info.services.commands import CommandError, CommandRunner
from tsc_iaas_info.services.degradation import DegradationTracker
from tsc_iaas_info.services.runtime_collector import RuntimeCollector


class _FailingRunner(CommandRunner):
    def run(self, argv: list[str], timeout: int) -> str:
        raise CommandError(f"timeout: {argv[0]}")


def test_free_failure_degrades_instead_of_crashing() -> None:
    """A failing `free` records degradation and returns empty blocks."""
    tracker = DegradationTracker()
    result = RuntimeCollector({}, _FailingRunner(), 1)._memory(tracker)  # pylint: disable=protected-access
    assert result["ram"]["used_percent"] is None
    assert "required_field_collection_failed" in tracker.as_list()


def test_unwritable_when_not_rw() -> None:
    """Read-only mount options short-circuit to unwritable."""
    collector = RuntimeCollector({}, _FailingRunner(), 1)
    tracker = DegradationTracker()
    assert collector._writable({"options": "ro,relatime"}, "/", tracker) is False  # pylint: disable=protected-access
    assert tracker.as_list() == []


def test_memory_falls_back_to_meminfo(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """When free fails, /proc/meminfo values are used without degrading."""
    collector = RuntimeCollector({}, _FailingRunner(), 1)
    monkeypatch.setattr(collector, "_meminfo", lambda: (8_000_000_000, 2_000_000_000, 0, 0))
    tracker = DegradationTracker()
    result = collector._memory(tracker)  # pylint: disable=protected-access
    assert result["ram"]["used_percent"] == 25.0
    assert tracker.as_list() == []


def test_mounts_fallback_without_findmnt_degrades() -> None:
    """No ansible_mounts and no findmnt records a degradation."""
    tracker = DegradationTracker()
    assert RuntimeCollector({}, _FailingRunner(), 1)._mountpoints(tracker) == []  # pylint: disable=protected-access
    assert "required_field_collection_failed" in tracker.as_list()
