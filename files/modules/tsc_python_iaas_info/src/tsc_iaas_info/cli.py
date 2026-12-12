"""Command line interface for tsc_iaas_info."""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path
from typing import Any, Sequence

argcomplete: Any
try:
    argcomplete = importlib.import_module("argcomplete")
except ImportError:  # pragma: no cover - argcomplete is optional
    argcomplete = None

from .config.settings import default_config_path, load_config
from .lib.tsc_logger import configure_logging
from .services.collector_app import CollectorApp
from .services.commands import SubprocessRunner


def threshold(value: str) -> int:
    """Parse an integer threshold in the range 0-100."""
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"threshold must be an integer: {value!r}") from exc
    if parsed < 0 or parsed > 100:
        raise argparse.ArgumentTypeError(f"threshold must be in 0-100: {value!r}")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    """Build the command parser with strict combinations."""
    parser = argparse.ArgumentParser(prog="tsc-iaas-info")
    metadata = parser.add_argument_group("static metadata")
    metadata.add_argument("--contract_no")
    metadata.add_argument("--location")
    metadata.add_argument("--sn")

    parser.add_argument("--runtime", action="store_true")
    parser.add_argument("--pretty", action="store_true")
    parser.add_argument("--stdout", action="store_true")
    parser.add_argument("--cpu_threshold", type=threshold)
    parser.add_argument("--memory_threshold", type=threshold)
    parser.add_argument("--storage_threshold", type=threshold)
    return parser


def validate_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Validate argument combinations that argparse cannot express directly."""
    if args.runtime and (args.contract_no or args.location or args.sn):
        parser.error("--runtime cannot be combined with --contract_no, --location, or --sn")
    if not args.runtime and any(
        value is not None
        for value in (args.cpu_threshold, args.memory_threshold, args.storage_threshold)
    ):
        parser.error("thresholds can only be used with --runtime")
    for value in (args.contract_no, args.location, args.sn):
        if value is not None and not value.strip():
            parser.error("empty string is not allowed for metadata arguments")


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point."""
    configure_logging()
    package_root = Path(__file__).resolve().parent
    parser = build_parser()
    if argcomplete is not None:
        argcomplete.autocomplete(parser)
    args = parser.parse_args(argv)
    validate_args(parser, args)

    config = load_config(default_config_path(package_root)).with_thresholds(
        cpu=args.cpu_threshold,
        memory=args.memory_threshold,
        storage=args.storage_threshold,
    )

    app = CollectorApp(config, package_root, SubprocessRunner())
    try:
        if args.runtime:
            doc = app.run_runtime()
        else:
            doc = app.run_static(args, persist=not args.stdout)
    except ValueError as exc:
        # Fatal input error (e.g. blacklisted explicit SN): message on stderr, stdout stays empty.
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=2 if args.pretty else None))
    return 0
