"""Degradation tracking.

Two kinds of degradation are tracked so the static path can tell them apart:

- **Global** identifiers (``add``) record a collection *event* such as a
  command timing out or Ansible fact collection failing. These are always
  reported, even if a historical value later covers the resulting gap.
- **Field-scoped** identifiers (``add_field``) record that a *required field*
  had no value from its primary sources. The static path fills such fields
  from the historical JSON (requirement 2.2 places history as a lower-priority
  source), and once the backfill succeeds the field is no longer a failure, so
  the matching ``field_key`` is cleared (``clear_field``). A field that is
  still empty after the backfill keeps its degradation.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class DegradationTracker:
    """Collect unique stable degradation identifiers."""

    _global: list[str] = field(default_factory=list)
    _scoped: dict[str, set[str]] = field(default_factory=dict)

    def add(self, name: str) -> None:
        """Add a global degradation identifier if absent."""
        if name not in self._global:
            self._global.append(name)

    def add_field(self, name: str, field_key: str) -> None:
        """Record that a required field failed, keyed so it can be cleared later."""
        self._scoped.setdefault(name, set()).add(field_key)

    def clear_field(self, name: str, field_key: str) -> None:
        """Drop one field-scoped failure; remove the identifier if it was the last."""
        keys = self._scoped.get(name)
        if keys is None:
            return
        keys.discard(field_key)
        if not keys:
            del self._scoped[name]

    def as_list(self) -> list[str]:
        """Return a copy of the identifiers still in force."""
        names = list(self._global)
        for name in self._scoped:
            if name not in names:
                names.append(name)
        return names

    def warning_value(self) -> list[str] | None:
        """Return the warning projection value."""
        names = self.as_list()
        return names if names else None
