#!/usr/bin/env python3
"""Build the Celmis code plugin for Codex, Cursor and Agent Plugins clients.

    python packaging/build_plugins.py --client codex --url https://celmis.example.com/backend --out ./celmis-codex
    python packaging/build_plugins.py --client cursor --url https://celmis.example.com/backend --out ./celmis-cursor --marketplace
    python packaging/build_plugins.py --check     # CI: the copies in the Claude Code plugin equal the sources
    python packaging/build_plugins.py --sync      # copy the sources into the Claude Code plugin

``--url`` is the server's public address as the web app's MCP settings show it,
without ``/mcp/``. It goes literally into the package's ``mcp.json`` (the Agent
Plugins standard allows no variable there), so a package is built per instance.
The server also serves these packages as zip files: see ``docs/CLIENT_PLUGINS.md``.

``--check`` fails (exit 1) when ``packaging/claude-plugin/celmis-code/skills/*``,
``hooks/celmis_hook.py`` or ``agents/celmis-explore.md`` differ from their sources
(``src/mcp_server/builtin_skills/`` and ``src/client_plugins/assets/``). The cure is
``--sync``, and committing the result.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.client_plugins import builder  # noqa: E402


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--client", choices=builder.CLIENTS, help="which package to build")
    p.add_argument("--url", help="the server's public address, e.g. https://celmis.example.com/backend")
    p.add_argument("--out", type=Path, help="folder to write the package into")
    p.add_argument("--marketplace", action="store_true",
                   help="codex/cursor: wrap the plugin in a marketplace folder (what "
                        "`codex plugin marketplace add` and Cursor's marketplace import take)")
    p.add_argument("--check", action="store_true",
                   help="verify the Claude Code plugin's copies equal their sources; exit 1 if not")
    p.add_argument("--sync", action="store_true",
                   help="write the sources into the Claude Code plugin")
    # Where the sources and the copies are; the defaults are the repository's own.
    p.add_argument("--skills-dir", type=Path, default=None, help=argparse.SUPPRESS)
    p.add_argument("--claude-plugin-dir", type=Path, default=None, help=argparse.SUPPRESS)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    modes = [bool(args.check), bool(args.sync), bool(args.client)]
    if sum(modes) != 1:
        parser.error("give exactly one of --client (with --url and --out), --check, --sync")

    if args.check:
        problems = builder.check_claude_copies(args.claude_plugin_dir, args.skills_dir)
        if problems:
            print("packaging/claude-plugin/celmis-code is out of step with its sources "
                  "(src/mcp_server/builtin_skills, src/client_plugins/assets):", file=sys.stderr)
            for line in problems:
                print(f"  {line}", file=sys.stderr)
            print("Run `python packaging/build_plugins.py --sync` and commit the result.",
                  file=sys.stderr)
            return 1
        print("the Claude Code plugin's skills, hook script and subagent equal their sources")
        return 0

    if args.sync:
        try:
            changed = builder.sync_claude_copies(args.claude_plugin_dir, args.skills_dir)
        except builder.PackageError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        for line in changed:
            print(f"  {line}")
        print(f"{len(changed)} file(s) written or removed")
        return 0

    if not args.url or not args.out:
        parser.error("--client needs --url and --out")
    try:
        written = builder.build(args.client, args.url, args.out, marketplace=args.marketplace,
                                skills_dir=args.skills_dir)
    except builder.PackageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"{len(written)} file(s) written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
