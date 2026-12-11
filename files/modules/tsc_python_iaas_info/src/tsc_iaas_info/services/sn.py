"""Serial number normalization and blacklist checks."""

from __future__ import annotations

from typing import Any


def normalize_text(value: Any) -> str | None:
    """Return stripped text, mapping empty values to None."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def blacklisted(value: str, blacklist: list[str]) -> bool:
    """Return True when value matches a blacklist entry ignoring case."""
    candidate = value.strip().lower()
    return candidate in {item.strip().lower() for item in blacklist}
