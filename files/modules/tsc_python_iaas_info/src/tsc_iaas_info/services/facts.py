"""Ansible fact collection and archival."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..lib.tsc_logger import get_logger
from .commands import CommandError, CommandRunner

LOGGER = get_logger()


@dataclass(frozen=True)
class FactArchive:
    """Manage local fact archives."""

    directory: Path
    retention: int
    runner: CommandRunner
    timeout: int

    def collect(self) -> dict[str, Any]:
        """Collect, archive, and return local Ansible facts."""
        output = self.runner.run(
            ["ansible", "localhost", "-m", "setup", "-c", "local"],
            timeout=self.timeout,
        )
        payload = _parse_ansible_json(output)
        facts = payload.get("ansible_facts")
        if not isinstance(facts, dict):
            raise ValueError("ansible setup output has no ansible_facts object")
        self.directory.mkdir(parents=True, exist_ok=True)
        epoch = int(time.time())
        archive = self.directory / f"facts_{epoch}.json"
        while archive.exists():
            # Every successful collection adds an archive, even within one second.
            epoch += 1
            archive = self.directory / f"facts_{epoch}.json"
        archive.write_text(
            json.dumps(payload, sort_keys=True, ensure_ascii=False), encoding="utf-8"
        )
        self._rotate()
        LOGGER.debug("archived ansible facts to {}", archive)
        return facts

    def _rotate(self) -> None:
        archives = [
            path
            for path in self.directory.glob("facts_*.json")
            if path.stem.removeprefix("facts_").isdigit()
        ]
        archives.sort(key=lambda path: int(path.stem.removeprefix("facts_")))
        for path in archives[: -self.retention] if self.retention > 0 else archives:
            path.unlink(missing_ok=True)


def collect_facts_safely(archive: FactArchive, tracker: Any) -> dict[str, Any]:
    """Collect facts and record failures as degraded events."""
    try:
        return archive.collect()
    except (CommandError, ValueError, OSError, json.JSONDecodeError) as exc:
        LOGGER.warning("ansible fact collection failed: {}", exc)
        tracker.add("ansible_facts_collection_failed")
        return {}


def _parse_ansible_json(output: str) -> dict[str, Any]:
    """Parse ansible ad-hoc output, stripping the host status preamble.

    Ansible prefixes ad-hoc command output with a ``host | STATUS =>`` line.
    Strip everything before the first ``{`` so the remaining text is pure JSON.
    """
    start = output.find("{")
    if start < 0:
        raise ValueError("ansible setup output has no JSON object")
    data = json.loads(output[start:])
    if not isinstance(data, dict):
        raise ValueError("ansible setup output JSON is not an object")
    return data
