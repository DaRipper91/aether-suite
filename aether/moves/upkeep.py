"""Keeping the Trash from piling up. The only permanent delete in Aether, and only on items in a Trash."""
from __future__ import annotations

import hashlib
import os
import stat
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from aether.moves import checks, journal, prefs, trash
from aether.moves.zones import DRIVES, under

DAY = 86400


@dataclass(frozen=True)
class Item:
    path: str                # in a Trash's files/
    original: str
    deleted: float           # 0 when the record has no readable date
    size: int
    by_aether: bool


def roots(home: str) -> list[str]:
    """The home Trash and the private Trash of each mounted drive."""
    data = os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    out = [os.path.join(data, "Trash")]
    out += [os.path.join(m, f".Trash-{os.getuid()}") for m in checks.mount_points()
            if any(under(m, d) for d in DRIVES)]
    return [r for r in out if os.path.isdir(r)]


def _size(path: str) -> int:
    try:
        if os.path.islink(path) or not os.path.isdir(path):
            return os.lstat(path).st_size
    except OSError:
        return 0
    total = 0
    for base, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(base, name)).st_size
            except OSError:
                continue
    return total


def _record(path: str) -> tuple[str, float, bool]:
    original, deleted, ours = trash.original_of(path), 0.0, False
    try:
        for line in Path(trash.info_path(path)).read_text(errors="surrogateescape").splitlines():
            if line.startswith("DeletionDate="):
                deleted = datetime.strptime(line[13:].strip()[:19], "%Y-%m-%dT%H:%M:%S").timestamp()
            ours = ours or line == trash.MARK
    except (OSError, ValueError):
        pass
    return original, deleted, ours


def items(home: str | None = None) -> list[Item]:
    """What is in the Trash and has a record, oldest first."""
    home = home or os.path.realpath(os.path.expanduser("~"))
    out = []
    for root in roots(home):
        files = os.path.join(root, "files")
        if trash.linked(os.path.join(files, "x")) or not os.path.isdir(files):
            continue
        for name in os.listdir(files):
            path = os.path.join(files, name)
            if os.path.lexists(trash.info_path(path)):
                original, deleted, ours = _record(path)
                out.append(Item(path, original, deleted, _size(path), ours))
    return sorted(out, key=lambda i: (i.deleted, i.path))


def older_than(days: int, home: str | None = None, only_ours: bool = False) -> list[Item]:
    """Items trashed more than ``days`` ago. An item with no date is never old."""
    cut = time.time() - days * DAY
    return [i for i in items(home) if i.deleted and i.deleted <= cut and (i.by_aether or not only_ours)]


def _delete(path: str, device: int) -> None:
    """Remove a tree without following a link or crossing onto another filesystem."""
    st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode):
        os.unlink(path)
        return
    if st.st_dev != device:
        raise OSError(f"{path} is on another filesystem; left alone")
    with os.scandir(path) as found:
        names = [e.name for e in found]
    for name in names:
        _delete(os.path.join(path, name), device)
    os.rmdir(path)


def plan_id(chosen: list[Item]) -> str:
    text = "\0".join(f"{i.path}\0{i.deleted}" for i in chosen)
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()[:16]


def purge(chosen: list[Item], *, confirm: str, home: str | None = None,
          journal_root: Path | None = None) -> tuple[list[Item], list[str]]:
    """Delete exactly the items shown, for good. Returns (deleted, why the others were left)."""
    home = home or os.path.realpath(os.path.expanduser("~"))
    if confirm != plan_id(chosen):
        return [], ["that is not the list that was shown"]
    done, left = [], []
    with journal.locked(journal_root or journal.default_root()) as mine:
        if not mine:
            return [], ["a change is being applied; try again"]
        allowed = {os.path.join(r, "files") for r in roots(home)}
        mounts = checks.mount_points()
        for item in chosen:
            path = item.path
            if os.path.dirname(path) not in allowed or os.path.basename(path) in ("", ".", "..") \
                    or trash.linked(path) or _record(path)[:2] != (item.original, item.deleted):
                left.append(f"{path}: it changed since the list was made")
                continue
            # the kernel lists mounts by their real paths
            real = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
            if any(under(m, real) for m in mounts):
                left.append(f"{path}: something is mounted inside it")
                continue
            try:
                if os.path.lexists(path):
                    _delete(path, os.lstat(os.path.dirname(path)).st_dev)
            except OSError as exc:
                left.append(f"{path}: {exc}")
                continue
            trash.forget(path)
            done.append(item)
    return done, left


def auto_empty(home: str | None = None) -> list[Item]:
    """Only when switched on: delete what *Aether* trashed longer ago than the kept days."""
    home = home or os.path.realpath(os.path.expanduser("~"))
    chosen_prefs = prefs.load(home)
    if not chosen_prefs["auto_empty"] or chosen_prefs["trash_days"] < 1:
        return []
    chosen = older_than(chosen_prefs["trash_days"], home, only_ours=True)
    return purge(chosen, confirm=plan_id(chosen), home=home)[0] if chosen else []
