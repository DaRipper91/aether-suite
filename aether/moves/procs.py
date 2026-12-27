"""Which of the user's processes are using something under a path."""
from __future__ import annotations

import contextlib
import os
from pathlib import Path

PROC = "/proc"


def in_use(path: str) -> list[tuple[int, str]] | None:
    """(pid, name) of each process with a working folder, program, open file or mapping at or under
    ``path``. None when the process list itself cannot be read."""
    try:
        pids = [p for p in os.listdir(PROC) if p.isdigit()]
    except OSError:
        return None
    if not pids:
        return None
    inside = path + "/"
    found = []
    for pid in pids:
        base = f"{PROC}/{pid}"
        try:
            if os.stat(base).st_uid != os.getuid():
                continue
        except OSError:
            continue
        links = [f"{base}/cwd", f"{base}/exe", f"{base}/root"]
        with contextlib.suppress(OSError):         # gone, or a sandboxed process that hides it
            links += [f"{base}/fd/{n}" for n in os.listdir(f"{base}/fd")]
        targets = []
        for link in links:
            try:
                targets.append(os.readlink(link))
            except OSError:
                continue
        with contextlib.suppress(OSError, IndexError):
            targets += [line.split(None, 5)[5].rstrip("\n") for line in Path(base, "maps").read_text(
                errors="surrogateescape").splitlines() if "/" in line]
        if any(t == path or t.startswith(inside) for t in targets):
            try:
                name = Path(base, "comm").read_text().strip()
            except OSError:
                name = "?"
            found.append((int(pid), name))
    return found
