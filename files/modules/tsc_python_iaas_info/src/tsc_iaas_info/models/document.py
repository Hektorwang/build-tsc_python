"""Document model helpers for canonical JSON output."""

from __future__ import annotations

import json
from typing import Any, cast

SCHEMA_VERSION = 3
WARNING_KEYS = (
    "cpu_usage",
    "memory_usage",
    "storage_usage",
    "inode_usage",
    "storage_unwritable",
    "pd_cnt_diffrent",
    "direct_disk_cnt_diffrent",
    "raid_status",
    "cpu_model_changed",
    "cpu_cnt_changed",
    "memory_slot_cnt_changed",
    "memory_total_changed",
    "collection_degraded",
)


def canonical_json(value: Any) -> str:
    """Return canonical JSON text used for sorting and comparison."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _canonicalize(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _canonicalize(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        items = [_canonicalize(item) for item in value]
        return sorted(items, key=canonical_json)
    return value


def canonicalize_document(doc: dict[str, Any]) -> dict[str, Any]:
    """Return the document with sorted dict keys and list elements."""
    return cast(dict[str, Any], _canonicalize(doc))


def empty_warning() -> dict[str, Any]:
    """Return the stable warning skeleton."""
    return {key: None for key in WARNING_KEYS}
