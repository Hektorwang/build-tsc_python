"""Tests for CollectorApp orchestration in static and runtime modes."""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tsc_iaas_info.config.settings import default_config_path, load_config
from tsc_iaas_info.models.document import WARNING_KEYS
from tsc_iaas_info.services import collector_app, runtime_collector, static_collector
from tsc_iaas_info.services.collector_app import CollectorApp
from tsc_iaas_info.services.commands import CommandError
from tsc_iaas_info.services.runtime_collector import RuntimeCollector
from tsc_iaas_info.services.static_collector import StaticCollector
from tsc_iaas_info.services.storage import DISK_FIELDS
from tests.unit._fakes import (
    FREE_95,
    LSCPU_VM,
    LSBLK_VM,
    PACKAGE_ROOT,
    STATIC_FACTS,
    MapRunner,
    make_app,
    make_args,
    patch_environment,
)
from tests.unit.test_raid_collector import _FakeRunner

CPU_BEFORE = [100, 0, 100, 700, 100, 0, 0, 0, 0, 0]
CPU_AFTER = [200, 0, 200, 800, 100, 0, 0, 0, 0, 0]  # delta total 300, idle 100


@pytest.fixture(name="cpu_samples")
def _cpu_samples(monkeypatch: pytest.MonkeyPatch) -> None:
    samples = iter([CPU_BEFORE, CPU_AFTER])
    monkeypatch.setattr(RuntimeCollector, "_cpu_sample", lambda self: next(samples))
    monkeypatch.setattr(runtime_collector, "time", SimpleNamespace(sleep=lambda seconds: None))


def _history_disk(**overrides: Any) -> dict[str, Any]:
    """Build a historical disk record with the canonical schema."""
    record: dict[str, Any] = {field: None for field in DISK_FIELDS}
    record.update({"type": "direct", "size": 1.0, "unit": "T"})
    record.update(overrides)
    return record


class _StubRaidCollector:
    """RaidCollector stand-in returning class-level canned records."""

    pds: list[dict[str, Any]] = []
    vds: list[dict[str, Any]] = []
    output_text: str = ""

    def __init__(self, _runner: Any, _timeout: int) -> None:
        pass

    def collect(self, _tracker: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Return the canned PD/VD records."""
        return self.pds, self.vds


def _mount(
    path: Path,
    options: str,
    used_percent: int,
    fstype: str = "xfs",
    device: str = "/dev/sda1",
) -> dict[str, Any]:
    return {
        "mount": str(path),
        "device": device,
        "fstype": fstype,
        "options": options,
        "size_total": 100_000_000_000,
        "size_available": 100_000_000_000 * (100 - used_percent) // 100,
        "inode_total": 1000,
        "inode_available": 1000 * (100 - used_percent) // 100,
    }


# ---------------------------------------------------------------- static mode


def test_static_document_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    """Static output has asset fields and meta, and never a warning object."""
    patch_environment(monkeypatch, dict(STATIC_FACTS), {})
    runner = MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM})
    doc = make_app(runner).run_static(make_args(), persist=False)
    assert "warning" not in doc
    assert doc["machine_type"] == "vm"
    assert doc["manufacturer"] == "VMware, Inc."
    assert doc["cpu"] == {
        "cpu_cnt": 1,
        "cpu_model": "Intel(R) Xeon(R) Silver 4110 CPU @ 2.10GHz",
    }
    assert [m["size"] for m in doc["memory"]] == [16.0, 16.0]
    assert doc["sn"] == "VMware-42-1b"
    assert doc["os_distribution"] == "AlmaLinux"
    assert doc["os_distribution_major_version"] == "8"
    assert doc["os_kernel"] == STATIC_FACTS["ansible_kernel"]
    assert doc["contract_no"] is None and doc["location"] is None
    assert doc["meta"]["schema_version"] == 3
    assert doc["meta"]["degraded"] == []
    assert datetime.fromisoformat(doc["meta"]["generated_at"]).tzinfo is not None
    assert [d["type"] for d in doc["storage"]] == ["direct"]
    assert doc["storage"][0]["size"] == pytest.approx(0.1288, abs=1e-4)


def test_static_persists_only_when_requested(monkeypatch: pytest.MonkeyPatch) -> None:
    """persist=False never touches the disk; persist=True calls persist_static."""
    patch_environment(monkeypatch, dict(STATIC_FACTS), {})
    calls: list[Any] = []
    monkeypatch.setattr(collector_app, "persist_static", lambda doc, log_dir: calls.append(log_dir))
    app = make_app(MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM}))
    app.run_static(make_args(), persist=False)
    assert not calls
    app.run_static(make_args(), persist=True)
    assert calls == [app.log_dir]


def test_static_cli_values_override_history(monkeypatch: pytest.MonkeyPatch) -> None:
    """CLI values win over history; absent values are inherited from history."""
    history = {"contract_no": "C-OLD", "location": "rack-old", "sn": "HIST-SN"}
    patch_environment(monkeypatch, dict(STATIC_FACTS), history)
    app = make_app(MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM}))
    inherited = app.run_static(make_args(), persist=False)
    assert (inherited["contract_no"], inherited["location"], inherited["sn"]) == (
        "C-OLD",
        "rack-old",
        "HIST-SN",
    )
    overridden = app.run_static(
        make_args(contract_no="C-NEW", location="roomA", sn="CLI-SN"), persist=False
    )
    assert (overridden["contract_no"], overridden["location"], overridden["sn"]) == (
        "C-NEW",
        "roomA",
        "CLI-SN",
    )


def test_static_history_is_read_from_app_log_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """History loading follows the app log directory instead of the global default."""
    monkeypatch.setattr(
        collector_app, "collect_facts_safely", lambda archive, tracker: dict(STATIC_FACTS)
    )
    (tmp_path / "tsc_iaas_info.json").write_text(
        json.dumps({"contract_no": "C-LOCAL"}), encoding="utf-8"
    )
    app = make_app(MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM}))
    app.log_dir = tmp_path
    doc = app.run_static(make_args(), persist=False)
    assert doc["contract_no"] == "C-LOCAL"


def test_static_blacklisted_explicit_sn_is_fatal(monkeypatch: pytest.MonkeyPatch) -> None:
    """An explicitly passed blacklisted SN aborts the run."""
    patch_environment(monkeypatch, dict(STATIC_FACTS), {})
    app = make_app(MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM}))
    with pytest.raises(ValueError):
        app.run_static(make_args(sn="To be filled by O.E.M."), persist=False)


def test_static_blacklisted_detected_sn_becomes_null(monkeypatch: pytest.MonkeyPatch) -> None:
    """A blacklisted auto-detected SN is normalised to null."""
    facts = dict(STATIC_FACTS, ansible_product_serial="0000000000")
    patch_environment(monkeypatch, facts, {})
    monkeypatch.setattr(static_collector, "_read_dmi", lambda name: None)
    runner = MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM})
    doc = make_app(runner).run_static(make_args(), persist=False)
    assert doc["sn"] is None


def test_static_sn_falls_back_to_dmi(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without an ansible serial, DMI sysfs is used as the auto-detection source."""
    facts = dict(STATIC_FACTS)
    facts.pop("ansible_product_serial")
    patch_environment(monkeypatch, facts, {})
    monkeypatch.setattr(
        static_collector,
        "_read_dmi",
        lambda name: "DMI-SN" if name == "product_serial" else None,
    )
    runner = MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM})
    doc = make_app(runner).run_static(make_args(), persist=False)
    assert doc["sn"] == "DMI-SN"


def test_static_blacklisted_dmi_sn_becomes_null(monkeypatch: pytest.MonkeyPatch) -> None:
    """A blacklisted DMI serial is normalised to null like a fact value."""
    facts = dict(STATIC_FACTS)
    facts.pop("ansible_product_serial")
    patch_environment(monkeypatch, facts, {})
    monkeypatch.setattr(static_collector, "_read_dmi", lambda name: "To be filled by O.E.M.")
    runner = MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM})
    doc = make_app(runner).run_static(make_args(), persist=False)
    assert doc["sn"] is None


def test_static_fact_failure_is_degraded_not_fatal() -> None:
    """Without ansible the run still completes and records the failure."""
    app = make_app(MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM}))
    doc = app.run_static(make_args(), persist=False)
    assert "ansible_facts_collection_failed" in doc["meta"]["degraded"]


def test_static_missing_required_fields_degrade(monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing required fields give nulls plus a degradation entry."""
    patch_environment(monkeypatch, {}, {})
    monkeypatch.setattr(StaticCollector, "_dmi", lambda self, name: None)
    monkeypatch.setattr(StaticCollector, "_os_release_path", lambda self: None)
    monkeypatch.setattr(static_collector, "_read_dmi", lambda name: None)
    runner = MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM})
    doc = make_app(runner).run_static(make_args(), persist=False)
    assert doc["product_name"] is None
    assert "required_field_collection_failed" in doc["meta"]["degraded"]
    assert len(doc["meta"]["degraded"]) == len(set(doc["meta"]["degraded"]))


def test_static_lsblk_failure_degrades(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failing lsblk does not abort the run."""
    patch_environment(monkeypatch, dict(STATIC_FACTS), {})
    doc = make_app(MapRunner({})).run_static(make_args(), persist=False)
    assert doc["storage"] == []
    assert "required_field_collection_failed" in doc["meta"]["degraded"]


def test_static_corrupt_history_degrades(monkeypatch: pytest.MonkeyPatch) -> None:
    """A corrupt baseline is treated as absent and reported in meta.degraded."""
    patch_environment(monkeypatch, dict(STATIC_FACTS), {})
    monkeypatch.setattr(collector_app, "load_history", lambda _path: (None, True))
    runner = MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM})
    doc = make_app(runner).run_static(make_args(), persist=False)
    assert "history_file_corrupted" in doc["meta"]["degraded"]


def test_static_storage_missing_model_degrades(monkeypatch: pytest.MonkeyPatch) -> None:
    """A storage record without model or size is a required-field failure."""
    patch_environment(monkeypatch, dict(STATIC_FACTS), {})
    lsblk = (
        'NAME="sda" MODEL="" SERIAL="S1" SIZE="1000000000000" '
        'TYPE="disk" VENDOR="ATA" TRAN="sata" WWN=""'
    )
    doc = make_app(MapRunner({"lsblk": lsblk})).run_static(make_args(), persist=False)
    assert doc["storage"][0]["model"] is None
    assert "required_field_collection_failed" in doc["meta"]["degraded"]


def test_static_fills_missing_fields_from_history(monkeypatch: pytest.MonkeyPatch) -> None:
    """Historical JSON is the lowest-priority source for static fields."""
    history: dict[str, Any] = {
        "machine_type": "pm",
        "product_name": "PowerEdge R740",
        "manufacturer": "Dell Inc.",
        "cpu": {"cpu_model": "Xeon Gold 6130", "cpu_cnt": 2},
        "memory": [{"locator": "A1", "type": "DDR4", "size": 32.0, "unit": "G"}],
        "storage": [_history_disk(model="ST1000", serial="S1", interface="sata")],
    }
    patch_environment(monkeypatch, {}, history)
    monkeypatch.setattr(StaticCollector, "_dmi", lambda self, name: None)
    monkeypatch.setattr(StaticCollector, "_os_release_path", lambda self: None)
    monkeypatch.setattr(static_collector, "_read_dmi", lambda name: None)
    doc = make_app(MapRunner({})).run_static(make_args(), persist=False)
    assert doc["machine_type"] == "pm"
    assert doc["product_name"] == "PowerEdge R740"
    assert doc["manufacturer"] == "Dell Inc."
    assert doc["cpu"] == {"cpu_model": "Xeon Gold 6130", "cpu_cnt": 2}
    assert doc["memory"] == history["memory"]
    assert doc["storage"] == history["storage"]
    # The lsblk command itself failed this run (a global event), so degradation
    # remains even though history supplied the values. Field-scoped failures for
    # the recovered scalar fields were cleared by apply_history_fallback.
    assert "required_field_collection_failed" in doc["meta"]["degraded"]


def test_static_current_values_beat_history(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fields collected this run are never overwritten by history."""
    history: dict[str, Any] = {
        "product_name": "Old Product",
        "manufacturer": "Old Vendor",
        "cpu": {"cpu_model": "Old CPU", "cpu_cnt": 8},
        "memory": [{"locator": "OLD", "type": "DDR3", "size": 8.0, "unit": "G"}],
        "storage": [_history_disk(model="Old Disk", serial="OLD", interface="sata")],
    }
    patch_environment(monkeypatch, dict(STATIC_FACTS), history)
    runner = MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM})
    doc = make_app(runner).run_static(make_args(), persist=False)
    assert doc["product_name"] == "VMware Virtual Platform"
    assert doc["manufacturer"] == "VMware, Inc."
    assert doc["cpu"]["cpu_model"] == "Intel(R) Xeon(R) Silver 4110 CPU @ 2.10GHz"
    assert doc["cpu"]["cpu_cnt"] == 1
    assert [m["size"] for m in doc["memory"]] == [16.0, 16.0]
    assert [d["model"] for d in doc["storage"]] == ["Virtual disk"]


def test_static_ignores_invalid_history_records(monkeypatch: pytest.MonkeyPatch) -> None:
    """Historical records that cannot satisfy the schema are dropped."""
    history: dict[str, Any] = {
        "memory": [{"locator": "A1"}, {"locator": "A2", "type": "DDR4", "size": 16.0, "unit": "G"}],
        "storage": [
            {"model": "No type", "size": 1.0},
            {"type": "direct", "model": None, "size": 1.0},
            {"type": "direct", "model": "No size"},
        ],
    }
    facts = dict(STATIC_FACTS)
    facts.pop("ansible_memory_devices")
    patch_environment(monkeypatch, facts, history)
    doc = make_app(MapRunner({})).run_static(make_args(), persist=False)
    assert doc["memory"] == [{"locator": "A2", "type": "DDR4", "size": 16.0, "unit": "G"}]
    assert doc["storage"] == []


class _StaticRaid(_StubRaidCollector):
    """One RAID-managed physical disk."""

    pds = [
        _history_disk(
            type="raid",
            ctl_no=0,
            enc=0,
            slot=0,
            state="Onln",
            model="RAID Disk",
            serial="RAIDSER",
            size=1.0,
            interface="SAS",
        )
    ]


def test_static_raid_managed_disk_is_type_raid(monkeypatch: pytest.MonkeyPatch) -> None:
    """RAID/JBOD physical disks enter storage as type raid, next to direct disks."""
    patch_environment(monkeypatch, dict(STATIC_FACTS), {})
    monkeypatch.setattr(collector_app, "RaidCollector", _StaticRaid)
    runner = MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM})
    doc = make_app(runner).run_static(make_args(), persist=False)
    assert sorted(disk["type"] for disk in doc["storage"]) == ["direct", "raid"]
    raid = next(disk for disk in doc["storage"] if disk["type"] == "raid")
    assert (raid["ctl_no"], raid["model"], raid["size"]) == (0, "RAID Disk", 1.0)
    assert doc["meta"]["degraded"] == []


class _ArchivedRaid(_StubRaidCollector):
    """RaidCollector stand-in with raw vendor output."""

    output_text = "### storcli /c0 show all\nraw output\n"


def test_static_archives_raid_output_beside_facts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Static collection writes one plain-text RAID archive next to facts."""
    patch_environment(monkeypatch, dict(STATIC_FACTS), {})
    monkeypatch.setattr(collector_app, "RaidCollector", _ArchivedRaid)
    app = make_app(MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM}), log_dir=tmp_path)
    app.run_static(make_args(), persist=False)
    archived = list(tmp_path.glob("raid_*.txt"))
    assert len(archived) == 1
    assert archived[0].read_text(encoding="utf-8") == _ArchivedRaid.output_text


def test_static_real_raid_collector_writes_raw_archive(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The real RaidCollector's raw vendor output flows through the real archive."""
    lsi = Path(__file__).resolve().parents[2] / "fixtures" / "vendor" / "lsi"
    show_all = (lsi / "c0_show_healthy.txt").read_text(encoding="utf-8")
    runner = _FakeRunner(
        {
            ("lspci",): "RAID bus controller: LSI MegaRAID",
            ("storcli", "show"): (lsi / "show.txt").read_text(encoding="utf-8"),
            ("storcli", "/c0", "show", "all"): show_all,
            ("lsblk",): LSBLK_VM,
        }
    )
    monkeypatch.setattr(shutil, "which", lambda tool: "/bin/storcli" if tool == "storcli" else None)
    patch_environment(monkeypatch, dict(STATIC_FACTS), {})
    app = make_app(runner, log_dir=tmp_path)
    app.run_static(make_args(), persist=False)
    archived = sorted(tmp_path.glob("raid_*.txt"))
    assert len(archived) == 1
    text = archived[0].read_text(encoding="utf-8")
    assert "### storcli show" in text
    assert "### storcli /c0 show all" in text
    assert "Number of Controllers = 1" in text


def test_tool_version_prefers_module_release_note(tmp_path: Path) -> None:
    """The module's own release note wins over the bundle-wide one."""
    module_root = tmp_path / "module"
    package_root = module_root / "src" / "tsc_iaas_info"
    package_root.mkdir(parents=True)
    (module_root / "release-note.md").write_text(
        "# Release Note\n\n## Version=9.9.9\n", encoding="utf-8"
    )
    config = load_config(default_config_path(PACKAGE_ROOT))
    app = CollectorApp(config, package_root, MapRunner({}))
    assert app._tool_version() == "9.9.9"  # pylint: disable=protected-access


# --------------------------------------------------------------- runtime mode


@pytest.mark.usefixtures("cpu_samples")
def test_runtime_document_without_warnings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A healthy host produces numeric usage values and an all-null warning object."""
    facts = dict(STATIC_FACTS, ansible_mounts=[_mount(tmp_path, "rw,relatime", 10)])
    patch_environment(monkeypatch, facts, {})
    free = FREE_95.replace("95000000000", "10000000000")
    doc = make_app(MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM, "free": free})).run_runtime()
    assert set(doc) == {"meta", "cpu", "memory", "storage", "warning"}
    assert doc["cpu"] == {"used_percent": 66.67, "iowait_percent": 0.0}
    assert set(doc["warning"]) == set(WARNING_KEYS)
    assert all(value is None for value in doc["warning"].values())
    assert set(doc["storage"]) == {"mountpoint", "raid", "count"}
    assert doc["storage"]["raid"] == []
    assert doc["storage"]["count"] == {"raid": 0, "direct": 1}
    mount = doc["storage"]["mountpoint"][0]
    assert set(mount) == {"target", "source", "filesystem", "size", "inodes", "writable"}
    assert mount["target"] == str(tmp_path)
    assert mount["source"] == "/dev/sda1"
    assert mount["filesystem"] == "xfs"
    assert mount["size"]["used_percent"] == 10.0
    assert mount["inodes"] == {"total": 1000, "used": 100, "used_percent": 10.0}
    assert mount["writable"] is True
    assert doc["meta"]["degraded"] == []


@pytest.mark.usefixtures("cpu_samples")
def test_runtime_threshold_warnings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Strictly greater than the threshold triggers warnings; read-only mounts are reported."""
    readonly = tmp_path / "ro"
    facts = dict(
        STATIC_FACTS,
        ansible_mounts=[_mount(tmp_path, "rw,relatime", 95), _mount(readonly, "ro", 10)],
    )
    patch_environment(monkeypatch, facts, {})
    runner = MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM, "free": FREE_95})
    warning = make_app(runner, cpu=50).run_runtime()["warning"]
    assert warning["cpu_usage"] == {"value": 66.67, "threshold": 50, "targets": []}
    assert warning["memory_usage"] == {"value": 95.0, "threshold": 90, "targets": []}
    assert warning["storage_usage"] == {"value": 95.0, "threshold": 90, "targets": [str(tmp_path)]}
    assert warning["inode_usage"]["targets"] == [str(tmp_path)]
    assert warning["storage_unwritable"] == {"targets": [str(readonly)]}
    assert warning["raid_status"] is None


@pytest.mark.usefixtures("cpu_samples")
def test_runtime_skips_network_and_optical_mounts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Network, optical, and loop mounts are neither collected nor alerted."""
    facts = dict(
        STATIC_FACTS,
        ansible_mounts=[
            _mount(tmp_path, "rw", 10),
            _mount(tmp_path / "nas", "rw", 99, fstype="nfs4", device="nas:/export"),
            _mount(tmp_path / "cd", "ro", 100, fstype="iso9660", device="/dev/sr0"),
            _mount(tmp_path / "loop", "ro", 100, fstype="ext4", device="/dev/loop0"),
        ],
    )
    patch_environment(monkeypatch, facts, {})
    doc = make_app(MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM})).run_runtime()
    assert [m["target"] for m in doc["storage"]["mountpoint"]] == [str(tmp_path)]
    assert doc["warning"]["storage_usage"] is None
    assert doc["warning"]["inode_usage"] is None
    assert doc["warning"]["storage_unwritable"] is None


@pytest.mark.usefixtures("cpu_samples")
def test_runtime_threshold_is_strictly_greater(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A value equal to the threshold does not warn."""
    patch_environment(
        monkeypatch, dict(STATIC_FACTS, ansible_mounts=[_mount(tmp_path, "rw", 10)]), {}
    )
    runner = MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM, "free": FREE_95})
    warning = make_app(runner, memory=95).run_runtime()["warning"]
    assert warning["memory_usage"] is None


@pytest.mark.usefixtures("cpu_samples")
def test_runtime_projects_degradation_to_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    """meta.degraded and warning.collection_degraded carry identical entries."""
    patch_environment(monkeypatch, {}, {})
    doc = make_app(MapRunner({})).run_runtime()
    assert doc["meta"]["degraded"]
    assert doc["warning"]["collection_degraded"] == doc["meta"]["degraded"]
    assert set(doc["warning"]) == set(WARNING_KEYS)


@pytest.mark.usefixtures("cpu_samples")
def test_runtime_corrupt_history_degrades(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A corrupt baseline does not crash runtime and is exposed as degraded."""
    facts = dict(STATIC_FACTS, ansible_mounts=[_mount(tmp_path, "ro", 10)])
    patch_environment(monkeypatch, facts, {})
    monkeypatch.setattr(collector_app, "load_history", lambda _path: (None, True))
    doc = make_app(MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM, "free": FREE_95})).run_runtime()
    assert "history_file_corrupted" in doc["meta"]["degraded"]
    assert doc["warning"]["collection_degraded"] == doc["meta"]["degraded"]


@pytest.mark.usefixtures("cpu_samples")
def test_runtime_disk_changes_skipped_without_current_storage(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A failed disk collection must not look like every disk disappeared."""
    history = {"storage": [{"type": "direct"}, {"type": "raid"}]}
    facts = dict(STATIC_FACTS, ansible_mounts=[_mount(tmp_path, "ro", 10)])
    patch_environment(monkeypatch, facts, history)
    warning = make_app(MapRunner({"free": FREE_95})).run_runtime()["warning"]
    assert warning["pd_cnt_diffrent"] is None
    assert warning["direct_disk_cnt_diffrent"] is None


@pytest.mark.usefixtures("cpu_samples")
def test_runtime_detects_hardware_changes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Differences against the baseline raise the hardware change warnings."""
    history = {
        "cpu": {"cpu_cnt": 4, "cpu_model": "Old CPU"},
        "memory": [{"size": 16.0}, {"size": 16.0}, {"size": 16.0}, {"size": 16.0}],
        "storage": [{"type": "direct"}, {"type": "direct"}],
    }
    facts = dict(STATIC_FACTS, ansible_mounts=[_mount(tmp_path, "rw", 10)])
    patch_environment(monkeypatch, facts, history)
    free = FREE_95.replace("95000000000", "10000000000")
    runner = MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM, "free": free})
    warning = make_app(runner).run_runtime()["warning"]
    assert warning["cpu_cnt_changed"] == {"original": 4, "current": 1}
    assert warning["cpu_model_changed"]["original"] == "Old CPU"
    assert warning["memory_slot_cnt_changed"] == {"original": 4, "current": 2}
    assert warning["memory_total_changed"] == {"original": 64.0, "current": 32.0, "unit": "G"}
    assert warning["direct_disk_cnt_diffrent"] == {"original": 2, "current": 1}


class _MissingIdentityRaid(_StubRaidCollector):
    """RAID records without a PD slot or VD id."""

    pds = [
        {
            "type": "raid",
            "ctl_no": 0,
            "enc": 0,
            "slot": None,
            "state": "Online",
            "model": "M",
            "serial": "S",
            "wwn": None,
            "size": 1.0,
            "unit": "T",
            "interface": "SAS",
        }
    ]
    vds = [{"controller": 0, "vd": None, "state": "Optimal"}]


class _MissingStateRaid(_StubRaidCollector):
    """RAID records whose vendor state is absent."""

    pds = [
        {
            "type": "raid",
            "ctl_no": 0,
            "enc": 0,
            "slot": 0,
            "state": None,
            "model": "M",
            "serial": "S",
            "wwn": None,
            "size": 1.0,
            "unit": "T",
            "interface": "SAS",
        }
    ]
    vds = [{"controller": 0, "vd": "0", "state": None}]


def _raid_pd(state: str, slot: int) -> dict[str, Any]:
    """Build one RAID physical disk record."""
    return {
        "type": "raid",
        "ctl_no": 0,
        "enc": 0,
        "slot": slot,
        "state": state,
        "model": "M",
        "serial": f"S{slot}",
        "wwn": None,
        "size": 1.0,
        "unit": "T",
        "interface": "SAS",
    }


class _HealthyRaid(_StubRaidCollector):
    """RAID PD and VD with normal vendor states."""

    pds = [_raid_pd("Onln", 0)]
    vds = [{"controller": 0, "vd": "0", "state": "Optl"}]


class _MixedRaid(_StubRaidCollector):
    """One healthy PD, one offline PD, and a degraded VD."""

    pds = [_raid_pd("Onln", 0), _raid_pd("Offln", 1)]
    vds = [{"controller": 0, "vd": "0", "state": "Dgrd"}]


class _UnknownStateRaid(_StubRaidCollector):
    """RAID records with a vendor state outside the mapping table."""

    pds = [
        {
            "type": "raid",
            "ctl_no": 0,
            "enc": 0,
            "slot": 0,
            "state": "Weird",
            "model": "M",
            "serial": "S",
            "wwn": None,
            "size": 1.0,
            "unit": "T",
            "interface": "SAS",
        }
    ]
    vds = []


def _run_runtime_with_raid(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stub: type[_StubRaidCollector]
) -> dict[str, Any]:
    facts = dict(STATIC_FACTS, ansible_mounts=[_mount(tmp_path, "ro", 10)])
    patch_environment(monkeypatch, facts, {})
    monkeypatch.setattr(collector_app, "RaidCollector", stub)
    runner = MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM, "free": FREE_95})
    return make_app(runner).run_runtime()


@pytest.mark.usefixtures("cpu_samples")
def test_runtime_missing_raid_identity_degrades(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A PD without slot or a VD without id is a required-field failure."""
    doc = _run_runtime_with_raid(monkeypatch, tmp_path, _MissingIdentityRaid)
    assert "required_field_collection_failed" in doc["meta"]["degraded"]


@pytest.mark.usefixtures("cpu_samples")
def test_runtime_missing_raid_state_has_null_desc(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Absent vendor state yields null state_desc and no RAID alert."""
    doc = _run_runtime_with_raid(monkeypatch, tmp_path, _MissingStateRaid)
    assert all(obj["state_desc"] is None for obj in doc["storage"]["raid"])
    assert doc["warning"]["raid_status"] is None


@pytest.mark.usefixtures("cpu_samples")
def test_runtime_unknown_raid_state_warns(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """An unmapped state is unknown/warning, never info."""
    doc = _run_runtime_with_raid(monkeypatch, tmp_path, _UnknownStateRaid)
    alert = doc["warning"]["raid_status"]
    assert alert[0]["state_desc"] == "unknown"
    assert alert[0]["state_level"] == "warning"


@pytest.mark.usefixtures("cpu_samples")
@pytest.mark.usefixtures("cpu_samples")
def test_runtime_healthy_raid_is_not_a_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Normal VD/PD objects stay in storage.raid but never enter warning.raid_status."""
    doc = _run_runtime_with_raid(monkeypatch, tmp_path, _HealthyRaid)
    assert len(doc["storage"]["raid"]) == 2
    assert {obj["state_desc"] for obj in doc["storage"]["raid"]} == {"online", "normal"}
    assert doc["warning"]["raid_status"] is None
    assert doc["meta"]["degraded"] == []


@pytest.mark.usefixtures("cpu_samples")
def test_runtime_abnormal_raid_is_reported(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Abnormal VD/PD objects appear in both storage.raid and warning.raid_status."""
    doc = _run_runtime_with_raid(monkeypatch, tmp_path, _MixedRaid)
    assert len(doc["storage"]["raid"]) == 3
    alert = doc["warning"]["raid_status"]
    assert [item for item in alert if item.get("pd") == "0:1"]
    assert [item for item in alert if item.get("vd") == "0"]
    assert {item["state_level"] for item in alert} == {"critical", "warning"}
    assert all(item["state_desc"] for item in alert)


@pytest.mark.usefixtures("cpu_samples")
def test_runtime_raid_tool_missing_is_collection_degraded(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """RAID hardware without any vendor tool degrades but does not crash."""
    monkeypatch.setattr(shutil, "which", lambda tool: None)
    facts = dict(STATIC_FACTS, ansible_mounts=[_mount(tmp_path, "ro", 10)])
    patch_environment(monkeypatch, facts, {})
    runner = MapRunner(
        {
            "lspci": "RAID bus controller: LSI MegaRAID",
            "lsblk": LSBLK_VM,
            "free": FREE_95,
        }
    )
    doc = make_app(runner).run_runtime()
    assert doc["storage"]["raid"] == []
    assert "raid_tool_not_found" in doc["meta"]["degraded"]
    assert doc["warning"]["collection_degraded"] == doc["meta"]["degraded"]
    assert doc["warning"]["raid_status"] is None


@pytest.mark.parametrize(
    ("tool_output", "identifier"),
    [
        (CommandError("timeout: storcli"), "raid_tool_timeout"),
        ("garbage", "raid_tool_parse_failed"),
    ],
)
@pytest.mark.usefixtures("cpu_samples")
def test_runtime_raid_tool_failure_is_collection_degraded(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    tool_output: Any,
    identifier: str,
) -> None:
    """RAID tool timeout or unparseable output reaches collection_degraded."""
    monkeypatch.setattr(shutil, "which", lambda tool: "/bin/storcli" if tool == "storcli" else None)
    facts = dict(STATIC_FACTS, ansible_mounts=[_mount(tmp_path, "ro", 10)])
    patch_environment(monkeypatch, facts, {})
    runner = MapRunner(
        {
            "lspci": "RAID bus controller: LSI MegaRAID",
            "storcli": tool_output,
            "lsblk": LSBLK_VM,
            "free": FREE_95,
        }
    )
    doc = make_app(runner, log_dir=tmp_path).run_runtime()
    assert doc["storage"]["raid"] == []
    assert identifier in doc["meta"]["degraded"]
    assert doc["warning"]["collection_degraded"] == doc["meta"]["degraded"]
    assert doc["warning"]["raid_status"] is None


@pytest.mark.usefixtures("cpu_samples")
def test_runtime_archives_raid_output_beside_facts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Runtime collection also writes one plain-text RAID archive."""
    facts = dict(STATIC_FACTS, ansible_mounts=[_mount(tmp_path, "rw", 10)])
    patch_environment(monkeypatch, facts, {})
    monkeypatch.setattr(collector_app, "RaidCollector", _ArchivedRaid)
    runner = MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM, "free": FREE_95})
    app = make_app(runner, log_dir=tmp_path)
    app.run_runtime()
    archived = list(tmp_path.glob("raid_*.txt"))
    assert len(archived) == 1
    assert archived[0].read_text(encoding="utf-8") == _ArchivedRaid.output_text


@pytest.mark.usefixtures("cpu_samples")
def test_runtime_never_persists(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Runtime mode must not write the static asset files."""

    def boom(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("runtime must not persist")

    monkeypatch.setattr(collector_app, "persist_static", boom)
    facts = dict(STATIC_FACTS, ansible_mounts=[_mount(tmp_path, "rw", 10)])
    patch_environment(monkeypatch, facts, {})
    make_app(MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM, "free": FREE_95})).run_runtime()
