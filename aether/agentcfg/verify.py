"""Verify mode: what a tool was predicted to load against what a real session says it loaded.

Claude Code writes an ``instructions`` record into each session transcript
(``~/.claude/projects/<folder>/<session>.jsonl``) listing the instruction files it put into context, and a
``nested_memory`` record each time a sub-folder file is loaded on demand. This module reads those records
(never the conversation text), asks :func:`aether.agentcfg.resolver.resolve` what it would predict for the
same folder, and reports the difference. Predictions are made from the files and settings as they are now,
so a session recorded before a file or setting changed can disagree for that reason alone.
"""
from __future__ import annotations

import glob
import json
import os
import re
import sqlite3
import urllib.parse
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from aether.agentcfg.resolver import Route, resolve
from aether.refs.common import HOME

SESSION_READERS = ("claude-code", "codex", "opencode", "antigravity")
SLACK_PER_FILE = 256       # wrapper text a harness adds around each file in its recorded text
SLACK_BASE = 512


@dataclass
class Observed:
    session: str
    path: str
    cwd: str
    version: str
    started: str
    launch: list[tuple[str, str]] = field(default_factory=list)       # (kind, path) from the launch record
    on_demand: list[str] = field(default_factory=list)                # paths loaded later, in order
    # Codex and OpenCode record the combined text, not a list of paths. It is kept in memory only, never
    # printed, and left out of repr so it cannot leak into a log.
    body: str = field(default="", repr=False)
    has_body: bool = False


@dataclass
class Comparison:
    observed: Observed
    predicted: Route | None
    missing_from_prediction: list[str] = field(default_factory=list)  # loaded, but not predicted
    not_loaded: list[str] = field(default_factory=list)                # predicted to load, but not seen
    order_differs: bool = False
    changed_since: list[str] = field(default_factory=list)            # a gap explained by a file edited later
    skipped: str = ""

    @property
    def verdict(self) -> str:
        if self.skipped:
            return "skipped"
        if self.missing_from_prediction or self.not_loaded:
            return "gap"
        if self.order_differs:
            return "order differs"
        return "not comparable" if self.changed_since else "match"    # files changed: proves nothing either way

    @property
    def explained(self) -> bool:
        return bool(self.changed_since)


def _epoch(stamp: str) -> float:
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def claude_sessions(home: Path = HOME) -> list[Path]:
    """Session transcripts, newest first."""
    files = glob.glob(str(home / ".claude" / "projects" / "*" / "*.jsonl"))
    return sorted((Path(f) for f in files), key=lambda p: p.stat().st_mtime, reverse=True)


def read_claude_session(path: Path) -> Observed | None:
    """The launch and on-demand instruction files of one Claude Code session, or None if it records none."""
    obs = Observed(path.stem, str(path), "", "", "")
    have_launch = False
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not obs.cwd and '"cwd"' in line:
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    obs.cwd = rec.get("cwd") or ""
                    obs.version = rec.get("version") or obs.version
                    obs.started = rec.get("timestamp") or obs.started
                if '"attachment"' not in line or ("instructions" not in line and "nested_memory" not in line):
                    continue
                try:
                    att = json.loads(line).get("attachment") or {}
                except ValueError:
                    continue
                if att.get("type") == "instructions" and not have_launch and isinstance(att.get("files"), list):
                    obs.launch = [(str(f.get("type", "")), str(f.get("path", ""))) for f in att["files"]
                                  if isinstance(f, dict)]
                    have_launch = True
                elif att.get("type") == "nested_memory" and att.get("path") and att["path"] not in obs.on_demand:
                    obs.on_demand.append(str(att["path"]))
    except OSError:
        return None
    return obs if have_launch and obs.cwd else None


INSTRUCTION_NAMES = {"CLAUDE.md", "AGENTS.md", "GEMINI.md", "CLAUDE.local.md", "AGENTS.override.md"}


def removed_since(started: float, home: Path = HOME) -> list[str]:
    """Instruction files moved to the Trash after ``started`` (read from the Trash's own info records)."""
    info = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share") / "Trash" / "info"
    out: list[str] = []
    for f in glob.glob(str(info / "*.trashinfo")):
        try:
            text = Path(f).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        path = re.search(r"^Path=(.*)$", text, re.M)
        when = re.search(r"^DeletionDate=(.*)$", text, re.M)
        if not path or not when:
            continue
        name = urllib.parse.unquote(path.group(1))
        try:
            stamp = datetime.strptime(when.group(1).strip(), "%Y-%m-%dT%H:%M:%S").timestamp()
        except ValueError:
            continue
        if os.path.basename(name) in INSTRUCTION_NAMES and stamp > started:
            out.append(name)
    return out


def _explain_removals(cmp: Comparison, home: Path) -> Comparison:
    """A session cannot be compared with today's files if one of its instruction files was removed since.

    Only a removal that could have mattered counts: the file is one the session recorded, or it sits in the
    session's folder or above it (for harnesses that record text, not paths)."""
    differs = cmp.not_loaded or cmp.missing_from_prediction
    started = _epoch(cmp.observed.started)
    if not differs or not started:
        return cmp
    recorded = {p for _k, p in cmp.observed.launch}
    cwd = Path(cmp.observed.cwd)
    gone = [p for p in removed_since(started, home)
            if p in recorded or (not recorded and Path(p).parent in (cwd, *cwd.parents))]
    if gone:
        note = "differs because a link was removed after the session: " + ", ".join(sorted(gone)[:3])
        cmp.changed_since += [f"{x} [{note}]" for x in cmp.not_loaded + cmp.missing_from_prediction]
        cmp.not_loaded, cmp.missing_from_prediction = [], []
    return cmp


def _read_text(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def compare_text(tool: str, obs: Observed, home: Path = HOME, env: dict[str, str] | None = None) -> Comparison:
    """Compare a prediction with a recorded block of text by finding each predicted file's contents in it.

    Files are grouped by content, so a copy and its original count together. A file is "loaded" as many
    times as its text appears; text left over that matches no predicted file is reported as bytes."""
    if not Path(obs.cwd).is_dir():
        return Comparison(obs, None, skipped=f"the folder {obs.cwd} no longer exists")
    route = resolve(tool, obs.cwd, home=home, env=env)
    steps = [s for s in route.steps if s.loaded and s.when == "launch"]
    groups: dict[str, list] = {}
    for s in steps:
        text = _read_text(s.real)
        if text:
            groups.setdefault(text, []).append(s)
    cmp = Comparison(obs, route)
    started = _epoch(obs.started)
    explained_bytes, positions = 0, []
    for text, group in groups.items():
        seen_n, want = obs.body.count(text), len(group)
        explained_bytes += seen_n * len(text.encode())
        if seen_n:
            positions.append((obs.body.find(text), group[0].path))
        if seen_n == want:
            continue
        names = ", ".join(sorted({s.path for s in group}))
        changed = started and any(os.path.exists(s.real) and os.stat(s.real).st_mtime > started for s in group)
        if changed:
            cmp.changed_since.append(names)
        elif seen_n < want:
            cmp.not_loaded.append(f"{names} (predicted {want}x, recorded {seen_n}x)")
        else:
            cmp.missing_from_prediction.append(
                f"{names} (recorded {seen_n}x, predicted {want}x; expected if a link was removed since)")
    left = len(obs.body.encode()) - explained_bytes
    if not cmp.changed_since and left > SLACK_BASE + SLACK_PER_FILE * max(1, len(steps)):
        cmp.missing_from_prediction.append(f"about {left:,} bytes of recorded text match no predicted file")
    predicted_order = [g[0].path for g in groups.values() if g[0].path in {p for _, p in positions}]
    cmp.order_differs = [p for _, p in sorted(positions)] != predicted_order
    return _explain_removals(cmp, home)


def codex_home(home: Path, env: dict[str, str] | None = None) -> Path:
    given = (env if env is not None else os.environ).get("CODEX_HOME")
    return Path(given) if given else home / ".codex"


def codex_sessions(home: Path = HOME, env: dict[str, str] | None = None) -> list[Path]:
    files = glob.glob(str(codex_home(home, env) / "sessions" / "**" / "*.jsonl"), recursive=True)
    return sorted((Path(f) for f in files), key=lambda p: p.stat().st_mtime, reverse=True)


def read_codex_session(path: Path) -> Observed | None:
    """Codex puts the combined AGENTS.md text in one user message headed '# AGENTS.md instructions', with
    ' for <dir>' added only when a folder's file is part of it (seen on 0.179.0)."""
    obs = Observed(path.stem, str(path), "", "", "")
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not obs.cwd and '"session_meta"' in line:
                    try:
                        meta = json.loads(line).get("payload") or {}
                    except ValueError:
                        continue
                    obs.cwd = meta.get("cwd") or ""
                    obs.version = meta.get("cli_version") or ""
                    obs.started = meta.get("timestamp") or ""
                if "# AGENTS.md instructions" not in line or obs.has_body:
                    continue
                try:
                    payload = json.loads(line).get("payload") or {}
                except ValueError:
                    continue
                for part in payload.get("content") or []:
                    text = part.get("text", "") if isinstance(part, dict) else ""
                    m = re.search(r"<INSTRUCTIONS>\n?(.*?)</INSTRUCTIONS>", text, re.S)
                    if text.startswith("# AGENTS.md instructions") and m:
                        obs.body, obs.has_body = m.group(1), True
                        break
    except OSError:
        return None
    return obs if obs.cwd else None


def _opencode_paths(body: str) -> list[tuple[str, str]]:
    """The recorded instruction text is a JSON list of {path, content}; keep the paths, drop the content."""
    try:
        entries = json.loads(body)
    except ValueError:
        return []
    return [("Project", str(e["path"])) for e in entries if isinstance(e, dict) and e.get("path")] \
        if isinstance(entries, list) else []


def _norm(path: str) -> str:
    return os.path.realpath(path) if os.path.exists(path) else path


def compare_paths(tool: str, obs: Observed, home: Path = HOME, env: dict[str, str] | None = None) -> Comparison:
    """Compare predicted files with a recorded list of paths. A path that no longer exists was removed
    after the session, which explains a difference; it is not a gap."""
    if not Path(obs.cwd).is_dir():
        return Comparison(obs, None, skipped=f"the folder {obs.cwd} no longer exists")
    route = resolve(tool, obs.cwd, home=home, env=env)
    pred = [(_norm(s.path), s.path) for s in route.steps if s.loaded and s.when == "launch"]
    seen = [(_norm(p), p) for _k, p in obs.launch]
    cmp = Comparison(obs, route)
    pred_n, seen_n = Counter(k for k, _ in pred), Counter(k for k, _ in seen)
    shown = {k: shown for k, shown in [*pred, *seen]}
    for key in {*pred_n, *seen_n}:
        want, got = pred_n[key], seen_n[key]
        if want == got:
            continue
        label = f"{shown[key]} (predicted {want}x, recorded {got}x)"
        if got > want and not os.path.exists(shown[key]):
            cmp.changed_since.append(label)
        elif got > want:
            cmp.missing_from_prediction.append(label)
        elif not got and os.path.exists(shown[key]) and os.path.getmtime(shown[key]) > _epoch(obs.started) > 0:
            cmp.changed_since.append(label)          # written after the session, so it may not have been there
        else:
            cmp.not_loaded.append(label)
    common = [k for k, _ in seen if k in pred_n]
    cmp.order_differs = list(dict.fromkeys(common)) != [k for k in dict.fromkeys(k for k, _ in pred) if k in seen_n]
    return _explain_removals(cmp, home)


def opencode_db(home: Path = HOME) -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share") / "opencode" / "opencode.db"


def read_opencode_sessions(db: Path, limit: int) -> list[Observed]:
    """OpenCode v2 keeps each session's start-of-session instruction text in a hashed blob.

    Only the tables ``instruction_state``, ``instruction_blob`` and ``session_v2`` are read, read-only; the
    database also holds credentials in other tables, which are never touched."""
    if not db.is_file():
        return []
    out: list[Observed] = []
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        rows = con.execute(
            "select s.session_id, v.directory, s.initial_values, v.time_created, v.version "
            "from instruction_state s join session_v2 v on v.id = s.session_id "
            "order by v.time_created desc limit ?", (limit * 4,)).fetchall()
        for sid, directory, initial, created, version in rows:
            try:
                digest = json.loads(initial).get("core/instructions")
            except (ValueError, AttributeError):
                digest = None
            blob = con.execute("select value from instruction_blob where hash = ?", (digest,)).fetchone() \
                if digest else None
            stamp = datetime.fromtimestamp((created / 1000) if created and created > 1e12 else (created or 0),
                                           tz=UTC).isoformat()
            obs = Observed(sid, str(db), directory or "", version or "", stamp,
                           body=blob[0] if blob else "", has_body=bool(blob))
            obs.launch = _opencode_paths(obs.body)
            out.append(obs)
            if len(out) >= limit:
                break
        con.close()
    except sqlite3.Error:
        return out
    return out


def compare_claude(obs: Observed, home: Path = HOME, env: dict[str, str] | None = None) -> Comparison:
    if not Path(obs.cwd).is_dir():
        return Comparison(obs, None, skipped=f"the folder {obs.cwd} no longer exists")
    route = resolve("claude-code", obs.cwd, home=home, env=env)
    seen = [p for _kind, p in obs.launch]
    predicted = [s.path for s in route.steps if s.loaded and s.when == "launch"]
    cmp = Comparison(obs, route)
    started = _epoch(obs.started)
    for p in [p for p in predicted if p not in seen]:
        # a file created or edited after the session began cannot have been loaded by it
        if started and os.path.exists(p) and os.stat(p).st_mtime > started:
            cmp.changed_since.append(p)
        else:
            cmp.not_loaded.append(p)
    for p in [p for p in seen if p not in predicted]:
        if not os.path.exists(p):
            cmp.changed_since.append(p)                    # loaded then, deleted since
        else:
            cmp.missing_from_prediction.append(p)
    common_seen = [p for p in seen if p in predicted]
    common_pred = [p for p in predicted if p in seen]
    cmp.order_differs = common_seen != common_pred
    return _explain_removals(cmp, home)


def antigravity_sessions(home: Path = HOME) -> list[Path]:
    """Conversation databases, newest first."""
    files = glob.glob(str(home / ".gemini" / "antigravity-cli" / "conversations" / "*.db"))
    return sorted((Path(f) for f in files), key=lambda p: p.stat().st_mtime, reverse=True)


def _proto(data: bytes) -> dict[int, object]:
    """The first value of each field of a protobuf message; only varints and byte strings are needed."""
    def varint(i: int) -> tuple[int, int]:
        value = shift = 0
        while True:
            byte = data[i]
            value, shift, i = value | (byte & 0x7F) << shift, shift + 7, i + 1
            if byte < 0x80:
                return value, i

    out: dict[int, object] = {}
    i = 0
    try:
        while i < len(data):
            key, i = varint(i)
            if key & 7 == 0:
                value, i = varint(i)
            elif key & 7 == 2:
                size, i = varint(i)
                value, i = data[i:i + size], i + size
            else:
                break
            out.setdefault(key >> 3, value)
    except IndexError:
        pass
    return out


RULE_BLOCK = re.compile(r"<RULE\[([^\]\n]+)\]>\n.*?</RULE\[\1\]>", re.S)


def read_antigravity_session(path: Path, home: Path = HOME) -> Observed | None:
    """The rule files one `agy` conversation listed in its first request (each as ``<RULE[path]>``)."""
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            meta = db.execute("select data from trajectory_metadata_blob").fetchone()
            first = db.execute("select data from gen_metadata order by idx limit 1").fetchone()
        finally:
            db.close()
    except sqlite3.Error:
        return None
    if not meta or not first:
        return None
    top = _proto(meta[0])
    folder = _proto(top.get(1) or b"").get(1) or b""
    stamp = _proto(top.get(2) or b"").get(1) or 0
    cwd = urllib.parse.unquote(folder.decode("utf-8", "replace").removeprefix("file://"))
    names = dict.fromkeys(RULE_BLOCK.findall(first[0].decode("utf-8", "replace")))    # the request holds two copies
    if not cwd or not names:
        return None
    obs = Observed(path.stem, str(path), cwd, "", datetime.fromtimestamp(stamp, UTC).isoformat())
    glob_file = str(home / ".gemini" / "GEMINI.md")
    obs.launch = [("rule", glob_file if n == "user_global" else n) for n in names]
    obs.has_body = True
    return obs


def verify(tool: str, session: str | None = None, limit: int = 5, home: Path = HOME,
           env: dict[str, str] | None = None) -> list[Comparison]:
    """Compare the newest ``limit`` sessions that recorded instructions (or the one named)."""
    if tool not in SESSION_READERS:
        raise KeyError(f"no session-log reader for {tool!r} yet (readers exist for: {', '.join(SESSION_READERS)})")
    out: list[Comparison] = []
    if tool == "opencode":
        for obs in read_opencode_sessions(opencode_db(home), limit * 3 if not session else 10_000):
            if session and not obs.session.startswith(session):
                continue
            if obs.has_body and obs.cwd:
                out.append(compare_paths(tool, obs, home, env) if obs.launch else compare_text(tool, obs, home, env))
            if len(out) >= limit:
                break
        return out
    if tool == "antigravity":
        files = antigravity_sessions(home)
    else:
        files = claude_sessions(home) if tool == "claude-code" else codex_sessions(home, env)
    if session:
        named = Path(session) if os.sep in session else next((p for p in files if session in p.stem), None)
        files = [named] if named and named.is_file() else []
    for p in files:
        if tool == "claude-code":
            obs = read_claude_session(p)
            cmp = compare_claude(obs, home, env) if obs else None
        elif tool == "antigravity":
            obs = read_antigravity_session(p, home)
            cmp = compare_paths(tool, obs, home, env) if obs else None
        else:
            obs = read_codex_session(p)
            cmp = compare_text(tool, obs, home, env) if obs else None
        if cmp:
            out.append(cmp)
        if len(out) >= limit:
            break
    return out
