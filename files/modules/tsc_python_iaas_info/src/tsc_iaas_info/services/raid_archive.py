"""Plain-text archival of RAID vendor command output."""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from ..lib.tsc_logger import get_logger

LOGGER = get_logger()


@dataclass(frozen=True)
class RaidArchive:
    """Write one text file per RAID collection run.

    Files live beside the JSON fact archives and rotate by numeric epoch.
    Identical output is never deduplicated: every run keeps its own file.
    """

    directory: Path
    retention: int

    def write(self, content: str) -> Path | None:
        """Archive one run's command output and return the file path.

        Empty content writes nothing. An archive failure must not abort
        collection, so ``OSError`` is logged and swallowed.
        """
        if not content.strip():
            return None
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            epoch = int(time.time())
            target = self.directory / f"raid_{epoch}.txt"
            while target.exists():
                epoch += 1
                target = self.directory / f"raid_{epoch}.txt"
            target.write_text(content, encoding="utf-8")
            self._rotate()
        except OSError as exc:
            LOGGER.warning("RAID output archive failed: {}", exc)
            return None
        LOGGER.debug("archived RAID command output to {}", target)
        return target

    def _rotate(self) -> None:
        """Keep only the newest ``retention`` numeric archives."""
        archives = [
            path
            for path in self.directory.glob("raid_*.txt")
            if path.stem.removeprefix("raid_").isdigit()
        ]
        archives.sort(key=lambda path: int(path.stem.removeprefix("raid_")))
        for path in archives[: -self.retention] if self.retention > 0 else archives:
            path.unlink(missing_ok=True)
