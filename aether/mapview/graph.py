"""The diagram: what points at a file or folder, then what points at those, out to a chosen depth."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from aether.mapview.whereused import NO_INDEX
from aether.refs.index import DEFAULT_DB, RefIndex

MAX_DEPTH = 4
PER_LEVEL = 14          # boxes drawn in one column


@dataclass
class Graph:
    levels: list[list[str]] = field(default_factory=list)      # levels[0] is the selection
    edges: list[tuple[str, str, str]] = field(default_factory=list)   # (from, to, kind)
    hidden: int = 0                                           # referrers there was no room to draw
    reason: str = ""
    labels: dict[str, str] = field(default_factory=dict)      # path -> name to show instead
    bad: set[str] = field(default_factory=set)                # paths that need attention


def walk(target: str, depth: int, db: Path | str = DEFAULT_DB) -> Graph:
    """Breadth first, each file drawn once at its shortest distance. Loops add an edge, not a box."""
    target = os.path.abspath(target)
    graph = Graph([[target]])
    if not Path(db).is_file():
        graph.reason = NO_INDEX
        return graph
    index = RefIndex(db)
    try:
        if index.indexed_at() is None:
            graph.reason = NO_INDEX
            return graph
        seen = {target}
        for _ in range(min(max(depth, 1), MAX_DEPTH)):
            level: list[str] = []
            for node in graph.levels[-1]:
                for hit in index.refs_to(node, limit=200):
                    if hit.src not in seen:
                        if len(level) >= PER_LEVEL:
                            graph.hidden += 1
                            continue
                        seen.add(hit.src)
                        level.append(hit.src)
                    edge = (hit.src, node, hit.kind)
                    if edge not in graph.edges:
                        graph.edges.append(edge)
            if not level:
                break
            graph.levels.append(level)
    finally:
        index.close()
    if len(graph.levels) == 1:
        graph.reason = "Nothing in the index points here."
    return graph
