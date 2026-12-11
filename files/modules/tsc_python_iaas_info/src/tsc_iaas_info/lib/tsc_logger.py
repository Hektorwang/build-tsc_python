"""Logging facade for tsc_iaas_info.

All diagnostics go to stderr so stdout stays pure JSON. Loguru is used when it is
available in the runtime environment; a minimal stderr fallback keeps the tool
usable in stripped-down environments without adding a new package dependency.
The dynamic import is intentional: loguru is not a declared dependency of this
module, and mypy must never fail on environments where it is absent.
"""

from __future__ import annotations

import importlib
import sys
from typing import Any, Protocol


class Logger(Protocol):
    """Minimal logger interface used by application code."""

    def debug(self, message: str, *_args: Any, **_kwargs: Any) -> None:
        """Write a debug message."""

    def info(self, message: str, *_args: Any, **_kwargs: Any) -> None:
        """Write an info message."""

    def warning(self, message: str, *_args: Any, **_kwargs: Any) -> None:
        """Write a warning message."""

    def error(self, message: str, *_args: Any, **_kwargs: Any) -> None:
        """Write an error message."""


def _import_loguru() -> Any:
    """Import the loguru logger or return None when unavailable."""
    try:
        module = importlib.import_module("loguru")
    except ImportError:
        return None
    return module.logger


class _StderrLogger:
    """Minimal logger implementation writing to stderr."""

    def debug(self, message: str, *_args: Any, **_kwargs: Any) -> None:
        """Write a debug message to stderr."""
        self._write("DEBUG", message)

    def info(self, message: str, *_args: Any, **_kwargs: Any) -> None:
        """Write an info message to stderr."""
        self._write("INFO", message)

    def warning(self, message: str, *_args: Any, **_kwargs: Any) -> None:
        """Write a warning message to stderr."""
        self._write("WARNING", message)

    def error(self, message: str, *_args: Any, **_kwargs: Any) -> None:
        """Write an error message to stderr."""
        self._write("ERROR", message)

    def _write(self, level: str, message: str) -> None:
        """Format and emit one line on stderr."""
        print(f"{level} | {message}", file=sys.stderr)


def configure_logging(level: str = "INFO") -> None:
    """Configure the process logger once."""
    logger = _import_loguru()
    if logger is None:
        return
    logger.remove()
    logger.add(
        sys.stderr,
        level=level,
        format="{time:YYYY-MM-DD HH:mm:ss} | {level} | {message}",
    )


def get_logger() -> Logger:
    """Return the configured application logger."""
    configure_logging()
    logger: Logger | None = _import_loguru()
    if logger is not None:
        return logger
    return _StderrLogger()
