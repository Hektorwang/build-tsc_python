"""Runtime CPU, memory, and mountpoint collection."""

from __future__ import annotations

import os
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from ..lib.tsc_logger import get_logger
from .commands import CommandError, CommandRunner
from .degradation import DegradationTracker
from .sn import normalize_text

LOGGER = get_logger()

# Only local block devices are collected. Network mounts (server:/path,
# //server/share, user@host:/path), pseudo filesystems (tmpfs, overlay, proc)
# and optical or loop devices are excluded by their source attribute, so a
# new or unknown filesystem type cannot slip through a stale type blacklist.
_LOCAL_SOURCE_PREFIX = "/dev/"
_EXCLUDED_SOURCE_PREFIXES = ("/dev/loop", "/dev/sr")
# ZFS is local storage whose source is a dataset name rather than a /dev path.
_LOCAL_NON_BLOCK_FILESYSTEMS = frozenset({"zfs"})


def _is_local_mount(filesystem: str | None, source: str | None) -> bool:
    """Return whether a mount comes from local storage.

    Classification uses the mount source attribute rather than a filesystem
    type blacklist. A missing source is kept so the existing degradation path
    can report it. ``none`` is treated as a local source: it commonly appears
    for LVM/device-mapper mounts whose backing device is not exposed as a
    ``/dev`` path by some kernels or Ansible versions, and those mounts are
    typically the root disk that must not be dropped from collection.
    """
    if source is None or source == "none":
        return True
    if source.startswith(_EXCLUDED_SOURCE_PREFIXES):
        return False
    if source.startswith(_LOCAL_SOURCE_PREFIX):
        return True
    return filesystem is not None and filesystem.lower() in _LOCAL_NON_BLOCK_FILESYSTEMS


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
            try:
                output = self.runner.run(["free", "-b"], timeout=self.timeout)
                lines = output.splitlines()
                mem, swap = lines[1].split(), lines[2].split()
                values = (int(mem[1]), int(mem[2]), int(swap[1]), int(swap[2]))
            except (CommandError, OSError, ValueError, IndexError) as exc:
                LOGGER.debug("free failed, falling back to /proc/meminfo: {}", exc)
                values = self._meminfo()
            m_total, m_used, s_total, s_used = values
            return {
                "ram": self._memory_block(m_total, m_used),
                "swap": self._memory_block(s_total, s_used),
            }
        except (OSError, ValueError, KeyError) as exc:
            LOGGER.warning("memory runtime collection failed: {}", exc)
            tracker.add("required_field_collection_failed")
            return {"ram": self._empty_memory_block(), "swap": self._empty_memory_block()}

    def _meminfo(self) -> tuple[int, int, int, int]:
        """Read RAM/swap totals and used bytes from /proc/meminfo."""
        info: dict[str, int] = {}
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            key, _, rest = line.partition(":")
            parts = rest.split()
            if parts:
                info[key] = int(parts[0]) * 1024
        total = info["MemTotal"]
        available = info.get("MemAvailable", info["MemFree"])
        return total, total - available, info["SwapTotal"], info["SwapTotal"] - info["SwapFree"]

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
            mounts = self._mounts_fallback()
        if not mounts:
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
            source = normalize_text(mount.get("device"))
            filesystem = normalize_text(mount.get("fstype"))
            if not _is_local_mount(filesystem, source):
                continue
            if source is None or filesystem is None:
                tracker.add("required_field_collection_failed")
            size = self._size_block(mount, tracker)
            inodes = self._inode_block(mount, tracker)
            result.append(
                {
                    "target": target,
                    "source": source,
                    "filesystem": filesystem,
                    "size": size,
                    "inodes": inodes,
                    "writable": self._writable(mount, target, tracker),
                }
            )
        return result

    def _mounts_fallback(self) -> list[dict[str, Any]]:
        """Collect mounts with findmnt + statvfs when ansible_mounts is unavailable."""
        try:
            output = self.runner.run(
                ["findmnt", "-rn", "-o", "TARGET,SOURCE,FSTYPE,OPTIONS"], timeout=self.timeout
            )
        except (CommandError, OSError) as exc:
            LOGGER.debug("findmnt fallback failed: {}", exc)
            return []
        mounts: list[dict[str, Any]] = []
        for line in output.splitlines():
            parts = line.split()
            if len(parts) < 4:
                continue
            target = parts[0].replace("\\x20", " ")
            entry: dict[str, Any] = {
                "mount": target,
                "device": parts[1],
                "fstype": parts[2],
                "options": parts[3],
            }
            try:
                stat = os.statvfs(target)
                entry["size_total"] = stat.f_blocks * stat.f_frsize
                entry["size_available"] = stat.f_bavail * stat.f_frsize
                entry["inode_total"] = stat.f_files
                entry["inode_available"] = stat.f_favail
            except OSError:
                pass
            mounts.append(entry)
        return mounts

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

    def _inode_block(self, mount: Mapping[str, Any], tracker: DegradationTracker) -> dict[str, Any]:
        """Return inode statistics, degrading only when support is evident.

        A missing or zero ``inode_total`` means the filesystem does not
        support inode statistics, so it yields nulls without degradation. A
        positive total with an unusable available count (or a negative used
        count) is a collection or calculation failure and degrades.
        """
        empty = {"total": None, "used": None, "used_percent": None}
        total = mount.get("inode_total")
        available = mount.get("inode_available")
        if not isinstance(total, (int, float)) or total <= 0:
            return empty
        if not isinstance(available, (int, float)) or available > total:
            tracker.add("required_field_collection_failed")
            return empty
        used = total - available
        return {
            "total": total,
            "used": used,
            "used_percent": round(used / total * 100, 2),
        }

    def _writable(self, mount: Mapping[str, Any], target: str, tracker: DegradationTracker) -> bool:
        """Probe writability in a worker thread so a hung mount cannot block the run."""
        options = normalize_text(mount.get("options"))
        if options is None:
            tracker.add("required_field_collection_failed")
            return False
        if "rw" not in options.split(","):
            return False
        outcome: dict[str, bool] = {}

        def probe() -> None:
            outcome["ok"] = self._probe_write(Path(target))

        worker = threading.Thread(target=probe, daemon=True)
        worker.start()
        worker.join(self.timeout)
        if worker.is_alive():
            LOGGER.warning("writability probe for {} timed out", target)
            tracker.add("required_field_collection_failed")
            return False
        return outcome.get("ok", False)

    def _probe_write(self, path: Path) -> bool:
        try:
            if not path.is_dir():
                return False
            with tempfile.NamedTemporaryFile(
                prefix="tsc_iaas_info_", dir=path, delete=True
            ) as handle:
                stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                handle.write(stamp.encode("utf-8"))
                handle.flush()
            return True
        except OSError as exc:
            LOGGER.debug("mountpoint {} is not writable: {}", path, exc)
            return False
