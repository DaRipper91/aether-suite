"""Who points at a file or folder, for the Map. Reads the reference index; never builds it here,
because a first build of a home folder takes minutes."""
from __future__ import annotations

import os
from pathlib import Path

from aether.refs.index import DEFAULT_DB, Hit, RefIndex, group_by_folder

LIMIT = 200
NO_INDEX = "No reference index yet. Build it with: aether refs --reindex"


def where_used(path: str, db: Path | str = DEFAULT_DB) -> tuple[dict[str, list[Hit]], str]:
    """(hits grouped by folder, reason). ``reason`` says why there is nothing to show."""
    if not Path(db).is_file():
        return {}, NO_INDEX
    index = RefIndex(db)          # opened here: a SQLite connection belongs to the thread that made it
    try:
        if index.indexed_at() is None:
            return {}, NO_INDEX
        hits = index.refs_to(path, limit=LIMIT)
    finally:
        index.close()
    return group_by_folder(hits), "" if hits else "Nothing in the index points here."


def associated(folder: str, db: Path | str = DEFAULT_DB) -> tuple[list[tuple[str, int, int, list[str]]], str]:
    """Folders tied to ``folder``: (project, references in, references out, kinds), busiest first.

    "In" means that project points into ``folder``; "out" means ``folder`` points at it."""
    if not Path(db).is_file():
        return [], NO_INDEX
    folder = os.path.abspath(folder)
    lo, hi = folder + "/", folder + "0"                  # every path under the folder sorts in between
    inside_src = "(src=? OR (src>=? AND src<?))"
    inside_dst = "(dst=? OR (dst>=? AND dst<?))"
    args = (folder, lo, hi)
    index = RefIndex(db)
    try:
        if index.indexed_at() is None:
            return [], NO_INDEX
        incoming = index.db.execute(f"SELECT src, kind FROM mentions WHERE kind!='import' AND {inside_dst} "
                                    f"AND NOT {inside_src}", args + args).fetchall()
        outgoing = index.db.execute(f"SELECT dst, kind FROM mentions WHERE kind!='import' AND {inside_src} "
                                    f"AND NOT {inside_dst}", args + args).fetchall()
    finally:
        index.close()
    found: dict[str, list] = {}
    roots: dict[str, str] = {}
    for column, rows in ((0, incoming), (1, outgoing)):
        for path, kind in rows:
            if not os.path.lexists(path):
                continue                                 # a pointer to something gone ties nothing
            project = roots.get(path) or roots.setdefault(path, _project(path))
            if folder == project or folder.startswith(project.rstrip("/") + "/"):
                continue                                 # the home folder or a parent is not "another" project
            entry = found.setdefault(project, [0, 0, set()])
            entry[column] += 1
            entry[2].add(kind)
    ordered = sorted(found.items(), key=lambda kv: (-(kv[1][0] + kv[1][1]), kv[0]))
    return ([(p, i, o, sorted(k)) for p, (i, o, k) in ordered],
            "" if found else "No other folder is tied to this one in the index.")


def _project(path: str) -> str:
    """The git checkout holding ``path``, or else its own folder."""
    start = path if os.path.isdir(path) else os.path.dirname(path)
    probe = start
    while probe != os.path.dirname(probe) and probe != str(Path.home()):
        if os.path.exists(os.path.join(probe, ".git")):
            return probe
        probe = os.path.dirname(probe)
    return start
