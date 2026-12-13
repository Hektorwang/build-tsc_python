"""Direct disk discovery and RAID-to-lsblk merge projection."""

from __future__ import annotations

import re
from pathlib import Path, PurePath
from typing import Any, Mapping

from .commands import CommandError, CommandRunner
from .sn import normalize_text

DISK_FIELDS = (
    "type",
    "model",
    "serial",
    "wwn",
    "size",
    "unit",
    "ctl_no",
    "enc",
    "slot",
    "interface",
)


def parse_lsblk(text: str) -> list[dict[str, Any]]:
    """Parse `lsblk -Pdo ...` output into disk candidates."""
    pattern = re.compile(r'(\w+)="([^"]*)"')
    disks: list[dict[str, Any]] = []
    for line in text.splitlines():
        fields = dict(pattern.findall(line))
        if fields.get("TYPE") != "disk" or not fields.get("NAME") or not fields.get("SIZE"):
            # Requirement 2.2.4 step 2: only records with a name and size are disks.
            continue
        if _is_logical_volume(fields):
            # RAID virtual disks are configuration state, not static assets.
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
                "_name": fields["NAME"],
                "_candidate": False,
            }
        )
    return disks


def _is_logical_volume(fields: Mapping[str, str]) -> bool:
    """Return True for controller-exported logical volumes (VDs)."""
    model = (fields.get("MODEL") or "").strip().lower()
    return "logical volume" in model or model.startswith("logical")


def _size_tb(raw: str | None) -> float | None:
    text = normalize_text(raw)
    if text is None:
        return None
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)([KMGTPE]?)(B?)", text, re.I)
    if not match:
        return None
    value = float(match.group(1))
    unit = match.group(2).upper()
    # Decimal units, converted to TB. A bare number is bytes (lsblk -b).
    factors = {"": 1e-12, "K": 1e-9, "M": 1e-6, "G": 1e-3, "T": 1, "P": 1e3, "E": 1e6}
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
            # lsblk has the authoritative interface; the RAID tool only supplements it.
            if system_disk.get("interface") is not None:
                merged["interface"] = system_disk.get("interface")
            used.add(index)
            break
        result.append(merged)
    for index, system_disk in enumerate(system_disks):
        if index in used:
            continue
        if system_disk.get("_candidate"):
            # Behind a RAID/HBA controller but unmatched by the vendor tool. Even
            # without serial/wwn it is still a RAID-managed physical disk (requirement
            # 2.2.4 step 5: RAID/HBA-managed disks including JBOD are `raid`), not
            # something to drop silently. Missing identity is handled by the storage
            # field degradation checks, not by omitting the disk.
            record = _disk_skeleton(system_disk)
            record["type"] = "raid"
            result.append(record)
            continue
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
        ["lsblk", "-bPdo", "NAME,MODEL,SERIAL,SIZE,TYPE,VENDOR,TRAN,WWN"],
        timeout=timeout,
    )
    return parse_lsblk(output)


PCI_ADDR = re.compile(r"^[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$", re.I)
VIRTUAL_TOKENS = ("virtual disk", "vmware", "virtio", "qemu", "xen")
VIRTUAL_NAME = re.compile(r"^(vd|xvd)[a-z]+$")
VENDOR_KEYWORDS = ("megaraid", "adaptec", "perc", "smartarray", "hiraid", "raid", "logical")


def _block_device_path(name: str, sys_root: Path) -> PurePath | None:
    """Resolve /sys/block/<name> to its real device path."""
    try:
        return (sys_root / "block" / name).resolve(strict=True)
    except OSError:
        return None


def _read_pci_class(pci_dir: PurePath) -> str | None:
    """Read the sysfs ``class`` attribute of a PCI device directory."""
    try:
        raw = Path(pci_dir, "class").read_text(encoding="utf-8").strip().lower()
    except OSError:
        return None
    return raw.removeprefix("0x")


def pci_device_of(device_path: PurePath) -> tuple[str | None, str | None]:
    """Return (pci_address, pci_class) of the nearest PCI device above a block device.

    The path depth is not fixed, so every parent is inspected and the deepest
    component that looks like a PCI address wins.
    """
    for part in [device_path, *device_path.parents]:
        if PCI_ADDR.match(part.name):
            return part.name, _read_pci_class(part)
    return None, None


def _is_virtual(disk: Mapping[str, Any]) -> bool:
    text = f"{disk.get('model') or ''} {disk.get('_vendor') or ''}".lower()
    if any(token in text for token in VIRTUAL_TOKENS):
        return True
    return bool(VIRTUAL_NAME.match(str(disk.get("_name") or "")))


def _pci_candidate(pci_class: str, description: str) -> bool:
    """Return True when the PCI class marks a RAID/HBA controller."""
    prefix = pci_class[:4]
    if prefix in ("0104", "0107"):
        return True
    return prefix == "0106" and "raid" in description.lower()


def classify_system_disks(
    disks: list[dict[str, Any]],
    runner: CommandRunner,
    timeout: int,
    sys_root: Path = Path("/sys"),
) -> list[dict[str, Any]]:
    """Mark lsblk disks that sit behind a RAID/HBA controller as RAID candidates.

    Order: virtual disks are direct; sysfs PCI class decides next; vendor/model
    keywords are only a fallback when the PCI class cannot be determined.
    """
    for disk in disks:
        disk["_candidate"] = False
        if _is_virtual(disk):
            continue
        device = _block_device_path(str(disk.get("_name") or ""), sys_root)
        address, pci_class = pci_device_of(device) if device is not None else (None, None)
        if pci_class is not None and address is not None:
            description = ""
            try:
                description = runner.run(["lspci", "-D", "-s", address], timeout=timeout)
            except CommandError:
                description = ""
            disk["_candidate"] = _pci_candidate(pci_class, description)
            continue
        text = f"{disk.get('model') or ''} {disk.get('_vendor') or ''}".lower()
        disk["_candidate"] = any(keyword in text for keyword in VENDOR_KEYWORDS)
    return disks
