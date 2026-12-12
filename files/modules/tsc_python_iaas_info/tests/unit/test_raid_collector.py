"""Tests for RAID collection orchestration."""

from __future__ import annotations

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

    def run(self, argv: list[str], timeout: int) -> str:
        value = self.outputs.get(tuple(argv), CommandError(f"unavailable: {argv[0]}"))
        if isinstance(value, Exception):
            raise value
        return str(value)


def _read(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def _only_storcli(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        collector.shutil, "which", lambda tool: "/bin/storcli" if tool == "storcli" else None
    )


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
    pds, vds = collector.RaidCollector(runner, 5).collect(tracker)
    assert {p["ctl_no"] for p in pds} == {0, 1}
    assert {v["controller"] for v in vds} == {0, 1}
    assert tracker.as_list() == []


def test_timeout_uses_stable_identifier() -> None:
    """A vendor tool timeout is recorded as raid_tool_timeout."""
    runner = _FakeRunner(
        {
            ("lspci",): "RAID bus controller: LSI MegaRAID",
            ("storcli", "show"): "Number of Controllers = 1",
            ("storcli", "/c0", "show", "all"): CommandError("timeout: storcli"),
        }
    )
    tracker = DegradationTracker()
    collector.RaidCollector(runner, 5).collect(tracker)
    assert tracker.as_list() == ["raid_tool_timeout"]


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
    collector.RaidCollector(runner, 5).collect(tracker)
    assert tracker.as_list() == ["raid_tool_parse_failed"]


def test_no_raid_hardware_is_silent() -> None:
    """No RAID evidence means no records and no degradation."""
    tracker = DegradationTracker()
    pds, vds = collector.RaidCollector(_FakeRunner({("lspci",): "VGA controller"}), 5).collect(
        tracker
    )
    assert (pds, vds, tracker.as_list()) == ([], [], [])
