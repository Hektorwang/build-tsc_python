"""Tests for command line parsing and entry point wiring."""

from __future__ import annotations

import json
from typing import Any

import pytest

from tsc_iaas_info import cli


def _parse(argv: list[str]) -> None:
    parser = cli.build_parser()
    cli.validate_args(parser, parser.parse_args(argv))


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["--contract_no", "c1", "--location", "r1", "--sn", "S1"],
        ["--runtime"],
        [
            "--runtime",
            "--cpu_threshold",
            "0",
            "--memory_threshold",
            "100",
            "--storage_threshold",
            "70",
        ],
    ],
)
def test_valid_combinations(argv: list[str]) -> None:
    """Supported argument combinations are accepted."""
    _parse(argv)


@pytest.mark.parametrize(
    "argv",
    [
        ["--runtime", "--contract_no", "c1"],
        ["--runtime", "--location", "r1"],
        ["--runtime", "--sn", "S1"],
        ["--cpu_threshold", "50"],
        ["--memory_threshold", "50"],
        ["--storage_threshold", "50"],
        ["--runtime", "--cpu_threshold", "101"],
        ["--runtime", "--cpu_threshold", "-1"],
        ["--runtime", "--cpu_threshold", "abc"],
        ["--runtime", "--cpu_threshold", "50.5"],
        ["--sn", "  "],
        ["--contract_no", ""],
    ],
)
def test_invalid_combinations_exit_nonzero(argv: list[str]) -> None:
    """Illegal combinations and values exit through argparse with a non-zero code."""
    with pytest.raises(SystemExit) as info:
        _parse(argv)
    assert info.value.code != 0


def test_help_exits_zero() -> None:
    """--help prints usage and exits with 0."""
    with pytest.raises(SystemExit) as info:
        cli.build_parser().parse_args(["--help"])
    assert info.value.code == 0


class _FakeApp:
    """Collector stand-in recording how the CLI drives it."""

    instances: list["_FakeApp"] = []

    def __init__(self, config: Any, _package_root: Any, _runner: Any) -> None:
        self.config = config
        self.mode = ""
        self.persist: bool | None = None
        _FakeApp.instances.append(self)

    def run_runtime(self) -> dict[str, Any]:
        """Record runtime mode and return a fake document."""
        self.mode = "runtime"
        return {"meta": {"b": 1, "a": 2}}

    def run_static(self, _args: Any, persist: bool = True) -> dict[str, Any]:
        """Record static mode and persistence, then return a fake document."""
        self.mode = "static"
        self.persist = persist
        return {"meta": {"b": 1, "a": 2}}


@pytest.fixture(name="fake_app")
def _fake_app(monkeypatch: pytest.MonkeyPatch) -> type[_FakeApp]:
    _FakeApp.instances = []
    monkeypatch.setattr(cli, "CollectorApp", _FakeApp)
    monkeypatch.setattr(cli, "configure_logging", lambda: None)
    return _FakeApp


def test_main_runtime_applies_thresholds(
    fake_app: type[_FakeApp], capsys: pytest.CaptureFixture[str]
) -> None:
    """Thresholds override the config defaults; others keep the packaged values."""
    assert cli.main(["--runtime", "--cpu_threshold", "50", "--storage_threshold", "70"]) == 0
    app = fake_app.instances[0]
    assert app.mode == "runtime"
    assert (app.config.thresholds.cpu, app.config.thresholds.memory) == (50, 90)
    assert app.config.thresholds.storage == 70
    assert json.loads(capsys.readouterr().out) == {"meta": {"a": 2, "b": 1}}


def test_main_static_persists_by_default(
    fake_app: type[_FakeApp], capsys: pytest.CaptureFixture[str]
) -> None:
    """Static mode persists unless --stdout is given; stdout is pure sorted JSON."""
    assert cli.main([]) == 0
    assert fake_app.instances[0].persist is True
    out = capsys.readouterr().out
    assert out.strip() == '{"meta": {"a": 2, "b": 1}}'


def test_main_stdout_flag_skips_persistence(fake_app: type[_FakeApp]) -> None:
    """--stdout turns persistence off."""
    cli.main(["--stdout"])
    assert fake_app.instances[0].persist is False


@pytest.mark.usefixtures("fake_app")
def test_main_pretty_output(capsys: pytest.CaptureFixture[str]) -> None:
    """--pretty indents the JSON."""
    cli.main(["--pretty"])
    out = capsys.readouterr().out
    assert "\n  " in out
    assert json.loads(out) == {"meta": {"a": 2, "b": 1}}


def test_fatal_value_error_exits_nonzero_with_stderr_message(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A fatal ValueError becomes a one-line stderr error, exit code 2, empty stdout."""

    class _Boom(_FakeApp):
        def run_static(self, _args: Any, persist: bool = True) -> dict[str, Any]:
            """Fail the way a blacklisted serial number does."""
            raise ValueError("sn is in blacklist")

    monkeypatch.setattr(cli, "CollectorApp", _Boom)
    monkeypatch.setattr(cli, "configure_logging", lambda: None)
    assert cli.main(["--sn", "0000000000"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.strip() == "error: sn is in blacklist"
