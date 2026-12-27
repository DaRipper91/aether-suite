"""Antigravity CLI (`agy`) provider. It lives under ~/.gemini but isn't Gemini CLI's layout.

- skills:  ~/.gemini/config/skills/<n>/SKILL.md (global), <project>/.agents/skills/<n> (workspace)
- agents:  ~/.gemini/agents/<n>.agent.md, YAML frontmatter + prompt (agy ignores files without frontmatter)
- MCP:     ~/.gemini/config/mcp_config.json {"mcpServers": {n: {command,args,env} | {serverUrl}}}
- plugins: ~/.gemini/antigravity-cli/plugins/<dir>/ (plugin.json, skills/, mcp_config.json);
           on/off in ~/.gemini/config/config.json plugins.<dir>.enabled, else plugin.json "disabled"
- commands: none (agy migrated workflows into skills)

Gemini CLI's own folders (~/.gemini/skills, settings.json, extensions/) aren't read by agy
and aren't listed.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from ..model import Item, Kind
from ..plan import Plan
from .base import StashProvider
from .claude import _describe, _mcp, _projects, _read_json, _skills, md_agent_content, md_render_agent, read_frontmatter

ID = "agy"


def _gem() -> Path:
    return Path.home() / ".gemini"


def _agents(root: Path) -> Iterator[Item]:
    if not root.is_dir():
        return
    for f in sorted(root.glob("*.agent.md")):
        meta, _, warns = read_frontmatter(f)
        if not meta and not warns:
            warns.append("no YAML frontmatter: agy ignores this agent")
        else:
            warns += [f"frontmatter missing '{k}'" for k in ("name", "description") if meta and not meta.get(k)]
        yield Item(Kind.AGENT, f.name.removesuffix(".agent.md"), ID, "global", str(f), _describe(meta),
                   warnings=warns, extra={"link": str(f.resolve())} if f.is_symlink() else {})


def _plugins() -> Iterator[Item]:
    root = _gem() / "antigravity-cli/plugins"
    if not root.is_dir():
        return
    switches = _read_json(_gem() / "config/config.json")[0].get("plugins") or {}
    for d in sorted(p for p in root.iterdir() if (p / "plugin.json").exists()):
        manifest, warns = _read_json(d / "plugin.json")
        entry = switches.get(d.name)
        enabled = entry.get("enabled") is not False if isinstance(entry, dict) else not manifest.get("disabled")
        yield Item(Kind.PLUGIN, d.name, ID, "global", str(d), _describe(manifest), enabled=enabled, warnings=warns)
        scope = f"plugin:{d.name}"
        children = [*_skills(d / "skills", scope, readonly=True),
                    *_mcp(_read_json(d / "mcp_config.json")[0].get("mcpServers"), d / "mcp_config.json",
                          ["mcpServers"], scope, readonly=True)]
        for c in children:
            c.provider, c.enabled = ID, enabled
            yield c


class AgyProvider(StashProvider):
    id = ID

    def scan(self) -> Iterator[Item]:
        cfg = _gem() / "config"
        for item in _skills(cfg / "skills", "global"):
            item.provider = ID
            yield item
        yield from _agents(_gem() / "agents")
        mj, warns = _read_json(cfg / "mcp_config.json")
        for item in _mcp(mj.get("mcpServers"), cfg / "mcp_config.json", ["mcpServers"], "global", warnings=warns):
            item.provider = ID
            yield item
        for proj in _projects(markers=(".agents",), known=False):
            for item in _skills(proj / ".agents/skills", f"project:{proj}"):
                item.provider = ID
                yield item
        yield from _plugins()
        yield from self.disabled_items()

    def destination(self, kind: Kind, name: str, scope: str) -> dict:
        proj = None if scope == "global" else Path(scope.removeprefix("project:"))
        if kind is Kind.SKILL:
            root = _gem() / "config" if proj is None else proj / ".agents"
            return {"path": str(root / "skills" / name)}
        if proj is not None:
            raise ValueError(f"agy only has per-project skills, not {kind}s; use --to agy (global)")
        if kind is Kind.AGENT:
            return {"path": str(_gem() / "agents" / f"{name}.agent.md")}
        if kind is Kind.MCP:
            return {"file": str(_gem() / "config/mcp_config.json"), "keys": ["mcpServers", name]}
        raise ValueError(f"agy has no {kind}s")

    def agent_content(self, item: Item) -> dict:
        return md_agent_content(item)

    def render_agent(self, name: str, content: dict, base: Item | None) -> str:
        return md_render_agent(name, content, md_agent_content(base)["extra"] if base and base.provider == ID else {})

    def mcp_content(self, item: Item) -> dict:
        out = super().mcp_content(item)
        if url := (item.extra.get("config") or {}).get("serverUrl"):
            out["url"] = url
        return out

    def render_mcp(self, content: dict, base: Item | None) -> dict:
        content = dict(content)
        if "url" in content:
            content["serverUrl"] = content.pop("url")  # agy's name for a remote server
        return super().render_mcp(content, base)

    def plan_plugin(self, item: Item, plan: Plan, on: bool) -> None:
        cfg = _gem() / "config/config.json"
        entry = (_read_json(cfg)[0].get("plugins") or {}).get(item.name)
        cur = entry.get("enabled") if isinstance(entry, dict) else None
        keys = ["plugins", item.name, "enabled"]
        plan.json_set(cfg, keys, new=on, **({"old": cur} if cur is not None else {}))
