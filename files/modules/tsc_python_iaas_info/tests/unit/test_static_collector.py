"""Tests for static CPU model extraction from ansible_processor."""

from __future__ import annotations

from typing import Any

from tsc_iaas_info.services.static_collector import _cpu_model_entries


def test_cpu_model_skips_index_and_vendor_entries() -> None:
    """Numeric indices and vendor strings are filtered out of the model list."""
    processors: list[Any] = [
        "0",
        "GenuineIntel",
        "Intel(R) Xeon(R) Silver 4110 CPU @ 2.10GHz",
        "1",
        "GenuineIntel",
        "Intel(R) Xeon(R) Silver 4110 CPU @ 2.10GHz",
    ]
    models = _cpu_model_entries(processors)
    assert models == ["Intel(R) Xeon(R) Silver 4110 CPU @ 2.10GHz"]


def test_cpu_model_empty_for_no_models() -> None:
    """A processor list without a model name yields no entries."""
    assert _cpu_model_entries(["0", "GenuineIntel", "1", "GenuineIntel"]) == []


def test_cpu_model_deduplicates_in_order() -> None:
    """Repeated model names keep only the first occurrence in order."""
    processors: list[Any] = [
        "0",
        "GenuineIntel",
        "Intel(R) Xeon(R) Silver 4110 CPU @ 2.10GHz",
        "1",
        "GenuineIntel",
        "Intel(R) Xeon(R) Gold 6248 CPU @ 2.50GHz",
        "2",
        "GenuineIntel",
        "Intel(R) Xeon(R) Silver 4110 CPU @ 2.10GHz",
    ]
    models = _cpu_model_entries(processors)
    assert models == [
        "Intel(R) Xeon(R) Silver 4110 CPU @ 2.10GHz",
        "Intel(R) Xeon(R) Gold 6248 CPU @ 2.50GHz",
    ]
