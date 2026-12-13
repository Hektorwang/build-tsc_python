"""End-to-end CLI runs with a fake command runner and no real system access."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tsc_iaas_info import cli
from tsc_iaas_info.models.document import WARNING_KEYS
from tsc_iaas_info.services import collector_app, runtime_collector
from tsc_iaas_info.services.runtime_collector import RuntimeCollector
from tests.unit._fakes import (
    FREE_95,
    LSCPU_VM,
    LSBLK_VM,
    STATIC_FACTS,
    MapRunner,
    patch_environment,
)


@pytest.fixture(name="env")
def _env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    facts: dict[str, Any] = dict(
        STATIC_FACTS,
        ansible_mounts=[
            {
                "mount": str(tmp_path),
                "device": "/dev/sda1",
                "fstype": "xfs",
                "options": "rw",
                "size_total": 100_000_000_000,
                "size_available": 50_000_000_000,
                "inode_total": 1000,
                "inode_available": 900,
            }
        ],
    )
    patch_environment(monkeypatch, facts, {})
    runner = MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM, "free": FREE_95})
    monkeypatch.setattr(cli, "SubprocessRunner", lambda: runner)
    monkeypatch.setattr(cli, "configure_logging", lambda: None)
    samples = iter([[100, 0, 100, 700, 100, 0, 0, 0, 0, 0], [200, 0, 200, 800, 100, 0, 0, 0, 0, 0]])
    monkeypatch.setattr(RuntimeCollector, "_cpu_sample", lambda self: next(samples))
    monkeypatch.setattr(runtime_collector, "time", SimpleNamespace(sleep=lambda seconds: None))

    def no_persist(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("must not persist")

    monkeypatch.setattr(collector_app, "persist_static", no_persist)


def test_static_run_prints_pure_json(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """stdout of a static run is a single compact JSON document without warning."""
    facts = dict(STATIC_FACTS)
    patch_environment(monkeypatch, facts, {})
    runner = MapRunner({"lsblk": LSBLK_VM, "lscpu": LSCPU_VM})
    monkeypatch.setattr(cli, "SubprocessRunner", lambda: runner)
    monkeypatch.setattr(cli, "configure_logging", lambda: None)
    # Static mode always persists; redirect it away from the production path.
    original_init = collector_app.CollectorApp.__init__

    def init_with_tmp(self: Any, config: Any, package_root: Any, runner: Any) -> None:
        original_init(self, config, package_root, runner, log_dir=tmp_path)

    monkeypatch.setattr(collector_app.CollectorApp, "__init__", init_with_tmp)
    assert cli.main(["--contract_no", "contract-2026-cz-3", "--location", "roomA"]) == 0
    out = capsys.readouterr().out
    doc = json.loads(out)
    assert doc["contract_no"] == "contract-2026-cz-3"
    assert doc["location"] == "roomA"
    assert "warning" not in doc
    assert out.strip().count("\n") == 0  # compact single line


@pytest.mark.usefixtures("env")
def test_runtime_run_prints_pure_json_with_all_warning_keys(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """stdout of a runtime run is pure JSON with the 13 stable warning keys."""
    assert cli.main(["--runtime", "--memory_threshold", "80"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert set(doc["warning"]) == set(WARNING_KEYS)
    assert doc["warning"]["memory_usage"] == {"value": 95.0, "threshold": 80, "targets": []}
    assert doc["warning"]["cpu_usage"] is None
    assert isinstance(doc["cpu"]["used_percent"], float)
    assert doc["meta"]["degraded"] == []


def test_invalid_arguments_exit_nonzero(capsys: pytest.CaptureFixture[str]) -> None:
    """Argument errors exit non-zero and keep stdout empty."""
    with pytest.raises(SystemExit) as info:
        cli.main(["--runtime", "--sn", "S1"])
    assert info.value.code != 0
    assert capsys.readouterr().out == ""
