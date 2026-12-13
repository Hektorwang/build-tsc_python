"""Tests for plain-text RAID command output archival."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from tsc_iaas_info.services import raid_archive


def test_identical_output_is_never_deduplicated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two runs within one second keep separate files even with equal content."""
    monkeypatch.setattr(raid_archive, "time", SimpleNamespace(time=lambda: 1000))
    archive = raid_archive.RaidArchive(tmp_path, retention=180)
    first = archive.write("same output\n")
    second = archive.write("same output\n")
    assert first == tmp_path / "raid_1000.txt"
    assert second == tmp_path / "raid_1001.txt"
    assert first is not None and second is not None
    assert first.read_text(encoding="utf-8") == second.read_text(encoding="utf-8")


def test_archive_rotates_to_retention(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the newest numeric archives survive rotation."""
    monkeypatch.setattr(raid_archive, "time", SimpleNamespace(time=lambda: 1000))
    archive = raid_archive.RaidArchive(tmp_path, retention=2)
    for content in ("one", "two", "three"):
        archive.write(content)
    assert sorted(path.name for path in tmp_path.glob("raid_*.txt")) == [
        "raid_1001.txt",
        "raid_1002.txt",
    ]


def test_rotation_ignores_non_epoch_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Files that do not follow the raid_<epoch>.txt pattern are left alone."""
    monkeypatch.setattr(raid_archive, "time", SimpleNamespace(time=lambda: 1000))
    keep = tmp_path / "raid_notes.txt"
    keep.write_text("manual\n", encoding="utf-8")
    raid_archive.RaidArchive(tmp_path, retention=1).write("archived")
    assert keep.read_text(encoding="utf-8") == "manual\n"


def test_empty_output_writes_nothing(tmp_path: Path) -> None:
    """A run without RAID vendor output creates no archive."""
    archive = raid_archive.RaidArchive(tmp_path, retention=180)
    assert archive.write(" \n") is None
    assert not list(tmp_path.iterdir())


def test_archive_failure_does_not_break_collection(tmp_path: Path) -> None:
    """An unwritable archive location is logged instead of raised."""
    blocker = tmp_path / "blocked"
    blocker.write_text("not a directory\n", encoding="utf-8")
    archive = raid_archive.RaidArchive(blocker, retention=180)
    assert archive.write("output\n") is None
