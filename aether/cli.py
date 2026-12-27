"""Command-line entry point (``aether``). Imports no Qt, so ``--check`` works without it."""
from __future__ import annotations

import argparse
import sys
from importlib import metadata

from aether import environment


def version() -> str:
    try:
        return metadata.version("aether-suite")
    except metadata.PackageNotFoundError:  # running from a source tree that is not installed
        return "unknown"


def main(argv: list[str] | None = None) -> int:
    args_in = sys.argv[1:] if argv is None else argv
    from aether import toolcli  # Qt-free tools: refs, agents, leftovers, docs, sort
    if args_in and args_in[0] in toolcli.TOOL_COMMANDS:
        return toolcli.run(args_in)
    parser = argparse.ArgumentParser(prog="aether", description="Aether: an AI dashboard for your setup.")
    parser.add_argument("--version", action="version", version=f"aether-suite {version()}")
    parser.add_argument("--check", action="store_true",
                        help="report the platform and what Aether can use here, then exit")
    args, rest = parser.parse_known_args(argv)

    if args.check:
        caps = environment.probe()
        print(environment.format_report(environment.detect(), caps))
        return 0 if caps.qt else 1

    try:
        from aether.app import AetherApp
    except ImportError as exc:
        print(f"aether: the Qt window cannot start here ({exc}).\nRun `aether --check` for details.",
              file=sys.stderr)
        return 1
    return AetherApp([sys.argv[0], *rest]).run()


def entry() -> None:
    raise SystemExit(main())
