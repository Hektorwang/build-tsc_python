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


UNKNOWN_STATE = StateRule(state="unknown", state_desc="unknown", state_level="warning")


def normalize_state(raw: str | None, rules: Mapping[str, StateRule]) -> StateRule:
    """Map a raw vendor state to a configured rule.

    Matching is exact after strip and case folding. VD and PD share the same
    rule index. An unmatched state is unknown/warning, never info.
    """
    if raw is None:
        return UNKNOWN_STATE
    return rules.get(raw.strip().lower(), UNKNOWN_STATE)
