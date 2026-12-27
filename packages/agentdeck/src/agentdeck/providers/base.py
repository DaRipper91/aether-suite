from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from datetime import datetime
from pathlib import Path

from ..model import Item, Kind, data_dir, disabled_records, state_file
from ..plan import Plan

MCP_PORTABLE = ("command", "args", "env", "cwd", "url")


class StashProvider:
    """What every file-based AI tool shares: disable (move aside / drop the MCP entry and
    remember it), enable, delete (to trash), and listing the disabled items back.

    Subclasses set `id`, and implement `scan`, `destination`, and the format hooks
    `agent_content` / `render_agent` / `mcp_content` / `render_mcp`.
    """

    id = ""

    def scan(self) -> Iterable[Item]:
        """Every live item this tool knows about. Must not raise on malformed files."""
        raise NotImplementedError

    def destination(self, kind: Kind, name: str, scope: str) -> dict:
        """Where `name` would live in `scope`: {"path"} or {"file", "keys"}. ValueError if impossible."""
        raise NotImplementedError

    # Format hooks: the neutral form is {"description", "body", "extra"} for agents and a
    # dict of MCP_PORTABLE keys for MCP servers. `base` is the item being overwritten, if any,
    # so tool-specific settings on that side survive a sync.
    def agent_content(self, item: Item) -> dict:
        raise NotImplementedError

    def render_agent(self, name: str, content: dict, base: Item | None) -> str:
        raise NotImplementedError

    def mcp_content(self, item: Item) -> dict:
        cfg = item.extra.get("config") or {}
        return {k: cfg[k] for k in MCP_PORTABLE if k in cfg}

    def render_mcp(self, content: dict, base: Item | None) -> dict:
        return {**((base.extra.get("config") or {}) if base else {}), **content}

    # ------------------------------------------------------------ disabled registry

    def disabled_items(self) -> Iterator[Item]:
        for r in disabled_records()[0]:
            if r.get("provider") == self.id:
                yield Item(Kind(r["kind"]), r["name"], self.id, r["scope"], r.get("stash") or r["path"],
                           r.get("description", ""), enabled=False, extra={"record": r})

    def _record(self, item: Item, **extra) -> dict:
        return {"provider": self.id, "kind": str(item.kind), "name": item.name, "scope": item.scope,
                "path": item.path, "description": item.description, **extra}

    def _refuse(self, item: Item, plan: Plan, verb: str) -> bool:
        """Items this tool doesn't own (plugin parts, synced copies). Subclasses add their own."""
        if item.scope.startswith("plugin:"):
            plan.skipped.append(f"{item.name}: part of {item.scope[7:]}; {verb} the plugin instead")
            return True
        return False

    def plan_plugin(self, item: Item, plan: Plan, on: bool) -> None:
        plan.skipped.append(f"{item.name}: {self.id} plugins aren't managed by agentdeck")

    # ------------------------------------------------------------ planning

    def plan_disable(self, item: Item, plan: Plan) -> None:
        """Append the actions that take `item` out of use, reversibly."""
        if not item.enabled:
            plan.skipped.append(f"{item.name}: already disabled")
        elif self._refuse(item, plan, "disable"):
            pass
        elif item.kind is Kind.PLUGIN:
            self.plan_plugin(item, plan, False)
        elif item.kind is Kind.MCP:
            plan.json_set(item.path, item.extra["keys"], old=item.extra["config"])
            plan.json_set(state_file(), ["disabled", item.id],
                          new=self._record(item, config=item.extra["config"], keys=item.extra["keys"]))
        else:
            slug = re.sub(r"[^\w.-]+", "_", item.scope)
            stash = data_dir() / "disabled" / self.id / str(item.kind) / slug / Path(item.path).name
            plan.move(item.path, stash)
            plan.json_set(state_file(), ["disabled", item.id], new=self._record(item, stash=str(stash)))

    def plan_enable(self, item: Item, plan: Plan) -> None:
        """Append the actions that restore a disabled `item`."""
        if item.kind is Kind.PLUGIN:
            if item.enabled:
                plan.skipped.append(f"{item.name}: already enabled")
            else:
                self.plan_plugin(item, plan, True)
            return
        rec = item.extra.get("record")
        if item.enabled or rec is None:
            plan.skipped.append(f"{item.name}: already enabled")
            return
        if item.kind is Kind.MCP:
            plan.json_set(rec["path"], rec["keys"], new=rec["config"])
        else:
            plan.move(rec["stash"], rec["path"])
        plan.json_set(state_file(), ["disabled", item.id], old=rec)

    def plan_delete(self, item: Item, plan: Plan) -> None:
        """Append the actions that remove `item` (to trash, never unlinked)."""
        if self._refuse(item, plan, "remove"):
            return
        if item.kind is Kind.PLUGIN:
            plan.skipped.append(f"{item.name}: uninstall plugins with the tool's own plugin command")
            return
        rec = item.extra.get("record")
        if rec is not None:  # disabled: drop the registry entry, trash the stash
            plan.json_set(state_file(), ["disabled", item.id], old=rec)
            if item.kind is Kind.MCP:
                return  # the config lives on in the undo history and backups
        elif item.kind is Kind.MCP:
            plan.json_set(item.path, item.extra["keys"], old=item.extra["config"])
            return
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        plan.move(item.path, data_dir() / "trash" / stamp / str(item.kind) / Path(item.path).name)


Provider = StashProvider
