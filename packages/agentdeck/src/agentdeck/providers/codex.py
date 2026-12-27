"""Codex provider (~/.codex).

- skills:  ~/.codex/skills/<n>/SKILL.md, same format as Claude's
- agents:  ~/.codex/agents/<n>.toml with name (snake_case), description, developer_instructions
           (the prompt), model, model_reasoning_effort
- MCP:     ~/.codex/config.toml [mcp_servers.<n>] with command/args/env/cwd or url
- commands: Codex has none

Global scope only. Codex has no per-project skills/agents folder to scan, and its plugins
(~/.codex/plugins) aren't listed yet.
"""

from __future__ import annotations

import tomllib
from collections.abc import Iterator
from pathlib import Path

import tomlkit

from ..model import Item, Kind
from .base import StashProvider
from .claude import _mcp, _skills

ID = "codex"


def _root() -> Path:
    return Path.home() / ".codex"


def _agents(root: Path) -> Iterator[Item]:
    if not root.is_dir():
        return
    for f in sorted(root.glob("*.toml")):
        try:
            data = tomllib.loads(f.read_text())
            warns = [f"missing '{k}'" for k in ("description", "developer_instructions") if not data.get(k)]
        except (OSError, tomllib.TOMLDecodeError) as e:
            data, warns = {}, [f"bad TOML: {e}"]
        extra = {k: data[k] for k in ("model", "model_reasoning_effort") if k in data}
        yield Item(Kind.AGENT, f.stem, ID, "global", str(f), " ".join(str(data.get("description", "")).split()),
                   warnings=warns, extra=extra)


class CodexProvider(StashProvider):
    id = ID

    def scan(self) -> Iterator[Item]:
        root = _root()
        for item in _skills(root / "skills", "global"):
            item.provider = ID
            yield item
        yield from _agents(root / "agents")
        cfg_file = root / "config.toml"
        try:
            cfg, warns = tomllib.loads(cfg_file.read_text()), []
        except FileNotFoundError:
            cfg, warns = {}, []
        except (OSError, tomllib.TOMLDecodeError) as e:
            cfg, warns = {}, [f"bad config.toml: {e}"]
        for item in _mcp(cfg.get("mcp_servers"), cfg_file, ["mcp_servers"], "global", warnings=warns):
            item.provider = ID
            yield item
        yield from self.disabled_items()

    def destination(self, kind: Kind, name: str, scope: str) -> dict:
        if scope != "global":
            raise ValueError("Codex has no per-project skills or agents; use --to codex (global)")
        root = _root()
        if kind is Kind.SKILL:
            return {"path": str(root / "skills" / name)}
        if kind is Kind.AGENT:
            return {"path": str(root / "agents" / f"{name}.toml")}
        if kind is Kind.MCP:
            return {"file": str(root / "config.toml"), "keys": ["mcp_servers", name]}
        raise ValueError(f"Codex has no {kind}s")

    def agent_content(self, item: Item) -> dict:
        data = tomllib.loads(Path(item.path).read_text())
        return {"description": str(data.get("description", "")),
                "body": str(data.get("developer_instructions", "")).strip() + "\n",
                "extra": {k: v for k, v in data.items() if k not in ("name", "description", "developer_instructions")}}

    def render_agent(self, name: str, content: dict, base: Item | None) -> str:
        # Keep Codex-only settings (model, reasoning effort…) of the agent being overwritten.
        doc = tomlkit.parse(Path(base.path).read_text()) if base and base.provider == ID else tomlkit.document()
        doc["name"] = name.replace("-", "_")  # Codex agent names are snake_case
        doc["description"] = content["description"]
        doc["developer_instructions"] = tomlkit.string("\n" + content["body"], multiline=True)
        return tomlkit.dumps(doc)
