"""RAID hardware detection and parsed model collection."""

from __future__ import annotations

import re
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
VIRTUAL_CONTROLLER_TOKENS = ("vmware", "pvscsi", "virtio", "qemu", "xen", "hyper-v", "virtual")
TOOLS = ("sas3ircu", "sas2ircu", "storcli", "storcli64", "arcconf", "hiraidadm")
OUTPUT_MARKERS = (
    "controller",
    "total",
    "status",
    "virtual drive",
    "physical drive",
    "vd list",
    "pd list",
    "logical device",
    "ir volume",
    "physical device",
)

ParseFunc = Callable[[str, int], tuple[list[dict[str, Any]], list[dict[str, Any]]]]


@dataclass(frozen=True)
class VendorCommand:
    """One RAID vendor tool invocation."""

    tool: str
    controller: int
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


def _failure_identifier(exc: Exception) -> str:
    """Map a failure to the stable degradation identifier."""
    message = str(exc).lower()
    if message.startswith("timeout"):
        return "raid_tool_timeout"
    if message.startswith("unavailable"):
        return "raid_tool_not_found"
    return "raid_tool_parse_failed"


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
        if not any(marker in lowered for marker in OUTPUT_MARKERS):
            raise ValueError("unrecognized output")
        pds, vds = command.parse(output, command.controller)
        sinks.extend(pds, vds)
    except (CommandError, ValueError) as exc:
        tracker.add(_failure_identifier(exc))
        LOGGER.warning("RAID tool {} failed: {}", command.tool, exc)


def _build_command(tool: str, controller: int) -> VendorCommand:
    """Build the vendor command for one controller."""
    if tool in ("sas2ircu", "sas3ircu"):
        return VendorCommand(
            tool, controller, [tool, str(controller), "display"], parsers.parse_sas_display
        )
    if tool in ("storcli", "storcli64"):
        return VendorCommand(
            tool,
            controller,
            [tool, f"/c{controller}", "show", "all"],
            parsers.parse_storcli_show_all,
        )
    if tool == "arcconf":
        return VendorCommand(
            tool,
            controller,
            ["arcconf", "GETCONFIG", str(controller)],
            parsers.parse_adaptec_getconfig,
        )
    return VendorCommand(
        tool, controller, ["hiraidadm", f"c{controller}", "show", "all"], parsers.parse_hiraid_table
    )


def _list_controllers(runner: CommandRunner, timeout: int, tool: str) -> list[int]:
    """Enumerate controller numbers for a vendor tool, defaulting to one controller."""
    default = [1] if tool == "arcconf" else [0]
    try:
        if tool in ("storcli", "storcli64"):
            text = runner.run([tool, "show"], timeout=timeout)
            match = re.search(r"(?:Controller Count|Number of Controllers)\s*=\s*(\d+)", text)
            return list(range(int(match.group(1)))) if match and int(match.group(1)) else default
        if tool in ("sas2ircu", "sas3ircu"):
            text = runner.run([tool, "list"], timeout=timeout)
            found = [int(m) for m in re.findall(r"^\s*(\d+)\s+SAS\w*", text, re.M)]
            return found or default
        if tool == "arcconf":
            text = runner.run(["arcconf", "list"], timeout=timeout)
            match = re.search(r"Controllers found:\s*(\d+)", text)
            return (
                list(range(1, int(match.group(1)) + 1))
                if match and int(match.group(1))
                else default
            )
        text = runner.run(["hiraidadm", "show", "allctrl"], timeout=timeout)
        found = [int(m) for m in re.findall(r"Controller Id\s*\|\s*(\d+)", text)]
        return found or default
    except CommandError as exc:
        LOGGER.debug("controller enumeration for {} failed: {}", tool, exc)
        return default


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
        available = [tool for tool in TOOLS if shutil.which(tool) is not None]
        if "storcli" in available and "storcli64" in available:
            available.remove("storcli64")

        if has_sas3:
            if "sas3ircu" in available:
                self._run_tool("sas3ircu", tracker, sinks)
            else:
                tracker.add("raid_tool_not_found")
            return sinks.pds, sinks.vds

        if not has_raid:
            return sinks.pds, sinks.vds
        if not available:
            tracker.add("raid_tool_not_found")
            return sinks.pds, sinks.vds

        for tool in available:
            if tool != "sas3ircu":
                self._run_tool(tool, tracker, sinks)
        return sinks.pds, sinks.vds

    def _run_tool(self, tool: str, tracker: DegradationTracker, sinks: Sinks) -> None:
        """Run one vendor tool against every controller it reports."""
        for controller in _list_controllers(self.runner, self.timeout, tool):
            _collect_command(
                self.runner, self.timeout, _build_command(tool, controller), tracker, sinks
            )


def detect_hardware_evidence(runner: CommandRunner, timeout: int) -> tuple[bool, bool]:
    """Return (has_raid_evidence, has_sas3_evidence)."""
    lines: list[str] = []
    for command in ("lspci", "lsmod"):
        try:
            lines.extend(runner.run([command], timeout=timeout).splitlines())
        except CommandError:
            LOGGER.debug("hardware evidence source {} unavailable", command)
    lowered = [line.lower() for line in lines]
    # Virtual SCSI controllers (for example VMware PVSCSI) share the generic
    # "Serial Attached SCSI controller" PCI description but are not RAID/HBA
    # hardware and must not trigger a raid_tool_not_found degradation.
    physical = [
        line for line in lowered if not any(token in line for token in VIRTUAL_CONTROLLER_TOKENS)
    ]
    has_raid = any(token in line for line in physical for token in RAID_TOKENS)
    has_sas3 = any(token in line for line in physical for token in SAS3_TOKENS)
    return has_raid, has_sas3
