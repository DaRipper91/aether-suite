"""Extra facts painted on the Map: git state and age. Looking must never change the repository."""
from __future__ import annotations

import os
import subprocess
import time

STALE_DAYS = 180
_GIT = ["git", "-c", "core.fsmonitor=false"]     # a repo's config must not make us run its program


def git_changes(folder: str) -> dict[str, str]:
    """Absolute path to "changed" or "new" for everything git reports in the checkout holding ``folder``.
    Folders on the way to such a file are marked too. Empty outside a checkout."""
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}      # status would otherwise rewrite the index

    def run(*args: str) -> bytes:
        return subprocess.run([*_GIT, "-C", folder, *args], capture_output=True, check=True,
                              timeout=20, env=env).stdout

    try:
        top = run("rev-parse", "--show-toplevel").decode("utf-8", "replace").rstrip("\n")
        raw = run("status", "--porcelain", "-z", "--untracked-files=normal")
    except (OSError, subprocess.SubprocessError):
        return {}
    out: dict[str, str] = {}
    entries = iter(raw.decode("utf-8", "replace").split("\0"))
    for entry in entries:
        if len(entry) < 4:
            continue
        code, rel = entry[:2], entry[3:]
        if "R" in code or "C" in code:
            next(entries, None)                          # the old name follows a rename or copy
        state = "new" if code == "??" else "changed"
        path = os.path.join(top, rel.rstrip("/"))
        out[path] = state
        parent = os.path.dirname(path)
        while len(parent) >= len(top) and parent != os.path.dirname(parent):
            out[parent] = "changed" if "changed" in (state, out.get(parent)) else state
            parent = os.path.dirname(parent)
    return out


def age_days(mtime: float, now: float | None = None) -> int:
    return int(max((now or time.time()) - mtime, 0) // 86400)
