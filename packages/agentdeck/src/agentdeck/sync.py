"""Copy/move items between scopes and keep tracked copies in sync.

A tracked copy has a record in state.json under "sync", keyed by the copy's id:
  {"source": id, "source_path", "kind", "name", "target_scope", "target_path" | "target_file"+"target_keys",
   "source_hash", "target_hash", "at"}
Comparing today's hashes with the recorded ones gives the copy's state.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import tomllib
from datetime import datetime
from pathlib import Path

from . import health
from .model import Item, Kind, data_dir, load_state, mask_secrets, short, state_file
from .plan import Plan
from .providers import CANONICAL_PROVIDERS, PROVIDERS, resolve_provider

STATES = {  # state: (symbol, meaning)
    "ok": ("✓", "in sync"),
    "changed": ("↑", "source changed; push to update the copy"),
    "edited": ("✎", "copy was edited; pull, detach, or push --force"),
    "conflict": ("≠", "both changed; pick a side or detach"),
    "orphaned": ("∅", "source is gone; detach to keep the copy"),
    "missing": ("?", "copy is gone; detach to forget it"),
}
ATTENTION = {"changed", "edited", "conflict", "orphaned", "missing"}
COPYABLE = (Kind.SKILL, Kind.AGENT, Kind.COMMAND, Kind.MCP, Kind.RULES)


def content_hash(item: Item) -> str | None:
    if item.kind is Kind.MCP:
        cfg = item.extra.get("config")
        return None if cfg is None else hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()
    return path_hash(Path(item.path))


def path_hash(p: Path) -> str | None:
    if not p.exists():
        return None
    h = hashlib.sha256()
    files = [p] if p.is_file() else sorted(f for f in p.rglob("*") if f.is_file())
    for f in files:
        h.update(str(f.relative_to(p) if f != p else "").encode() + b"\0")
        try:
            h.update(f.read_bytes())
        except OSError:
            h.update(b"<unreadable>")
    return h.hexdigest()


def records() -> dict:
    return load_state().get("sync") or {}


def annotate(items: list[Item]) -> None:
    """Set extra["sync"] (state) on tracked copies and extra["copies"] (ids) on their sources."""
    by_id = {i.id: i for i in items}
    for tid, rec in records().items():
        src, tgt = by_id.get(rec["source"]), by_id.get(tid)
        if src:
            src.extra.setdefault("copies", []).append(tid)
        if not tgt:
            continue
        tgt.extra["sync_source"] = rec["source"]
        if not src:
            tgt.extra["sync"] = "orphaned"
            continue
        s_changed = content_hash(src) != rec["source_hash"]
        t_changed = content_hash(tgt) != rec["target_hash"]
        tgt.extra["sync"] = ("conflict" if s_changed and t_changed else "changed" if s_changed
                             else "edited" if t_changed else "ok")


def status(items: list[Item]) -> list[tuple[str, dict, str]]:
    """(copy id, record, state) for every record, including copies that no longer exist."""
    by_id = {i.id: i for i in items}
    return [(tid, rec, by_id[tid].extra.get("sync", "ok") if tid in by_id else "missing")
            for tid, rec in records().items()]


def parse_scope(text: str) -> str:
    """`global`, `project:~/x`, a bare path, or any of those after a tool prefix
    (`codex`, `codex:global`, `claude:~/x`) → canonical destination string."""
    head, _, rest = text.partition(":")
    head_resolved = resolve_provider(head)
    if head_resolved in PROVIDERS:
        return f"{head_resolved}:{parse_scope(rest or 'global')}"
    if text == "global":
        return text
    raw = text.removeprefix("project:")
    path = Path(os.path.abspath(Path(raw).expanduser()))
    if not path.is_dir():
        raise ValueError(f"not a directory: {raw}")
    return f"project:{path}"


def split_target(dest: str, default_provider: str) -> tuple[str, str]:
    head, _, rest = dest.partition(":")
    head_resolved = resolve_provider(head)
    return (head_resolved, rest or "global") if head_resolved in PROVIDERS else (default_provider, dest)


def target_label(rec: dict) -> str:
    """Where a tracked copy lives, for display: `~/Projects/x`, `global`, or `codex`."""
    where = short(rec["target_scope"].removeprefix("project:"))
    prov = rec.get("target_provider", rec["source"].split(":", 1)[0])
    return where if prov == "claude" else prov if where == "global" else f"{prov}:{where}"


def _loc(item: Item) -> dict:
    return ({"file": item.path, "keys": item.extra["keys"]} if item.kind is Kind.MCP else {"path": item.path})


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-%f")


def _cfg_hash(cfg: dict) -> str:
    return hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()


def _text_hash(text: str) -> str:
    return hashlib.sha256(b"\0" + text.encode()).hexdigest()  # same as path_hash() of a file


def _put(p: Plan, frm: Item, to_provider: str, dst: dict, base: Item | None) -> str | None:
    """Append actions that put `frm`'s content at `dst` in `to_provider`'s format, replacing `base`
    (the item already there, backed up first). Returns the hash the written copy will have."""
    same = frm.provider == to_provider
    src, out = PROVIDERS[frm.provider], PROVIDERS[to_provider]
    if frm.kind is Kind.MCP:
        cfg = frm.extra.get("config") if same else out.render_mcp(src.mcp_content(frm), base)
        old = base.extra.get("config") if base is not None else _mcp_at(dst)
        p.json_set(dst["file"], dst["keys"], old=old, new=cfg)
        return _cfg_hash(cfg)
    if os.path.lexists(dst["path"]):
        _backup(p, dst["path"])
    if same or frm.kind is not Kind.AGENT:  # skills and commands have one format everywhere
        p.copy(frm.path, dst["path"])
        return content_hash(frm)
    text = out.render_agent(frm.name, src.agent_content(frm), base)
    p.write(dst["path"], text)
    return _text_hash(text)


def _backup(p: Plan, path: str) -> None:
    p.move(path, data_dir() / "backups" / f"{_stamp()}-{len(p.actions)}" / Path(path).name)


def _mcp_at(dst: dict):
    """The value currently at an MCP destination, or ... when absent (json_set's "absent")."""
    path = Path(dst["file"])
    try:
        text = path.read_text()
        data = tomllib.loads(text) if path.suffix == ".toml" else json.loads(text)
    except (OSError, ValueError):
        return ...
    node = data
    for k in dst["keys"]:
        if not isinstance(node, dict) or k not in node:
            return ...
        node = node[k]
    return node


def plan_copy(items: list[Item], targets: list[Item], scope: str, move: bool = False,
              force: bool = False) -> Plan:
    """Copy (tracked) or move `targets` to `scope`, which may name another tool (`codex:global`)."""
    verb, past = ("move", "moved") if move else ("copy", "copied")
    p = Plan(summary=f"{verb} {len(targets)} item(s) to {short(scope.removeprefix('project:'))}")
    by_id = {i.id: i for i in items}
    recs = records()
    for item in targets:
        to_prov, to_scope = split_target(scope, item.provider)
        why = None
        if item.kind not in COPYABLE:
            why = f"{item.kind}s can't be {past} between scopes"
        elif to_prov == item.provider and item.scope == to_scope:
            why = "already in that scope"
        elif not item.enabled:
            why = "disabled; enable it first"
        elif move and item.provider == "device":
            # Before the between-tools rule below, which would also refuse this but for the
            # wrong reason -- the item has no tool at all, not merely a different one.
            why = "found by the device scan, not owned by agentdeck; copy it instead"
        elif move and to_prov != item.provider:
            why = "moving between tools isn't supported; copy it instead"
        elif move and item.readonly:
            why = "read-only here (plugin or claude.ai); copy it instead"
        elif to_prov == "device":
            # `--to global` means "this item's own tool's global scope", and the device scan
            # owns no directories. Picking one for the user would silently install an orphan
            # into a tool they didn't name, so name the tool instead.
            why = ("it is not in any tool yet; adopt it with --to "
                   + ", ".join(d for d in CANONICAL_PROVIDERS if d != "device"))
        elif move and (item.id in recs or item.extra.get("copies")):
            why = "part of a tracked copy; detach it first"
        elif len(targets) > 1 and (bad := health.suspicious(item)):
            why = f"{bad}; {verb} it on its own to confirm"
        if why:
            p.skipped.append(f"{item.name}: {why}")
            continue
        try:
            dst = PROVIDERS[to_prov].destination(item.kind, item.name, to_scope)
        except ValueError as e:
            p.skipped.append(f"{item.name}: {e}")
            continue
        tid = f"{to_prov}:{item.kind}:{to_scope}:{item.name}"
        existing = by_id.get(tid)
        exists = existing is not None or ("path" in dst and os.path.lexists(dst["path"]))
        if existing is not None and not existing.enabled:
            p.skipped.append(f"{item.name}: a disabled copy exists there; enable or delete it first")
            continue
        if exists and not force:
            p.skipped.append(f"{item.name}: already exists there (--force replaces it, with a backup)")
            continue

        if move:
            if item.kind is Kind.MCP:
                p.json_set(item.path, item.extra["keys"], old=item.extra.get("config"))
                _put(p, item, to_prov, dst, existing)
            else:
                if exists:
                    _backup(p, dst["path"])
                p.move(item.path, dst["path"])
            continue

        th = _put(p, item, to_prov, dst, existing)
        rec = {"source": item.id, "source_path": item.path, "kind": str(item.kind), "name": item.name,
               "target_provider": to_prov, "target_scope": to_scope,
               **{f"target_{k}": v for k, v in dst.items()},
               "source_hash": content_hash(item), "target_hash": th, "at": _stamp()}
        kw = {"old": recs[tid]} if tid in recs else {}
        p.json_set(state_file(), ["sync", tid], new=rec, **kw)
    return p


def plan_track(source: Item, copies: list[Item]) -> Plan:
    """Link copies that already exist to `source` without changing any file. The recorded
    state is "copy == source", so an identical copy shows ✓ and a diverged one shows ✎."""
    p = Plan(summary=f"track {len(copies)} existing copy(ies) of {source.name}")
    recs = records()
    h = content_hash(source)
    for c in copies:
        if c.id == source.id or c.kind != source.kind:
            p.skipped.append(f"{c.name} ({c.scope}): not a copy of {source.id}")
            continue
        if c.id in recs:
            p.skipped.append(f"{c.name} ({c.scope}): already tracked")
            continue
        if source.provider != c.provider and c.kind is Kind.AGENT:
            p.skipped.append(f"{c.name}: tracking an existing agent across tools isn't supported; copy it instead")
            continue
        # What the copy's hash would be if it matched the source (an MCP entry in another tool's format differs).
        th = h
        if c.kind is Kind.MCP and c.provider != source.provider:
            th = _cfg_hash(PROVIDERS[c.provider].render_mcp(PROVIDERS[source.provider].mcp_content(source), None))
        p.json_set(state_file(), ["sync", c.id], new={
            "source": source.id, "source_path": source.path, "kind": str(c.kind), "name": c.name,
            "target_provider": c.provider, "target_scope": c.scope, **{f"target_{k}": v for k, v in _loc(c).items()},
            "source_hash": h, "target_hash": th, "at": _stamp()})
    return p


def plan_sync(items: list[Item], targets: list[Item], direction: str = "push", force: bool = False) -> Plan:
    """push: source → copy. pull: copy → source. detach: forget the link, keep both."""
    p = Plan(summary=f"{direction} {len(targets)} tracked copy(ies)")
    by_id = {i.id: i for i in items}
    recs = records()
    for tgt in targets:
        rec = recs.get(tgt.id)
        if rec is None:
            p.skipped.append(f"{tgt.name}: not a tracked copy")
            continue
        state = tgt.extra.get("sync", "missing")
        if direction == "detach":
            p.json_set(state_file(), ["sync", tgt.id], old=rec)
            continue
        src = by_id.get(rec["source"])
        if src is None:
            p.skipped.append(f"{tgt.name}: source is gone; detach to keep the copy")
            continue
        if state == "ok":
            p.skipped.append(f"{tgt.name}: already in sync")
            continue
        if direction == "push" and state in ("edited", "conflict") and not force:
            p.skipped.append(f"{tgt.name}: the copy was edited; pull it, detach it, or push with --force")
            continue
        if direction == "pull":
            if not src.enabled:
                p.skipped.append(f"{tgt.name}: source is disabled; enable it first")
                continue
            if src.readonly:
                p.skipped.append(f"{tgt.name}: source is read-only ({src.scope}); detach instead")
                continue
            if state in ("changed", "conflict") and not force:
                p.skipped.append(f"{tgt.name}: the source changed too; pull with --force to overwrite it")
                continue
        if direction == "push":
            sh, th = content_hash(src), _put(p, src, tgt.provider, _loc(tgt), tgt)
        else:
            sh, th = _put(p, tgt, src.provider, _loc(src), src), content_hash(tgt)
        p.json_set(state_file(), ["sync", tgt.id], old=rec,
                   new={**rec, "source_hash": sh, "target_hash": th, "at": _stamp()})
    return p


def _text(item: Item) -> dict[str, str]:
    if item.kind is Kind.MCP:
        # Masked before it can reach a diff: rotated secrets still show as a change
        # (fingerprints differ), but neither value is ever printed (P12 Task 3).
        cfg = mask_secrets(item.extra.get("config"))
        return {"config.json": json.dumps(cfg, indent=2, sort_keys=True) + "\n"}
    root = Path(item.path)
    files = [root] if root.is_file() else sorted(f for f in root.rglob("*") if f.is_file())
    out = {}
    for f in files:
        try:
            out[str(f.relative_to(root)) if f != root else root.name] = f.read_text()
        except (OSError, UnicodeDecodeError):
            out[str(f.relative_to(root)) if f != root else root.name] = "<binary>\n"
    return out


def diff(items: list[Item], tgt: Item) -> str:
    """Unified diff from the source (a/) to the copy (b/)."""
    rec = records().get(tgt.id)
    src = next((i for i in items if rec and i.id == rec["source"]), None)
    if src is None:
        return "No source to compare with."
    a, b = _text(src), _text(tgt)
    out = []
    for name in sorted(a.keys() | b.keys()):
        out += difflib.unified_diff(a.get(name, "").splitlines(True), b.get(name, "").splitlines(True),
                                    f"a/{name}", f"b/{name}")
    return "".join(out) or "No differences."
