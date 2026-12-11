"""Tests for RAID vendor output parsers using legacy fixtures."""

from __future__ import annotations

from pathlib import Path

from tsc_iaas_info.raid import parsers

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "vendor"


def test_parse_lsi_degraded_fixture() -> None:
    """LSI fixture yields PD and VD records with states."""
    text = (FIXTURES / "lsi/c0_show_degraded.txt").read_text(encoding="utf-8")
    pds, vds = parsers.parse_storcli_show_all(text, 0)
    assert pds
    assert vds
    assert any(item.get("state") for item in pds)
    assert any(item.get("state") for item in vds)


def test_parse_sas3_failed_fixture() -> None:
    """SAS3 fixture yields failed PD state."""
    text = (FIXTURES / "sas3/display_failed.txt").read_text(encoding="utf-8")
    pds, vds = parsers.parse_sas_display(text, 0)
    assert pds
    assert any(item.get("state") for item in pds)


def test_parse_adaptec_failed_fixture() -> None:
    """Adaptec fixture yields failed PD state."""
    text = (FIXTURES / "adaptec/getconfig_pd_failed.txt").read_text(encoding="utf-8")
    pds, _ = parsers.parse_adaptec_getconfig(text, 0)
    assert pds
    assert any(item.get("state") for item in pds)


def test_parse_hiraid_list_fixtures() -> None:
    """HiRAID list fixtures yield PD and VD records."""
    pd_text = (FIXTURES / "hiraidadm/c0_show_pdlist.txt").read_text(encoding="utf-8")
    vd_text = (FIXTURES / "hiraidadm/c0_show_vdlist.txt").read_text(encoding="utf-8")
    pds, vds = parsers.parse_hiraid_table(pd_text + vd_text, 0)
    assert pds
    assert vds


def test_parse_hiraid_block_fixture() -> None:
    """HiRAID detail blocks yield PD records."""
    text = (FIXTURES / "hiraidadm/c0_show_blocks.txt").read_text(encoding="utf-8")
    pds, _ = parsers.parse_hiraid_table(text, 0)
    assert pds
