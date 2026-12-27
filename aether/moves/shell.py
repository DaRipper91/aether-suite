"""The same step as a terminal command. Shown, never run."""
from __future__ import annotations

from shlex import quote

from aether.moves.types import (
    CopyOp,
    EditOp,
    LinkOp,
    MkdirOp,
    MoveOp,
    Op,
    PhoneCleanOp,
    PhoneCopyOp,
    RelinkOp,
    TrashOp,
    UnlinkOp,
)


def line(op: Op) -> str:
    if isinstance(op, PhoneCopyOp):
        return f"cp -r -n -T -- {quote(op.src)} {quote(op.dst)}"
    if isinstance(op, PhoneCleanOp):
        return f"# remove the half-copied files under {quote(op.dst)}"
    if isinstance(op, TrashOp):
        return f"gio trash -- {quote(op.src)}"
    if isinstance(op, CopyOp):
        return f"cp -a -n -T -- {quote(op.src)} {quote(op.dst)} && gio trash -- {quote(op.src)}"
    if isinstance(op, RelinkOp):
        return f"ln -sfn -- {quote(op.new)} {quote(op.link)}"
    if isinstance(op, LinkOp):
        return f"ln -s -- {quote(op.target)} {quote(op.path)}"
    if isinstance(op, UnlinkOp):
        return f"rm -- {quote(op.path)}"
    if isinstance(op, EditOp):
        if op.restore:
            return f"# put back the earlier {quote(op.file)}"
        return "; ".join(f"# edit {quote(op.file)}: line {h.line}, {h.old} -> {h.new}" for h in op.hunks)
    if isinstance(op, MoveOp):
        return f"mv -n -T -- {quote(op.src)} {quote(op.dst)}"
    if isinstance(op, MkdirOp):
        return f"mkdir -- {quote(op.path)}"
    return f"rmdir -- {quote(op.path)}"
