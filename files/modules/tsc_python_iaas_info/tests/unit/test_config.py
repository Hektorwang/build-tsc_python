"""Tests for configuration loading."""

from __future__ import annotations

from pathlib import Path

import pytest

from tsc_iaas_info.config.settings import load_config
from tsc_iaas_info.raid.models import normalize_state


def test_load_packaged_config() -> None:
    """The packaged config loads with expected defaults."""
    path = Path(__file__).resolve().parents[2] / "src/tsc_iaas_info/etc/config.toml"
    config = load_config(path)
    assert config.thresholds.cpu == 90
    assert config.timeouts.command_seconds == 30
    assert config.facts.retention == 180
    assert "to be filled by o.e.m." in config.normalized_blacklist()


@pytest.mark.parametrize("state", ["Okay", "Online,Spun Up", "online,spunup", " READY "])
def test_vendor_healthy_states_map_to_info(state: str) -> None:
    """Healthy state spellings found in vendor fixtures must not raise alerts."""
    path = Path(__file__).resolve().parents[2] / "src/tsc_iaas_info/etc/config.toml"
    config = load_config(path)
    assert normalize_state(state, config.state_rules).state_level == "info"


@pytest.mark.parametrize(
    ("state", "desc", "level"),
    [
        ("Critical", "degraded", "warning"),
        ("Removed", "missing", "critical"),
        ("Not Present", "missing", "critical"),
        ("Dead", "failed", "critical"),
        ("Copyback", "rebuild", "warning"),
        ("Reconstruct", "rebuild", "warning"),
        ("Unconfigured bad", "bad_unconfigured", "warning"),
        ("Foreign", "foreign", "warning"),
        ("TotallyNewState", "unknown", "warning"),
    ],
)
def test_state_rule_coverage(state: str, desc: str, level: str) -> None:
    """Parity states from the legacy state map normalize with the right severity."""
    path = Path(__file__).resolve().parents[2] / "src/tsc_iaas_info/etc/config.toml"
    config = load_config(path)
    rule = normalize_state(state, config.state_rules)
    assert (rule.state_desc, rule.state_level) == (desc, level)


def test_duplicate_state_alias_is_fatal(tmp_path: Path) -> None:
    """The same vendor spelling in two rules must fail config loading."""
    config = tmp_path / "config.toml"
    config.write_text(
        """
[thresholds]
cpu = 90
memory = 90
storage = 90
[timeouts]
command_seconds = 30
[facts]
retention = 180
[sn]
blacklist = []
[[raid.state_rules]]
states = ["Online"]
state_desc = "online"
state_level = "info"
[[raid.state_rules]]
states = ["online"]
state_desc = "normal"
state_level = "info"
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate RAID state alias"):
        load_config(config)


def test_load_missing_config_is_fatal() -> None:
    """A missing config file raises an error."""
    with pytest.raises(OSError):
        load_config(Path("/nonexistent/config.toml"))
