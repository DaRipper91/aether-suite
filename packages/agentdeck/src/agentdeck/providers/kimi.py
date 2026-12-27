"""Kimi Code provider (~/.kimi-code).

- skills: ~/.kimi-code/skills/<name>/SKILL.md (global), <project>/.kimi-code/skills/<name>/SKILL.md
  (project) -- same directory-bundle shape as Claude/Codex, confirmed from Kimi Code's own bundled
  import-skill docs.
- MCP: ~/.kimi-code/mcp.json (global), <project>/.kimi-code/mcp.json (project) -- both under an
  "mcpServers" key, the same shape Kimi already reads a project-root .mcp.json as ("Claude-compatible").
- agents/commands: Kimi Code has no discoverable per-file agent-profile or command directory, only
  a single AGENTS.md instructions file (which agentdeck doesn't track as a Kind.AGENT for any tool);
  not implemented here.

Kimi also reads a project-root .mcp.json directly as a Claude-compatible file, but that file already
belongs to ClaudeProvider in this codebase -- not rescanned here to avoid double-listing it.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from ..model import Item, Kind
from .base import StashProvider
from .claude import _mcp, _projects, _read_json, _skills

ID = "kimi"


def _root() -> Path:
    return Path.home() / ".kimi-code"


def _owned(items: Iterator[Item]) -> Iterator[Item]:
    """_skills/_mcp (from claude.py) tag every Item with claude.py's own provider id; retag as ours."""
    for item in items:
        item.provider = ID
        yield item


class KimiProvider(StashProvider):
    id = ID

    def scan(self) -> Iterator[Item]:
        root = _root()
        yield from _owned(_skills(root / "skills", "global"))
        mj, warns = _read_json(root / "mcp.json")
        yield from _owned(_mcp(mj.get("mcpServers"), root / "mcp.json", ["mcpServers"], "global", warnings=warns))

        for proj in _projects(markers=(".kimi-code",), known=False):
            scope = f"project:{proj}"
            kdir = proj / ".kimi-code"
            yield from _owned(_skills(kdir / "skills", scope))
            mj, warns = _read_json(kdir / "mcp.json")
            yield from _owned(_mcp(mj.get("mcpServers"), kdir / "mcp.json", ["mcpServers"], scope, warnings=warns))
        yield from self.disabled_items()

    def destination(self, kind: Kind, name: str, scope: str) -> dict:
        proj = None if scope == "global" else Path(scope.removeprefix("project:"))
        root = _root() if proj is None else proj / ".kimi-code"
        if kind is Kind.SKILL:
            return {"path": str(root / "skills" / name)}
        if kind is Kind.MCP:
            return {"file": str(root / "mcp.json"), "keys": ["mcpServers", name]}
        raise ValueError(f"Kimi has no {kind}s")
