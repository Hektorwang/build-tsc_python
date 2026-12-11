"""Static document persistence and history handling."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from ..models.document import canonical_json, canonicalize_document

LOG_DIR = Path("/var/log/tsc/tsc_iaas_info")
STATIC_LINK = LOG_DIR / "tsc_iaas_info.json"


def history_document(path: Path = STATIC_LINK) -> dict[str, Any] | None:
    """Load the hardware baseline, treating invalid content as absent."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def equivalent(left: dict[str, Any], right: dict[str, Any]) -> bool:
    """Compare documents after removing generated_at and canonicalizing."""
    a = canonicalize_document(dict(left))
    b = canonicalize_document(dict(right))
    if isinstance(a.get("meta"), dict):
        a["meta"].pop("generated_at", None)
    if isinstance(b.get("meta"), dict):
        b["meta"].pop("generated_at", None)
    return canonical_json(a) == canonical_json(b)


def persist_static(doc: dict[str, Any], log_dir: Path = LOG_DIR) -> Path:
    """Write a timestamped static file and update the stable symlink."""
    log_dir.mkdir(parents=True, exist_ok=True)
    link = log_dir / "tsc_iaas_info.json"
    target = log_dir / f"tsc_iaas_info-{int(time.time())}.json"
    normalized = canonicalize_document(doc)
    target.write_text(canonical_json(normalized) + "\n", encoding="utf-8")

    previous_target = link.resolve() if link.exists() else None
    if (
        previous_target is not None
        and previous_target != target
        and equivalent(json.loads(previous_target.read_text(encoding="utf-8")), normalized)
    ):
        previous_target.unlink(missing_ok=True)

    temp_link = link.with_suffix(".new")
    if temp_link.exists() or temp_link.is_symlink():
        temp_link.unlink()
    temp_link.symlink_to(target)
    temp_link.replace(link)
    return target
