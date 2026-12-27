"""Which instruction files the agents' own session records say were read. Paths only, never the text."""
from __future__ import annotations

import os
from pathlib import Path

from aether.agentcfg.verify import (
    antigravity_sessions,
    claude_sessions,
    opencode_db,
    read_antigravity_session,
    read_claude_session,
    read_opencode_sessions,
)
from aether.refs.common import HOME

SESSIONS = 40                                              # newest sessions read per agent
READABLE = ("claude-code", "opencode", "antigravity")      # these record file paths; codex and gemini do not


def _sessions(tool: str, home: Path, limit: int):
    if tool == "opencode":
        return read_opencode_sessions(opencode_db(home), limit)
    if tool == "claude-code":
        return (read_claude_session(p) for p in claude_sessions(home)[:limit])
    return (read_antigravity_session(p, home) for p in antigravity_sessions(home)[:limit])


def observed_files(home: Path = HOME, limit: int = SESSIONS) -> dict[str, set[str]]:
    """Real path to the agents seen reading it."""
    out: dict[str, set[str]] = {}
    for tool in READABLE:
        for obs in _sessions(tool, home, limit):
            if obs is None:
                continue
            for path in [p for _kind, p in obs.launch] + list(obs.on_demand):
                out.setdefault(os.path.realpath(path), set()).add(tool)
    return out
