"""Duplicate and cycle marks for the Map's overlays. Each returns {path: words} for a folder, plus a reason
when there is nothing to show. Read-only; secret-named files are never opened."""
from __future__ import annotations

import hashlib
import os
from collections import defaultdict
from pathlib import Path

from aether.mapview.whereused import NO_INDEX
from aether.refs.common import is_secret_path, skip_dir
from aether.refs.index import DEFAULT_DB, RefIndex

MAX_FILES = 20_000
MAX_BYTES = 5_000_000


def _mark_parents(out: dict[str, str], path: str, folder: str, words: str) -> None:
    parent = os.path.dirname(path)
    while parent != folder and parent.startswith(folder):
        out.setdefault(parent, words)
        parent = os.path.dirname(parent)


def duplicates(folder: str, cancelled=lambda: False) -> tuple[dict[str, str], str]:
    """Files under ``folder`` with identical content. Empty files and links are not duplicates."""
    folder = os.path.abspath(folder)
    sizes: dict[int, list[str]] = defaultdict(list)
    seen, cut = 0, False
    for base, dirs, files in os.walk(folder):
        if cancelled():
            return {}, "stopped"
        rel = os.path.relpath(base, folder)
        dirs[:] = [d for d in dirs if not skip_dir(rel, d)]
        for name in files:
            path = os.path.join(base, name)
            if os.path.islink(path) or is_secret_path(path):
                continue
            try:
                size = os.stat(path).st_size
            except OSError:
                continue
            if 0 < size <= MAX_BYTES:
                sizes[size].append(path)
                seen += 1
        if seen >= MAX_FILES:
            cut = True
            break
    groups: dict[bytes, list[str]] = defaultdict(list)
    for paths in sizes.values():
        if len(paths) < 2:
            continue
        for path in paths:
            if cancelled():
                return {}, "stopped"
            try:
                with open(path, "rb") as fh:
                    groups[hashlib.file_digest(fh, "blake2b").digest()].append(path)
            except OSError:
                continue
    out: dict[str, str] = {}
    for paths in groups.values():
        if len(paths) < 2:
            continue
        for path in paths:
            other = next(p for p in sorted(paths) if p != path)
            more = f" and {len(paths) - 2} more" if len(paths) > 2 else ""
            out[path] = f"same as {os.path.relpath(other, folder)}{more}"
            _mark_parents(out, path, folder, "holds duplicates")
    reason = f"only the first {MAX_FILES:,} files were compared" if cut else "" if out else "no duplicate files"
    return out, reason


def _components(edges: dict[str, set[str]]) -> list[list[str]]:
    """Strongly connected groups of two or more (Tarjan, without recursion)."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on: set[str] = set()
    found = []
    for root in list(edges):
        if root in index:
            continue
        todo = [(root, iter(edges.get(root, ())))]
        index[root] = low[root] = len(index)
        stack.append(root)
        on.add(root)
        while todo:
            node, children = todo[-1]
            child = next(children, None)
            if child is None:
                todo.pop()
                if todo:
                    low[todo[-1][0]] = min(low[todo[-1][0]], low[node])
                if low[node] == index[node]:
                    group = []
                    while True:
                        member = stack.pop()
                        on.discard(member)
                        group.append(member)
                        if member == node:
                            break
                    if len(group) > 1:
                        found.append(sorted(group))
            elif child not in index:
                index[child] = low[child] = len(index)
                stack.append(child)
                on.add(child)
                todo.append((child, iter(edges.get(child, ()))))
            elif child in on:
                low[node] = min(low[node], index[child])
    return found


def cycles(folder: str, db: Path | str = DEFAULT_DB) -> tuple[dict[str, str], str]:
    """Files under ``folder`` that point at each other in a loop, from the reference index."""
    if not Path(db).is_file():
        return {}, NO_INDEX
    folder = os.path.abspath(folder)
    lo, hi = folder + "/", folder + "0"
    index = RefIndex(db)
    try:
        if index.indexed_at() is None:
            return {}, NO_INDEX
        rows = index.db.execute("SELECT src, dst FROM mentions WHERE kind!='import' AND src>=? AND src<? "
                                "AND dst>=? AND dst<?", (lo, hi, lo, hi)).fetchall()
    finally:
        index.close()
    edges: dict[str, set[str]] = defaultdict(set)
    for src, dst in rows:
        if src != dst:
            edges[src].add(dst)
    out: dict[str, str] = {}
    for group in _components(edges):
        for path in group:
            other = next(p for p in group if p != path)
            out[path] = f"loop of {len(group)} with {os.path.basename(other)}"
            _mark_parents(out, path, folder, "holds a loop")
    return out, "" if out else "no reference loops in this folder"
