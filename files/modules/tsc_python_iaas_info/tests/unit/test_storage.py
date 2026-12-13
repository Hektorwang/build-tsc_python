"""Tests for lsblk parsing."""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Any

import pytest

from tsc_iaas_info.services import storage
from tsc_iaas_info.services.commands import CommandRunner
from tsc_iaas_info.services.storage import merge_disks, parse_lsblk

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "vendor" / "lsblk.txt"


def test_logical_volume_is_not_direct_disk() -> None:
    """RAID logical volumes are VDs and must not appear as direct disks."""
    disks = parse_lsblk(FIXTURE.read_text(encoding="utf-8"))
    assert len(disks) == 2
    assert all(d["type"] == "direct" for d in disks)
    assert all("LOGICAL" not in (d["model"] or "") for d in disks)


def test_bytes_converted_to_decimal_tb() -> None:
    """lsblk -b byte sizes convert to decimal TB."""
    line = (
        'NAME="sda" MODEL="X" SERIAL="S" SIZE="1000000000000" '
        'TYPE="disk" VENDOR="" TRAN="sata" WWN=""'
    )
    assert parse_lsblk(line)[0]["size"] == 1.0


def test_human_units_and_reverse_order() -> None:
    """Legacy lsblk fixtures: human-readable units and non-alphabetical order."""
    text = (
        'NAME="sdb" MODEL="SAMSUNG MZ7LH960" SERIAL="S3EVNX0K654321" SIZE="894.3G" '
        'TYPE="disk" VENDOR="ATA     " TRAN="sata" WWN="0x5002538e40a1b2c4"\n'
        'NAME="sda" MODEL="SAMSUNG MZ7LH960" SERIAL="S3EVNX0K123456" SIZE="894.3G" '
        'TYPE="disk" VENDOR="ATA     " TRAN="sata" WWN="0x5002538e40a1b2c3"\n'
        'NAME="sdd" MODEL="Generic Flash" SERIAL="FTP0001" SIZE="966.4M" '
        'TYPE="disk" VENDOR="SanDisk " TRAN="usb" WWN=""'
    )
    disks = parse_lsblk(text)
    assert [d["_name"] for d in disks] == ["sdb", "sda", "sdd"]
    assert disks[0]["size"] == pytest.approx(0.8943)
    assert disks[2]["size"] == pytest.approx(0.001, abs=1e-4)
    assert disks[2]["interface"] == "usb"


DEVICE = PurePosixPath(
    "/sys/devices/pci0000:00/0000:00:01.0/0000:03:00.0/host0/target0:0:0/0:0:0:0/block/sda"
)


class _Lspci(CommandRunner):
    def __init__(self, text: str = ""):
        self.text = text

    def run(self, argv: list[str], timeout: int) -> str:
        return self.text


def _disk(name: str, **extra: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "type": "direct",
        "model": "M",
        "serial": "S1",
        "wwn": None,
        "size": 1.0,
        "unit": "T",
        "ctl_no": None,
        "enc": None,
        "slot": None,
        "interface": None,
        "_vendor": "ATA",
        "_name": name,
        "_candidate": False,
    }
    base.update(extra)
    return base


def _patch_sysfs(monkeypatch: pytest.MonkeyPatch, pci_class: str | None) -> list[str]:
    """Fake sysfs without real directories (PCI addresses contain ':', illegal on Windows)."""
    seen: list[str] = []

    def read_class(pci_dir: PurePosixPath) -> str | None:
        seen.append(pci_dir.name)
        return pci_class

    monkeypatch.setattr(storage, "_block_device_path", lambda name, root: DEVICE)
    monkeypatch.setattr(storage, "_read_pci_class", read_class)
    return seen


def test_deepest_pci_address_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    """The controller (deepest PCI address) is inspected, not the root port."""
    seen = _patch_sysfs(monkeypatch, "010400")
    assert storage.pci_device_of(DEVICE) == ("0000:03:00.0", "010400")
    assert seen == ["0000:03:00.0"]


def test_pci_class_raid_controller_marks_candidate(monkeypatch: pytest.MonkeyPatch) -> None:
    """A disk below a 0104xx PCI device is a RAID candidate."""
    _patch_sysfs(monkeypatch, "010400")
    result = storage.classify_system_disks([_disk("sda")], _Lspci(), 1)
    assert result[0]["_candidate"] is True


def test_pci_class_sata_ahci_is_direct(monkeypatch: pytest.MonkeyPatch) -> None:
    """0106xx without RAID in the lspci description stays direct."""
    _patch_sysfs(monkeypatch, "010601")
    ahci = _Lspci("0000:03:00.0 SATA controller: Intel AHCI")
    assert storage.classify_system_disks([_disk("sda")], ahci, 1)[0]["_candidate"] is False
    raid = _Lspci("0000:03:00.0 SATA controller: Intel SATA Controller [RAID mode]")
    assert storage.classify_system_disks([_disk("sda")], raid, 1)[0]["_candidate"] is True


def test_virtual_disk_is_direct_before_sysfs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Virtual disks are direct even if sysfs would say RAID."""
    _patch_sysfs(monkeypatch, "010400")
    disk = _disk("sda", model="Virtual disk")
    assert storage.classify_system_disks([disk], _Lspci(), 1)[0]["_candidate"] is False


def test_keyword_fallback_only_without_pci_class(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without sysfs data the vendor keyword fallback applies."""
    monkeypatch.setattr(storage, "_block_device_path", lambda name, root: None)
    perc = _disk("sdb", model="PERC H730", serial=None)
    plain = _disk("sdc", model="ST1")
    result = storage.classify_system_disks([perc, plain], _Lspci(), 1)
    assert [d["_candidate"] for d in result] == [True, False]


def test_merge_unmatched_candidate_keeps_identityless_disk() -> None:
    """Unmatched RAID/HBA candidates stay in storage even without serial/wwn.

    A disk behind a RAID controller is still a physical disk (requirement 2.2.4
    step 5); missing identity is a field-level degradation, not a reason to drop
    the disk from the asset list.
    """
    with_id = _disk("sda", _candidate=True)
    without_id = _disk("sdb", _candidate=True, serial=None, wwn=None)
    merged = merge_disks([], [with_id, without_id])
    assert [d["type"] for d in merged] == ["raid", "raid"]


def test_lsblk_record_without_size_is_skipped() -> None:
    """Requirement 2.2.4 step 2: records without a size are not disks."""
    line = 'NAME="sda" MODEL="M" SERIAL="S" SIZE="" TYPE="disk" VENDOR="" TRAN="" WWN=""'
    assert not parse_lsblk(line)


def test_interface_prefers_lsblk_over_raid_tool() -> None:
    """The merged interface comes from lsblk when it is available."""
    raid = {
        "type": "raid",
        "serial": "S1",
        "wwn": None,
        "model": None,
        "size": 1.0,
        "unit": "T",
        "ctl_no": 0,
        "enc": 252,
        "slot": 0,
        "interface": "SAS",
    }
    merged = merge_disks([raid], [_disk("sda", serial="S1", interface="SATA")])
    assert merged[0]["interface"] == "SATA"


def test_interface_falls_back_to_raid_tool() -> None:
    """When lsblk has no interface, the RAID tool value is kept."""
    raid = {
        "type": "raid",
        "serial": "S1",
        "wwn": None,
        "model": None,
        "size": 1.0,
        "unit": "T",
        "ctl_no": 0,
        "enc": 252,
        "slot": 0,
        "interface": "SAS",
    }
    merged = merge_disks([raid], [_disk("sda", serial="S1")])
    assert merged[0]["interface"] == "SAS"


def test_merged_output_always_has_type() -> None:
    """Every storage[] record carries its type, and RAID type wins on a merge."""
    raid = {
        "type": "raid",
        "serial": "S1",
        "wwn": None,
        "model": None,
        "size": 1.0,
        "unit": "T",
        "ctl_no": 0,
        "enc": 252,
        "slot": 0,
        "interface": "SAS",
    }
    system = _disk("sda", model="M1")
    plain = _disk("sdb", serial="S2")
    merged = merge_disks([raid], [system, plain])
    assert [d["type"] for d in merged] == ["raid", "direct"]
    assert merged[0]["model"] == "M1"
    assert all("_name" not in d and "_candidate" not in d for d in merged)
