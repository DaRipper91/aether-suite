"""Record a folder before a reorganisation and compare it afterwards. No Qt.

A snapshot holds names, kinds, sizes and link targets, never file contents. It is not a backup."""
from __future__ import annotations

import gzip
import json
import os
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from aether.mapview.scan import Node, scan

KEEP = 30


def default_root() -> Path:
    state = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return Path(state) / "aether" / "snapshots"


@dataclass(frozen=True)
class Snapshot:
    folder: str
    taken: str                                   # ISO time
    entries: dict[str, tuple[str, int, str]]     # relative path -> (kind, size, link target); "!" marks broken
    partial: bool = False


def from_tree(tree: Node, when: datetime | None = None) -> Snapshot:
    entries: dict[str, tuple[str, int, str]] = {}
    todo = list(tree.children)
    while todo:
        node = todo.pop()
        target = ("!" if node.note == "broken link" else "") + node.target if node.kind == "link" else ""
        entries[os.path.relpath(node.path, tree.path)] = (node.kind, node.size if node.kind == "file" else 0, target)
        todo += node.children
    return Snapshot(tree.path, (when or datetime.now()).isoformat(timespec="seconds"), entries,
                    tree.note == "partial")


def take(folder: str, root: Path | None = None, cancelled: Callable[[], bool] = lambda: False) -> Path:
    """Save a snapshot of ``folder`` and drop the oldest ones of it beyond ``KEEP``."""
    shot = from_tree(scan(folder, cancelled=cancelled))
    if cancelled():
        raise RuntimeError("cancelled")
    root = root or default_root()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", shot.folder).strip("-")[-80:] or "root"
    stamp = shot.taken.replace(":", "")
    path, n = root / f"{stamp}-{slug}.json.gz", 1
    while path.exists():
        n += 1
        path = root / f"{stamp}.{n}-{slug}.json.gz"
    data = {"folder": shot.folder, "taken": shot.taken, "partial": shot.partial, "entries": shot.entries}
    with open(path, "xb", opener=lambda p, f: os.open(p, f, 0o600)) as fh:
        fh.write(gzip.compress(json.dumps(data).encode("utf-8", "surrogatepass")))
    for old in saved(shot.folder, root)[KEEP:]:
        old.unlink(missing_ok=True)
    return path


def load(path: Path) -> Snapshot:
    data = json.loads(gzip.decompress(Path(path).read_bytes()).decode("utf-8", "surrogatepass"))
    return Snapshot(data["folder"], data["taken"], {k: tuple(v) for k, v in data["entries"].items()},
                    data["partial"])


def saved(folder: str = "", root: Path | None = None) -> list[Path]:
    """Newest first; only those of ``folder`` when one is given."""
    root = root or default_root()
    found = sorted(root.glob("*.json.gz"), key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True) \
        if root.is_dir() else []
    if not folder:
        return found
    out = []
    for path in found:
        try:
            if load(path).folder == os.path.abspath(folder):
                out.append(path)
        except (OSError, ValueError, KeyError):
            continue
    return out


@dataclass(frozen=True)
class Diff:
    added: list[str]
    removed: list[str]
    moved: list[tuple[str, str]]        # (was, is)
    changed: list[str]                  # same name, different size, kind or target
    broke: list[str]                    # links that work no longer
    partial: bool = False

    @property
    def empty(self) -> bool:
        return not (self.added or self.removed or self.moved or self.changed or self.broke)


def _signature(entries: dict, path: str, inside: dict[str, list[str]]) -> tuple:
    """What a thing is apart from where it is: a folder is what it holds."""
    kind, size, target = entries[path]
    if kind != "dir":
        return (kind, size, target)
    cut = len(path) + 1
    return ("dir", tuple(sorted((p[cut:], entries[p][0], entries[p][1]) for p in inside.get(path, []))))


def _inside(entries: dict) -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for path in entries:
        parent = os.path.dirname(path)
        while parent:
            out[parent].append(path)
            parent = os.path.dirname(parent)
    return out


def _tops(paths: set[str]) -> list[str]:
    """Without those inside another of them: a new folder is one line, not a thousand."""
    out = []
    for path in sorted(paths):
        parent = os.path.dirname(path)
        while parent and parent not in paths:
            parent = os.path.dirname(parent)
        if not parent:
            out.append(path)
    return out


def compare(old: Snapshot, new: Snapshot) -> Diff:
    gone = set(old.entries) - set(new.entries)
    came = set(new.entries) - set(old.entries)
    was_in, is_in = _inside(old.entries), _inside(new.entries)
    by_signature: dict[tuple, list[str]] = defaultdict(list)
    for path in sorted(came):           # a moved folder may now sit inside a new one
        by_signature[_signature(new.entries, path, is_in)].append(path)
    moved, removed = [], []
    for path in _tops(gone):
        sig = _signature(old.entries, path, was_in)
        matches = by_signature.get(sig, [])
        same_name = [m for m in matches if os.path.basename(m) == os.path.basename(path)]
        worth = sig[1] not in (0, ())            # empty files and folders all look alike
        if len(same_name) == 1 or (worth and len(matches) == 1):
            pick = same_name[0] if len(same_name) == 1 else matches[0]
            matches.remove(pick)
            moved.append((path, pick))
        else:
            removed.append(path)
    taken = {is_ for _was, is_ in moved}
    both = set(old.entries) & set(new.entries)
    broke = sorted(p for p, (kind, _s, target) in new.entries.items()      # it worked at the snapshot
                   if kind == "link" and target.startswith("!") and p in old.entries
                   and not old.entries[p][2].startswith("!"))
    changed = sorted(p for p in both if old.entries[p] != new.entries[p] and p not in broke)
    return Diff([p for p in _tops(came) if p not in taken], removed, moved, changed, broke,
                old.partial or new.partial)


def against(path: Path, cancelled: Callable[[], bool] = lambda: False) -> tuple[Snapshot, Diff]:
    """A saved snapshot and how its folder differs now."""
    old = load(path)
    if not os.path.isdir(old.folder):
        raise RuntimeError(f"{old.folder} is no longer there")
    return old, compare(old, from_tree(scan(old.folder, cancelled=cancelled)))


def lines(diff: Diff, limit: int = 40) -> list[tuple[str, list[str]]]:
    """Headed lists for showing, the ones that matter most first."""
    groups = [("Links now broken", diff.broke), ("Moved or renamed", [f"{a}  →  {b}" for a, b in diff.moved]),
              ("Removed", diff.removed), ("Added", diff.added), ("Changed", diff.changed)]
    return [(f"{title} ({len(rows)})", rows[:limit] + ([f"and {len(rows) - limit} more"] if len(rows) > limit else []))
            for title, rows in groups if rows]
