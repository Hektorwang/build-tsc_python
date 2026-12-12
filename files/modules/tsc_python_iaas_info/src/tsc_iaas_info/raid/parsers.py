"""Parsers for RAID vendor tool text output."""

from __future__ import annotations

import re
from typing import Any


def parse_storcli_show_all(
    text: str, controller: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse storcli /cN show all output into PD and VD dictionaries."""
    pds: list[dict[str, Any]] = []
    vds: list[dict[str, Any]] = []
    lines = text.splitlines()
    section = ""
    for line in lines:
        stripped = line.strip()
        if "PD LIST" in stripped.upper():
            section = "pd"
            continue
        if "VD LIST" in stripped.upper():
            section = "vd"
            continue
        if not stripped or stripped.startswith("=") or stripped.startswith("-"):
            continue
        fields = stripped.split()
        if section == "pd" and re.match(r"^\d+:\d+\s", stripped):
            pds.append(_storcli_pd(fields, controller))
        elif section == "vd" and re.match(r"^\d+/\d+\s", stripped):
            vds.append(_storcli_vd(fields, controller))
    identities = _storcli_drive_identities(lines)
    for pd in pds:
        identity = identities.get((pd["enc"], pd["slot"]))
        if identity:
            pd.update(identity)
    return pds, vds


def _storcli_drive_identities(lines: list[str]) -> dict[tuple[Any, Any], dict[str, Any]]:
    """Collect serial/WWN from the per-drive attribute blocks of ``show all``.

    The PD LIST rows do not carry serial numbers, but the detailed
    ``Drive /cN/eN/sN Device attributes`` blocks that follow do.
    """
    identities: dict[tuple[Any, Any], dict[str, Any]] = {}
    current: dict[str, Any] | None = None
    for line in lines:
        stripped = line.strip()
        header = re.match(r"^Drive /c\d+/e(\d+)/s(\d+)\s+Device attributes", stripped, re.I)
        if header:
            current = {"enc": int(header.group(1)), "slot": int(header.group(2))}
            identities[(current["enc"], current["slot"])] = current
            continue
        if current is None or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        key = key.strip().lower()
        identity_value = value.strip() or None
        if key == "serial number":
            current["serial"] = identity_value
        elif key == "wwn":
            current["wwn"] = identity_value
    return identities


def _storcli_pd(fields: list[str], controller: int) -> dict[str, Any]:
    """Parse one PD LIST row.

    Columns: EID:Slt DID State DG Size(value unit) Intf Med SED PI SeSz Model... Sp
    Size spans two whitespace tokens (``3.637 TB``) so columns are indexed after it.
    """
    eid_slot = fields[0] if fields else ""
    enc, _, slot = eid_slot.partition(":")
    record: dict[str, Any] = {
        "type": "raid",
        "ctl_no": controller,
        "enc": int(enc) if enc.isdigit() else None,
        "slot": int(slot) if slot.isdigit() else None,
        "state": None,
        "model": None,
        "serial": None,
        "wwn": None,
        "size": None,
        "unit": "T",
        "interface": None,
    }
    if len(fields) > 2:
        record["state"] = fields[2]
    if len(fields) > 5:
        record["size"] = _parse_size_tb(f"{fields[4]}{fields[5]}")
    if len(fields) > 6:
        record["interface"] = fields[6]
    if len(fields) > 11:
        model_tokens = fields[11:-1] if len(fields) > 12 else fields[11:]
        record["model"] = " ".join(model_tokens).strip() or None
    return record


def _storcli_vd(fields: list[str], controller: int) -> dict[str, Any]:
    # The first VD LIST column is ``DG/VD``; the requirement's ``vd`` field is
    # the virtual disk number, so keep only the part after the slash.
    raw = fields[0] if fields else ""
    vd = raw.partition("/")[2] or raw or None
    return {
        "controller": controller,
        "vd": vd,
        "state": fields[2] if len(fields) > 2 else None,
    }


def _parse_size_tb(raw: str) -> float | None:
    match = re.fullmatch(
        r"([0-9]+(?:\.[0-9]+)?)\s*([KMGTPE]?)B", raw.strip().replace(",", ""), re.I
    )
    if not match:
        return None
    value = float(match.group(1))
    # Decimal units, converted to TB.
    factors = {"": 1e-12, "K": 1e-9, "M": 1e-6, "G": 1e-3, "T": 1, "P": 1e3, "E": 1e6}
    return round(value * factors[match.group(2).upper()], 4)


def parse_sas_display(
    text: str, controller: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse sas3ircu/sas2ircu display output (IR volumes and physical devices)."""
    pds: list[dict[str, Any]] = []
    vds: list[dict[str, Any]] = []
    block: dict[str, str] = {}
    kind = ""

    def flush() -> None:
        nonlocal block, kind
        if kind == "pd" and block.get("State"):
            pds.append(_sas_pd(block, controller))
        elif kind == "vd" and _sas_vd_status(block):
            vds.append(_sas_vd(block, controller))
        block = {}
        kind = ""

    for line in text.splitlines():
        stripped = line.strip()
        upper = stripped.upper()
        volume = re.match(r"^IR volume\s+(\d+)\s*$", stripped, re.I)
        if volume:
            flush()
            kind = "vd"
            block["IR volume"] = volume.group(1)
            continue
        if upper.startswith("DEVICE IS A"):
            flush()
            kind = "pd"
            continue
        if stripped.startswith("---") or upper.endswith(" INFORMATION"):
            flush()
            continue
        if ":" in stripped and kind:
            key, value = stripped.split(":", 1)
            block[key.strip()] = value.strip()
    flush()
    return pds, vds


def _sas_pd(block: dict[str, str], controller: int) -> dict[str, Any]:
    state = re.split(r"\(", block.get("State", ""), maxsplit=1)[0].strip()
    size_mb = re.match(r"\s*(\d+)", block.get("Size (in MB)/(in sectors)", ""))
    return {
        "type": "raid",
        "ctl_no": controller,
        "enc": _as_int(block.get("Enclosure #")),
        "slot": _as_int(block.get("Slot #")),
        "state": state or None,
        "model": block.get("Model Number") or None,
        "serial": block.get("Serial No") or None,
        "wwn": block.get("GUID") or None,
        "size": round(int(size_mb.group(1)) / 1e6, 4) if size_mb else None,
        "unit": "T",
        "interface": block.get("Protocol") or None,
    }


def _sas_vd_status(block: dict[str, str]) -> str:
    """Return the raw VD status, supporting both SAS2 and newer SAS3 labels."""
    return block.get("Status of volume") or block.get("Volume State") or ""


def _sas_vd(block: dict[str, str], controller: int) -> dict[str, Any]:
    state = re.split(r"\(", _sas_vd_status(block), maxsplit=1)[0].strip()
    return {"controller": controller, "vd": block.get("IR volume"), "state": state or None}


def parse_adaptec_getconfig(
    text: str, controller: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse arcconf GETCONFIG output into PD and VD dictionaries."""
    pds: list[dict[str, Any]] = []
    vds: list[dict[str, Any]] = []
    current_kind = ""
    current: dict[str, str] = {}

    def flush() -> None:
        nonlocal current, current_kind
        if current_kind == "pd" and current:
            pds.append(_adaptec_pd(current, controller))
        elif current_kind == "vd" and current:
            vds.append(_adaptec_vd(current, controller))
        current = {}
        current_kind = ""

    for line in text.splitlines():
        stripped = line.strip()
        upper = stripped.upper()
        if upper.startswith("LOGICAL DEVICE NUMBER"):
            flush()
            current_kind = "vd"
            current["vd"] = stripped.split()[-1]
            continue
        if upper.startswith("DEVICE #"):
            flush()
            current_kind = "pd"
            current["pd"] = stripped.split("#", maxsplit=1)[1].strip()
            continue
        if ":" in stripped and current_kind:
            key, value = stripped.split(":", 1)
            current[key.strip()] = value.strip()
    flush()
    return pds, vds


def _adaptec_pd(block: dict[str, str], controller: int) -> dict[str, Any]:
    location = re.search(
        r"Enclosure\s+(\d+).*?Slot\s+(\d+)", block.get("Reported Location", ""), re.I
    )
    enc = int(location.group(1)) if location else None
    slot = int(location.group(2)) if location else _as_int(block.get("pd"))
    return {
        "type": "raid",
        "ctl_no": controller,
        "enc": enc,
        "slot": slot,
        "state": block.get("State") or None,
        "model": block.get("Model") or None,
        "serial": block.get("Serial number") or block.get("Serial Number") or None,
        "wwn": block.get("World-wide name") or None,
        "size": _parse_size_tb(block.get("Size", "")),
        "unit": "T",
        "interface": (
            (block.get("Transfer Speed") or "").split()[0] or None
            if block.get("Transfer Speed")
            else None
        ),
    }


def _adaptec_vd(block: dict[str, str], controller: int) -> dict[str, Any]:
    return {
        "controller": controller,
        "vd": block.get("vd"),
        "state": block.get("Status of Logical Device") or None,
    }


def parse_hiraid_table(
    text: str, controller: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse hiraidadm list and detail output into PD and VD dictionaries."""
    lines = text.splitlines()
    pds, vds = _parse_hiraid_rows(lines, controller)
    block_pds, block_vds = _parse_hiraid_blocks(lines, controller)
    if not pds:
        pds.extend(block_pds)
    if not vds:
        vds.extend(block_vds)
    return pds, vds


def _parse_hiraid_rows(
    lines: list[str], controller: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse hiraidadm list tables that follow a header row."""
    pds: list[dict[str, Any]] = []
    vds: list[dict[str, Any]] = []
    for index, line in enumerate(lines):
        upper = " ".join(line.split()).upper()
        if not (upper.startswith("INDEX ENC SLOT") or upper.startswith("VDID RGID")):
            continue
        headers = upper.split()
        seen = False
        for row_line in lines[index + 1 :]:
            row = " ".join(row_line.split())
            if not row:
                continue
            if set(row) <= set("-= "):
                if seen:
                    break
                continue
            tokens = row.split()
            if len(tokens) < len(headers):
                break
            parsed = _hiraid_row(dict(zip(headers, tokens)), controller)
            if parsed is None:
                break
            seen = True
            kind, item = parsed
            if kind == "vd":
                vds.append(item)
            else:
                pds.append(item)
    return pds, vds


def _hiraid_row(record: dict[str, str], controller: int) -> tuple[str, dict[str, Any]] | None:
    """Build one PD or VD record from a hiraidadm table row."""
    status = record.get("STATUS")
    if status is None:
        return None
    if "VDID" in record:
        return "vd", {
            "controller": controller,
            "vd": record.get("VDID"),
            "state": status,
        }
    return "pd", {
        "type": "raid",
        "ctl_no": controller,
        "enc": _as_int(record.get("ENC")),
        "slot": _as_int(record.get("SLOT")),
        "state": status,
        "model": record.get("MODEL"),
        "serial": None,
        "wwn": None,
        "size": _parse_size_tb(record.get("CAPACITY", "")),
        "unit": "T",
        "interface": record.get("INTF"),
    }


def _parse_hiraid_blocks(
    lines: list[str], controller: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse hiraidadm key-value blocks from detail output."""
    pds: list[dict[str, Any]] = []
    vds: list[dict[str, Any]] = []
    block: dict[str, str] = {}
    kind = ""

    def flush() -> None:
        nonlocal block
        if kind == "pd" and block:
            pds.append(_hiraid_block_pd(block, controller))
        elif kind == "vd" and block.get("Status"):
            vds.append({"controller": controller, "vd": block.get("ID"), "state": block["Status"]})
        block = {}

    for line in lines:
        stripped = line.strip()
        upper = stripped.upper()
        if "VIRTUAL DRIVE INFORMATION" in upper:
            flush()
            kind = "vd"
            continue
        if "DRIVE MAJOR INFORMATION" in upper:
            flush()
            kind = "pd"
            continue
        if "|" in stripped and kind:
            key, value = stripped.split("|", 1)
            block[key.strip()] = value.strip()
    flush()
    return pds, vds


def _hiraid_block_pd(block: dict[str, str], controller: int) -> dict[str, Any]:
    size_text = block.get("Capacity", "")
    size_match = re.match(r"([0-9.]+[KMGTPE]?B)", size_text, re.I)
    return {
        "type": "raid",
        "ctl_no": controller,
        "enc": _as_int(block.get("Enc")),
        "slot": _as_int(block.get("Slot")),
        "state": block.get("Status") or None,
        "model": block.get("Model") or None,
        "serial": None,
        "wwn": None,
        "size": _parse_size_tb(size_match.group(1) if size_match else ""),
        "unit": "T",
        "interface": block.get("Intf") or None,
    }


def _as_int(value: str | None) -> int | None:
    if value is None:
        return None
    match = re.search(r"\d+", value)
    return int(match.group()) if match else None
