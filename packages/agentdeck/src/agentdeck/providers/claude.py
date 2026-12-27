"""Claude Code provider.

Scans ~/.claude, ~/.claude.json, ~/.mcp.json, installed plugins, and every project
under the configured project roots. Scanning never raises on malformed input: the
item is still listed, with the problem in `Item.warnings`.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from pathlib import Path

import yaml

from .. import catalog
from ..model import Item, Kind, project_roots
from ..plan import Plan
from .base import StashProvider

ID = "claude"
SKIP_DIRS = {"node_modules", "venv", ".venv", "__pycache__", "target", "build", "dist", "site-packages"}


# libyaml's parser where PyYAML was built with it: the same results, several times faster.
YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def _home() -> Path:
    return Path.home()


def read_frontmatter(path: Path) -> tuple[dict, str, list[str]]:
    try:
        text = path.read_text(errors="replace").lstrip("\ufeff").replace("\r\n", "\n")
    except OSError as e:
        return {}, "", [f"unreadable: {e.strerror}"]
    if not text.startswith("---"):
        return {}, text, []
    end = text.find("\n---", 3)
    if end == -1:
        return {}, text, ["frontmatter is never closed"]
    body = text[end + 4 :].lstrip("-\n")
    try:
        meta = yaml.load(text[3:end], Loader=YAML_LOADER)
    except yaml.YAMLError as e:
        return {}, body, [f"bad frontmatter: {str(e).splitlines()[0]}"]
    if meta is None:
        meta = {}
    if not isinstance(meta, dict):
        return {}, body, ["frontmatter is not a key/value mapping"]
    return meta, body, []


def scan_frontmatter(path: Path) -> tuple[dict, str, list[str]]:
    """read_frontmatter for listing: the body is only its first line, and unchanged files come from the catalog."""
    return catalog.lookup(path, read_frontmatter)


def _describe(meta: dict, body: str = "") -> str:
    desc = meta.get("description")
    if not desc and body:  # commands often skip frontmatter
        desc = next((ln.strip("# ") for ln in body.splitlines() if ln.strip()), "")
    return re.sub(r"\s+", " ", str(desc or "")).strip()


def _read_json(path: Path) -> tuple[dict, list[str]]:
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return {}, []
    except (OSError, ValueError) as e:
        return {}, [f"unreadable {path.name}: {e}"]
    return (data, []) if isinstance(data, dict) else ({}, [f"{path.name} is not an object"])


# ---------------------------------------------------------------- components


def _skills(root: Path, scope: str, readonly: bool = False) -> Iterator[Item]:
    if not root.is_dir():
        return
    for d in sorted(root.iterdir()):
        if d.name.startswith("."):
            continue
        if d.name == "synced" and scope == "global" and not (d / "SKILL.md").exists():
            # claude.ai-synced skills: skills/synced/<bucket>/<name>/SKILL.md
            for bucket in sorted(p for p in d.iterdir() if p.is_dir()):
                yield from _skills(bucket, "synced", readonly=True)
            continue
        if d.is_symlink() and not d.exists():
            yield Item(Kind.SKILL, d.name, ID, scope, str(d), readonly=readonly,
                       warnings=[f"dangling symlink → {os.readlink(d)}"])
            continue
        if not d.is_dir():
            continue
        md = d / "SKILL.md"
        meta, _, warns = scan_frontmatter(md) if md.exists() else ({}, "", ["no SKILL.md"])
        declared = meta.get("name")
        if declared and str(declared) != d.name:
            warns.append(f"frontmatter name '{declared}' differs from folder name")
        extra = {"link": str(d.resolve())} if d.is_symlink() else {}
        yield Item(Kind.SKILL, d.name, ID, scope, str(d), _describe(meta),
                   readonly=readonly, warnings=warns, extra=extra)


def _markdown(root: Path, kind: Kind, scope: str, readonly: bool = False) -> Iterator[Item]:
    """Agents and commands: one .md file each. Nested command dirs become `dir:name`."""
    if not root.is_dir():
        return
    for f in sorted(root.rglob("*.md")):
        meta, body, warns = scan_frontmatter(f)
        name = ":".join(f.relative_to(root).with_suffix("").parts)
        if kind is Kind.AGENT:
            body = ""  # an agent's body is its prompt, not a description
            warns += [f"frontmatter missing '{k}'" for k in ("name", "description") if not meta.get(k)]
        yield Item(kind, name, ID, scope, str(f), _describe(meta, body), readonly=readonly, warnings=warns,
                   extra={"link": str(f.resolve())} if f.is_symlink() else {})


def _mcp(servers: object, file: Path, keys: list[str], scope: str, readonly: bool = False,
         warnings: list[str] | None = None) -> Iterator[Item]:
    if not isinstance(servers, dict):
        return
    for name, cfg in servers.items():
        cfg_dict = cfg if isinstance(cfg, dict) else {}
        target = cfg_dict.get("command") or cfg_dict.get("url") or cfg_dict.get("httpUrl") or "?"
        desc = cfg_dict.get("description") or f"{cfg_dict.get('type', 'stdio')}: {target}"
        yield Item(Kind.MCP, name, ID, scope, str(file), str(desc), readonly=readonly,
                   warnings=list(warnings or []), extra={"config": cfg, "keys": [*keys, name]})


def _claude_json() -> dict:
    return _read_json(_home() / ".claude.json")[0]


def _projects(markers: tuple[str, ...] = (".claude", ".mcp.json"), known: bool = True) -> list[Path]:
    """Project dirs under the project roots containing any of `markers` (plus Claude's known projects)."""
    home = _home()
    found = {Path(p) for p in _claude_json().get("projects", {}) if Path(p).is_dir()} if known else set()
    for root in project_roots():
        if not root.is_dir():
            continue
        base = len(root.parts)
        for dirpath, dirnames, filenames in os.walk(root):
            here = Path(dirpath)
            if any(m in dirnames or m in filenames for m in markers):
                found.add(here)
            dirnames[:] = [] if len(here.parts) - base >= 2 else [
                d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS]
    found.discard(home)  # home is scanned as a project separately
    return sorted(found)


def _plugins(settings: dict) -> Iterator[Item]:
    installed, _ = _read_json(_home() / ".claude/plugins/installed_plugins.json")
    enabled_map = settings.get("enabledPlugins") or {}
    for key, installs in (installed.get("plugins") or {}).items():
        for inst in installs if isinstance(installs, list) else []:
            path = Path(inst.get("installPath", ""))
            manifest, warns = _read_json(path / ".claude-plugin/plugin.json")
            if not path.is_dir():
                warns.append("install path is missing")
            enabled = enabled_map.get(key, True) is not False
            scope = "global" if inst.get("scope", "user") == "user" else f"project:{inst.get('projectPath', '?')}"
            yield Item(Kind.PLUGIN, key, ID, scope, str(path), _describe(manifest), enabled=enabled,
                       readonly=False, warnings=warns, extra={"version": inst.get("version")})
            pscope = f"plugin:{key}"
            # ponytail: default component dirs only; plugin.json custom "skills"/"agents" paths not read yet
            children = [
                *_skills(path / "skills", pscope, readonly=True),
                *_markdown(path / "agents", Kind.AGENT, pscope, readonly=True),
                *_markdown(path / "commands", Kind.COMMAND, pscope, readonly=True),
            ]
            mcp = manifest.get("mcpServers")
            mcp_file = path / ".claude-plugin/plugin.json"
            if not isinstance(mcp, dict):
                mcp_file = path / ".mcp.json"
                mcp = _read_json(mcp_file)[0].get("mcpServers")
            children += _mcp(mcp, mcp_file, ["mcpServers"], pscope, readonly=True)
            for c in children:
                c.enabled = enabled
                yield c


def md_agent_content(item: Item) -> dict:
    """Neutral form of a markdown agent (YAML frontmatter + prompt body): Claude and agy share it."""
    meta, body, _ = read_frontmatter(Path(item.path))
    return {"description": str(meta.get("description") or item.description), "body": body.strip() + "\n",
            "extra": {k: v for k, v in meta.items() if k not in ("name", "description")}}


def md_render_agent(name: str, content: dict, keep: dict) -> str:
    meta = {"name": name, "description": content["description"], **keep}
    fm = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, width=10**9)
    return f"---\n{fm}---\n\n{content['body']}"


# ---------------------------------------------------------------- provider


class ClaudeProvider(StashProvider):
    id = ID

    def scan(self) -> Iterator[Item]:
        home = _home()
        cdir = home / ".claude"
        settings, swarn = _read_json(cdir / "settings.json")
        yield from _skills(cdir / "skills", "global")
        yield from _markdown(cdir / "agents", Kind.AGENT, "global")
        yield from _markdown(cdir / "commands", Kind.COMMAND, "global")

        cj = _claude_json()
        yield from _mcp(cj.get("mcpServers"), home / ".claude.json", ["mcpServers"], "global")
        for p, proj in (cj.get("projects") or {}).items():
            if isinstance(proj, dict):
                yield from _mcp(proj.get("mcpServers"), home / ".claude.json",
                                ["projects", p, "mcpServers"], f"project:{p}")

        for proj in [home, *_projects()]:
            scope = f"project:{proj}"
            if proj != home:
                pc = proj / ".claude"
                yield from _skills(pc / "skills", scope)
                yield from _markdown(pc / "agents", Kind.AGENT, scope)
                yield from _markdown(pc / "commands", Kind.COMMAND, scope)
            mj, warns = _read_json(proj / ".mcp.json")
            yield from _mcp(mj.get("mcpServers"), proj / ".mcp.json", ["mcpServers"], scope,
                            warnings=warns)

        for item in _plugins(settings):
            item.warnings += swarn if item.kind is Kind.PLUGIN else []
            yield item
        yield from self.disabled_items()

    def destination(self, kind: Kind, name: str, scope: str) -> dict:
        home = _home()
        proj = None if scope == "global" else Path(scope.removeprefix("project:"))
        if kind is Kind.MCP:
            return {"file": str(home / ".claude.json" if proj is None else proj / ".mcp.json"),
                    "keys": ["mcpServers", name]}
        if proj == home:
            raise ValueError("your home folder's .claude is the global scope; use --to global")
        root = home / ".claude" if proj is None else proj / ".claude"
        rel = name.replace(":", "/")
        sub = {Kind.SKILL: f"skills/{rel}", Kind.AGENT: f"agents/{rel}.md", Kind.COMMAND: f"commands/{rel}.md"}
        if kind not in sub:
            raise ValueError(f"{kind}s can't be copied between scopes")
        return {"path": str(root / sub[kind])}

    # ------------------------------------------------------------ formats

    def agent_content(self, item: Item) -> dict:
        return md_agent_content(item)

    def render_agent(self, name: str, content: dict, base: Item | None) -> str:
        # Keep Claude-only frontmatter (tools, model, color…) of the agent being overwritten;
        # the other tool's extras (e.g. a Codex model id) don't carry over.
        return md_render_agent(name, content, md_agent_content(base)["extra"] if base and base.provider == ID else {})

    def mcp_content(self, item: Item) -> dict:
        cfg = item.extra.get("config") or {}
        out = super().mcp_content(item)
        if "url" not in out and cfg.get("httpUrl"):
            out["url"] = cfg["httpUrl"]
        return out

    def render_mcp(self, content: dict, base: Item | None) -> dict:
        cfg = super().render_mcp(content, base)
        if "url" in content and "command" not in content:
            cfg.setdefault("type", "http")
        return cfg

    # ------------------------------------------------------------ planning

    def _refuse(self, item: Item, plan: Plan, verb: str) -> bool:
        if item.scope == "synced":
            plan.skipped.append(f"{item.name}: synced from claude.ai; manage it there")
            return True
        return super()._refuse(item, plan, verb)

    def plan_plugin(self, item: Item, plan: Plan, on: bool) -> None:
        settings = _home() / ".claude/settings.json"
        cur = (_read_json(settings)[0].get("enabledPlugins") or {})
        if item.name in cur:
            plan.json_set(settings, ["enabledPlugins", item.name], old=cur[item.name], new=on)
        else:
            plan.json_set(settings, ["enabledPlugins", item.name], new=on)
