"""RAID hardware detection and parsed model collection."""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from typing import Any, Callable

from ..lib.tsc_logger import get_logger
from ..services.commands import CommandError, CommandRunner
from ..services.degradation import DegradationTracker
from . import parsers

LOGGER = get_logger()

RAID_TOKENS = (
    "raid bus controller",
    "serial attached scsi controller",
    "megaraid",
    "adaptec",
    "fusion-mpt",
    "mpt2sas",
    "mpt3sas",
    "aacraid",
    "hiraid",
)
SAS3_TOKENS = ("sas3008", "sas3108", "sas3", "mpt3sas")
TOOLS = ("sas3ircu", "sas2ircu", "storcli", "arcconf", "hiraidadm")

ParseFunc = Callable[[str, int], tuple[list[dict[str, Any]], list[dict[str, Any]]]]


@dataclass(frozen=True)
class VendorCommand:
    """One RAID vendor tool invocation."""

    tool: str
    token: str
    argv: list[str]
    parse: ParseFunc


@dataclass
class Sinks:
    """Accumulator for parsed PD/VD records."""

    pds: list[dict[str, Any]] = field(default_factory=list)
    vds: list[dict[str, Any]] = field(default_factory=list)

    def extend(self, pds: list[dict[str, Any]], vds: list[dict[str, Any]]) -> None:
        """Add parsed records to the accumulators."""
        self.pds.extend(pds)
        self.vds.extend(vds)


def _collect_command(
    runner: CommandRunner,
    timeout: int,
    command: VendorCommand,
    tracker: DegradationTracker,
    sinks: Sinks,
) -> None:
    """Run one vendor tool and extend the sinks with parsed records."""
    try:
        output = runner.run(command.argv, timeout=timeout)
        lowered = output.lower()
        if "controller" not in lowered and "total" not in lowered and "status" not in lowered:
            return
        pds, vds = command.parse(output, 0)
        sinks.extend(pds, vds)
    except (CommandError, ValueError) as exc:
        suffix = "timeout" if "timeout" in str(exc).lower() else "parse_failed"
        tracker.add(f"raid_tool_{command.token}_{suffix}")
        LOGGER.warning("RAID tool {} failed: {}", command.token, exc)


def _vendor_commands() -> list[VendorCommand]:
    """Build the ordered list of vendor tool commands."""
    return [
        VendorCommand("sas2ircu", "sas2", ["sas2ircu", "0", "display"], parsers.parse_sas_display),
        VendorCommand(
            "storcli",
            "storcli",
            ["storcli", "/c0", "show", "all"],
            parsers.parse_storcli_show_all,
        ),
        VendorCommand(
            "arcconf",
            "adaptec",
            ["arcconf", "GETCONFIG", "0"],
            parsers.parse_adaptec_getconfig,
        ),
        VendorCommand(
            "hiraidadm",
            "hiraid",
            ["hiraidadm", "c0", "show", "all"],
            parsers.parse_hiraid_table,
        ),
    ]


@dataclass
class RaidCollector:
    """Detect RAID hardware and collect PD/VD models with vendor tools."""

    runner: CommandRunner
    timeout: int

    def collect(
        self, tracker: DegradationTracker
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Return (physical disks, virtual disks)."""
        sinks = Sinks()
        has_raid, has_sas3 = detect_hardware_evidence(self.runner, self.timeout)
        available = {tool for tool in TOOLS if shutil.which(tool) is not None}

        if has_sas3:
            if "sas3ircu" in available:
                self._run(
                    VendorCommand(
                        "sas3ircu",
                        "sas3",
                        ["sas3ircu", "0", "display"],
                        parsers.parse_sas_display,
                    ),
                    tracker,
                    sinks,
                )
            else:
                tracker.add("raid_tool_not_found")
            return sinks.pds, sinks.vds

        if not has_raid:
            return sinks.pds, sinks.vds
        if not available:
            tracker.add("raid_tool_not_found")
            return sinks.pds, sinks.vds

        for command in _vendor_commands():
            if command.tool in available:
                self._run(command, tracker, sinks)
        return sinks.pds, sinks.vds

    def _run(self, command: VendorCommand, tracker: DegradationTracker, sinks: Sinks) -> None:
        """Delegate one vendor command to the module-level runner."""
        _collect_command(self.runner, self.timeout, command, tracker, sinks)


def detect_hardware_evidence(runner: CommandRunner, timeout: int) -> tuple[bool, bool]:
    """Return (has_raid_evidence, has_sas3_evidence)."""
    lines: list[str] = []
    for command in ("lspci", "lsmod"):
        try:
            lines.extend(runner.run([command], timeout=timeout).splitlines())
        except CommandError:
            LOGGER.debug("hardware evidence source {} unavailable", command)
    lowered = [line.lower() for line in lines]
    has_raid = any(token in line for line in lowered for token in RAID_TOKENS)
    has_sas3 = any(token in line for line in lowered for token in SAS3_TOKENS)
    return has_raid, has_sas3
