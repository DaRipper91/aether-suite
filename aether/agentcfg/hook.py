"""Opt-in Claude Code ``InstructionsLoaded`` hook: a log of which instruction files were loaded, and why.

``aether hook install`` adds one entry to ``~/.claude/settings.json`` after showing it and asking. Claude
Code then runs ``python -m aether.agentcfg.hook record`` for every instruction file it loads and passes a
JSON object on stdin (fields seen on 2.1.352). Only paths and labels are kept, never file contents, and
``record`` always exits 0 so it cannot get in a session's way.
"""
from __future__ import annotations

import contextlib
import json
import os
import shlex
import stat
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from aether.refs.common import HOME

EVENT = "InstructionsLoaded"
MARK = "-m aether.agentcfg.hook record"
FIELDS = ("session_id", "cwd", "file_path", "memory_type", "load_reason", "parent_file_path",
          "trigger_file_path")
MAX_LOG_BYTES = 2_000_000


def log_path(home: Path = HOME, env: dict[str, str] | None = None) -> Path:
    env = dict(os.environ) if env is None else env
    return Path(env.get("XDG_STATE_HOME") or home / ".local" / "state") / "aether" / "instructions-loaded.jsonl"


def record(payload: str, path: Path) -> bool:
    """Append one load to the log. Returns False, and writes nothing, for input that is not a load."""
    try:
        data = json.loads(payload)
        entry = {k: str(data[k]) for k in FIELDS if data.get(k)}
    except (ValueError, TypeError, AttributeError):
        return False
    if "file_path" not in entry:
        return False
    entry = {"time": datetime.now().astimezone().isoformat(timespec="seconds"), **entry}
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > MAX_LOG_BYTES:
        os.replace(path, path.with_suffix(".jsonl.1"))              # keep one older log
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
    return True


def read_log(path: Path, last: int = 20) -> list[dict]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines[-last:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def entry(python: str = sys.executable) -> dict:
    """The block added to the settings. ``-P`` keeps the session's folder off the import path."""
    return {"hooks": [{"type": "command", "command": f"{shlex.quote(python)} -P {MARK}", "timeout": 10}]}


def settings_path(home: Path = HOME) -> Path:
    return home / ".claude" / "settings.json"


def _load(path: Path) -> dict:
    """The settings as a dict; raises ValueError rather than overwrite a file it cannot read."""
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict):
        raise ValueError(f"{path} does not hold the expected JSON object; nothing was changed")
    return data


def _ours(block: object) -> bool:
    return isinstance(block, dict) and any(MARK in str(h.get("command", "")) for h in block.get("hooks", [])
                                           if isinstance(h, dict))


def installed(home: Path = HOME) -> bool:
    return any(_ours(b) for b in _load(settings_path(home)).get("hooks", {}).get(EVENT, []))


def _write(path: Path, data: dict) -> str:
    """Back the file up, then replace it in one step. A linked settings file stays a link."""
    real = Path(os.path.realpath(path))
    real.parent.mkdir(parents=True, exist_ok=True)
    backup, mode = "", 0o600
    if real.exists():
        mode = stat.S_IMODE(real.stat().st_mode)
        backup = f"{real}.aether-bak-{datetime.now():%Y%m%d-%H%M%S-%f}"
        fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
        with os.fdopen(fd, "wb") as fh:
            fh.write(real.read_bytes())
    fd, tmp = tempfile.mkstemp(dir=real.parent, prefix=".settings-")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    os.chmod(tmp, mode)
    os.replace(tmp, real)
    return backup


def install(home: Path = HOME, python: str = sys.executable) -> str:
    path = settings_path(home)
    data = _load(path)
    blocks = data.setdefault("hooks", {}).setdefault(EVENT, [])
    if any(_ours(b) for b in blocks):
        return "The hook is already installed."
    blocks.append(entry(python))
    backup = _write(path, data)
    return f"Hook added to {path}." + (f" Backup: {backup}" if backup else "")


def remove(home: Path = HOME) -> str:
    path = settings_path(home)
    data = _load(path)
    blocks = data.get("hooks", {}).get(EVENT, [])
    keep = [b for b in blocks if not _ours(b)]
    if len(keep) == len(blocks):
        return "The hook is not installed."
    if keep:
        data["hooks"][EVENT] = keep
    else:
        del data["hooks"][EVENT]
        if not data["hooks"]:
            del data["hooks"]
    return f"Hook removed from {path}. Backup: {_write(path, data)}"


if __name__ == "__main__":
    if sys.argv[1:] == ["record"]:
        with contextlib.suppress(OSError):                          # a log that cannot be written is not fatal
            record(sys.stdin.read(), log_path())
    sys.exit(0)
