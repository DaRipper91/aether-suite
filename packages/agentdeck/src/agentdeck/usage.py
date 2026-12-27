"""How often Claude Code actually used each skill, agent, MCP server, and command.

Read from Claude Code's session transcripts (~/.claude/projects/**/*.jsonl) with a text scan
(they're large; parsing every line as JSON is much slower), cached per file by mtime + size.
Claude Code prunes transcripts after ~30 days by default, so "unused" means "not recently".
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .model import Item, Kind, data_dir

# \s* everywhere: Claude Code writes compact JSON today, but don't depend on its spacing.
TOOL = re.compile(r'"name":\s*"(Skill|Agent|Task)",\s*"input":\s*\{[^{}]*?"(?:skill|subagent_type)":\s*"([^"]+)"')
MCP = re.compile(r'"name":\s*"mcp__(.+?)__')
SLASH = re.compile(r"<command-name>/([\w:.-]+)</command-name>")
STAMP = re.compile(r'"timestamp":\s*"([0-9T:.-]+)')


def _scan_file(path: Path) -> dict[str, list]:
    """{"skill:name" | "agent:name" | "mcp:server" | "slash:name": [count, last timestamp]}"""
    out: dict[str, list] = {}

    def hit(key: str, when: str) -> None:
        n, last = out.get(key, [0, ""])
        out[key] = [n + 1, max(last, when)]

    try:
        with path.open(errors="replace") as f:
            for line in f:
                if '"name"' not in line and "<command-name>" not in line:
                    continue
                when = (m.group(1) if (m := STAMP.search(line)) else "")
                for tool, name in TOOL.findall(line):
                    hit(("skill:" if tool == "Skill" else "agent:") + name, when)
                for server in MCP.findall(line):
                    hit("mcp:" + server, when)
                for name in SLASH.findall(line):
                    hit("slash:" + name, when)
    except OSError:
        pass
    return out


def counts() -> dict[str, list]:
    """Totals over every transcript, re-reading only files that changed since the last run."""
    cache_file = data_dir() / "usage-cache.json"
    try:
        cache = json.loads(cache_file.read_text())
    except (OSError, ValueError):
        cache = {}
    fresh, total = {}, {}
    for f in (Path.home() / ".claude/projects").glob("**/*.jsonl"):
        st = f.stat()
        sig = [st.st_mtime, st.st_size]
        entry = cache.get(str(f))
        data = entry[1] if entry and entry[0] == sig else _scan_file(f)
        fresh[str(f)] = [sig, data]
        for k, (n, last) in data.items():
            tn, tlast = total.get(k, [0, ""])
            total[k] = [tn + n, max(tlast, last)]
    if fresh != cache:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(fresh))
    return total


def _keys(item: Item) -> list[str]:
    # ponytail: matches on the bare name, so a used "pdf" marks every Claude skill named pdf
    # (global and project copies alike); scope-exact matching would need the session's cwd.
    if item.kind in (Kind.SKILL, Kind.COMMAND):
        return [f"skill:{item.name}", f"slash:{item.name}"]
    if item.kind is Kind.AGENT:
        return [f"agent:{item.name}"]
    if item.kind is Kind.MCP:
        return sorted({f"mcp:{item.name}", f"mcp:{item.name.replace('-', '_')}"})  # set: no double count
    return []


def annotate(items: list[Item]) -> None:
    """Set extra["uses"] / extra["last_used"] on Claude items (other tools keep no transcripts here)."""
    totals = counts()
    bare: dict[str, list] = {}
    for k, (n, last) in totals.items():  # "ponytail:review" and "anthropic-skills:pdf" → bare names too
        kind, _, name = k.partition(":")
        key = f"{kind}:{name.rsplit(':', 1)[-1]}"
        bn, blast = bare.get(key, [0, ""])
        bare[key] = [bn + n, max(blast, last)]
    for i in items:
        if i.provider != "claude" or i.kind is Kind.PLUGIN:
            continue
        hits = [bare[k] for k in _keys(i) if k in bare]
        i.extra["uses"] = sum(n for n, _ in hits)
        i.extra["last_used"] = max((last for _, last in hits), default="")
