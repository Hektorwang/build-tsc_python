"""RAID state mapping helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from ..config.settings import StateRule


@dataclass(frozen=True)
class HealthObject:
    """A RAID PD or VD health object."""

    controller: int | None
    pd: str | None
    vd: str | None
    state: str | None
    state_desc: str | None
    state_level: str | None

    def as_dict(self, include_level: bool) -> dict[str, Any]:
        """Project the object to a document dictionary."""
        result: dict[str, Any] = {
            "controller": self.controller,
            "state": self.state,
            "state_desc": self.state_desc,
        }
        if self.pd is not None:
            result["pd"] = self.pd
        if self.vd is not None:
            result["vd"] = self.vd
        if include_level:
            result["state_level"] = self.state_level
        return result


def map_state(raw: str | None, rules: Mapping[str, StateRule]) -> StateRule:
    """Map a raw vendor state to a configured rule."""
    if raw is None:
        return StateRule(state_desc="unknown", state_level="warning", state="unknown")
    normalized = raw.strip().lower()
    if normalized in rules:
        return rules[normalized]
    for key, rule in rules.items():
        if key.lower() == normalized:
            return rule
    return StateRule(state_desc="unknown", state_level="warning", state="unknown")
