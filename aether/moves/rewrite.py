"""Updating what names a moved path: symlinks and plain-text files. Planned here, run by the engine."""
from __future__ import annotations

import hashlib
import os
import re
import stat

from aether.moves import fsops
from aether.moves.types import EditOp, Hunk, MoveOp, RelinkOp
from aether.moves.zones import under
from aether.refs.common import SECRET_CONTENT_RE, is_secret_path

MAX_BYTES = 1_000_000


def remap(path: str, moves: list[MoveOp]) -> str:
    for m in moves:
        if under(path, m.src):
            return m.dst + path[len(m.src):]
    return path


def read(path: str) -> bytes:
    with open(path, "rb", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW)) as fh:
        data = fh.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:                    # a cut-off copy must never be written back
        raise OSError(f"{path} is too large to edit")
    return data


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def forms(path: str, home: str) -> list[str]:
    if not under(path, home):
        return [path]
    rel = path[len(home):]
    return [path, "~" + rel, "$HOME" + rel, "${HOME}" + rel]


def replaced(data: bytes, hunks) -> bytes:
    """``data`` with each hunk applied to its own line; every other byte stays."""
    lines = data.split(b"\n")
    for h in hunks:
        # the old path, not followed by anything that would make it a longer name
        pattern = re.escape(os.fsencode(h.old)) + rb"(?![A-Za-z0-9_@+=,~%-]|\.[A-Za-z0-9_])"
        new = os.fsencode(h.new)
        lines[h.line - 1] = re.sub(pattern, lambda _m, new=new: new, lines[h.line - 1])
    return b"\n".join(lines)


def edit(path: str, numbers: list[int], moves: list[MoveOp], home: str) -> tuple[EditOp | None, str]:
    """(the edit, "") or (None, why this file is only reported)."""
    try:
        st = os.lstat(path)
        if is_secret_path(path):
            return None, "secret file: update by hand"
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_uid != os.getuid() or st.st_size > MAX_BYTES:
            return None, "not a small plain file of yours: update by hand"
        if any(a != "security.selinux" for a in os.listxattr(path, follow_symlinks=False)):
            return None, "has extended attributes: update by hand"
        data = read(path)
        text = data.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None, "cannot be read as text: update by hand"
    if "\0" in text[:4096] or SECRET_CONTENT_RE.search(text):
        return None, "looks binary or holds a credential: update by hand"
    lines = data.split(b"\n")
    hunks = []
    for n in sorted(set(numbers)):
        if not 0 < n <= len(lines):
            continue
        for m in moves:
            for old, new in zip(forms(m.src, home), forms(m.dst, home), strict=False):
                hunk = Hunk(n, old, new)
                if os.fsencode(old) in lines[n - 1] and replaced(data, [hunk]) != data:
                    hunks.append(hunk)
    if not hunks:
        return None, "the line no longer names it: check by hand"
    after = replaced(data, hunks)
    return EditOp(remap(path, moves), path, fsops.identity(path), sha(data), sha(after), tuple(hunks)), ""


def relink(link: str, moves: list[MoveOp]) -> RelinkOp | None:
    """The new target a link needs after ``moves``, or None when it stays right."""
    try:
        old = os.readlink(link)
    except OSError:
        return None
    here = remap(link, moves)
    aim = os.path.normpath(os.path.join(os.path.dirname(link), old))
    there = remap(aim, moves)
    new = there if os.path.isabs(old) else os.path.relpath(there, os.path.dirname(here))
    unmoved = os.path.normpath(os.path.join(os.path.dirname(here), old))
    if new == old or unmoved == there:
        return None
    return RelinkOp(here, link, old, new, fsops.identity(link))


def inner_links(folder: str, limit: int = 2000) -> list[str]:
    out = []
    for base, dirs, files in os.walk(folder):
        out += [p for n in (*dirs, *files) if os.path.islink(p := os.path.join(base, n))]
        if len(out) >= limit:
            break
    return out
