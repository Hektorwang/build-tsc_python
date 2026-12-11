"""Direct disk discovery and RAID-to-lsblk merge projection."""

from __future__ import annotations

import re
from typing import Any, Mapping

from .commands import CommandRunner
from .sn import normalize_text

DISK_FIELDS = ("model", "serial", "wwn", "size", "unit", "ctl_no", "enc", "slot", "interface")


def parse_lsblk(text: str) -> list[dict[str, Any]]:
    """Parse `lsblk -Pdo ...` output into disk candidates."""
    pattern = re.compile(r'(\w+)="([^"]*)"')
    disks: list[dict[str, Any]] = []
    for line in text.splitlines():
        fields = dict(pattern.findall(line))
        if fields.get("TYPE") != "disk" or not fields.get("NAME"):
            continue
        size = _size_tb(fields.get("SIZE"))
        disks.append(
            {
                "type": "direct",
                "model": normalize_text(fields.get("MODEL")),
                "serial": normalize_text(fields.get("SERIAL")),
                "wwn": normalize_text(fields.get("WWN")),
                "size": size,
                "unit": "T",
                "ctl_no": None,
                "enc": None,
                "slot": None,
                "interface": normalize_text(fields.get("TRAN")),
                "_vendor": normalize_text(fields.get("VENDOR")),
            }
        )
    return disks


def _size_tb(raw: str | None) -> float | None:
    text = normalize_text(raw)
    if text is None:
        return None
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)([KMGTPE]?)(B?)", text, re.I)
    if not match:
        return None
    value = float(match.group(1))
    unit = match.group(2).upper()
    factors = {"": 1e12, "K": 1e9, "M": 1e6, "G": 1e3, "T": 1, "P": 1e-3, "E": 1e-6}
    return round(value * factors[unit], 4)


def merge_disks(
    raid_disks: list[dict[str, Any]], system_disks: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Merge RAID PD and lsblk disks by WWN or serial."""
    result: list[dict[str, Any]] = []
    used: set[int] = set()
    for raid_disk in raid_disks:
        merged = _disk_skeleton(raid_disk)
        for index, system_disk in enumerate(system_disks):
            if index in used or not _same_disk(raid_disk, system_disk):
                continue
            for field in ("model", "serial", "wwn", "size"):
                if merged[field] is None:
                    merged[field] = system_disk.get(field)
            if merged["interface"] is None:
                merged["interface"] = system_disk.get("interface")
            used.add(index)
            break
        result.append(merged)
    for index, system_disk in enumerate(system_disks):
        if index not in used:
            result.append(_disk_skeleton(system_disk))
    return result


def _disk_skeleton(source: Mapping[str, Any]) -> dict[str, Any]:
    return {field: source.get(field) for field in DISK_FIELDS}


def _same_disk(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    left_wwn = normalize_text(left.get("wwn"))
    right_wwn = normalize_text(right.get("wwn"))
    if left_wwn is not None and right_wwn is not None and left_wwn.lower() == right_wwn.lower():
        return True
    left_serial = normalize_text(left.get("serial"))
    right_serial = normalize_text(right.get("serial"))
    return (
        left_serial is not None
        and right_serial is not None
        and left_serial.lower() == right_serial.lower()
    )


def collect_lsblk_disks(runner: CommandRunner, timeout: int) -> list[dict[str, Any]]:
    """Collect system visible disks via lsblk."""
    output = runner.run(
        ["lsblk", "-Pdo", "NAME,MODEL,SERIAL,SIZE,TYPE,VENDOR,TRAN,WWN"],
        timeout=timeout,
    )
    return parse_lsblk(output)
