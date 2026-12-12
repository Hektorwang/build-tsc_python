"""Tests for CollectorApp orchestration in static and runtime modes."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tsc_iaas_info.models.document import WARNING_KEYS
from tsc_iaas_info.services import collector_app, runtime_collector
from tsc_iaas_info.services.runtime_collector import RuntimeCollector
from tests.unit._fakes import (
    FREE_95,
    LSBLK_VM,
    STATIC_FACTS,
    MapRunner,
    make_app,
    make_args,
    patch_environment,
)

CPU_BEFORE = [100, 0, 100, 700, 100, 0, 0, 0, 0, 0]
CPU_AFTER = [200, 0, 200, 800, 100, 0, 0, 0, 0, 0]  # delta total 300, idle 100


@pytest.fixture(name="cpu_samples")
def _cpu_samples(monkeypatch: pytest.MonkeyPatch) -> None:
    samples = iter([CPU_BEFORE, CPU_AFTER])
    monkeypatch.setattr(RuntimeCollector, "_cpu_sample", lambda self: next(samples))
    monkeypatch.setattr(runtime_collector, "time", SimpleNamespace(sleep=lambda seconds: None))


def _mount(path: Path, options: str, used_percent: int) -> dict[str, Any]:
    return {
        "mount": str(path),
        "device": "/dev/sda1",
        "fstype": "xfs",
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
    doc = make_app(MapRunner({"lsblk": LSBLK_VM})).run_static(make_args(), persist=False)
    assert "warning" not in doc
    assert doc["machine_type"] == "vm"
    assert doc["manufacturer"] == "VMware, Inc."
    assert doc["cpu"] == {
        "cpu_cnt": 2,
        "cpu_model": "Intel(R) Xeon(R) Silver 4110 CPU @ 2.10GHz",
    }
    assert [m["size"] for m in doc["memory"]] == [16.0, 16.0]
    assert doc["sn"] == "VMware-42-1b"
    assert doc["contract_no"] is None and doc["location"] is None
    assert doc["meta"]["schema_version"] == 3
    assert doc["meta"]["degraded"] == []
    assert [d["type"] for d in doc["storage"]] == ["direct"]
    assert doc["storage"][0]["size"] == pytest.approx(0.1288, abs=1e-4)


def test_static_persists_only_when_requested(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """persist=False never touches the disk; persist=True calls persist_static."""
    patch_environment(monkeypatch, dict(STATIC_FACTS), {})
    calls: list[Any] = []
    monkeypatch.setattr(collector_app, "persist_static", lambda doc, log_dir: calls.append(log_dir))
    app = make_app(MapRunner({"lsblk": LSBLK_VM}))
    app.run_static(make_args(), persist=False)
    assert calls == []
    app.run_static(make_args(), persist=True)
    assert calls == [app.log_dir]


def test_static_cli_values_override_history(monkeypatch: pytest.MonkeyPatch) -> None:
    """CLI values win over history; absent values are inherited from history."""
    history = {"contract_no": "C-OLD", "location": "rack-old", "sn": "HIST-SN"}
    patch_environment(monkeypatch, dict(STATIC_FACTS), history)
    app = make_app(MapRunner({"lsblk": LSBLK_VM}))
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


def test_static_blacklisted_explicit_sn_is_fatal(monkeypatch: pytest.MonkeyPatch) -> None:
    """An explicitly passed blacklisted SN aborts the run."""
    patch_environment(monkeypatch, dict(STATIC_FACTS), {})
    app = make_app(MapRunner({"lsblk": LSBLK_VM}))
    with pytest.raises(ValueError):
        app.run_static(make_args(sn="To be filled by O.E.M."), persist=False)


def test_static_blacklisted_detected_sn_becomes_null(monkeypatch: pytest.MonkeyPatch) -> None:
    """A blacklisted auto-detected SN is normalised to null."""
    facts = dict(STATIC_FACTS, ansible_product_serial="0000000000")
    patch_environment(monkeypatch, facts, {})
    doc = make_app(MapRunner({"lsblk": LSBLK_VM})).run_static(make_args(), persist=False)
    assert doc["sn"] is None


def test_static_fact_failure_is_degraded_not_fatal() -> None:
    """Without ansible the run still completes and records the failure."""
    app = make_app(MapRunner({"lsblk": LSBLK_VM}))
    doc = app.run_static(make_args(), persist=False)
    assert "ansible_facts_collection_failed" in doc["meta"]["degraded"]


def test_static_missing_required_fields_degrade(monkeypatch: pytest.MonkeyPatch) -> None:
    """Missing required fields give nulls plus a degradation entry."""
    patch_environment(monkeypatch, {}, {})
    doc = make_app(MapRunner({"lsblk": LSBLK_VM})).run_static(make_args(), persist=False)
    assert doc["product_name"] is None
    assert "required_field_collection_failed" in doc["meta"]["degraded"]
    assert len(doc["meta"]["degraded"]) == len(set(doc["meta"]["degraded"]))


def test_static_lsblk_failure_degrades(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failing lsblk does not abort the run."""
    patch_environment(monkeypatch, dict(STATIC_FACTS), {})
    doc = make_app(MapRunner({})).run_static(make_args(), persist=False)
    assert doc["storage"] == []
    assert "required_field_collection_failed" in doc["meta"]["degraded"]


# --------------------------------------------------------------- runtime mode


def test_runtime_document_without_warnings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cpu_samples: None
) -> None:
    """A healthy host produces numeric usage values and an all-null warning object."""
    facts = dict(STATIC_FACTS, ansible_mounts=[_mount(tmp_path, "rw,relatime", 10)])
    patch_environment(monkeypatch, facts, {})
    free = FREE_95.replace("95000000000", "10000000000")
    doc = make_app(MapRunner({"lsblk": LSBLK_VM, "free": free})).run_runtime()
    assert set(doc) == {"meta", "cpu", "memory", "storage", "warning"}
    assert doc["cpu"] == {"used_percent": 66.67, "iowait_percent": 0.0}
    assert set(doc["warning"]) == set(WARNING_KEYS)
    assert all(value is None for value in doc["warning"].values())
    assert set(doc["storage"]) == {"mountpoint", "raid"}
    assert doc["storage"]["raid"] == []
    assert doc["storage"]["mountpoint"][0]["writable"] is True
    assert doc["meta"]["degraded"] == []


def test_runtime_threshold_warnings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cpu_samples: None
) -> None:
    """Strictly greater than the threshold triggers warnings; read-only mounts are reported."""
    readonly = tmp_path / "ro"
    facts = dict(
        STATIC_FACTS,
        ansible_mounts=[_mount(tmp_path, "rw,relatime", 95), _mount(readonly, "ro", 10)],
    )
    patch_environment(monkeypatch, facts, {})
    runner = MapRunner({"lsblk": LSBLK_VM, "free": FREE_95})
    warning = make_app(runner, cpu=50).run_runtime()["warning"]
    assert warning["cpu_usage"] == {"value": 66.67, "threshold": 50, "targets": []}
    assert warning["memory_usage"] == {"value": 95.0, "threshold": 90, "targets": []}
    assert warning["storage_usage"] == {"value": 95.0, "threshold": 90, "targets": [str(tmp_path)]}
    assert warning["inode_usage"]["targets"] == [str(tmp_path)]
    assert warning["storage_unwritable"] == {"targets": [str(readonly)]}
    assert warning["raid_status"] is None


def test_runtime_threshold_is_strictly_greater(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cpu_samples: None
) -> None:
    """A value equal to the threshold does not warn."""
    patch_environment(
        monkeypatch, dict(STATIC_FACTS, ansible_mounts=[_mount(tmp_path, "rw", 10)]), {}
    )
    runner = MapRunner({"lsblk": LSBLK_VM, "free": FREE_95})
    warning = make_app(runner, memory=95).run_runtime()["warning"]
    assert warning["memory_usage"] is None


def test_runtime_projects_degradation_to_warning(
    monkeypatch: pytest.MonkeyPatch, cpu_samples: None
) -> None:
    """meta.degraded and warning.collection_degraded carry identical entries."""
    patch_environment(monkeypatch, {}, {})
    doc = make_app(MapRunner({})).run_runtime()
    assert doc["meta"]["degraded"]
    assert doc["warning"]["collection_degraded"] == doc["meta"]["degraded"]
    assert set(doc["warning"]) == set(WARNING_KEYS)


def test_runtime_detects_hardware_changes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cpu_samples: None
) -> None:
    """Differences against the baseline raise the hardware change warnings."""
    history = {
        "cpu": {"cpu_cnt": 4, "cpu_model": "Old CPU"},
        "memory": [{"size": 16.0}, {"size": 16.0}, {"size": 16.0}, {"size": 16.0}],
        "storage": [{"type": "direct"}, {"type": "direct"}],
    }
    facts = dict(STATIC_FACTS, ansible_mounts=[_mount(tmp_path, "rw", 10)])
    patch_environment(monkeypatch, facts, history)
    free = FREE_95.replace("95000000000", "10000000000")
    warning = make_app(MapRunner({"lsblk": LSBLK_VM, "free": free})).run_runtime()["warning"]
    assert warning["cpu_cnt_changed"] == {"original": 4, "current": 2}
    assert warning["cpu_model_changed"]["original"] == "Old CPU"
    assert warning["memory_slot_cnt_changed"] == {"original": 4, "current": 2}
    assert warning["memory_total_changed"] == {"original": 64.0, "current": 32.0, "unit": "G"}
    assert warning["direct_disk_cnt_diffrent"] == {"original": 2, "current": 1}


def test_runtime_never_persists(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cpu_samples: None
) -> None:
    """Runtime mode must not write the static asset files."""

    def boom(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("runtime must not persist")

    monkeypatch.setattr(collector_app, "persist_static", boom)
    facts = dict(STATIC_FACTS, ansible_mounts=[_mount(tmp_path, "rw", 10)])
    patch_environment(monkeypatch, facts, {})
    make_app(MapRunner({"lsblk": LSBLK_VM, "free": FREE_95})).run_runtime()
