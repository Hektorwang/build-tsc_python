"""Tests for warning generation."""

# The explicit key list in test_warning_object_contract pins the external
# contract and intentionally duplicates WARNING_KEYS from the model.
# pylint: disable=duplicate-code

from __future__ import annotations

from pathlib import Path

from tsc_iaas_info.config.settings import Config, load_config
from tsc_iaas_info.services.degradation import DegradationTracker
from tsc_iaas_info.services.warnings import WarningBuilder


def test_warning_object_contract() -> None:
    """Warnings use stable structured objects and stable keys."""
    config = load_config(Path(__file__).resolve().parents[2] / "src/tsc_iaas_info/etc/config.toml")
    tracker = DegradationTracker()
    tracker.add("raid_tool_not_found")
    history = {
        "cpu": {"cpu_cnt": 2, "cpu_model": "old"},
        "memory": [{"size": 32}],
        "storage": [{"type": "raid"}, {"type": "raid"}, {"type": "direct"}],
    }
    runtime = {
        "cpu": {"used_percent": 95.5},
        "memory": {"ram": {"used_percent": 91.0}},
        "storage": {
            "mountpoint": [
                {
                    "target": "/",
                    "writable": False,
                    "size": {"used_percent": 95.0},
                    "inodes": {"used_percent": 95.0},
                }
            ],
            "disks": [{"type": "raid"}, {"type": "direct"}],
        },
        "static_cpu": {"cpu_cnt": 1, "cpu_model": "new"},
        "static_memory": [{"size": 16}],
    }
    warning = WarningBuilder(config, history, tracker).build(runtime, [])
    assert warning["cpu_usage"] == {"value": 95.5, "threshold": 90, "targets": []}
    assert warning["storage_unwritable"] == {"targets": ["/"]}
    assert warning["pd_cnt_diffrent"] == {"original": 2, "current": 1}
    assert warning["collection_degraded"] == ["raid_tool_not_found"]
    assert set(warning) == {
        "cpu_usage",
        "memory_usage",
        "storage_usage",
        "inode_usage",
        "storage_unwritable",
        "pd_cnt_diffrent",
        "direct_disk_cnt_diffrent",
        "raid_status",
        "cpu_model_changed",
        "cpu_cnt_changed",
        "memory_slot_cnt_changed",
        "memory_total_changed",
        "collection_degraded",
    }


def _config() -> Config:
    return load_config(Path(__file__).resolve().parents[2] / "src/tsc_iaas_info/etc/config.toml")


def test_no_history_skips_hardware_change_warnings() -> None:
    """Without a baseline, hardware change warnings stay null."""
    runtime = {
        "cpu": {"used_percent": 1.0},
        "memory": {"ram": {"used_percent": 1.0}},
        "storage": {"mountpoint": [], "disks": [{"type": "raid"}, {"type": "direct"}]},
        "static_cpu": {"cpu_cnt": 2, "cpu_model": "m"},
        "static_memory": [{"size": 16}],
    }
    warning = WarningBuilder(_config(), {}, DegradationTracker()).build(runtime, [])
    for key in (
        "pd_cnt_diffrent",
        "direct_disk_cnt_diffrent",
        "memory_slot_cnt_changed",
        "memory_total_changed",
        "cpu_model_changed",
        "cpu_cnt_changed",
    ):
        assert warning[key] is None
