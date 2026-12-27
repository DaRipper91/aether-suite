"""Size a folder tree for the Map. Reads names and sizes only; never opens a file.

Links are not followed. Folders the reference engine treats as noise (caches, ``node_modules`` and
the like) appear as boxes marked "not scanned" rather than being walked or silently left out.
"""
from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field

from aether.refs.common import SKIP_DIR_NAMES, is_secret_path

MAX_ENTRIES = 300_000


@dataclass
class Node:
    path: str
    name: str
    kind: str                      # dir | file | link | other
    size: int = 0                  # bytes; for a folder, the sum of what was scanned under it
    note: str = ""                 # "not scanned" | "no access" | "broken link" | "secret" | "partial"
    target: str = ""               # where a link points
    mtime: float = 0.0             # for a folder, the newest thing scanned under it
    children: list[Node] = field(default_factory=list)


def scan(root: str, max_entries: int = MAX_ENTRIES,
         cancelled: Callable[[], bool] = lambda: False) -> Node:
    """The tree under ``root``. Stops at ``max_entries`` and marks what it did not reach as partial."""
    root = os.path.abspath(os.path.expanduser(root))
    top = Node(root, os.path.basename(root) or root, "dir")
    order = [top]                  # breadth first, so a cut-off scan still shows every upper folder
    seen = 0
    i = 0
    while i < len(order):
        folder = order[i]
        i += 1
        if cancelled() or seen >= max_entries:
            folder.note = "partial"
            continue
        try:
            with os.scandir(folder.path) as entries:
                for entry in entries:
                    if seen >= max_entries:
                        folder.note = "partial"
                        break
                    seen += 1
                    child = _node(entry)
                    folder.children.append(child)
                    if child.kind == "dir" and not child.note:
                        order.append(child)
        except OSError:
            folder.note = "no access"
    for folder in reversed(order):   # children come after their parents, so this sums bottom up
        folder.size = sum(c.size for c in folder.children)
        folder.mtime = max((c.mtime for c in folder.children), default=folder.mtime)
        if any(c.note == "partial" for c in folder.children):
            folder.note = "partial"
        folder.children.sort(key=lambda c: (-c.size, c.name))
    return top


def _node(entry: os.DirEntry) -> Node:
    node = Node(entry.path, entry.name, "other")
    try:
        node.mtime = entry.stat(follow_symlinks=False).st_mtime
        if entry.is_symlink():
            node.kind, node.target = "link", os.readlink(entry.path)
            node.note = "" if os.path.exists(entry.path) else "broken link"
        elif entry.is_dir(follow_symlinks=False):
            node.kind = "dir"
            if entry.name in SKIP_DIR_NAMES:
                node.note = "not scanned"
        elif entry.is_file(follow_symlinks=False):
            node.kind, node.size = "file", entry.stat(follow_symlinks=False).st_size
            if is_secret_path(entry.path):
                node.note = "secret"
    except OSError:
        node.note = "no access"
    return node
