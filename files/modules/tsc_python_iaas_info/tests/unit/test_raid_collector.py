"""Tests for RAID collection orchestration."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from tsc_iaas_info.raid import collector
from tsc_iaas_info.services.commands import CommandError, CommandRunner
from tsc_iaas_info.services.degradation import DegradationTracker

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "vendor" / "lsi"


class _FakeRunner(CommandRunner):
    def __init__(self, outputs: dict[tuple[str, ...], Any]):
        self.outputs = outputs
        self.calls: list[tuple[str, ...]] = []

    def run(self, argv: list[str], timeout: int) -> str:
        self.calls.append(tuple(argv))
        value = self.outputs.get(tuple(argv), CommandError(f"unavailable: {argv[0]}"))
        if isinstance(value, Exception):
            raise value
        return str(value)


def _read(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def _only_storcli(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda tool: "/bin/storcli" if tool == "storcli" else None)


def test_multiple_controllers_are_collected() -> None:
    """Every controller reported by storcli is queried."""
    runner = _FakeRunner(
        {
            ("lspci",): "RAID bus controller: LSI MegaRAID",
            ("storcli", "show"): "Number of Controllers = 2",
            ("storcli", "/c0", "show", "all"): _read("c0_show_healthy.txt"),
            ("storcli", "/c1", "show", "all"): _read("c0_show_degraded.txt"),
        }
    )
    tracker = DegradationTracker()
    raid = collector.RaidCollector(runner, 5)
    pds, vds = raid.collect(tracker)
    assert {p["ctl_no"] for p in pds} == {0, 1}
    assert {v["controller"] for v in vds} == {0, 1}
    assert not tracker.as_list()
    assert "### storcli /c0 show all" in raid.output_text
    assert "### storcli /c1 show all" in raid.output_text


def test_raw_output_is_reset_between_runs() -> None:
    """A reused collector records only the latest run's command output."""
    runner = _FakeRunner(
        {
            ("lspci",): "RAID bus controller: LSI MegaRAID",
            ("storcli", "show"): "Number of Controllers = 1",
            ("storcli", "/c0", "show", "all"): _read("c0_show_healthy.txt"),
        }
    )
    raid = collector.RaidCollector(runner, 5)
    raid.collect(DegradationTracker())
    first = raid.output_text
    raid.collect(DegradationTracker())
    second = raid.output_text
    assert first == second
    assert second.count("### storcli /c0 show all") == 1


def test_timeout_uses_stable_identifier() -> None:
    """A vendor tool timeout is recorded as raid_tool_timeout and archived."""
    runner = _FakeRunner(
        {
            ("lspci",): "RAID bus controller: LSI MegaRAID",
            ("storcli", "show"): "Number of Controllers = 1",
            ("storcli", "/c0", "show", "all"): CommandError("timeout: storcli"),
        }
    )
    tracker = DegradationTracker()
    raid = collector.RaidCollector(runner, 5)
    raid.collect(tracker)
    assert tracker.as_list() == ["raid_tool_timeout"]
    assert "### storcli /c0 show all" in raid.output_text
    assert "ERROR: timeout: storcli" in raid.output_text


def test_controller_enumeration_failure_degrades() -> None:
    """A failed controller enumeration is a RAID tool failure, not silent."""
    runner = _FakeRunner(
        {
            ("lspci",): "RAID bus controller: LSI MegaRAID",
            ("storcli", "show"): CommandError("timeout: storcli show"),
            ("storcli", "/c0", "show", "all"): _read("c0_show_healthy.txt"),
        }
    )
    tracker = DegradationTracker()
    raid = collector.RaidCollector(runner, 5)
    raid.collect(tracker)
    assert tracker.as_list() == ["raid_tool_timeout"]
    assert "ERROR: timeout: storcli show" in raid.output_text


def test_unrecognized_output_is_parse_failure() -> None:
    """Output without recognizable content degrades as parse failure."""
    runner = _FakeRunner(
        {
            ("lspci",): "RAID bus controller: LSI MegaRAID",
            ("storcli", "show"): "Number of Controllers = 1",
            ("storcli", "/c0", "show", "all"): "garbage",
        }
    )
    tracker = DegradationTracker()
    raid = collector.RaidCollector(runner, 5)
    raid.collect(tracker)
    assert tracker.as_list() == ["raid_tool_parse_failed"]
    assert "garbage" in raid.output_text
    assert "ERROR: unrecognized output" in raid.output_text


def test_raid_evidence_without_tools_degrades(monkeypatch: pytest.MonkeyPatch) -> None:
    """RAID hardware with no vendor tool available records raid_tool_not_found."""
    monkeypatch.setattr(shutil, "which", lambda tool: None)
    runner = _FakeRunner({("lspci",): "RAID bus controller: LSI MegaRAID"})
    tracker = DegradationTracker()
    pds, vds = collector.RaidCollector(runner, 5).collect(tracker)
    assert (pds, vds, tracker.as_list()) == ([], [], ["raid_tool_not_found"])
    assert ("storcli", "/c0", "show", "all") not in runner.calls


def test_sas3_uses_only_sas3ircu(monkeypatch: pytest.MonkeyPatch) -> None:
    """SAS3 evidence selects sas3ircu and never double-collects through storcli."""
    monkeypatch.setattr(
        shutil,
        "which",
        lambda tool: f"/bin/{tool}" if tool in ("sas3ircu", "storcli") else None,
    )
    sas_root = FIXTURES.parent / "sas3"
    runner = _FakeRunner(
        {
            ("lspci",): "Serial Attached SCSI controller: LSI SAS3008",
            ("sas3ircu", "list"): (sas_root / "list.txt").read_text(encoding="utf-8"),
            ("sas3ircu", "0", "display"): (sas_root / "display_healthy.txt").read_text(
                encoding="utf-8"
            ),
            ("storcli", "show"): "Number of Controllers = 1",
            ("storcli", "/c0", "show", "all"): _read("c0_show_healthy.txt"),
        }
    )
    tracker = DegradationTracker()
    pds, vds = collector.RaidCollector(runner, 5).collect(tracker)
    assert pds and vds
    assert not tracker.as_list()
    assert not any(call[0] == "storcli" for call in runner.calls)


def test_sas3_missing_tool_does_not_fall_back_to_storcli(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without sas3ircu, SAS3 hardware degrades instead of using the LSI channel."""
    monkeypatch.setattr(shutil, "which", lambda tool: "/bin/storcli" if tool == "storcli" else None)
    runner = _FakeRunner({("lspci",): "Serial Attached SCSI controller: LSI SAS3008"})
    tracker = DegradationTracker()
    pds, vds = collector.RaidCollector(runner, 5).collect(tracker)
    assert (pds, vds, tracker.as_list()) == ([], [], ["raid_tool_not_found"])
    assert not any(call[0] == "storcli" for call in runner.calls)


def test_virtual_sas_controller_is_not_raid_evidence() -> None:
    """VMware PVSCSI shares the SAS PCI class but must not trigger RAID tools."""
    runner = _FakeRunner(
        {
            ("lspci",): "Serial Attached SCSI controller: VMware PVSCSI SCSI Controller",
            ("lsmod",): "vmw_pvscsi 28672 2",
        }
    )
    tracker = DegradationTracker()
    pds, vds = collector.RaidCollector(runner, 5).collect(tracker)
    assert (pds, vds, tracker.as_list()) == ([], [], [])
    assert not any(call[0] == "storcli" for call in runner.calls)


def test_no_raid_hardware_is_silent() -> None:
    """No RAID evidence means no records and no degradation."""
    tracker = DegradationTracker()
    pds, vds = collector.RaidCollector(_FakeRunner({("lspci",): "VGA controller"}), 5).collect(
        tracker
    )
    assert (pds, vds, tracker.as_list()) == ([], [], [])
