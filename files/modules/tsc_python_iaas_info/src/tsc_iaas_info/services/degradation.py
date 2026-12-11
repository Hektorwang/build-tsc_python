"""Degradation tracking."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class DegradationTracker:
    """Collect unique stable degradation identifiers."""

    items: list[str] = field(default_factory=list)

    def add(self, name: str) -> None:
        """Add a degradation identifier if absent."""
        if name not in self.items:
            self.items.append(name)

    def as_list(self) -> list[str]:
        """Return a copy of the identifiers."""
        return list(self.items)

    def warning_value(self) -> list[str] | None:
        """Return the warning projection value."""
        return list(self.items) if self.items else None
