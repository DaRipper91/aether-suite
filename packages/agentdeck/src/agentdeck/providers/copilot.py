"""GitHub Copilot CLI provider (~/.copilot).

- agents: ~/.copilot/agents/<name>.agent.md (personal custom agents, global), per GitHub's
  custom-agents configuration reference.
- skills: ~/.copilot/skills/ -- both directory bundles (<name>/SKILL.md, Claude's shape) and
  flat <name>.md files.
- MCP: ~/.copilot/mcp-config.json (global), <project>/.copilot/mcp-config.json (project),
  both under an "mcpServers" key. Local servers carry "type": "local" instead of Claude's
  bare "command" shape; render_mcp backfills type/tools so a rendered entry stays valid.

Repository-level agents (<project>/.github/agents/*.md) are deliberately NOT rescanned:
they'd be listed twice -- here and by the device scan, which crawls the Projects hot zone
and has no `.github/agents` prune rule (pruning the basename would hide every agents/ dir).
The device scan surfaces them as orphans; `--to copilot` moves one into personal scope.

agentdeck doesn't rescan the project-root .mcp.json here; that file belongs to ClaudeProvider
to avoid double-listing it.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from ..model import Item, Kind
from .base import StashProvider
from .claude import (
    _describe,
    _markdown,
    _mcp,
    _projects,
    _read_json,
    _skills,
    md_agent_content,
    md_render_agent,
    scan_frontmatter,
)

ID = "copilot"

MCP_FILE = "mcp-config.json"


def _root() -> Path:
    return Path.home() / ".copilot"


def _owned(items: Iterator[Item]) -> Iterator[Item]:
    """_skills/_markdown/_mcp (from claude.py) tag every Item with claude.py's own id; retag."""
    for item in items:
        item.provider = ID
        yield item


def _agents(dir: Path, scope: str) -> Iterator[Item]:
    """Personal custom agents: <name>.agent.md and plain <name>.md, one agent each."""
    for item in _markdown(dir, Kind.AGENT, scope):
        if item.name.endswith(".agent"):
            item.name = item.name[:-6]
        yield item


def _flat_skills(dir: Path, scope: str) -> Iterator[Item]:
    """Flat <name>.md skill files directly in `dir`; bundle dirs are _skills' territory.
    (_markdown's rglob would also pick up SKILL.md inside bundles and double-list them.)"""
    if not dir.is_dir():
        return
    for f in sorted(dir.glob("*.md")):
        meta, body, warns = scan_frontmatter(f)
        yield Item(Kind.SKILL, f.stem, ID, scope, str(f), _describe(meta, body), warnings=warns)


class CopilotProvider(StashProvider):
    id = ID

    def scan(self) -> Iterator[Item]:
        root = _root()
        yield from _owned(_agents(root / "agents", "global"))
        yield from _owned(_skills(root / "skills", "global"))
        yield from _flat_skills(root / "skills", "global")
        mj, warns = _read_json(root / MCP_FILE)
        yield from _owned(_mcp(mj.get("mcpServers"), root / MCP_FILE, ["mcpServers"], "global",
                               warnings=warns))

        for proj in _projects(markers=(".copilot",), known=False):
            scope = f"project:{proj}"
            cdir = proj / ".copilot"
            yield from _owned(_agents(cdir / "agents", scope))
            yield from _owned(_skills(cdir / "skills", scope))
            yield from _flat_skills(cdir / "skills", scope)
            mj, warns = _read_json(cdir / MCP_FILE)
            yield from _owned(_mcp(mj.get("mcpServers"), cdir / MCP_FILE, ["mcpServers"], scope,
                                   warnings=warns))
        yield from self.disabled_items()

    def destination(self, kind: Kind, name: str, scope: str) -> dict:
        proj = None if scope == "global" else Path(scope.removeprefix("project:"))
        root = _root() if proj is None else proj / ".copilot"
        if kind is Kind.MCP:
            return {"file": str(root / MCP_FILE), "keys": ["mcpServers", name]}
        rel = name.replace(":", "/")
        sub = {Kind.AGENT: f"agents/{rel}.agent.md", Kind.SKILL: f"skills/{rel}"}
        if kind not in sub:
            raise ValueError(f"Copilot has no {kind}s")
        return {"path": str(root / sub[kind])}

    # ------------------------------------------------------------ formats

    def agent_content(self, item: Item) -> dict:
        return md_agent_content(item)

    def render_agent(self, name: str, content: dict, base: Item | None) -> str:
        # Keep Copilot-only frontmatter (tools, mcp-servers…) of the agent being overwritten;
        # the other tool's extras (e.g. a Claude model id) don't carry over.
        return md_render_agent(name, content, md_agent_content(base)["extra"]
                               if base and base.provider == ID else {})

    def render_mcp(self, content: dict, base: Item | None) -> dict:
        cfg = super().render_mcp(content, base)
        if cfg.get("command") is not None or (cfg.get("args") is not None and "url" not in cfg):
            cfg.setdefault("type", "local")
            cfg.setdefault("tools", ["*"])  # Copilot requires an explicit allowlist for local servers
        elif cfg.get("url") is not None:
            cfg.setdefault("type", "http")
        return cfg
