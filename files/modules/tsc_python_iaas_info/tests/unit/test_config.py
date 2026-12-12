"""Tests for configuration loading."""

from __future__ import annotations

from pathlib import Path

import pytest

from tsc_iaas_info.config.settings import load_config
from tsc_iaas_info.raid.models import map_state


def test_load_packaged_config() -> None:
    """The packaged config loads with expected defaults."""
    path = Path(__file__).resolve().parents[2] / "src/tsc_iaas_info/etc/config.toml"
    config = load_config(path)
    assert config.thresholds.cpu == 90
    assert config.timeouts.command_seconds == 30
    assert config.facts.retention == 180
    assert "to be filled by o.e.m." in config.normalized_blacklist()


@pytest.mark.parametrize(("kind", "state"), [("vd", "Okay"), ("pd", "Online,Spun Up")])
def test_vendor_healthy_states_map_to_info(kind: str, state: str) -> None:
    """Healthy state spellings found in vendor fixtures must not raise alerts."""
    path = Path(__file__).resolve().parents[2] / "src/tsc_iaas_info/etc/config.toml"
    config = load_config(path)
    rules = config.vd_states if kind == "vd" else config.pd_states
    assert map_state(state, rules).state_level == "info"


def test_load_missing_config_is_fatal() -> None:
    """A missing config file raises an error."""
    with pytest.raises(OSError):
        load_config(Path("/nonexistent/config.toml"))
