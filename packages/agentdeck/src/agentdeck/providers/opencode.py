"""OpenCode provider.

- config: ~/.config/opencode/opencode.jsonc (global), <project>/opencode.jsonc (project root —
  opencode's own convention: it walks up from cwd to the nearest git root looking for this file).
  A project's config is also read from <project>/.opencode/opencode.jsonc, since some setups nest
  it there instead. Both the .json and .jsonc extension are accepted at each location.
- agents: the "agent" block, one JSON object per named agent. Unlike Claude/agy/Codex, an agent
  here isn't its own file — it's a key in the same config file as everything else — so agentdeck
  can list/disable/delete these but can't copy a single one out as a standalone file.
- mcp: the "mcp" block: {"type": "local"|"remote", "command": [bin, *args], "environment", "cwd",
  "url", "headers", "enabled", ...}. Different enough from the shared MCP_PORTABLE shape (which
  splits command/args and calls the env map "env") that content needs translating both ways.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

from ..model import Item, Kind, state_file, strip_jsonc
from ..plan import Plan
from .base import StashProvider
from .claude import _projects

ID = "opencode"
CONFIG_NAMES = ("opencode.jsonc", "opencode.json")


def _find_config(*roots: Path) -> Path | None:
    """The first existing opencode.json(c) across `roots`, tried in order."""
    for root in roots:
        for name in CONFIG_NAMES:
            p = root / name
            if p.is_file():
                return p
    return None


def _drift_warnings(*roots: Path) -> list[str]:
    """Warn when the candidate locations for one config hold more than one real file.

    `_find_config` resolves CONFIG_NAMES across `roots` in order and takes the first hit,
    so any later file is invisible: its agents and MCP servers silently vanish from the
    deck, and agentdeck's own writes land in the file the user is not looking at. Nothing
    errors — the items just disappear. Two ways to reach this: both extensions in one
    directory, or a project holding both `<proj>/opencode.jsonc` and the nested
    `<proj>/.opencode/opencode.jsonc` that some setups use instead. A drop-in
    `opencode.jsonc` written by another tool (e.g. capdeck's transpiler) is the realistic
    way to hit the first.
    """
    found = [n for root in roots for n in CONFIG_NAMES if (root / n).is_file()]
    if len(found) < 2:
        return []
    where = " and ".join(sorted({str(root) for root in roots if any((root / n).is_file() for n in CONFIG_NAMES)}))
    return [f"{where}: {' and '.join(found)} both exist; using {found[0]}, "
            f"ignoring {' and '.join(found[1:])}"]


def _global_file() -> Path:
    return _find_config(Path.home() / ".config/opencode") or (Path.home() / ".config/opencode/opencode.jsonc")


def _project_file(proj: Path) -> Path:
    return _find_config(proj, proj / ".opencode") or (proj / "opencode.jsonc")


def _read_jsonc(path: Path) -> tuple[dict, list[str]]:
    try:
        data = json.loads(strip_jsonc(path.read_text()))
    except FileNotFoundError:
        return {}, []
    except (OSError, ValueError) as e:
        return {}, [f"unreadable {path.name}: {e}"]
    return (data, []) if isinstance(data, dict) else ({}, [f"{path.name} is not an object"])


def _agents(cfg: dict, file: Path, scope: str, warnings: list[str]) -> Iterator[Item]:
    agents = cfg.get("agent")
    if not isinstance(agents, dict):
        return
    for name, spec in agents.items():
        spec_dict = spec if isinstance(spec, dict) else {}
        warns = [*warnings, *([f"{name}: missing 'description'"] if not spec_dict.get("description") else [])]
        yield Item(Kind.AGENT, name, ID, scope, str(file), str(spec_dict.get("description", "")),
                   warnings=warns, extra={"config": spec, "keys": ["agent", name]})


def _mcp(cfg: dict, file: Path, scope: str, warnings: list[str]) -> Iterator[Item]:
    mcp_block = cfg.get("mcp")
    if not isinstance(mcp_block, dict):
        return
    has_servers = isinstance(mcp_block.get("servers"), dict)
    servers = mcp_block["servers"] if has_servers else mcp_block
    base_keys = ["mcp", "servers"] if has_servers else ["mcp"]
    for name, spec in servers.items():
        spec_dict = spec if isinstance(spec, dict) else {}
        cmd = spec_dict.get("command")
        target = " ".join(cmd) if isinstance(cmd, list) else spec_dict.get("url") or "?"
        is_enabled = spec.get("enabled") is not False and not spec.get("disabled", False)
        yield Item(Kind.MCP, name, ID, scope, str(file), f"{spec_dict.get('type', 'local')}: {target}",
                   enabled=is_enabled, warnings=list(warnings),
                   extra={"config": spec, "keys": [*base_keys, name]})


class OpencodeProvider(StashProvider):
    id = ID

    def scan(self) -> Iterator[Item]:
        groot = Path.home() / ".config/opencode"
        gfile = _global_file()
        cfg, warns = _read_jsonc(gfile)
        warns += _drift_warnings(groot)
        yield from _agents(cfg, gfile, "global", warns)
        yield from _mcp(cfg, gfile, "global", warns)

        for proj in _projects(markers=(".opencode", "opencode.json", "opencode.jsonc"), known=False):
            scope = f"project:{proj}"
            pfile = _project_file(proj)
            cfg, warns = _read_jsonc(pfile)
            warns += _drift_warnings(proj, proj / ".opencode")
            yield from _agents(cfg, pfile, scope, warns)
            yield from _mcp(cfg, pfile, scope, warns)
        yield from self.disabled_items()

    def destination(self, kind: Kind, name: str, scope: str) -> dict:
        if kind is Kind.AGENT:
            raise ValueError("opencode agents live inline in opencode.jsonc alongside other config; "
                              "edit the file by hand instead of copying")
        if kind is not Kind.MCP:
            raise ValueError(f"opencode has no {kind}s")
        proj = None if scope == "global" else Path(scope.removeprefix("project:"))
        file = _global_file() if proj is None else _project_file(proj)
        cfg, _ = _read_jsonc(file)
        mcp_block = cfg.get("mcp")
        keys = ["mcp", "servers", name] if isinstance(mcp_block, dict) and "servers" in mcp_block else ["mcp", name]
        return {"file": str(file), "keys": keys}

    # ------------------------------------------------------------ formats

    def agent_content(self, item: Item) -> dict:
        # Reachable when an opencode agent is copied OUT to another tool (destination() only
        # blocks copying IN); same reason as destination()'s refusal, so fail with the same message.
        raise NotImplementedError("opencode agents live inline in opencode.jsonc alongside other config; "
                                   "copy the file by hand instead of via agentdeck")

    def mcp_content(self, item: Item) -> dict:
        cfg = item.extra.get("config") or {}
        out = {}
        cmd = cfg.get("command")
        if isinstance(cmd, list) and cmd:
            out["command"], out["args"] = cmd[0], cmd[1:]
        if "cwd" in cfg:
            out["cwd"] = cfg["cwd"]
        if "environment" in cfg:
            out["env"] = cfg["environment"]
        if "url" in cfg:
            out["url"] = cfg["url"]
        return out

    def render_mcp(self, content: dict, base: Item | None) -> dict:
        cfg = dict((base.extra.get("config") or {}) if base else {})
        if "url" in content and "command" not in content:
            cfg["type"] = "remote"
            cfg["url"] = content["url"]
            cfg.pop("command", None)
            cfg.pop("environment", None)
            cfg.pop("cwd", None)
        else:
            cfg["type"] = "local"
            cfg["command"] = [content["command"], *content.get("args", [])]
            cfg.pop("url", None)
            if "env" in content:
                cfg["environment"] = content["env"]
            if "cwd" in content:
                cfg["cwd"] = content["cwd"]
        cfg.setdefault("enabled", True)
        return cfg

    # ------------------------------------------------------------ planning
    # Custom agents share one file with everything else, so (unlike the base class's default,
    # which moves a whole file per item) disabling/deleting one must edit just its "agent" key —
    # the same way the base class already treats Kind.MCP.

    def plan_disable(self, item: Item, plan: Plan) -> None:
        if item.kind is not Kind.AGENT:
            super().plan_disable(item, plan)
            return
        if not item.enabled:
            plan.skipped.append(f"{item.name}: already disabled")
        elif not self._refuse(item, plan, "disable"):
            plan.json_set(item.path, item.extra["keys"], old=item.extra["config"])
            plan.json_set(state_file(), ["disabled", item.id],
                          new=self._record(item, config=item.extra["config"], keys=item.extra["keys"]))

    def plan_enable(self, item: Item, plan: Plan) -> None:
        if item.kind is not Kind.AGENT:
            super().plan_enable(item, plan)
            return
        rec = item.extra.get("record")
        if item.enabled or rec is None:
            plan.skipped.append(f"{item.name}: already enabled")
            return
        plan.json_set(rec["path"], rec["keys"], new=rec["config"])
        plan.json_set(state_file(), ["disabled", item.id], old=rec)

    def plan_delete(self, item: Item, plan: Plan) -> None:
        if item.kind is not Kind.AGENT:
            super().plan_delete(item, plan)
            return
        if self._refuse(item, plan, "remove"):
            return
        rec = item.extra.get("record")
        if rec is not None:
            plan.json_set(state_file(), ["disabled", item.id], old=rec)
            return  # the config lives on in the undo history and backups
        plan.json_set(item.path, item.extra["keys"], old=item.extra["config"])
