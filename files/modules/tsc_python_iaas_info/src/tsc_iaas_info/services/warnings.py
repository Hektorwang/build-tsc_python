"""Warning generation from runtime data and hardware baseline."""

from __future__ import annotations

from typing import Any, Mapping

from ..config.settings import Config
from ..models.document import empty_warning
from ..raid.models import HealthObject
from .degradation import DegradationTracker


class WarningBuilder:
    """Build the stable warning object consumed by Zabbix."""

    def __init__(self, config: Config, history: Mapping[str, Any], tracker: DegradationTracker):
        self.config = config
        self.history = history
        self.tracker = tracker

    def build(self, runtime: Mapping[str, Any], health: list[HealthObject]) -> dict[str, Any]:
        """Return warning values for all defined keys."""
        warning = empty_warning()
        mounts = runtime.get("storage", {}).get("mountpoint", [])
        self._apply_thresholds(warning, runtime, mounts)
        self._apply_disk_changes(warning, runtime)
        self._apply_hardware_changes(warning, runtime)
        abnormal = [
            obj.as_dict(include_level=True)
            for obj in health
            if obj.state_level in ("warning", "critical")
        ]
        warning["raid_status"] = abnormal or None
        warning["collection_degraded"] = self.tracker.warning_value()
        return warning

    def _apply_thresholds(
        self,
        warning: dict[str, Any],
        runtime: Mapping[str, Any],
        mounts: list[dict[str, Any]],
    ) -> None:
        """Fill usage and writability warnings."""
        thresholds = self.config.thresholds
        cpu_value = runtime.get("cpu", {}).get("used_percent")
        warning["cpu_usage"] = self._threshold_warning(cpu_value, thresholds.cpu, [])
        ram = runtime.get("memory", {}).get("ram", {})
        warning["memory_usage"] = self._threshold_warning(
            ram.get("used_percent"), thresholds.memory, []
        )
        warning["storage_usage"] = self._mount_warning(mounts, "size", thresholds.storage)
        warning["inode_usage"] = self._mount_warning(mounts, "inodes", thresholds.storage)
        unwritable = [str(item.get("target")) for item in mounts if item.get("writable") is False]
        warning["storage_unwritable"] = {"targets": unwritable} if unwritable else None

    def _apply_disk_changes(self, warning: dict[str, Any], runtime: Mapping[str, Any]) -> None:
        """Fill disk count change warnings."""
        if not isinstance(self.history.get("storage"), list):
            return
        current_storage = runtime.get("storage", {}).get("disks", [])
        if not current_storage:
            # A failed collection is reported through collection_degraded; it must not
            # masquerade as "all disks disappeared".
            return
        history_storage = self.history.get("storage", [])
        current_raid = sum(1 for disk in current_storage if disk.get("type") == "raid")
        current_direct = sum(1 for disk in current_storage if disk.get("type") == "direct")
        warning["pd_cnt_diffrent"] = self._number_change(
            self._count_type(history_storage, "raid"), current_raid
        )
        warning["direct_disk_cnt_diffrent"] = self._number_change(
            self._count_type(history_storage, "direct"), current_direct
        )

    def _apply_hardware_changes(self, warning: dict[str, Any], runtime: Mapping[str, Any]) -> None:
        """Fill CPU and memory baseline change warnings."""
        if not self.history:
            return
        current_cpu = runtime.get("static_cpu") or {}
        history_cpu = self.history.get("cpu") or {}
        warning["cpu_model_changed"] = self._string_change(
            history_cpu.get("cpu_model"), current_cpu.get("cpu_model")
        )
        warning["cpu_cnt_changed"] = self._number_change(
            history_cpu.get("cpu_cnt"), current_cpu.get("cpu_cnt")
        )
        history_memory = self.history.get("memory", [])
        current_memory = runtime.get("static_memory", [])
        if not isinstance(history_memory, list) or not history_memory or not current_memory:
            return
        warning["memory_slot_cnt_changed"] = self._number_change(
            len(history_memory), len(current_memory)
        )
        warning["memory_total_changed"] = self._memory_total_change(history_memory, current_memory)

    def _threshold_warning(
        self, value: Any, threshold: int, targets: list[str]
    ) -> dict[str, Any] | None:
        if not isinstance(value, (int, float)) or value <= threshold:
            return None
        return {"value": value, "threshold": threshold, "targets": targets}

    def _mount_warning(
        self, mounts: list[dict[str, Any]], key: str, threshold: int
    ) -> dict[str, Any] | None:
        targets: list[str] = []
        offenders: list[float] = []
        for mount in mounts:
            block = mount.get(key) or {}
            value = block.get("used_percent")
            if isinstance(value, (int, float)) and value > threshold:
                targets.append(str(mount.get("target")))
                offenders.append(value)
        if not offenders:
            return None
        return {"value": max(offenders), "threshold": threshold, "targets": targets}

    def _count_type(self, disks: list[Any], disk_type: str) -> int | None:
        if not isinstance(disks, list):
            return None
        return sum(1 for disk in disks if isinstance(disk, dict) and disk.get("type") == disk_type)

    def _number_change(self, original: Any, current: Any) -> dict[str, Any] | None:
        if original is None or current is None or original == current:
            return None
        return {"original": original, "current": current}

    def _string_change(self, original: Any, current: Any) -> dict[str, Any] | None:
        if original is None or current is None or original == current:
            return None
        return {"original": original, "current": current}

    def _memory_total_change(
        self, original: list[Any], current: list[Any]
    ) -> dict[str, Any] | None:
        original_total = self._memory_sum(original)
        current_total = self._memory_sum(current)
        if original_total == current_total:
            return None
        return {"original": original_total, "current": current_total, "unit": "G"}

    def _memory_sum(self, items: list[Any]) -> float:
        total = 0.0
        for item in items:
            if isinstance(item, dict) and isinstance(item.get("size"), (int, float)):
                total += float(item["size"])
        return round(total, 2)
