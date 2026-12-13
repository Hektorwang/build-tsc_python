"""Shared test doubles for collector and CLI tests."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import tsc_iaas_info
from tsc_iaas_info.config.settings import default_config_path, load_config
from tsc_iaas_info.services import collector_app
from tsc_iaas_info.services.collector_app import CollectorApp
from tsc_iaas_info.services.commands import CommandError, CommandRunner

PACKAGE_ROOT = Path(tsc_iaas_info.__file__).resolve().parent

STATIC_FACTS: dict[str, Any] = {
    "ansible_virtualization_type": "VMware",
    "ansible_virtualization_role": "guest",
    "ansible_architecture": "x86_64",
    "ansible_product_name": "VMware Virtual Platform",
    "ansible_system_vendor": "VMware, Inc.",
    "ansible_distribution": "AlmaLinux",
    "ansible_distribution_major_version": "8",
    "ansible_kernel": "4.18.0-553.el8_10.x86_64",
    "ansible_processor": ["0", "GenuineIntel", "Intel(R) Xeon(R) Silver 4110 CPU @ 2.10GHz"],
    "ansible_processor_count": 2,
    "ansible_memory_devices": [
        {"locator": "RAM slot #0", "type": "DDR4", "size": "16384 MB"},
        {"locator": "RAM slot #1", "type": "DDR4", "size": "16384 MB"},
    ],
    "ansible_product_serial": "VMware-42-1b",
}

# lscpu output used by the socket-count collector. ``Socket(s): 1`` matches the
# single-socket VM that STATIC_FACTS describes (the former ansible_processor_count
# of 2 was a logical-CPU count, not sockets, and is no longer used).
LSCPU_VM = (
    "Architecture:        x86_64\n"
    "CPU op-mode(s):      32-bit, 64-bit\n"
    "Byte Order:          Little Endian\n"
    "CPU(s):              2\n"
    "On-line CPU(s) list: 0,1\n"
    "Thread(s) per core:  2\n"
    "Core(s) per socket:  1\n"
    "Socket(s):           1\n"
)

LSBLK_VM = (
    'NAME="sda" MODEL="Virtual disk" SERIAL="" SIZE="128849018880" TYPE="disk" '
    'VENDOR="VMware" TRAN="" WWN=""\n'
)

FREE_95 = (
    "              total        used        free\n"
    "Mem:    100000000000 95000000000  5000000000\n"
    "Swap:              0           0           0\n"
)


class MapRunner(CommandRunner):
    """Runner returning canned stdout keyed by argv[0]; unknown commands are unavailable."""

    def __init__(self, outputs: dict[str, Any]):
        self.outputs = outputs
        self.calls: list[list[str]] = []

    def run(self, argv: list[str], timeout: int) -> str:
        self.calls.append(argv)
        if argv[0] not in self.outputs:
            raise CommandError(f"unavailable: {argv[0]}")
        value = self.outputs[argv[0]]
        if isinstance(value, Exception):
            raise value
        return str(value)


def make_args(**overrides: Any) -> SimpleNamespace:
    """Build a static-mode argument namespace."""
    values: dict[str, Any] = {"contract_no": None, "location": None, "sn": None}
    values.update(overrides)
    return SimpleNamespace(**values)


def make_app(runner: CommandRunner, log_dir: Path | None = None, **thresholds: int) -> CollectorApp:
    """Create a CollectorApp with the packaged config."""
    config = load_config(default_config_path(PACKAGE_ROOT)).with_thresholds(**thresholds)
    return CollectorApp(config, PACKAGE_ROOT, runner, log_dir=log_dir)


def patch_environment(
    monkeypatch: pytest.MonkeyPatch,
    facts: dict[str, Any] | None,
    history: dict[str, Any] | None = None,
) -> None:
    """Replace fact collection and history loading.

    ``facts=None`` keeps the real fact collection (which fails without ansible).
    """
    if facts is not None:
        monkeypatch.setattr(collector_app, "collect_facts_safely", lambda archive, tracker: facts)
    monkeypatch.setattr(collector_app, "load_history", lambda _path: (history, False))
