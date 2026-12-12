"""Tests for Ansible fact archiving, rotation, and failure handling."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from tsc_iaas_info.services import facts
from tsc_iaas_info.services.commands import CommandError, CommandRunner
from tsc_iaas_info.services.degradation import DegradationTracker

ANSIBLE_OUTPUT = (
    'localhost | SUCCESS => {"ansible_facts": {"ansible_kernel": "5.0", "ansible_hostname": "h1"}}'
)


class _Runner(CommandRunner):
    """Runner returning canned ansible output."""

    def __init__(self, output: str):
        self.output = output

    def run(self, argv: list[str], timeout: int) -> str:
        return self.output


class _FailingRunner(CommandRunner):
    """Runner that simulates an ansible timeout."""

    def run(self, argv: list[str], timeout: int) -> str:
        raise CommandError("timeout: ansible")


def _archives(directory: Path) -> list[str]:
    return sorted(path.name for path in directory.glob("facts_*.json"))


def test_collect_strips_preamble_and_archives_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The archived file contains the full parsed payload, not the preamble."""
    monkeypatch.setattr(facts, "time", SimpleNamespace(time=lambda: 1000))
    archive = facts.FactArchive(tmp_path, 180, _Runner(ANSIBLE_OUTPUT), 5)
    collected = archive.collect()
    assert collected["ansible_kernel"] == "5.0"
    assert _archives(tmp_path) == ["facts_1000.json"]
    text = (tmp_path / "facts_1000.json").read_text(encoding="utf-8")
    assert text.startswith('{"ansible_facts"')


def test_same_second_collections_add_separate_archives(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every successful collection adds an archive even within one second."""
    monkeypatch.setattr(facts, "time", SimpleNamespace(time=lambda: 1000))
    archive = facts.FactArchive(tmp_path, 180, _Runner(ANSIBLE_OUTPUT), 5)
    archive.collect()
    archive.collect()
    assert _archives(tmp_path) == ["facts_1000.json", "facts_1001.json"]


def test_rotation_keeps_newest_archives(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Retention removes the oldest archives by epoch."""
    monkeypatch.setattr(facts, "time", SimpleNamespace(time=lambda: 1000))
    archive = facts.FactArchive(tmp_path, 2, _Runner(ANSIBLE_OUTPUT), 5)
    archive.collect()
    archive.collect()
    archive.collect()
    assert _archives(tmp_path) == ["facts_1001.json", "facts_1002.json"]


def test_rotation_ignores_non_epoch_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A stray facts_*.json file must not break rotation or be deleted."""
    stray = tmp_path / "facts_notes.json"
    stray.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(facts, "time", SimpleNamespace(time=lambda: 1000))
    archive = facts.FactArchive(tmp_path, 1, _Runner(ANSIBLE_OUTPUT), 5)
    archive.collect()
    archive.collect()
    assert _archives(tmp_path) == ["facts_1001.json", "facts_notes.json"]


def test_failed_collection_archives_nothing(tmp_path: Path) -> None:
    """A failed ansible run records degradation and writes no archive."""
    archive = facts.FactArchive(tmp_path, 180, _FailingRunner(), 5)
    tracker = DegradationTracker()
    assert facts.collect_facts_safely(archive, tracker) == {}
    assert not _archives(tmp_path)
    assert tracker.as_list() == ["ansible_facts_collection_failed"]
