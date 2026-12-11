"""Tests for canonical document helpers."""

from __future__ import annotations

from tsc_iaas_info.models.document import (
    WARNING_KEYS,
    canonicalize_document,
    canonical_json,
    empty_warning,
)


def test_canonicalize_sorts_dicts_and_lists() -> None:
    """Canonicalization sorts dict keys and list elements."""
    value = {"b": [3, 1, 2], "a": {"z": 1, "y": 2}}
    result = canonicalize_document(value)
    assert list(result) == ["a", "b"]
    assert result["b"] == [1, 2, 3]
    assert canonical_json(result) == '{"a":{"y":2,"z":1},"b":[1,2,3]}'


def test_warning_keys_are_stable() -> None:
    """Warning skeleton contains all required keys."""
    warning = empty_warning()
    assert len(warning) == 13
    assert set(warning) == set(WARNING_KEYS)
    assert all(value is None for value in warning.values())
