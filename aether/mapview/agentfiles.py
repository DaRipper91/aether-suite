"""Agent files view (tool K): the files the agents use, and which agents use each.

"Use" here is predicted from each tool's loading rules (``aether/agentcfg/tools``), not observed in a
session. Names and paths only: nothing is opened."""
from __future__ import annotations

import fnmatch
import os
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from aether.agentcfg.finder import BUNDLED_PARTS, find_agent_files
from aether.agentcfg.registry import Tool, load_tools
from aether.refs.common import HOME

AGENTS = {"claude-code": "CC", "codex": "CX", "gemini-cli": "GM", "opencode": "OC", "antigravity": "AG"}


@dataclass
class Row:
    path: str                  # the real file, symlinks resolved
    role: str
    scope: str                 # global | project | nested | bundled
    users: set[str] = field(default_factory=set)          # tool ids, among AGENTS
    via: set[str] = field(default_factory=set)            # other paths that lead here
    count: int = 1             # skills in the folder, for a skills row


def _inside(path: str, roots: tuple[Path, ...]) -> bool:
    return any(path == str(r) or path.startswith(str(r) + os.sep) for r in roots)


def _users(path: str, real: str, scope: str, hint: str, tools: list[Tool]) -> set[str]:
    found = set()
    for t in tools:
        if any(os.path.realpath(g) == real for g in t.global_instructions if os.path.lexists(g)):
            found.add(t.id)
        elif scope in ("project", "nested"):
            if any(fnmatch.fnmatch(path, f"*/{pattern}") for pattern in t.project_instructions):
                found.add(t.id)
        elif _inside(path, t.skills) or _inside(path, t.agents):
            found.add(t.id)
    if hint in AGENTS:
        found.add(hint)
    return found


def collect(home: Path = HOME, tools: list[Tool] | None = None) -> list[Row]:
    """One row per real file, so a master file reached through five links is one row."""
    tools = [t for t in (tools if tools is not None else load_tools(home=home)) if t.id in AGENTS]
    result = find_agent_files(home, tools=load_tools(home=home))
    rows: dict[str, Row] = {}
    for f in result["files"]:
        row = rows.setdefault(f.real, Row(f.real, f.role, f.scope))
        row.users |= _users(f.path, f.real, f.scope, f.tool, tools)
        if f.path != f.real:
            row.via.add(f.path)
    for fam in result["skill_families"]:
        real = os.path.realpath(fam.root)
        parts = Path(os.path.relpath(fam.root, home)).parts
        # in ~/.claude, ~/.codex and the like is where bundled things live
        in_tool_home = bool(parts) and parts[0].startswith(".")
        scope = "bundled" if in_tool_home and BUNDLED_PARTS & set(parts) else "global"
        row = rows.setdefault(real, Row(real, "skills folder", scope, count=0))
        row.count += fam.count
        row.users |= _users(fam.root, real, "global", fam.tool, tools)
    return sorted(rows.values(), key=lambda r: r.path)


def select(rows: list[Row], agents: set[str], shared_only: bool = False, bundled: bool = False) -> list[Row]:
    """Files any of ``agents`` use, or with ``shared_only`` the ones every one of them uses."""
    return [r for r in rows if (bundled or r.scope != "bundled")
            and (agents <= r.users if shared_only and agents else r.users & agents)]


def folders(rows: list[Row]) -> list[tuple[str, int]]:
    """Folders holding those files, fullest first."""
    return sorted(Counter(os.path.dirname(r.path) for r in rows).items(), key=lambda kv: (-kv[1], kv[0]))
