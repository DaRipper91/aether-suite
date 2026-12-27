"""``aether dashboard``: the dashboard as text, for Termux and any terminal. No Qt; read only.

Everything shown comes from files, repositories and local servers, so control characters are removed before
it reaches the terminal."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import textwrap
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from aether.data import FleetSource, HexmindSource, MimirSource, ReposSource, SkillsSource, Source, defaults
from aether.data.activity import ActivitySource
from aether.data.skillsets import SkillSetsSource, tally

REPOS_SHOWN = 15


def sources() -> dict[str, tuple[str, Any]]:
    """name -> (title, build the source). Built only when asked for."""
    mimir = f"http://127.0.0.1:{defaults.port('MIMIR_PORT', 8766)}"
    hexmind = f"http://127.0.0.1:{defaults.port('HEXMIND_PORT', 8765)}"
    return {
        "fleet": ("Fleet", lambda: FleetSource(defaults.armory_dir())),
        "security": ("Security · Mímir", lambda: MimirSource(mimir, defaults.mimir_token())),
        "agents": ("Agents · Hexmind", lambda: HexmindSource(hexmind, defaults.hexmind_token())),
        "skills": ("Skills", lambda: SkillsSource(defaults.agentic_dir())),
        "sets": ("Skill sets", lambda: SkillSetsSource(defaults.agentic_dir(), defaults.armory_dir())),
        "activity": ("Activity", lambda: ActivitySource(defaults.projects_dir(), mimir, defaults.mimir_token())),
        "repos": ("Repos", lambda: ReposSource(defaults.projects_dir())),
    }


def clean(value: object) -> str:
    """One printable line: no escape sequences, newlines or other control characters."""
    return "".join(c if c.isprintable() else " " for c in str(value))


def _fleet(d: dict) -> list[str]:
    out = []
    for host, h in sorted(d.get("hosts", {}).items()):
        snap = h.get("snapshot")
        out.append(f"{host} ({h.get('kind', '?')}, {h.get('arch', '?')})")
        out.append(f"  {snap['total']} items, {snap['mcp_servers']} MCP, snapshot {snap['generated'][:10] or '?'}"
                   if snap else "  no inventory snapshot")
    return out or ["no hosts in the registry"]


def _security(d: dict) -> list[str]:
    out = [f"{d['flag_count']} flagged, {d['quarantined']} quarantined, {d['running_agents']} agents running"]
    for f in d.get("flags", [])[:5]:
        out.append(f"  ! {f.get('title') or f.get('msg') or f.get('message') or f.get('kind') or 'flag'}")
    return out


def _agents(d: dict) -> list[str]:
    out = [f"lead {d['lead'] or 'not chosen'}, {'busy' if d['busy'] else 'idle'}",
           f"{len(d['members'])} members, {d['active_tasks']} active tasks"]
    if d["pending_plan_tasks"]:
        out.append(f"plan waiting for approval: {d['pending_plan_tasks']} tasks")
    return out


def _skills(d: dict) -> list[str]:
    audit = d.get("audit_totals", {})
    return [f"{d.get('total', 0)} total, {d.get('verified_clean', 0)} clean",
            f"audit: {audit.get('ERROR', 0)} err, {audit.get('HIGH', 0)} high, {audit.get('MED', 0)} med"]


def _sets(d: dict) -> list[str]:
    """A block per set, since a phone is too narrow for the window's table. * marks copies that differ."""
    out = []
    for group in d.get("sets", []):
        cells = []
        for place in [*d.get("tools", []), *d.get("hosts", {})]:
            have, total, differ = tally(group["members"], place)
            if total:
                cells.append(f"{place} {have}/{total}{'*' if differ else ''}")
        out += [group["name"], "  " + ", ".join(cells)]
    return out or ["no skill sets found"]


def _activity(d: dict) -> list[str]:
    out = [f"{time.strftime('%d %b %H:%M', time.localtime(e['when']))} {e['source']}: {e['text']}"
           for e in d.get("events", [])]
    return (out or ["nothing recent"]) + list(d.get("notes", []))


def _repos(d: dict) -> list[str]:
    loud = []
    repos = d.get("repos", [])
    for r in repos:
        words = [r["error"]] if r["error"] else []
        words += [f"{r['dirty']} uncommitted"] if r["dirty"] else []
        words += [f"{r['ahead']} to push"] if r["ahead"] else []
        words += [f"{r['behind']} behind"] if r["behind"] else []
        words += [f"CI {r['ci']}"] if r["ci"] in ("failed", "running", "unknown", "cancelled") else []
        if words:
            loud.append(f"{r['name']} ({r['branch']}): {', '.join(words)}")
    out = sorted(loud, key=str.casefold)[:REPOS_SHOWN]
    hidden = f", {len(loud) - REPOS_SHOWN} more need attention" if len(loud) > REPOS_SHOWN else ""
    return out + [f"{len(repos)} repositories, {len(repos) - len(loud)} with nothing to do{hidden}"]


RENDER = {"fleet": _fleet, "security": _security, "agents": _agents, "skills": _skills, "sets": _sets,
          "activity": _activity, "repos": _repos}


def fetch(names: list[str]) -> dict[str, Any]:
    """Every section at once; a source that fails says why and the others are unaffected."""
    table = sources()

    def one(name: str):
        source: Source = table[name][1]()
        return source.fetch()

    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(zip(names, pool.map(one, names), strict=True))


def section_lines(name: str, result: Any) -> list[str]:
    """One section as printable lines, unwrapped. Bad data becomes a line saying so, never an exception."""
    try:
        lines = RENDER[name](result.data) if result.ok else [f"unavailable: {clean(result.error)}"]
    except (AttributeError, KeyError, TypeError, ValueError):
        lines = ["unavailable: unexpected data"]
    return [clean(line) for line in lines]


def render(results: dict[str, Any], width: int, bold: bool = False) -> str:
    table = sources()
    out: list[str] = []
    for name, result in results.items():
        title = table[name][0].upper()
        out += ["", f"\033[1m{title}\033[0m" if bold else title]
        for text in section_lines(name, result):
            indent = len(text) - len(text.lstrip(" "))
            out += textwrap.wrap(text.strip(), width, initial_indent=" " * indent,
                                 subsequent_indent=" " * (indent + 2),
                                 break_on_hyphens=False) or [""]
    return "\n".join(out[1:])


def main(argv: list[str]) -> int:
    names = list(RENDER)
    p = argparse.ArgumentParser(prog="aether dashboard", description="The dashboard as text. Changes nothing.")
    p.add_argument("section", nargs="*", help=f"any of: {', '.join(names)} (default: all)")
    p.add_argument("--watch", type=float, metavar="SECONDS", help="redraw until Ctrl+C (at least 5 seconds)")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    if unknown := [s for s in a.section if s not in names]:
        p.error(f"unknown section: {', '.join(unknown)}")
    wanted = a.section or names
    if a.json:
        results = fetch(wanted)
        print(json.dumps({n: {"ok": r.ok, "data": r.data, "error": r.error} for n, r in results.items()}, indent=2))
        return 0
    tty = sys.stdout.isatty()
    try:
        while True:
            text = render(fetch(wanted), max(20, shutil.get_terminal_size((80, 24)).columns), tty)
            if a.watch and tty:
                print("\033[2J\033[H", end="")
            print(text, flush=True)
            if not a.watch:
                return 0
            time.sleep(max(5.0, a.watch))
    except KeyboardInterrupt:
        return 130
