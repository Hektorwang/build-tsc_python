"""Tests for static persistence, symlink handling and history loading."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tsc_iaas_info.services import persistence


def _doc(generated_at: str, items: list[int], cpu: int = 2) -> dict[str, Any]:
    return {
        "cpu": {"cpu_cnt": cpu},
        "items": items,
        "meta": {"generated_at": generated_at, "schema_version": 3, "degraded": []},
    }


def _persist(doc: dict[str, Any], log_dir: Path, monkeypatch: pytest.MonkeyPatch, ts: int) -> Path:
    """Persist at a fixed timestamp; skip where symlinks cannot be created."""
    monkeypatch.setattr(persistence, "time", SimpleNamespace(time=lambda: ts))
    try:
        return persistence.persist_static(doc, log_dir)
    except (OSError, NotImplementedError) as exc:  # pragma: no cover - platform specific
        pytest.skip(f"symlinks unavailable on this platform: {exc}")
        raise


def _files(log_dir: Path) -> list[str]:
    return sorted(p.name for p in log_dir.glob("tsc_iaas_info-*.json"))


def test_first_run_writes_timestamp_file_and_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first run creates a timestamped file and a link pointing at it."""
    target = _persist(_doc("t1", [2, 1]), tmp_path, monkeypatch, 1000)
    assert target.name == "tsc_iaas_info-1000.json"
    link = tmp_path / "tsc_iaas_info.json"
    assert link.resolve() == target.resolve()
    text = target.read_text(encoding="utf-8")
    assert text.endswith("\n")
    assert json.loads(text)["items"] == [1, 2]  # lists are sorted before persisting


def test_equivalent_content_keeps_only_newest_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Same content (ignoring generated_at and list order) leaves a single file."""
    _persist(_doc("t1", [1, 2]), tmp_path, monkeypatch, 1000)
    _persist(_doc("t2", [2, 1]), tmp_path, monkeypatch, 1001)
    assert _files(tmp_path) == ["tsc_iaas_info-1001.json"]
    assert (tmp_path / "tsc_iaas_info.json").resolve().name == "tsc_iaas_info-1001.json"


def test_changed_content_keeps_both_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Changed content keeps the old file as the hardware baseline history."""
    _persist(_doc("t1", [1]), tmp_path, monkeypatch, 1000)
    _persist(_doc("t2", [1], cpu=1), tmp_path, monkeypatch, 1001)
    assert _files(tmp_path) == ["tsc_iaas_info-1000.json", "tsc_iaas_info-1001.json"]
    assert (tmp_path / "tsc_iaas_info.json").resolve().name == "tsc_iaas_info-1001.json"


def test_same_second_different_content_uses_next_epoch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Different content in the same second must not overwrite the baseline."""
    _persist(_doc("t1", [1]), tmp_path, monkeypatch, 1000)
    _persist(_doc("t2", [2]), tmp_path, monkeypatch, 1000)
    assert _files(tmp_path) == ["tsc_iaas_info-1000.json", "tsc_iaas_info-1001.json"]
    assert (tmp_path / "tsc_iaas_info.json").resolve().name == "tsc_iaas_info-1001.json"


def test_same_second_equivalent_content_reuses_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Equivalent content in the same second stays a single timestamped file."""
    _persist(_doc("t1", [1]), tmp_path, monkeypatch, 1000)
    _persist(_doc("t2", [1]), tmp_path, monkeypatch, 1000)
    assert _files(tmp_path) == ["tsc_iaas_info-1000.json"]
    assert (tmp_path / "tsc_iaas_info.json").resolve().name == "tsc_iaas_info-1000.json"


def test_corrupt_previous_file_does_not_block_persist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A corrupt previous document is treated as absent instead of crashing."""
    _persist(_doc("t1", [1]), tmp_path, monkeypatch, 1000)
    (tmp_path / "tsc_iaas_info-1000.json").write_text("{not json", encoding="utf-8")
    target = _persist(_doc("t2", [1]), tmp_path, monkeypatch, 1001)
    assert target.name == "tsc_iaas_info-1001.json"
    assert _files(tmp_path) == ["tsc_iaas_info-1000.json", "tsc_iaas_info-1001.json"]
    assert (tmp_path / "tsc_iaas_info.json").resolve().name == "tsc_iaas_info-1001.json"


def test_json_types_are_not_conflated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """1 and 1.0 count as different content, so both files stay."""
    first = _doc("t1", [])
    first["x"] = 1
    second = _doc("t2", [])
    second["x"] = 1.0
    _persist(first, tmp_path, monkeypatch, 1000)
    _persist(second, tmp_path, monkeypatch, 1001)
    assert len(_files(tmp_path)) == 2


def test_load_history_missing_is_absent(tmp_path: Path) -> None:
    """A missing history file is treated as absent, not an error."""
    assert persistence.load_history(tmp_path / "nope.json") == (None, False)


@pytest.mark.parametrize("content", ["{not json", "[1, 2]", '"text"', ""])
def test_load_history_reports_corruption(tmp_path: Path, content: str) -> None:
    """An existing but invalid history file is reported as corrupted."""
    path = tmp_path / "tsc_iaas_info.json"
    path.write_text(content, encoding="utf-8")
    assert persistence.load_history(path) == (None, True)


def test_load_history_valid_is_not_corrupted(tmp_path: Path) -> None:
    """A valid object is returned with corrupted=False."""
    path = tmp_path / "tsc_iaas_info.json"
    path.write_text('{"sn": "S1"}', encoding="utf-8")
    assert persistence.load_history(path) == ({"sn": "S1"}, False)
