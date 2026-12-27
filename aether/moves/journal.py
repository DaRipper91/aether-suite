"""One folder per batch: the plan, an append-only record of each step, and a state word.

A step writes "begin", makes one atomic change, syncs the folders, then writes "end", so after a crash
the file identities show which side of the change it stopped on."""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import secrets
import shutil
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from aether.moves import fsops
from aether.moves.types import Plan

KEEP = 50


def default_root() -> Path:
    state = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return Path(state) / "aether" / "moves"


def ensure(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True, mode=0o700)


@contextlib.contextmanager
def locked(root: Path) -> Iterator[bool]:
    """True when this process may write; False while another is applying."""
    ensure(root)
    fd = os.open(root / "lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
        else:
            yield True
    finally:
        os.close(fd)


def batches(root: Path) -> list[str]:
    """Oldest first."""
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and p.name != "pending")


def new_batch(root: Path, plan: Plan) -> str:
    name = f"{datetime.now(UTC):%Y%m%dT%H%M%S%fZ}-{secrets.token_hex(2)}"
    folder = root / name
    folder.mkdir(mode=0o700)
    fsops.fsync_dir(str(root))
    fsops.atomic_write(str(folder / "plan.json"), json.dumps(plan.to_dict()).encode())
    set_state(root, name, "open")
    return name


def set_state(root: Path, batch: str, state: str) -> None:
    if batch not in batches(root):                       # never write outside the journal
        raise ValueError(f"no such batch: {batch}")
    fsops.atomic_write(str(root / batch / "STATE"), state.encode())


def state(root: Path, batch: str) -> str:
    try:
        return (root / batch / "STATE").read_text()
    except OSError:
        return ""


def append(root: Path, batch: str, record: dict) -> None:
    fd = os.open(root / batch / "journal.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, (json.dumps(record) + "\n").encode())
        os.fsync(fd)
    finally:
        os.close(fd)


def records(root: Path, batch: str) -> list[dict]:
    out = []
    try:
        for text in (root / batch / "journal.jsonl").read_text().splitlines():
            with contextlib.suppress(ValueError):      # a line cut short by a crash
                out.append(json.loads(text))
    except OSError:
        pass
    return out


def load_plan(root: Path, batch: str) -> Plan:
    return Plan.from_dict(json.loads((root / batch / "plan.json").read_text()))


def save_pending(root: Path, plan: Plan) -> None:
    """A plan shown on the command line, waiting to be applied by its id."""
    ensure(root / "pending")
    fsops.atomic_write(str(root / "pending" / f"{plan.plan_id}.json"), json.dumps(plan.to_dict()).encode())


def load_pending(root: Path, plan_id: str) -> Plan | None:
    if not plan_id.isalnum():
        return None
    try:
        return Plan.from_dict(json.loads((root / "pending" / f"{plan_id}.json").read_text()))
    except (OSError, ValueError, KeyError):
        return None


def prune(root: Path, keep: int = KEEP) -> None:
    """Drop the oldest finished batches. An open one is never removed."""
    done = [b for b in batches(root) if state(root, b) in ("closed", "undone", "rolled-back")]
    for batch in done[:-keep] if keep else done:
        shutil.rmtree(root / batch)
