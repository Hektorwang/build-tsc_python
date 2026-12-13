"""Static document persistence and history handling."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from ..models.document import canonical_json, canonicalize_document

LOG_DIR = Path("/var/log/tsc/tsc_iaas_info")


def static_link(log_dir: Path = LOG_DIR) -> Path:
    """Return the stable static document link for a log directory."""
    return log_dir / "tsc_iaas_info.json"


STATIC_LINK = static_link()


def load_history(path: Path = STATIC_LINK) -> tuple[dict[str, Any] | None, bool]:
    """Load the hardware baseline and report whether an existing file is corrupt.

    Returns ``(document, corrupted)``. A missing file is not corruption; an
    unreadable or non-object file is.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None, False
    except OSError:
        return None, True
    try:
        data = json.loads(text)
    except ValueError:
        return None, True
    if not isinstance(data, dict):
        return None, True
    return data, False


def equivalent(left: dict[str, Any], right: dict[str, Any]) -> bool:
    """Compare documents after removing generated_at and canonicalizing."""
    a = canonicalize_document(dict(left))
    b = canonicalize_document(dict(right))
    if isinstance(a.get("meta"), dict):
        a["meta"].pop("generated_at", None)
    if isinstance(b.get("meta"), dict):
        b["meta"].pop("generated_at", None)
    return canonical_json(a) == canonical_json(b)


def _target_for(log_dir: Path, stamp: int, normalized: dict[str, Any]) -> Path:
    """Return a free timestamped path without overwriting different content.

    Two runs within the same second would otherwise share one filename and the
    second would destroy the first, which must remain as the hardware baseline.
    Equivalent content may reuse the existing file; different content moves to
    the next free epoch while keeping the required filename format.
    """
    target = log_dir / f"tsc_iaas_info-{stamp}.json"
    while target.exists():
        try:
            existing = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            existing = None
        if isinstance(existing, dict) and equivalent(existing, normalized):
            return target
        stamp += 1
        target = log_dir / f"tsc_iaas_info-{stamp}.json"
    return target


def persist_static(doc: dict[str, Any], log_dir: Path = LOG_DIR) -> Path:
    """Write a timestamped static file and update the stable symlink."""
    log_dir.mkdir(parents=True, exist_ok=True)
    link = static_link(log_dir)
    normalized = canonicalize_document(doc)
    target = _target_for(log_dir, int(time.time()), normalized)
    target.write_text(canonical_json(normalized) + "\n", encoding="utf-8")

    previous_target = link.resolve() if link.exists() else None
    if previous_target is not None and previous_target != target:
        try:
            previous = json.loads(previous_target.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # A corrupt previous document is treated as absent, not fatal.
            previous = None
        if isinstance(previous, dict) and equivalent(previous, normalized):
            previous_target.unlink(missing_ok=True)

    temp_link = link.with_suffix(".new")
    if temp_link.exists() or temp_link.is_symlink():
        temp_link.unlink()
    temp_link.symlink_to(target)
    temp_link.replace(link)
    return target
