"""Where the dashboard's sources are looked for. No Qt: the window and the terminal share these."""
from __future__ import annotations

import os
from pathlib import Path

from aether.mapview.layout import load as load_rules

_CHECKOUT = Path(__file__).resolve().parents[2]


def port(env: str, default: int) -> int:
    try:
        return int(os.environ.get(env, default))
    except ValueError:
        return default


def hexmind_token() -> str:
    """HEXMIND_TOKEN, else the file a Hexmind server creates when it is given none."""
    env = os.environ.get("HEXMIND_TOKEN")
    if env:
        return env
    try:
        return (Path.home() / ".config" / "hexmind" / "server-token").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def mimir_token() -> str:
    env = os.environ.get("MIMIR_TOKEN")
    if env:
        return env
    token_file = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "mimir" / "token"
    try:
        return token_file.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def armory_dir() -> Path:
    env = os.environ.get("AETHER_ARMORY_DIR")
    return Path(env) if env else _CHECKOUT / "armory"


def agentic_dir() -> Path:
    env = os.environ.get("AETHER_AGENTIC_ROOT") or os.environ.get("AETHER_AGENTIC_DIR")
    return Path(env).expanduser() if env else _CHECKOUT / "agentic"


def projects_dir() -> Path:
    """Where the layout rules say repositories live."""
    env = os.environ.get("AETHER_PROJECTS_DIR")
    return Path(env).expanduser() if env else Path(load_rules().projects or Path.home() / "Projects")
