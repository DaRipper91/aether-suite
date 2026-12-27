"""Every precondition. Read-only, and run both when planning and again just before each step."""
from __future__ import annotations

import os
import re
import stat
import unicodedata
from collections.abc import Iterable
from pathlib import Path

from aether.moves import crossdrive, phone, procs, rewrite, trash, walk
from aether.moves.types import (
    CopyOp,
    EditOp,
    Issue,
    LinkOp,
    MkdirOp,
    MoveOp,
    Op,
    PhoneCleanOp,
    PhoneCopyOp,
    RelinkOp,
    RestoreOp,
    RmdirOp,
    TrashOp,
    UnlinkOp,
)
from aether.moves.zones import Zones, under
from aether.refs.common import is_secret_path

MAX_BATCH = 1000
TRACKED_NAME = re.compile(r"[A-Za-z0-9_.@+=,~%/-]+")        # what the reference index can see
MOUNTINFO = "/proc/self/mountinfo"


def _no(code: str, path: str, message: str) -> Issue:
    return Issue("refuse", code, path, message)


def mount_points() -> list[str]:
    try:
        lines = Path(MOUNTINFO).read_text(errors="surrogateescape").splitlines()
    except OSError:
        return []
    return [re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), line.split()[4]) for line in lines]


def _name_issues(dst: str, src: str) -> list[Issue]:
    name, parent = os.path.basename(dst), os.path.dirname(dst)
    if (name in ("", ".", "..") or name != name.strip() or any(unicodedata.category(c) == "Cc" for c in name)
            or len(os.fsencode(name)) > 255 or len(os.fsencode(dst)) > 4095):
        return [_no("bad-name", dst, "That name cannot be used.")]
    if unicodedata.normalize("NFC", name) != name:
        return [_no("name-not-nfc", dst, "That name is spelled with separate accent marks.")]
    folded = unicodedata.normalize("NFC", name).casefold()
    try:
        siblings = os.listdir(parent)
    except OSError:
        return []
    for other in siblings:
        path = os.path.join(parent, other)
        if other != name and path != src and unicodedata.normalize("NFC", other).casefold() == folded:
            return [_no("case-collision", dst, f"{other} is already there and differs only in case or accents.")]
    return []


def _repo_of(path: str, home: str) -> str:
    probe = os.path.dirname(path)
    while under(probe, home):
        if os.path.exists(os.path.join(probe, ".git")):
            return probe
        probe = os.path.dirname(probe)
    return ""


def _parent_issues(parent: str) -> list[Issue]:
    if os.path.realpath(parent) != parent:
        return [_no("parent-is-symlink", parent, f"Use the real folder: {os.path.realpath(parent)}")]
    if not os.path.isdir(parent):
        return [_no("dest-parent-missing", parent, "That folder does not exist.")]
    if not os.access(parent, os.W_OK | os.X_OK):
        return [_no("no-permission", parent, "You cannot write in that folder.")]
    return []


def _move(op: MoveOp, zones: Zones, busy: list[str], undo: bool, freed: set[str]) -> list[Issue]:
    src, dst = op.src, op.dst
    src_parent, dst_parent = os.path.dirname(src), os.path.dirname(dst)
    to_trash, from_trash = isinstance(op, TrashOp), isinstance(op, RestoreOp)
    out = ([] if from_trash else zones.check(src, True)) + ([] if to_trash else zones.check(dst, False))
    if any(i.level == "refuse" for i in out):
        return out
    for side in ([dst] if to_trash else [src] if from_trash else []) + \
            ([op.trash] if isinstance(op, CopyOp) else []):
        if part := trash.linked(side):
            return [_no("trash-is-symlink", part, "The Trash is not a plain folder.")]
    if src == dst:
        return [_no("same-path", src, "It is already there.")]
    if under(dst_parent, src):
        return [_no("into-own-subtree", dst, "A folder cannot go inside itself.")]
    try:
        st = os.lstat(src)
    except OSError:
        return [_no("source-missing", src, "It is no longer there.")]
    out += _parent_issues(src_parent)
    if not to_trash:
        out += _parent_issues(dst_parent)
    if os.path.lexists(dst) and dst not in freed:
        same_file = os.path.samestat(os.lstat(dst), st) and os.path.basename(src).casefold() == \
            os.path.basename(dst).casefold() and src_parent == dst_parent
        out.append(_no("case-insensitive-fs" if same_file else "dest-exists", dst, "Something is already there."))
    if any(i.level == "refuse" for i in out):
        return out
    if not (undo or to_trash or from_trash):   # undo gives back a name that already existed
        out += _name_issues(dst, src)
        if not (TRACKED_NAME.fullmatch(src) and TRACKED_NAME.fullmatch(dst)):
            out.append(Issue("warn", "untracked-name", src,
                             "The reference index cannot see paths like this, so nothing that names it was checked.",
                             True))
    if not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode)):
        out.append(_no("special-file", src, "Sockets, pipes and devices are not moved."))
    if st.st_uid != os.getuid():
        out.append(Issue("warn", "not-owner", src, "It belongs to another user. Their running programs "
                                                   "cannot be checked.", True))
    if stat.S_ISDIR(st.st_mode) and src_parent != dst_parent and not os.access(src, os.W_OK):
        out.append(_no("no-permission", src, "The folder is read-only."))
    if stat.S_ISLNK(st.st_mode) and src_parent != dst_parent and not os.path.isabs(os.readlink(src)):
        out.append(Issue("warn", "relative-link-moves", src, "This relative link will point somewhere else.", True))
    if st.st_dev != os.lstat(src_parent).st_dev:
        out.append(_no("mount-or-subvolume-root", src, "It is a mount point or subvolume."))
    elif isinstance(op, CopyOp):
        out += _copy_issues(op)
    elif os.lstat(src_parent).st_dev != trash.device(dst_parent):
        out.append(_no("cross-device", dst, "These are now on different filesystems."))
    if any(under(m, src) for m in mount_points()):
        out.append(_no("contains-mount", src, "Something is mounted on or inside it."))
    if any(under(src, b) or under(b, src) for b in busy):
        out.append(_no("busy-in-app", src, "It is open in Aether."))
    if stat.S_ISDIR(st.st_mode):
        git = os.path.join(src, ".git")
        if os.path.isfile(git):
            out.append(_no("git-worktree", src, "A git worktree or submodule: use git to move it."))
        elif os.path.isdir(os.path.join(git, "worktrees")) and os.listdir(os.path.join(git, "worktrees")):
            out.append(_no("repo-has-worktrees", src, "Its worktrees hold paths back into it."))
    before, after = _repo_of(src, zones.home), _repo_of(dst, zones.home)
    if before and before != after:
        code = "changes-repo" if after else "leaves-repo"
        out.append(Issue("warn", code, src, "Git in the old repository will show this as deleted.", True))
    if any(i.level == "refuse" for i in out):
        return out                             # no point walking a folder or scanning processes
    if stat.S_ISDIR(st.st_mode):
        found = walk.walk_tree(src)
        for i in found:
            if i.code == "contains-foreign-owner":
                i = Issue("warn", i.code, i.path, "Some of it belongs to another user.", True)
            if i.level == "refuse" or i.needs_ack or src_parent != dst_parent:
                out.append(i)
    users = procs.in_use(src)
    if users is None:
        out.append(_no("cannot-check-processes", src, "The process list cannot be read."))
    elif users:
        who = ", ".join(f"{name} (pid {pid})" for pid, name in users[:5])
        out.append(_no("in-use", src, f"In use by {who}. Close it or cd out first."))
    return out


def _copy_issues(op: CopyOp) -> list[Issue]:
    out = [Issue("warn", "cross-device", op.dst, "Another filesystem: it is copied, checked, and the original "
                                                 "goes to the Trash. Ownership and some permissions may change.", True)]
    try:
        total, linked = crossdrive.sizes(op.src)
        secret = any(is_secret_path(p) for p in crossdrive.entries(op.src))
        space = os.statvfs(os.path.dirname(op.dst))
    except OSError as exc:
        return [_no("unreadable-subtree", op.src, f"Cannot read all of it: {exc}")]
    if linked:
        out.append(_no("hard-linked", linked, "A copy would split this hard-linked file."))
    if total > space.f_bavail * space.f_frsize:
        out.append(_no("no-space", op.dst, "Not enough room there."))
    if secret:
        out.append(Issue("warn", "secret-copy", op.src, "A secret file will be written to the other drive, and "
                                                        "the original stays in the Trash.", True))
    if not trash.writable(op.trash):
        out.append(_no("trash-not-usable", op.src, "Its Trash cannot be written, so the original could not go there."))
    if trash.device(op.trash) != os.lstat(os.path.dirname(op.src)).st_dev:
        out.append(_no("trash-other-filesystem", op.src, "There is no Trash on that filesystem."))
    return out


def _rewrite_issues(op: RelinkOp | EditOp, zones: Zones, busy: list[str]) -> list[Issue]:
    relinking = isinstance(op, RelinkOp)
    final, was = (op.link, op.link_id) if relinking else (op.file, op.file_id)
    out = zones.check(final, False)
    if any(i.level == "refuse" for i in out):
        return out
    path = final if os.path.lexists(final) else op.at
    if any(under(path, b) or under(final, b) for b in busy):
        return [_no("busy-in-app", path, "It is open in Aether.")]
    if os.path.realpath(os.path.dirname(path)) != os.path.dirname(path):
        return [_no("parent-is-symlink", path, "Its folder is reached through a link.")]
    if not relinking:
        users = procs.in_use(path)
        if users is None:
            return [_no("cannot-check-processes", path, "The process list cannot be read.")]
        if users:
            return [_no("in-use", path, f"In use by {users[0][1]} (pid {users[0][0]}).")]
    try:
        if relinking:
            same = os.readlink(path) == op.old
        else:
            same = rewrite.sha(rewrite.read(path)) == op.sha_before and os.lstat(path).st_ino == was.ino
    except OSError:
        same = False
    return out if same else [_no("pointer-file-changed", path, "It changed after the plan was made.")]


def _link_issues(op: LinkOp | UnlinkOp, zones: Zones, freed: set[str]) -> list[Issue]:
    out = zones.check(op.path, False)
    if any(i.level == "refuse" for i in out):
        return out
    out += _parent_issues(os.path.dirname(op.path))
    if isinstance(op, LinkOp):
        if os.path.lexists(op.path) and op.path not in freed:
            out.append(_no("dest-exists", op.path, "Something is already there."))
        if op.want:
            master = os.path.join(os.path.dirname(op.path), op.target)
            try:
                same = rewrite.sha(rewrite.read(master)) == op.want
            except OSError:
                same = False
            if not same:
                out.append(_no("source-changed", master, "It changed after the plan was made."))
    elif not os.path.islink(op.path) or os.readlink(op.path) != op.target:
        out.append(_no("undo-changed", op.path, "It is no longer the link that was made."))
    return out


def check_op(op: Op, zones: Zones, busy: Iterable[str] = (), undo: bool = False,
             freed: Iterable[str] = ()) -> list[Issue]:
    """``freed``: names an earlier step of the same plan will have emptied by the time this one runs."""
    busy, freed = [os.path.abspath(b) for b in busy], set(freed)
    if isinstance(op, PhoneCopyOp | PhoneCleanOp):
        return phone.check(op, zones, freed)
    if isinstance(op, MoveOp):
        return _move(op, zones, busy, undo, freed)
    if isinstance(op, LinkOp | UnlinkOp):
        return _link_issues(op, zones, freed)
    if isinstance(op, RelinkOp | EditOp):
        return _rewrite_issues(op, zones, busy)
    out = zones.check(op.path, isinstance(op, RmdirOp))
    if any(i.level == "refuse" for i in out):
        return out
    out += _parent_issues(os.path.dirname(op.path))
    if isinstance(op, MkdirOp):
        if os.path.lexists(op.path):
            out.append(_no("dest-exists", op.path, "Something is already there."))
        elif not any(i.level == "refuse" for i in out):
            out += _name_issues(op.path, "")
    else:
        if os.path.islink(op.path) or not os.path.isdir(op.path):
            out.append(_no("undo-changed", op.path, "It is no longer the folder that was made."))
        elif os.listdir(op.path):
            out.append(_no("undo-not-empty", op.path, "The folder has things in it now."))
    return out


def freed_before(ops, n: int) -> set[str]:
    """Names that the steps before step ``n`` take something away from."""
    out = {o.src if isinstance(o, MoveOp) else o.path for o in ops[:n] if isinstance(o, MoveOp | UnlinkOp)}
    return out | {o.dst for o in ops[:n] if isinstance(o, PhoneCleanOp)}


def check_batch(ops: list[Op]) -> list[Issue]:
    if len(ops) > MAX_BATCH:
        return [_no("batch-too-big", "", f"More than {MAX_BATCH} steps at once.")]
    sources = [o.src for o in ops if isinstance(o, MoveOp)]
    targets = [o.dst if isinstance(o, MoveOp) else o.path for o in ops if isinstance(o, MoveOp | MkdirOp | RmdirOp)]
    for i, a in enumerate(sources):
        if any(under(a, b) for j, b in enumerate(sources) if i != j):
            return [_no("batch-overlap", a, "One item is inside another, or listed twice.")]
    copies = [o for o in ops if isinstance(o, PhoneCopyOp)]
    if any(under(a.src, b.src) for i, a in enumerate(copies) for j, b in enumerate(copies) if i != j):
        return [_no("batch-overlap", copies[0].src, "One item is inside another, or listed twice.")]
    targets += [o.dst.casefold() for o in copies]
    if len(set(targets)) != len(targets) or set(targets) & set(sources):
        return [_no("batch-overlap", "", "Two steps want the same name.")]
    return []
