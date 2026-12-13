"""Tests for static CPU model extraction from ansible_processor."""

from __future__ import annotations

from typing import Any

from tsc_iaas_info.services.commands import CommandRunner
from tsc_iaas_info.services.degradation import DegradationTracker
from tsc_iaas_info.services.static_collector import StaticCollector, _cpu_model_entries

# These tests intentionally exercise internal collector helpers directly.
# pylint: disable=protected-access


class _QuietRunner(CommandRunner):
    """Runner returning empty output for fallback commands."""

    def run(self, argv: list[str], timeout: int) -> str:
        return ""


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
    assert not _cpu_model_entries(["0", "GenuineIntel", "1", "GenuineIntel"])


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


def test_system_fields_use_fallback_without_degrading() -> None:
    """Missing facts that have a working fallback must not be marked degraded."""
    facts = {
        "ansible_architecture": "x86_64",
        "ansible_kernel": "5.0",
        "ansible_product_name": "PowerEdge R740",
        "ansible_system_vendor": "Dell Inc.",
        "ansible_distribution": "RedHat",
        "ansible_virtualization_type": "kvm",
        "ansible_virtualization_role": "host",
    }
    tracker = DegradationTracker()
    info = StaticCollector(facts, _QuietRunner(), 1)._system_info(tracker)
    assert info["machine_type"] == "pm"
    assert info["manufacturer"] == "Dell Inc."
    assert not tracker.as_list()


def test_cpu_cnt_uses_lscpu_socket_count_not_logical_cpu_fact() -> None:
    """Physical socket count comes from lscpu, never ansible_processor_count.

    ``ansible_processor_count`` is a logical CPU count; using it would report
    48 sockets on a 2x24-core host. The same rule applies to VMs and PMs.
    """

    class _LscpuRunner(CommandRunner):
        def run(self, argv: list[str], timeout: int) -> str:
            assert argv == ["lscpu"]
            return "CPU(s): 48\nSocket(s):   2\n"

    facts = {
        "ansible_processor": ["0", "GenuineIntel", "Intel(R) Xeon(R) Gold 6248 CPU @ 2.50GHz"],
        "ansible_processor_count": 48,
    }
    cpu = StaticCollector(facts, _LscpuRunner(), 1).collect_cpu(DegradationTracker())
    assert cpu["cpu_cnt"] == 2
