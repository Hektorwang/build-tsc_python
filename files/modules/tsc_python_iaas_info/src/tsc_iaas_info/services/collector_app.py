"""Application orchestration for static and runtime collection."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from ..config.settings import Config
from ..lib.tsc_logger import get_logger
from ..models.document import SCHEMA_VERSION, canonicalize_document
from ..raid.collector import RaidCollector
from ..raid.models import HealthObject, map_state
from .commands import CommandError, CommandRunner
from .degradation import DegradationTracker
from .facts import FactArchive, collect_facts_safely
from .persistence import history_document, persist_static
from .runtime_collector import RuntimeCollector
from .sn import normalize_text
from .static_collector import (
    StaticCollector,
    collect_management_metadata,
    collect_sn,
)
from .storage import classify_system_disks, collect_lsblk_disks, merge_disks
from .warnings import WarningBuilder

LOGGER = get_logger()


def _pd_label(enc: Any, slot: Any) -> str | None:
    """Format a physical disk id as ``enc:slot`` (or just ``slot`` without enclosure)."""
    if slot is None:
        return None
    return f"{enc}:{slot}" if enc is not None else str(slot)


class CollectorApp:
    """Coordinate fact collection, asset/runtime collection, and warnings."""

    def __init__(self, config: Config, package_root: Path, runner: CommandRunner):
        self.config = config
        self.package_root = package_root
        self.runner = runner
        self.log_dir = Path("/var/log/tsc/tsc_iaas_info")
        self.fact_archive = FactArchive(
            directory=self.log_dir,
            retention=config.facts.retention,
            runner=runner,
            timeout=config.timeouts.command_seconds,
        )

    def run_static(self, args: Any, persist: bool = True) -> dict[str, Any]:
        """Build and optionally persist a static asset document."""
        tracker = DegradationTracker()
        facts = collect_facts_safely(self.fact_archive, tracker)
        history = history_document() or {}
        collector = StaticCollector(facts, self.runner, self.config.timeouts.command_seconds)
        doc = collector.collect(tracker)
        doc.update(collect_management_metadata(args.contract_no, args.location, history))
        doc["sn"] = collect_sn(
            facts,
            args.sn,
            history,
            self.config.normalized_blacklist(),
        )
        raid_pds, _ = RaidCollector(self.runner, self.config.timeouts.command_seconds).collect(
            tracker
        )
        doc["storage"] = merge_disks(raid_pds, self._collect_system_disks(tracker))
        self._check_raid_identity(doc["storage"], tracker)
        doc["meta"] = self._meta(tracker)
        normalized = canonicalize_document(doc)
        if persist:
            persist_static(normalized, self.log_dir)
        return normalized

    def run_runtime(self) -> dict[str, Any]:
        """Build a runtime monitoring document."""
        tracker = DegradationTracker()
        facts = collect_facts_safely(self.fact_archive, tracker)
        history = history_document() or {}
        runtime = RuntimeCollector(
            facts, self.runner, self.config.timeouts.command_seconds
        ).collect(tracker)
        raid_pds, raid_vds = RaidCollector(
            self.runner, self.config.timeouts.command_seconds
        ).collect(tracker)
        system_disks = self._collect_system_disks(tracker)
        runtime["storage"]["disks"] = merge_disks(raid_pds, system_disks)

        static_collector = StaticCollector(facts, self.runner, self.config.timeouts.command_seconds)
        runtime["static_cpu"] = static_collector.collect_cpu(tracker)
        runtime["static_memory"] = static_collector.collect_memory(tracker)

        health: list[HealthObject] = []
        for item in raid_pds:
            rule = map_state(normalize_text(item.get("state")), self.config.pd_states)
            health.append(
                HealthObject(
                    controller=item.get("ctl_no"),
                    pd=_pd_label(item.get("enc"), item.get("slot")),
                    vd=None,
                    state=normalize_text(item.get("state")),
                    state_desc=rule.state_desc,
                    state_level=rule.state_level,
                )
            )
        for item in raid_vds:
            rule = map_state(normalize_text(item.get("state")), self.config.vd_states)
            health.append(
                HealthObject(
                    controller=item.get("controller"),
                    pd=None,
                    vd=normalize_text(item.get("vd")),
                    state=normalize_text(item.get("state")),
                    state_desc=rule.state_desc,
                    state_level=rule.state_level,
                )
            )
        runtime["storage"]["raid"] = [obj.as_dict(include_level=False) for obj in health]

        warning = WarningBuilder(self.config, history, tracker).build(runtime, health)
        doc = {
            "meta": self._meta(tracker),
            "cpu": runtime["cpu"],
            "memory": runtime["memory"],
            "storage": {
                "mountpoint": runtime["storage"]["mountpoint"],
                "raid": runtime["storage"]["raid"],
            },
            "warning": warning,
        }
        return canonicalize_document(doc)

    def _check_raid_identity(self, disks: list[dict[str, Any]], tracker: DegradationTracker) -> None:
        """RAID-managed disks must carry a controller number; otherwise degrade."""
        if any(d.get("type") == "raid" and d.get("ctl_no") is None for d in disks):
            tracker.add("required_field_collection_failed")

    def _collect_system_disks(self, tracker: DegradationTracker) -> list[dict[str, Any]]:
        """Collect system disks, degrading instead of failing the run."""
        try:
            timeout = self.config.timeouts.command_seconds
            return classify_system_disks(
                collect_lsblk_disks(self.runner, timeout), self.runner, timeout
            )
        except (CommandError, OSError) as exc:
            LOGGER.warning("lsblk collection failed: {}", exc)
            tracker.add("required_field_collection_failed")
            return []

    def _meta(self, tracker: DegradationTracker) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "tool_version": self._tool_version(),
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "degraded": tracker.as_list(),
        }

    def _tool_version(self) -> str:
        release = Path("/home/tsc/tsc_tools/release-note.md")
        if not release.is_file():
            release = self.package_root / "release-note.md"
        if not release.is_file():
            release = self.package_root.parent.parent / "release-note.md"
        try:
            for line in release.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.lstrip("# ").startswith("Version="):
                    return line.split("=", 1)[1].strip()
        except OSError:
            return "unknown"
        return "unknown"
