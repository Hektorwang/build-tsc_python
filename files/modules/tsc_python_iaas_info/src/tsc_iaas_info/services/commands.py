"""External command execution with single-step timeout."""

from __future__ import annotations

import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass


class CommandError(RuntimeError):
    """Raised when an external command fails or times out."""


class CommandRunner(ABC):
    """Abstract command runner."""

    @abstractmethod
    def run(self, argv: list[str], timeout: int) -> str:
        """Run a command and return stdout."""


@dataclass(frozen=True)
class SubprocessRunner(CommandRunner):
    """Command runner backed by subprocess."""

    def run(self, argv: list[str], timeout: int) -> str:
        """Run a command with a timeout and return its stdout."""
        try:
            result = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                timeout=timeout,
                errors="replace",
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise CommandError(f"timeout: {argv[0]}") from exc
        except OSError as exc:
            raise CommandError(f"unavailable: {argv[0]}") from exc
        if result.returncode != 0:
            raise CommandError(f"failed: {argv[0]} (rc={result.returncode})")
        return result.stdout.replace("\r", "")
