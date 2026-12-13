"""Configuration loading for tsc_iaas_info."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping

from tomlkit import parse


@dataclass(frozen=True)
class Thresholds:
    """Runtime alert thresholds."""

    cpu: int
    memory: int
    storage: int


@dataclass(frozen=True)
class Timeouts:
    """Command timeout configuration."""

    command_seconds: int


@dataclass(frozen=True)
class FactsConfig:
    """Ansible fact archive configuration."""

    retention: int


@dataclass(frozen=True)
class StateRule:
    """RAID state mapping rule."""

    state: str
    state_desc: str
    state_level: str


@dataclass(frozen=True)
class Config:
    """Validated application configuration."""

    thresholds: Thresholds
    timeouts: Timeouts
    facts: FactsConfig
    sn_blacklist: List[str]
    state_rules: Dict[str, StateRule]

    def normalized_blacklist(self) -> List[str]:
        """Return stripped lowercase SN blacklist values."""
        return [value.strip().lower() for value in self.sn_blacklist]

    def with_thresholds(
        self, cpu: int | None = None, memory: int | None = None, storage: int | None = None
    ) -> "Config":
        """Return a copy with overridden thresholds."""
        return Config(
            thresholds=Thresholds(
                cpu=self.thresholds.cpu if cpu is None else cpu,
                memory=self.thresholds.memory if memory is None else memory,
                storage=self.thresholds.storage if storage is None else storage,
            ),
            timeouts=self.timeouts,
            facts=self.facts,
            sn_blacklist=list(self.sn_blacklist),
            state_rules=dict(self.state_rules),
        )


def _as_mapping(value: Any, key: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"config section {key} must be a table")
    return value


def _as_int(value: Any, key: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"config key {key} must be an integer")
    return value


_STATE_LEVELS = frozenset({"info", "warning", "critical"})


def _as_state_rules(value: Any, key: str) -> Dict[str, StateRule]:
    """Expand the ordered state-rule table into a case-insensitive index."""
    if not isinstance(value, list):
        raise ValueError(f"config key {key} must be an array of tables")
    rules: Dict[str, StateRule] = {}
    for index, raw in enumerate(value):
        item = _as_mapping(raw, f"{key}[{index}]")
        states = item.get("states")
        if not isinstance(states, list) or not states:
            raise ValueError(f"config key {key}[{index}].states must be a non-empty array")
        desc = str(item.get("state_desc", "unknown"))
        level = str(item.get("state_level", "warning"))
        if level not in _STATE_LEVELS:
            raise ValueError(f"config key {key}[{index}].state_level must be info/warning/critical")
        for state in states:
            if not isinstance(state, str) or not state.strip():
                raise ValueError(f"config key {key}[{index}].states must contain non-empty strings")
            normalized = state.strip().lower()
            if normalized in rules:
                raise ValueError(f"duplicate RAID state alias: {state}")
            rules[normalized] = StateRule(state=state, state_desc=desc, state_level=level)
    return rules


def load_config(path: Path) -> Config:
    """Load and validate config.toml.

    A missing or invalid file is fatal by design; no implicit defaults are used.
    """
    text = path.read_text(encoding="utf-8")
    document = parse(text).unwrap()

    thresholds = _as_mapping(document.get("thresholds"), "thresholds")
    timeouts = _as_mapping(document.get("timeouts"), "timeouts")
    facts = _as_mapping(document.get("facts"), "facts")
    sn = _as_mapping(document.get("sn"), "sn")
    raid = _as_mapping(document.get("raid"), "raid")

    blacklist_raw = sn.get("blacklist", [])
    if not isinstance(blacklist_raw, list):
        raise ValueError("config key sn.blacklist must be an array")
    blacklist = [str(item) for item in blacklist_raw]

    return Config(
        thresholds=Thresholds(
            cpu=_as_int(thresholds.get("cpu"), "thresholds.cpu"),
            memory=_as_int(thresholds.get("memory"), "thresholds.memory"),
            storage=_as_int(thresholds.get("storage"), "thresholds.storage"),
        ),
        timeouts=Timeouts(
            command_seconds=_as_int(timeouts.get("command_seconds"), "timeouts.command_seconds")
        ),
        facts=FactsConfig(retention=_as_int(facts.get("retention"), "facts.retention")),
        sn_blacklist=blacklist,
        state_rules=_as_state_rules(raid.get("state_rules", []), "raid.state_rules"),
    )


def default_config_path(package_root: Path) -> Path:
    """Return path to the packaged config.toml."""
    return package_root / "etc" / "config.toml"
