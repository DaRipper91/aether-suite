"""Cursor provider (~/.cursor).

- rules: ~/.cursor/rules/<name>.mdc (global) and <project>/.cursor/rules/<name>.mdc (project)
  -- markdown files with `description` / `globs` / `alwaysApply` frontmatter, Kind.RULES.
  The legacy project-root .cursorrules file stays with the generic device scan.
- commands: ~/.cursor/commands/<name>.md (global), <project>/.cursor/commands/<name>.md.
- MCP: ~/.cursor/mcp.json (global), <project>/.cursor/mcp.json (project), both under an
  "mcpServers" key (the documented global location; "tools available everywhere").
- agents: Cursor has no documented per-file custom-agent directory; not implemented, and
  destination() refuses the kind.

The device scan skips everything under .cursor (OWNED_DIRS), so no .mdc surface is listed twice.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import yaml

from ..model import Item, Kind
from .base import StashProvider
from .claude import (
    _describe,
    _markdown,
    _mcp,
    _projects,
    _read_json,
    md_agent_content,
    md_render_agent,
    read_frontmatter,
    scan_frontmatter,
)

ID = "cursor"

MCP_FILE = "mcp.json"


def _root() -> Path:
    return Path.home() / ".cursor"


def _owned(items: Iterator[Item]) -> Iterator[Item]:
    """claude.py's scan helpers tag every Item with claude.py's own id; retag as ours."""
    for item in items:
        item.provider = ID
        yield item


def _rules(dir: Path, scope: str) -> Iterator[Item]:
    """.mdc rule files: `description`/`globs`/`alwaysApply` frontmatter + prompt body."""
    if not dir.is_dir():
        return
    for f in sorted(dir.rglob("*.mdc")):
        meta, body, warns = scan_frontmatter(f)
        name = ":".join(f.relative_to(dir).with_suffix("").parts)
        extra = {k: meta[k] for k in ("globs", "alwaysApply") if k in meta}
        yield Item(Kind.RULES, name, ID, scope, str(f), _describe(meta, body), warnings=warns,
                   extra=extra)


class CursorProvider(StashProvider):
    id = ID

    def scan(self) -> Iterator[Item]:
        root = _root()
        yield from self._scan_root(root, "global")

        for proj in _projects(markers=(".cursor",), known=False):
            yield from self._scan_root(proj / ".cursor", f"project:{proj}")
        yield from self.disabled_items()

    def _scan_root(self, root: Path, scope: str) -> Iterator[Item]:
        yield from _rules(root / "rules", scope)
        yield from _owned(_markdown(root / "commands", Kind.COMMAND, scope))
        mj, warns = _read_json(root / MCP_FILE)
        yield from _owned(_mcp(mj.get("mcpServers"), root / MCP_FILE, ["mcpServers"], scope,
                               warnings=warns))

    def destination(self, kind: Kind, name: str, scope: str) -> dict:
        proj = None if scope == "global" else Path(scope.removeprefix("project:"))
        root = _root() if proj is None else proj / ".cursor"
        if kind is Kind.MCP:
            return {"file": str(root / MCP_FILE), "keys": ["mcpServers", name]}
        rel = name.replace(":", "/")
        sub = {Kind.RULES: f"rules/{rel}.mdc", Kind.COMMAND: f"commands/{rel}.md"}
        if kind not in sub:
            raise ValueError(f"Cursor has no {kind}s")
        return {"path": str(root / sub[kind])}

    # ------------------------------------------------------------ formats

    def agent_content(self, item: Item) -> dict:
        if item.kind is Kind.RULES:
            meta, body, _ = read_frontmatter(Path(item.path))
            return {"description": str(meta.get("description") or item.description),
                    "body": body.strip() + "\n",
                    "extra": {k: meta[k] for k in ("globs", "alwaysApply") if k in meta}}
        return md_agent_content(item)

    def render_agent(self, name: str, content: dict, base: Item | None) -> str:
        if "globs" in content["extra"] or "alwaysApply" in content["extra"]:
            # A rules file: keep the source rule's own globs/alwaysApply, revive as .mdc.
            meta = {"description": content["description"],
                    **{k: content["extra"][k] for k in ("globs", "alwaysApply") if k in content["extra"]}}
            fm = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, width=10**9)
            return f"---\n{fm}---\n\n{content['body']}"
        return md_render_agent(name, content, {})
