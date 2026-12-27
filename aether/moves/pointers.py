"""What names the paths being moved, from the reference index, and which of it can be updated."""
from __future__ import annotations

import os
import time

from aether.moves import rewrite
from aether.moves.types import CopyOp, Issue, MoveOp, Op, Pointer, TrashOp
from aether.moves.zones import Zones, under
from aether.refs.common import is_secret_path
from aether.refs.index import RefIndex

LIMIT = 5000
STALE_AFTER = 24 * 3600


def _warn(code: str, path: str, message: str) -> Issue:
    return Issue("warn", code, path, message, True)


def _why_not(path: str, zones: Zones, moves: list[MoveOp]) -> str:
    """Why this file or link may not be touched; "" when it may."""
    if any(i.level == "refuse" for i in zones.check(rewrite.remap(path, moves), False)):
        return "in a protected place: update by hand"
    if any(path == m.src for m in moves):
        return "is itself being moved: update by hand"       # rewriting it would hide it from undo
    if any(isinstance(m, CopyOp | TrashOp) and under(path, m.src) for m in moves):
        return "moves with it: update by hand"
    name = os.path.basename(path)
    if "/projects/" in path and path.endswith(".jsonl") or "/sessions/" in path or path.endswith((".log", ".bak")) \
            or name.endswith(("_history", ".history")):
        return "history or log: left as it was"
    if any(under(path, os.path.join(zones.home, d)) for d in (".local/share", ".local/state", ".cache")):
        return "a program's own data: left as it was"
    return ""


def find(moves: list[MoveOp], index: RefIndex | None,
         zones: Zones) -> tuple[list[Pointer], list[Issue], float | None, list[Op]]:
    """(what names them, warnings, index age, rewrites on offer). Trashing offers none."""
    sources = [m.src for m in moves]
    changing = [m for m in moves if not isinstance(m, TrashOp)]
    offers: list[Op] = []
    out: list[Pointer] = []
    seen_links: set[str] = set()

    def offer(src: str, line, kind: str, dst: str, op: Op, why: str) -> None:
        offers.append(op)
        out.append(Pointer(src, line, kind, dst, why, str(len(offers))))

    for m in changing:                       # links that travel with a folder and would point elsewhere
        inner = [m.src] if os.path.islink(m.src) else rewrite.inner_links(m.src) if os.path.isdir(m.src) else []
        for link in inner:
            seen_links.add(link)
            if not (op := rewrite.relink(link, changing)) or isinstance(m, CopyOp):
                continue
            if link == m.src:
                out.append(Pointer(link, None, "symlink", op.old, "its own target would change: fix by hand"))
            else:
                offer(link, None, "symlink", op.old, op, f"would break: point it at {op.new}")

    built = index.indexed_at() if index is not None else None
    if built is None:
        return out, [_warn("no-index", "", "No reference index, so nothing that names these paths was checked.")], \
            None, offers
    issues: dict[str, Issue] = {}
    age = time.time() - built
    texts: dict[str, list] = {}
    for src in sources:
        parent = os.path.dirname(src)
        if age > STALE_AFTER or (os.path.isdir(parent) and os.stat(parent).st_mtime > built):
            issues["index-stale"] = _warn("index-stale", src, "The reference index is older than this folder. "
                                                              "Refresh it with: aether refs --refresh")
        hits = index.refs_to(src, limit=LIMIT)
        if len(hits) >= LIMIT:
            issues["pointer-check-truncated"] = _warn("pointer-check-truncated", src, "Too many references to list.")
        if os.path.islink(src):          # the link's target stays put, so only names of the link count
            hits = [h for h in hits if h.dst == src or h.dst.startswith(src + "/")]
        for h in hits:
            secret = h.note or is_secret_path(h.src)
            why = (h.note or "secret file: path only") if secret else "names the old path; update by hand"
            if secret or not changing:
                out.append(Pointer(h.src, h.line, h.kind, h.dst, why))
            elif blocked := _why_not(h.src, zones, moves):
                out.append(Pointer(h.src, h.line, h.kind, h.dst, blocked))
            elif h.kind == "symlink":
                if h.src in seen_links:
                    continue
                seen_links.add(h.src)
                if op := rewrite.relink(h.src, changing):
                    offer(h.src, None, h.kind, h.dst, op, f"would break: point it at {op.new}")
                else:
                    out.append(Pointer(h.src, h.line, h.kind, h.dst, "points through another link"))
            elif h.kind == "path" and h.line:
                texts.setdefault(h.src, []).append(h)
            else:
                out.append(Pointer(h.src, h.line, h.kind, h.dst, why))
    for path, hits in texts.items():
        op, why = rewrite.edit(path, [h.line for h in hits], changing, zones.home)
        if op:
            offer(path, hits[0].line, "path", hits[0].dst, op,
                  "can be updated: line " + ", ".join(str(n) for n in sorted({h.line for h in op.hunks})))
        else:
            out += [Pointer(path, h.line, h.kind, h.dst, why) for h in hits]
    return out, list(issues.values()), age, offers
