"""Find every automatic action (hooks, notify, plugins, statusLine) and turn them off/on.

Pure functions: they read files and return new text. Writing goes through edits.Store,
which takes the backup, checks for conflicts and journals the change.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shlex
import tomllib
from pathlib import Path

from . import agent_audit as AA
from .masking import clip as _clip

INTERPRETERS = {"node", "python", "python3", "bash", "sh", "bun", "deno", "uv", "uvx", "npx", "fish", "zsh", "env"}
OFF_MARK = "# mimir-off: "


class HookError(ValueError):
    pass


# ---------------------------------------------------------------- json helpers
def strip_jsonc(text: str) -> str:
    """Remove // and /* */ comments and trailing commas outside strings."""
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1]); i += 2; continue
            if c == '"':
                in_str = False
        elif c == '"':
            in_str = True; out.append(c)
        elif text.startswith("//", i):
            j = text.find("\n", i); i = n if j < 0 else j; continue
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2); i = n if j < 0 else j + 2; continue
        else:
            out.append(c)
        i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def parse_json_text(text: str, allow_comments: bool):
    try:
        return json.loads(text), False
    except ValueError:
        if not allow_comments:
            raise
        return json.loads(strip_jsonc(text)), True


def load_jsonc(p: Path):
    t = AA.safe_read(Path(p))
    if t is None:
        return None
    try:
        return parse_json_text(t, True)[0]
    except ValueError:
        return None


def dump_like(obj, original: str) -> str:
    """Re-serialise keeping the file's indent style and trailing newline."""
    indent = 2
    for line in original.splitlines()[1:6]:
        m = re.match(r"^(\s+)\S", line)
        if m:
            ws = m.group(1)
            indent = "\t" if ws.startswith("\t") else len(ws)
            break
    s = json.dumps(obj, indent=indent, ensure_ascii=False)
    return s + ("\n" if original.endswith("\n") or not original else "")


def program_of(cmd: str) -> str:
    try:
        parts = shlex.split(cmd)
    except ValueError:
        parts = cmd.split()
    while parts and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", parts[0]):   # drop FOO=bar prefixes
        parts = parts[1:]
    if not parts:
        return "?"
    first = os.path.basename(parts[0])
    if first in INTERPRETERS and len(parts) > 1:
        rest = [x for x in parts[1:] if not x.startswith("-")]
        if first in ("bash", "sh", "fish", "zsh") and "-c" in parts:
            inner = parts[parts.index("-c") + 1] if parts.index("-c") + 1 < len(parts) else ""
            return program_of(inner) if inner else first
        if rest:
            return os.path.basename(rest[0].replace("${CLAUDE_PLUGIN_ROOT}", "")) or first
    return first


def _hid(*parts) -> str:
    return hashlib.sha1("\x1f".join(map(str, parts)).encode()).hexdigest()[:12]


def events_root(d):
    """Return (events_dict, root_key) for Claude-style hook JSON, or (None, None)."""
    if not isinstance(d, dict):
        return None, None
    if isinstance(d.get("hooks"), dict):
        return d["hooks"], "hooks"
    if d and all(isinstance(v, list) for v in d.values()) and all(k[:1].isupper() for k in d):
        return d, None
    return None, None


def iter_json_hooks(d):
    ev, _ = events_root(d)
    if ev is None:
        return
    for event, groups in ev.items():
        if not isinstance(groups, list):
            continue
        for gi, g in enumerate(groups):
            if not isinstance(g, dict):
                continue
            inner = g.get("hooks")
            if isinstance(inner, list):
                for hi, h in enumerate(inner):
                    if isinstance(h, dict):
                        yield event, gi, hi, g.get("matcher", ""), h
            elif "command" in g:            # flat style: [{"matcher":..,"command":..}]
                yield event, gi, None, g.get("matcher", ""), g


def hook_cmd(h: dict) -> str:
    return str(h.get("command") or h.get("prompt") or h.get("url") or h.get("type") or json.dumps(h))


# ---------------------------------------------------------------- disable / enable (JSON)
def disable_json_hook(text: str, allow_comments: bool, event: str, gi: int, hi, expect: dict):
    d, had_comments = parse_json_text(text, allow_comments)
    if had_comments:
        raise HookError("This file has comments; turning a hook off would delete them. Edit it as text instead.")
    ev, root_key = events_root(d)
    if ev is None or event not in ev:
        raise HookError("The hook isn't there any more. Rescan.")
    groups = ev[event]
    try:
        g = groups[gi]
        h = g["hooks"][hi] if hi is not None else g
    except (IndexError, KeyError, TypeError):
        raise HookError("The hook moved since the scan. Rescan.")
    if h != expect:
        raise HookError("The hook changed since the scan. Rescan.")
    group_meta = {k: v for k, v in g.items() if k != "hooks"} if hi is not None else None
    removed_group = False
    if hi is None:
        groups.pop(gi); removed_group = True
    else:
        g["hooks"].pop(hi)
        if not g["hooks"]:
            groups.pop(gi); removed_group = True
    removed_event = False
    if not groups:
        del ev[event]; removed_event = True
    record = {"root_key": root_key, "event": event, "gi": gi, "hi": hi, "group_meta": group_meta,
              "hook": copy.deepcopy(h), "removed_group": removed_group, "removed_event": removed_event}
    return dump_like(d, text), record


def enable_json_hook(text: str, allow_comments: bool, rec: dict) -> str:
    d, had_comments = parse_json_text(text, allow_comments) if text.strip() else ({}, False)
    if had_comments:
        raise HookError("This file has comments now; turn the hook back on by editing it as text.")
    if rec.get("root_key") == "hooks":
        ev = d.setdefault("hooks", {})
    else:
        ev = d
    groups = ev.setdefault(rec["event"], [])
    hook = rec["hook"]
    if rec["hi"] is None:                       # flat style
        if hook not in groups:
            groups.insert(min(rec["gi"], len(groups)), hook)
        return dump_like(d, text or "{}\n")
    meta = rec.get("group_meta") or {}
    target = next((g for g in groups if isinstance(g, dict) and {k: v for k, v in g.items() if k != "hooks"} == meta), None)
    if target is None:
        groups.insert(min(rec["gi"], len(groups)), {**meta, "hooks": [hook]})
    elif hook not in target.setdefault("hooks", []):
        target["hooks"].insert(min(rec["hi"], len(target["hooks"])), hook)
    return dump_like(d, text or "{}\n")


# ---------------------------------------------------------------- Codex notify (TOML)
def _notify_span(lines, off: bool):
    """Return (start, end) line indexes of the top-level notify = [...] assignment."""
    pat = re.compile(r"^\s*" + (re.escape(OFF_MARK) if off else "") + r"notify\s*=")
    for i, l in enumerate(lines):
        if not off and re.match(r"^\s*\[", l):
            return None                       # past the top-level table
        if pat.match(l):
            depth, j = 0, i
            while j < len(lines):
                body = lines[j][len(OFF_MARK):] if off and lines[j].startswith(OFF_MARK) else lines[j]
                body = re.sub(r'"(?:\\.|[^"\\])*"', '""', body).split("#")[0]
                depth += body.count("[") - body.count("]")
                if depth <= 0:
                    return i, j
                j += 1
            return i, len(lines) - 1
    return None


def notify_state(text: str):
    lines = text.splitlines(keepends=True)
    if _notify_span(lines, False):
        s, e = _notify_span(lines, False)
        return "on", "".join(lines[s:e + 1]).strip()
    sp = _notify_span(lines, True)
    if sp:
        s, e = sp
        return "off", "".join(l[len(OFF_MARK):] for l in lines[s:e + 1]).strip()
    return None, ""


def toggle_notify(text: str, on: bool) -> str:
    lines = text.splitlines(keepends=True)
    sp = _notify_span(lines, on)          # turning on: look for the commented-out copy
    if not sp:
        raise HookError("Codex notify setting not found in that state. Rescan.")
    s, e = sp
    for k in range(s, e + 1):
        lines[k] = lines[k][len(OFF_MARK):] if on else OFF_MARK + lines[k]
    new = "".join(lines)
    tomllib.loads(new)          # raises if we broke it
    return new


# ---------------------------------------------------------------- collect
def collect(home: Path, file_items, quarantine_off: list[dict]) -> list[dict]:
    out, seen = [], {}

    def add(**h):
        base = h.pop("_key")
        n = seen.get(base, 0)
        seen[base] = n + 1
        h["id"] = _hid(base, n)
        h["command"] = _clip(h.get("command", ""), 260)
        out.append(h)

    for it in file_items:
        p = Path(it.real)
        name = p.name
        if it.cat == "hookfile":
            add(_key=("plugin", it.real), agent="opencode", scope=it.scope, file_item=it.id, file=it.path,
                event="plugin (local code)", matcher="", command=f"{name}", program=name, state="on",
                toggle="quarantine-file", note="Turning it off moves the plugin file to quarantine.")
            continue
        if it.broken or it.mode == "inspect":
            continue
        if name in ("settings.json", "settings.local.json", "hooks.json") or (name.endswith(".json") and "hook" in name):
            text = AA.safe_read(p)
            if text is None:
                continue
            try:
                d, had_comments = parse_json_text(text, True)
            except ValueError:
                continue
            for event, gi, hi, matcher, h in iter_json_hooks(d):
                cmd = hook_cmd(h)
                ok = it.mode == "edit" and not had_comments
                add(_key=(it.real, event, matcher, json.dumps(h, sort_keys=True)), agent=it.agent, scope=it.scope,
                    file_item=it.id, file=it.path, event=event, matcher=matcher, command=cmd, program=program_of(cmd),
                    state="on", toggle="json" if ok else None, gi=gi, hi=hi, raw=h,
                    note="" if ok else ("File has comments; edit as text." if had_comments else it.reason))
            if isinstance(d, dict) and isinstance(d.get("statusLine"), dict):
                cmd = d["statusLine"].get("command", "")
                add(_key=(it.real, "statusLine"), agent=it.agent, scope=it.scope, file_item=it.id, file=it.path,
                    event="statusLine (runs constantly)", matcher="", command=cmd, program=program_of(cmd), state="on",
                    toggle=None, note="Edit settings.json as text to change or remove it.")
        elif name == "config.toml" and "/.codex" in it.real:
            text = AA.safe_read(p) or ""
            st, val = notify_state(text)
            if st:
                add(_key=(it.real, "notify"), agent="Codex", scope=it.scope, file_item=it.id, file=it.path,
                    event="notify (after each turn)", matcher="", command=val, program=_notify_prog(val), state=st,
                    toggle="toml-notify" if it.mode == "edit" else None, note="Off = commented out with a mimir-off marker.")
        elif name in ("opencode.json", "opencode.jsonc"):
            d = load_jsonc(p)
            if isinstance(d, dict):
                pls = d.get("plugin") or d.get("plugins") or []
                for pl in (pls if isinstance(pls, list) else []):
                    add(_key=(it.real, "plugin", pl), agent="opencode", scope=it.scope, file_item=it.id, file=it.path,
                        event="plugin (package)", matcher="", command=str(pl), program=str(pl).split("@")[0], state="on",
                        toggle=None, note="Remove it from the plugin list in opencode.json (edit as text).")

    # plugin-provided hooks (read-only: updates would overwrite edits; turn the plugin off instead)
    enabled = {}
    cs = AA.load_json(home / ".claude/settings.json") or {}
    if isinstance(cs, dict):
        ep = cs.get("enabledPlugins")
        enabled = {k.split("@")[0]: v for k, v in ep.items()} if isinstance(ep, dict) else {}
    for agent, base in (("Claude Code", home / ".claude/plugins"), ("Codex", home / ".codex/plugins")):
        if not base.is_dir():
            continue
        seen_files = set()
        for f in sorted(base.rglob("hooks/*.json"))[:500]:
            rf = os.path.realpath(f)
            if rf in seen_files or "node_modules" in f.parts:
                continue
            seen_files.add(rf)
            root = f.parent.parent
            meta = AA.load_json(root / ".claude-plugin/plugin.json") or AA.load_json(root / "plugin.json") or {}
            pname = meta.get("name") if isinstance(meta, dict) else None
            pname = pname or root.name
            on = enabled.get(pname) if agent == "Claude Code" else None
            d = AA.load_json(f)
            for event, gi, hi, matcher, h in iter_json_hooks(d):
                cmd = hook_cmd(h)
                add(_key=(rf, event, matcher, json.dumps(h, sort_keys=True)), agent=agent,
                    scope=f"plugin: {pname}", file_item=None, file=str(f).replace(str(home), "~"), event=event,
                    matcher=matcher, command=cmd, program=program_of(cmd),
                    state="on" if on or (agent == "Codex") else "off (plugin disabled)" if on is False else "unknown",
                    toggle=None, note="Comes from a plugin. Turn the plugin off (`/plugin` in Claude Code) rather "
                                      "than editing its files, which updates overwrite.")

    # hooks Mímir turned off (kept in the quarantine manifest so they can go back exactly)
    for q in quarantine_off:
        if q.get("kind") == "hook" and q.get("status") == "off":
            r = q["record"]
            cmd = hook_cmd(r["hook"])
            add(_key=("off", q["id"]), agent=q.get("agent", "?"), scope=q.get("scope", ""), file_item=q.get("item_id"),
                file=q.get("origin_display", q.get("origin")), event=r["event"], matcher=(r.get("group_meta") or {}).get("matcher", ""),
                command=cmd, program=program_of(cmd), state="off", toggle="json", qid=q["id"],
                note=f"Turned off {q.get('ts', '')}.")
        if q.get("kind") == "file" and q.get("status") == "off" and q.get("cat") == "hookfile":
            add(_key=("offfile", q["id"]), agent="opencode", scope=q.get("scope", ""), file_item=None,
                file=q.get("origin_display"), event="plugin (local code)", matcher="", command=Path(q["origin"]).name,
                program=Path(q["origin"]).name, state="off", toggle="quarantine-file", qid=q["id"],
                note="In quarantine. Turning it on restores the file.")
    return out


def _notify_prog(val: str) -> str:
    m = re.search(r'\[\s*"([^"]+)"', val)
    return os.path.basename(m.group(1)) if m else "?"
