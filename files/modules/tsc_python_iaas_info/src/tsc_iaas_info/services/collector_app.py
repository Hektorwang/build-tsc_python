"""Application orchestration for static and runtime collection."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from ..config.settings import Config
from ..lib.tsc_logger import get_logger
from ..models.document import SCHEMA_VERSION, canonicalize_document
from ..raid.collector import RaidCollector
from ..raid.models import HealthObject, normalize_state
from .commands import CommandError, CommandRunner
from .degradation import DegradationTracker
from .facts import FactArchive, collect_facts_safely
from .persistence import load_history, persist_static, static_link
from .raid_archive import RaidArchive
from .runtime_collector import RuntimeCollector
from .sn import normalize_text
from .static_collector import (
    StaticCollector,
    apply_history_fallback,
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

    def __init__(
        self,
        config: Config,
        package_root: Path,
        runner: CommandRunner,
        log_dir: Path | None = None,
    ):
        self.config = config
        self.package_root = package_root
        self.runner = runner
        self.log_dir = log_dir if log_dir is not None else Path("/var/log/tsc/tsc_iaas_info")
        self.fact_archive = FactArchive(
            directory=self.log_dir,
            retention=config.facts.retention,
            runner=runner,
            timeout=config.timeouts.command_seconds,
        )
        self.raid_archive = RaidArchive(directory=self.log_dir, retention=config.facts.retention)

    def run_static(self, args: Any, persist: bool = True) -> dict[str, Any]:
        """Build and optionally persist a static asset document."""
        tracker = DegradationTracker()
        facts = collect_facts_safely(self.fact_archive, tracker)
        history = self._history(tracker)
        collector = StaticCollector(facts, self.runner, self.config.timeouts.command_seconds)
        doc = collector.collect(tracker)
        doc.update(collect_management_metadata(args.contract_no, args.location, history))
        doc["sn"] = collect_sn(
            facts,
            args.sn,
            history,
            self.config.normalized_blacklist(),
        )
        raid = RaidCollector(self.runner, self.config.timeouts.command_seconds)
        raid_pds, _ = raid.collect(tracker)
        self.raid_archive.write(raid.output_text)
        doc["storage"] = merge_disks(raid_pds, self._collect_system_disks(tracker))
        self._check_raid_identity(doc["storage"], tracker)
        self._check_storage_fields(doc["storage"], tracker)
        apply_history_fallback(doc, history, tracker)
        doc["meta"] = self._meta(tracker)
        normalized = canonicalize_document(doc)
        if persist:
            persist_static(normalized, self.log_dir)
        return normalized

    def run_runtime(self) -> dict[str, Any]:
        """Build a runtime monitoring document."""
        tracker = DegradationTracker()
        facts = collect_facts_safely(self.fact_archive, tracker)
        history = self._history(tracker)
        runtime = RuntimeCollector(
            facts, self.runner, self.config.timeouts.command_seconds
        ).collect(tracker)
        raid = RaidCollector(self.runner, self.config.timeouts.command_seconds)
        raid_pds, raid_vds = raid.collect(tracker)
        self.raid_archive.write(raid.output_text)
        system_disks = self._collect_system_disks(tracker)
        runtime["storage"]["disks"] = merge_disks(raid_pds, system_disks)
        self._check_raid_identity(runtime["storage"]["disks"], tracker)
        self._check_storage_fields(runtime["storage"]["disks"], tracker)

        static_collector = StaticCollector(facts, self.runner, self.config.timeouts.command_seconds)
        runtime["static_cpu"] = static_collector.collect_cpu(tracker)
        runtime["static_memory"] = static_collector.collect_memory(tracker)

        health = self._raid_health(raid_pds, raid_vds, tracker)
        runtime["storage"]["raid"] = [obj.as_dict(include_level=False) for obj in health]

        warning = WarningBuilder(self.config, history, tracker).build(runtime, health)
        disks = runtime["storage"]["disks"]
        doc = {
            "meta": self._meta(tracker),
            "cpu": runtime["cpu"],
            "memory": runtime["memory"],
            "storage": {
                "mountpoint": runtime["storage"]["mountpoint"],
                "raid": runtime["storage"]["raid"],
                "count": {
                    "raid": sum(1 for d in disks if d.get("type") == "raid"),
                    "direct": sum(1 for d in disks if d.get("type") == "direct"),
                },
            },
            "warning": warning,
        }
        return canonicalize_document(doc)

    def _raid_health(
        self,
        raid_pds: list[dict[str, Any]],
        raid_vds: list[dict[str, Any]],
        tracker: DegradationTracker,
    ) -> list[HealthObject]:
        """Build VD/PD health objects, degrading when a required identity is missing."""
        health: list[HealthObject] = []
        for item in raid_pds:
            state = normalize_text(item.get("state"))
            rule = normalize_state(state, self.config.state_rules) if state is not None else None
            pd_label = _pd_label(item.get("enc"), item.get("slot"))
            if pd_label is None:
                tracker.add("required_field_collection_failed")
            health.append(
                HealthObject(
                    controller=item.get("ctl_no"),
                    pd=pd_label,
                    vd=None,
                    state=state,
                    state_desc=rule.state_desc if rule is not None else None,
                    state_level=rule.state_level if rule is not None else None,
                )
            )
        for item in raid_vds:
            state = normalize_text(item.get("state"))
            rule = normalize_state(state, self.config.state_rules) if state is not None else None
            vd_label = normalize_text(item.get("vd"))
            if vd_label is None:
                tracker.add("required_field_collection_failed")
            health.append(
                HealthObject(
                    controller=item.get("controller"),
                    pd=None,
                    vd=vd_label,
                    state=state,
                    state_desc=rule.state_desc if rule is not None else None,
                    state_level=rule.state_level if rule is not None else None,
                )
            )
        return health

    def _history(self, tracker: DegradationTracker) -> dict[str, Any]:
        """Load the hardware baseline, recording corruption as a degradation."""
        history, corrupted = load_history(static_link(self.log_dir))
        if corrupted:
            tracker.add("history_file_corrupted")
        return history or {}

    def _check_raid_identity(
        self, disks: list[dict[str, Any]], tracker: DegradationTracker
    ) -> None:
        """RAID-managed disks must carry a controller number; otherwise degrade."""
        if any(d.get("type") == "raid" and d.get("ctl_no") is None for d in disks):
            tracker.add("required_field_collection_failed")

    def _check_storage_fields(
        self, disks: list[dict[str, Any]], tracker: DegradationTracker
    ) -> None:
        """Model and size are required for every static storage record."""
        if any(d.get("model") is None or d.get("size") is None for d in disks):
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
        """Read the module's own release note first, then fall back to the bundle."""
        candidates = (
            self.package_root.parent.parent / "release-note.md",
            self.package_root / "release-note.md",
            Path("/home/tsc/tsc_tools/release-note.md"),
        )
        for release in candidates:
            if not release.is_file():
                continue
            try:
                lines = release.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for line in lines:
                if line.lstrip("# ").startswith("Version="):
                    return line.split("=", 1)[1].strip()
        return "unknown"
