"""Tests for document equivalence."""

from __future__ import annotations

from tsc_iaas_info.services.persistence import equivalent


def test_equivalent_ignores_generated_at_and_order() -> None:
    """Equivalence ignores generated_at, key order, and list order."""
    left = {
        "b": [2, 1],
        "meta": {"generated_at": "2026-01-01", "schema_version": 3},
    }
    right = {
        "meta": {"schema_version": 3, "generated_at": "2026-02-02"},
        "b": [1, 2],
    }
    assert equivalent(left, right)


def test_equivalent_distinguishes_json_types() -> None:
    """Integer, float, and string values are not equivalent."""
    base = {"value": 1}
    assert not equivalent(base, {"value": 1.0})
    assert not equivalent(base, {"value": "1"})
