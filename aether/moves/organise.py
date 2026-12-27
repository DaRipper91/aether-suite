"""One source of truth for a repo's instruction files: ``AGENTS.md``, with the others linked to it.

Only repositories, only these names, and only when nothing would be lost: a file is replaced by a
link when it is byte-for-byte the same as ``AGENTS.md``. Anything that differs is reported."""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field

from aether.moves import fsops, trash
from aether.moves.types import LinkOp, MoveOp, Op, TrashOp
from aether.moves.zones import Zones

MASTER = "AGENTS.md"
OTHERS = ("CLAUDE.md", "GEMINI.md", ".cursorrules")


@dataclass
class Findings:
    ops: list[Op] = field(default_factory=list)
    differs: list[str] = field(default_factory=list)      # left alone: they say something else
    linked: list[str] = field(default_factory=list)       # already links


def repos(folder: str, depth: int = 3) -> list[str]:
    out = []
    if os.path.isdir(os.path.join(folder, ".git")):
        out.append(folder)
    if depth:
        try:
            with os.scandir(folder) as found:
                below = sorted(e.path for e in found if e.is_dir(follow_symlinks=False) and not e.name.startswith("."))
        except OSError:
            below = []
        for path in below:
            out += repos(path, depth - 1)
    return out


def _read(path: str) -> bytes | None:
    try:
        with open(path, "rb", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW)) as fh:
            return fh.read(2_000_000)
    except OSError:
        return None


def _move(src: str, dst: str, cls=MoveOp) -> MoveOp:
    return cls(src, dst, fsops.identity(src), fsops.identity(os.path.dirname(src)),
               fsops.identity(os.path.dirname(dst)))


def look(folder: str, zones: Zones) -> Findings:
    out, taken = Findings(), set()
    for repo in repos(folder):
        master = os.path.join(repo, MASTER)
        there = [os.path.join(repo, n) for n in OTHERS if os.path.lexists(os.path.join(repo, n))]
        real = [p for p in there if os.path.isfile(p) and not os.path.islink(p)]
        out.linked += [p for p in there if os.path.islink(p)]
        if os.path.islink(master):
            continue
        source = master
        if not os.path.lexists(master):
            if not real:
                continue
            source = real.pop(0)                             # becomes AGENTS.md, with a link left behind
            out.ops.append(_move(source, master))
            out.ops.append(LinkOp(source, MASTER, fsops.identity(repo)))
        text = _read(source)
        for path in real:
            if text is None or _read(path) != text or os.lstat(path).st_size != len(text):
                out.differs.append(path)
                continue
            out.ops.append(_move(path, trash.reserve(path, zones.home, taken), TrashOp))
            want = hashlib.sha256(text).hexdigest() if source == master else ""
            out.ops.append(LinkOp(path, MASTER, fsops.identity(repo), want))
    return out
