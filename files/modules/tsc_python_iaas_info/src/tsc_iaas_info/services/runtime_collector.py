"""Runtime CPU, memory, and mountpoint collection."""

from __future__ import annotations

import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from ..lib.tsc_logger import get_logger
from .commands import CommandRunner
from .degradation import DegradationTracker
from .sn import normalize_text

LOGGER = get_logger()


class RuntimeCollector:
    """Collect runtime resource usage."""

    def __init__(self, facts: Mapping[str, Any], runner: CommandRunner, timeout: int):
        self.facts = facts
        self.runner = runner
        self.timeout = timeout

    def collect(self, tracker: DegradationTracker) -> dict[str, Any]:
        """Return runtime CPU, memory, and mountpoint data."""
        return {
            "cpu": self._cpu(tracker),
            "memory": self._memory(tracker),
            "storage": {"mountpoint": self._mountpoints(tracker), "raid": []},
        }

    def _cpu(self, tracker: DegradationTracker) -> dict[str, Any]:
        try:
            first = self._cpu_sample()
            time.sleep(1)
            second = self._cpu_sample()
            deltas = [b - a for a, b in zip(first, second)]
            total = sum(deltas)
            if total <= 0:
                raise ValueError("zero CPU delta")
            idle, iowait = deltas[3], deltas[4]
            return {
                "used_percent": round(100.0 - idle / total * 100, 2),
                "iowait_percent": round(iowait / total * 100, 2),
            }
        except (OSError, ValueError, IndexError) as exc:
            LOGGER.warning("CPU runtime collection failed: {}", exc)
            tracker.add("required_field_collection_failed")
            return {"used_percent": None, "iowait_percent": None}

    def _cpu_sample(self) -> list[int]:
        lines = Path("/proc/stat").read_text(encoding="utf-8").splitlines()
        return [int(value) for value in lines[0].split()[1:11]]

    def _memory(self, tracker: DegradationTracker) -> dict[str, Any]:
        try:
            output = self.runner.run(["free", "-b"], timeout=self.timeout)
            lines = output.splitlines()
            mem = lines[1].split()
            swap = lines[2].split()
            m_total, m_used = int(mem[1]), int(mem[2])
            s_total, s_used = int(swap[1]), int(swap[2])
            return {
                "ram": self._memory_block(m_total, m_used),
                "swap": self._memory_block(s_total, s_used),
            }
        except (ValueError, IndexError) as exc:
            LOGGER.warning("memory runtime collection failed: {}", exc)
            tracker.add("required_field_collection_failed")
            return {"ram": self._empty_memory_block(), "swap": self._empty_memory_block()}

    def _memory_block(self, total: int, used: int) -> dict[str, Any]:
        if total <= 0:
            return self._empty_memory_block()
        return {
            "total": round(total / 1_000_000_000, 2),
            "used": round(used / 1_000_000_000, 2),
            "used_percent": round(used / total * 100, 2),
            "unit": "G",
        }

    def _empty_memory_block(self) -> dict[str, Any]:
        return {"total": None, "used": None, "used_percent": None, "unit": "G"}

    def _mountpoints(self, tracker: DegradationTracker) -> list[dict[str, Any]]:
        mounts = self.facts.get("ansible_mounts")
        if not isinstance(mounts, list):
            tracker.add("required_field_collection_failed")
            return []
        result: list[dict[str, Any]] = []
        for mount in mounts:
            if not isinstance(mount, dict):
                continue
            target = normalize_text(mount.get("mount"))
            if target is None:
                tracker.add("required_field_collection_failed")
                continue
            size = self._size_block(mount, tracker)
            inodes = self._inode_block(mount)
            result.append(
                {
                    "target": target,
                    "source": normalize_text(mount.get("device")),
                    "filesystem": normalize_text(mount.get("fstype")),
                    "size": size,
                    "inodes": inodes,
                    "writable": self._writable(mount, target),
                }
            )
        return result

    def _size_block(self, mount: Mapping[str, Any], tracker: DegradationTracker) -> dict[str, Any]:
        total = mount.get("size_total")
        available = mount.get("size_available")
        if not isinstance(total, (int, float)) or not isinstance(available, (int, float)):
            tracker.add("required_field_collection_failed")
            return {"total": None, "used": None, "used_percent": None, "unit": "G"}
        if total <= 0:
            tracker.add("required_field_collection_failed")
            return {"total": None, "used": None, "used_percent": None, "unit": "G"}
        used = total - available
        return {
            "total": round(total / 1_000_000_000, 2),
            "used": round(used / 1_000_000_000, 2),
            "used_percent": round(used / total * 100, 2),
            "unit": "G",
        }

    def _inode_block(self, mount: Mapping[str, Any]) -> dict[str, Any]:
        total = mount.get("inode_total")
        available = mount.get("inode_available")
        if (
            not isinstance(total, (int, float))
            or not isinstance(available, (int, float))
            or total <= 0
        ):
            return {"total": None, "used": None, "used_percent": None}
        used = total - available
        return {
            "total": total,
            "used": used,
            "used_percent": round(used / total * 100, 2),
        }

    def _writable(self, mount: Mapping[str, Any], target: str) -> bool:
        options = normalize_text(mount.get("options"))
        if options is None or "rw" not in options:
            return False
        path = Path(target)
        if not path.is_dir():
            return False
        try:
            with tempfile.NamedTemporaryFile(
                prefix="tsc_iaas_info_", dir=path, delete=True
            ) as handle:
                stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                handle.write(stamp.encode("utf-8"))
                handle.flush()
            return True
        except OSError as exc:
            LOGGER.debug("mountpoint {} is not writable: {}", target, exc)
            return False
