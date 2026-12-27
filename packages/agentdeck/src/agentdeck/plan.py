"""Plan → confirm → apply, with backups, rollback on failure, and undo.

A plan is a list of JSON-serialisable actions:

  {"op": "move", "src": ..., "dst": ...}
  {"op": "copy", "src": ..., "dst": ..., "trash": ...}
  {"op": "write", "dst": ..., "content": ..., "trash": ...}
  {"op": "replace", "dst": ..., "old": ..., "content": ...}
  {"op": "json_set", "file": ..., "keys": [...], "old": ..., "new": ...}

`copy`/`write` never overwrite; their inverse moves the new file to "trash" instead of deleting it.
`json_set` also edits `.toml` files (via tomlkit, so comments and formatting survive) and
tolerates `//` and `/* */` comments when reading a `.jsonc` file, though (unlike `.toml`)
those comments don't survive being written back out.
`json_set` omits "old" when the key must currently be absent and omits "new" to
delete the key. It edits exactly one key and refuses if that key no longer holds
"old", so it is safe against Claude Code rewriting `~/.claude.json` concurrently.
Every action is its own inverse with the fields swapped, which is how undo works.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .model import data_dir, strip_jsonc


class ApplyError(Exception):
    """Any failure while applying or undoing a plan (Conflicts and everything else)."""


class Conflict(ApplyError):
    """The filesystem no longer matches what the plan expected."""


@dataclass
class Plan:
    summary: str = ""
    actions: list[dict] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # human-readable reasons

    def move(self, src: Path | str, dst: Path | str) -> None:
        self.actions.append({"op": "move", "src": str(src), "dst": str(dst)})

    def copy(self, src: Path | str, dst: Path | str) -> None:
        trash = data_dir() / "trash" / f"{datetime.now():%Y%m%d-%H%M%S-%f}-{len(self.actions)}" / Path(dst).name
        self.actions.append({"op": "copy", "src": str(src), "dst": str(dst), "trash": str(trash)})

    def write(self, dst: Path | str, content: str) -> None:
        trash = data_dir() / "trash" / f"{datetime.now():%Y%m%d-%H%M%S-%f}-{len(self.actions)}" / Path(dst).name
        self.actions.append({"op": "write", "dst": str(dst), "content": content, "trash": str(trash)})

    def replace(self, dst: Path | str, old: str, content: str) -> None:
        self.actions.append({"op": "replace", "dst": str(dst), "old": old, "content": content})

    def json_set(self, file: Path | str, keys: list[str], old=..., new=...) -> None:
        a = {"op": "json_set", "file": str(file), "keys": list(keys)}
        if old is not ...:
            a["old"] = old
        if new is not ...:
            a["new"] = new
        self.actions.append(a)


def describe(a: dict) -> str:
    home = str(Path.home())
    short = lambda p: p.replace(home, "~", 1)
    if a["op"] in ("move", "copy"):
        return f"{a['op']:<8}{short(a['src'])}\n     →  {short(a['dst'])}"
    if a["op"] == "write":
        return f"write   {short(a['dst'])}  (converted, {len(a['content'].splitlines())} lines)"
    if a["op"] == "replace":
        return f"edit    {short(a['dst'])}  ({len(a['content'].splitlines())} lines)"
    key = ".".join(a["keys"])
    verb = "remove" if "new" not in a else "add" if "old" not in a else "set"
    return f"config  {verb} {key} in {short(a['file'])}"


def invert(a: dict) -> dict:
    if a["op"] in ("copy", "write"):
        return {"op": "move", "src": a["dst"], "dst": a["trash"]}
    if a["op"] == "move":
        return {**a, "src": a["dst"], "dst": a["src"]}
    if a["op"] == "replace":
        return {**a, "old": a["content"], "content": a["old"]}
    inv = {k: v for k, v in a.items() if k not in ("old", "new")}  # keeps "created" for undo
    if "new" in a:
        inv["old"] = a["new"]
    if "old" in a:
        inv["new"] = a["old"]
    return inv


def _history() -> Path:
    return data_dir() / "history.jsonl"


def _move(a: dict) -> None:
    src, dst = Path(a["src"]), Path(a["dst"])
    if not src.exists() and not src.is_symlink():
        raise Conflict(f"{src} no longer exists")
    if dst.exists() or dst.is_symlink():
        raise Conflict(f"{dst} already exists")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(src, dst)


def _copy(a: dict) -> None:
    src, dst = Path(a["src"]), Path(a["dst"])
    if not src.exists():
        raise Conflict(f"{src} no longer exists")
    if dst.exists() or dst.is_symlink():
        raise Conflict(f"{dst} already exists")
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dst, symlinks=False)
    else:
        shutil.copy2(src, dst)


def _write(a: dict) -> None:
    dst = Path(a["dst"])
    if dst.exists() or dst.is_symlink():
        raise Conflict(f"{dst} already exists")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(a["content"])


def _replace(a: dict, backup_dir: Path | None) -> None:
    dst = Path(a["dst"])
    if not dst.is_file() or dst.is_symlink():
        raise Conflict(f"{dst} is not an editable regular file")
    raw = dst.read_text()
    if raw != a["old"]:
        raise Conflict(f"{dst} changed since the edit was opened")
    if backup_dir:
        backup = backup_dir / str(dst).lstrip("/")
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_text(raw)
    fd, tmp = tempfile.mkstemp(dir=dst.parent, prefix=f".{dst.name}.")
    with os.fdopen(fd, "w") as f:
        f.write(a["content"])
    shutil.copymode(dst, tmp)
    if dst.read_text() != raw:
        os.unlink(tmp)
        raise Conflict(f"{dst} changed while saving")
    os.replace(tmp, dst)


def _json_set(a: dict, backup_dir: Path | None) -> None:
    path = Path(a["file"])
    toml = path.suffix == ".toml"
    raw = path.read_text() if path.exists() else None
    if toml:
        import tomlkit

        data = tomlkit.parse(raw or "")
    else:
        data = json.loads(strip_jsonc(raw) if path.suffix == ".jsonc" and raw else raw) if raw else {}
    parent, chain, created = data, [], 0
    for k in a["keys"][:-1]:
        if k not in parent:
            parent[k] = tomlkit.table(is_super_table=True) if toml else {}
            created += 1
        chain.append((parent, k))
        parent = parent[k]
    last = a["keys"][-1]
    current = parent[last].unwrap() if toml and last in parent and hasattr(parent[last], "unwrap") else (
        parent.get(last) if last in parent else None)
    if (last in parent) != ("old" in a) or (last in parent and current != a["old"]):
        raise Conflict(f"{path}: {'.'.join(a['keys'])} changed since the plan was made")
    if "new" in a:
        parent[last] = a["new"]
        if created:
            a["created"] = created  # recorded in history so undo removes exactly these parents
    else:
        del parent[last]
        for holder, k in reversed(chain[len(chain) - a.get("created", 0):]):
            if not holder[k]:
                del holder[k]

    if backup_dir and raw is not None:
        dest = backup_dir / str(path).lstrip("/")
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(raw)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    with os.fdopen(fd, "w") as f:
        if toml:
            f.write(tomlkit.dumps(data))
        else:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
    if raw is not None:
        shutil.copymode(path, tmp)
    # ponytail: re-read narrows the race with Claude Code to microseconds; a file lock
    # would close it, but Claude Code doesn't take one either.
    if (path.read_text() if path.exists() else None) != raw:
        os.unlink(tmp)
        raise Conflict(f"{path} changed while writing")
    os.replace(tmp, path)


def _run(a: dict, backup_dir: Path | None) -> None:
    if a["op"] == "replace":
        _replace(a, backup_dir)
    else:
        {"move": _move, "copy": _copy, "write": _write}.get(a["op"], lambda a: _json_set(a, backup_dir))(a)


def _run_all(actions: list[dict], backup_dir: Path | None) -> None:
    done: list[dict] = []
    try:
        for a in actions:
            _run(a, backup_dir)
            done.append(a)
    except Exception:
        for a in reversed(done):
            _run(invert(a), None)
        raise


def apply(plan: Plan) -> None:
    """Run every action or none of them, then record the plan for undo."""
    if not plan.actions:
        return
    try:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        _run_all(plan.actions, data_dir() / "backups" / stamp)
        _history().parent.mkdir(parents=True, exist_ok=True)
        with _history().open("a") as f:
            f.write(json.dumps({"at": stamp, "summary": plan.summary, "actions": plan.actions}) + "\n")
    except ApplyError:
        raise
    except Exception as e:  # surfaced as one type so every front-end can catch it once
        raise ApplyError(str(e)) from e


def history() -> list[dict]:
    try:
        raw = _history().read_text().splitlines()
    except OSError:
        return []
    out = []
    for line in raw:  # a torn line (Ctrl+C mid-write) is skipped, not a crash
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def undo() -> dict | None:
    """Reverse the most recently applied plan. Returns it, or None if history is empty."""
    entries = history()
    if not entries:
        return None
    last = entries.pop()
    try:
        _run_all([invert(a) for a in reversed(last["actions"])], None)
        _history().write_text("".join(json.dumps(e) + "\n" for e in entries))
    except ApplyError:
        raise
    except Exception as e:
        raise ApplyError(str(e)) from e
    return last
