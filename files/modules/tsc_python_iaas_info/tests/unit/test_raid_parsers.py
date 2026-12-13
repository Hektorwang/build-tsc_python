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
    pds, _ = parsers.parse_sas_display(text, 0)
    assert pds
    assert any(item.get("state") for item in pds)


def test_parse_sas3_real_format_fixture() -> None:
    """Real sas3ircu uses ``Size (in MB)`` and colon-separated PHY slots.

    Synthetic fixture per ADR-0001 section 4.6; replace with a real capture
    from target hardware before retiring the legacy bash modules.
    """
    text = (FIXTURES / "sas3/display_real_format.txt").read_text(encoding="utf-8")
    pds, vds = parsers.parse_sas_display(text, 0)
    assert [(p["enc"], p["slot"], p["state"]) for p in pds] == [
        (2, 0, "Optimal"),
        (2, 1, "Failed"),
    ]
    assert vds == [{"controller": 0, "vd": "1", "state": "Degraded"}]


def test_parse_sas2_healthy_fixture() -> None:
    """SAS2 output yields healthy PD states and the IR volume."""
    text = (FIXTURES / "sas2/display_healthy.txt").read_text(encoding="utf-8")
    pds, vds = parsers.parse_sas_display(text, 0)
    assert [(p["slot"], p["state"]) for p in pds] == [(0, "Optimal"), (1, "Optimal")]
    assert vds == [{"controller": 0, "vd": "1", "state": "Optimal"}]


def test_parse_sas3_healthy_volume_state() -> None:
    """Newer SAS3 firmware labels the VD state as ``Volume State``."""
    text = (FIXTURES / "sas3/display_healthy.txt").read_text(encoding="utf-8")
    pds, vds = parsers.parse_sas_display(text, 0)
    assert pds
    assert vds == [{"controller": 0, "vd": "1", "state": "Okay"}]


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


def test_storcli_degraded_exact_values() -> None:
    """storcli PD/VD rows are split by whitespace and keep real values."""
    text = (FIXTURES / "lsi/c0_show_degraded.txt").read_text(encoding="utf-8")
    pds, vds = parsers.parse_storcli_show_all(text, 0)
    assert [p["state"] for p in pds] == ["Onln", "Onln", "Onln", "Offln"]
    assert pds[0]["enc"] == 252 and pds[0]["slot"] == 0
    assert pds[0]["size"] == 3.637
    assert pds[0]["model"] == "ST4000NM0023"
    assert pds[0]["interface"] == "SAS"
    assert vds == [{"controller": 0, "vd": "0", "state": "Dgrd"}]


def test_storcli_detailed_attributes_add_serial_and_wwn() -> None:
    """Per-drive attribute blocks supply serial and WWN for the PD LIST rows."""
    text = (FIXTURES / "lsi/c0_show_all_healthy.txt").read_text(encoding="utf-8")
    pds, _ = parsers.parse_storcli_show_all(text, 0)
    assert [(p["serial"], p["wwn"]) for p in pds] == [
        ("Z1Z3ABCD", "5000c5007e123456"),
        ("Z1Z3EFGH", "5000c5007e165432"),
    ]


def test_storcli_missing_attributes_leave_identity_null() -> None:
    """Output without detailed drive blocks keeps serial and WWN null."""
    text = (FIXTURES / "lsi/c0_show_degraded.txt").read_text(encoding="utf-8")
    pds, _ = parsers.parse_storcli_show_all(text, 0)
    assert all(p["serial"] is None and p["wwn"] is None for p in pds)


def test_storcli_rebuilding_state() -> None:
    """Rebuild state is surfaced for the PD and Optl for the VD."""
    text = (FIXTURES / "lsi/c0_show_rebuilding.txt").read_text(encoding="utf-8")
    pds, vds = parsers.parse_storcli_show_all(text, 0)
    assert pds[3]["state"] == "Rbld"
    assert vds[0]["state"] == "Optl"


def test_sas_parses_every_device_and_volume_id() -> None:
    """Each physical device is a separate record; the IR volume id is kept."""
    text = (FIXTURES / "sas3/display_failed.txt").read_text(encoding="utf-8")
    pds, vds = parsers.parse_sas_display(text, 0)
    assert [(p["slot"], p["state"], p["serial"]) for p in pds] == [
        (0, "Ready", "W1234567"),
        (1, "Failed", "W2345678"),
    ]
    assert pds[1]["wwn"] == "5000c5007e3a5678"
    assert vds == [{"controller": 0, "vd": "1", "state": "Degraded"}]


def test_adaptec_fields_complete() -> None:
    """Adaptec PDs carry enclosure, slot, serial and size."""
    text = (FIXTURES / "adaptec/getconfig_1_combined.txt").read_text(encoding="utf-8")
    pds, _ = parsers.parse_adaptec_getconfig(text, 1)
    assert pds[0]["serial"] == "W1234567"
    assert (pds[0]["enc"], pds[0]["slot"]) == (0, 0)
    assert pds[0]["size"] == 0.8574


def test_hiraid_no_garbage_rows() -> None:
    """Concatenated PD and VD tables yield exactly one PD and one VD."""
    pd_text = (FIXTURES / "hiraidadm/c0_show_pdlist.txt").read_text(encoding="utf-8")
    vd_text = (FIXTURES / "hiraidadm/c0_show_vdlist.txt").read_text(encoding="utf-8")
    pds, vds = parsers.parse_hiraid_table(pd_text + vd_text, 0)
    assert [p["state"] for p in pds] == ["online"]
    assert [v["state"] for v in vds] == ["normal"]
