"""The move engine's own settings: protected folders and how long the Trash is kept. No Qt."""
from __future__ import annotations

import json
import os
from pathlib import Path

DEFAULTS = {"protected": [], "trash_days": 30, "auto_empty": False}


def file_for(home: str) -> Path:
    config = os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    return Path(config) / "aether" / "moves.json"


def _home() -> str:
    return os.path.realpath(os.path.expanduser("~"))


def load(home: str | None = None) -> dict:
    """The saved values over the defaults; anything unreadable or of the wrong type is ignored."""
    out = {k: list(v) if isinstance(v, list) else v for k, v in DEFAULTS.items()}
    try:
        saved = json.loads(file_for(home or _home()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    if isinstance(saved, dict):
        out.update({k: v for k, v in saved.items() if k in DEFAULTS and type(v) is type(DEFAULTS[k])})
    return out


def save(home: str | None = None, **values) -> None:
    home = home or _home()
    path = file_for(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(load(home) | values, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def protect(folder: str, on: bool = True, home: str | None = None) -> list[str]:
    folder = os.path.abspath(os.path.expanduser(folder))
    kept = [p for p in load(home)["protected"] if p != folder]
    if on:
        kept.append(folder)
    save(home, protected=sorted(kept))
    return sorted(kept)
