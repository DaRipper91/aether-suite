"""A bounded look through a folder that is about to move."""
from __future__ import annotations

import os
import stat
import time

from aether.moves.types import Issue

MAX_ENTRIES = 200_000
MAX_SECONDS = 10.0


def walk_tree(root: str, max_entries: int | None = None, max_seconds: float = MAX_SECONDS) -> list[Issue]:
    """Refusals for what must not be carried along, and a warning for links that would break."""
    limit = MAX_ENTRIES if max_entries is None else max_entries
    dev, uid, started, count = os.lstat(root).st_dev, os.getuid(), time.monotonic(), 0
    out: dict[str, Issue] = {}

    def add(code: str, path: str, message: str, level: str = "refuse", ack: bool = False) -> None:
        out.setdefault(code, Issue(level, code, path, message, ack))

    todo = [root]
    while todo:
        folder = todo.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            add("unreadable-subtree", folder, "A folder inside cannot be read, so it cannot be checked.")
            continue
        for e in entries:
            count += 1
            if count > limit or time.monotonic() - started > max_seconds:
                add("too-big-to-check", root, "Too big to check. Move it from the terminal if you are sure.")
                return list(out.values())
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                add("unreadable-subtree", e.path, "Something inside cannot be read.")
                continue
            if st.st_uid != uid:
                add("contains-foreign-owner", e.path, "It holds files owned by another user.")
            if e.name == ".git" and stat.S_ISREG(st.st_mode):
                add("git-worktree", e.path, "It holds a git worktree or submodule.")
            if stat.S_ISDIR(st.st_mode):
                if st.st_dev != dev:
                    add("contains-mount", e.path, "It holds a mount point or subvolume.")
                else:
                    todo.append(e.path)
            elif stat.S_ISLNK(st.st_mode):
                target = os.readlink(e.path)
                if not os.path.isabs(target):
                    end = os.path.normpath(os.path.join(folder, target))
                    if end != root and not end.startswith(root + "/"):
                        add("relative-link-moves", e.path,
                            "A relative link inside points outside and will break.", "warn", True)
            elif not stat.S_ISREG(st.st_mode):
                add("contains-special", e.path, "It holds a socket, pipe or device a program may be using.")
    return list(out.values())
