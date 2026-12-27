"""Short labels for paths, so a phone is told ``Aether`` and not ``/home/you/Projects/Aether``. No Qt."""
from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import PurePosixPath

MAX_PARTS = 4
_ABSOLUTE = re.compile(r"(?<![\w.~:/])/(?:[^\s'\"<>|:,;()\[\]{}]+/)*([^\s'\"<>|:,;()\[\]{}/]+)/?")


def labels(paths: Iterable[str]) -> dict[str, str]:
    """path -> label. The folder name, or ``parent/name`` (and so on) only where two paths would share one."""
    unique = sorted({str(p).rstrip("/") or "/" for p in paths if p})
    parts = {p: [x for x in PurePosixPath(p).parts if x != "/"] for p in unique}
    out: dict[str, str] = {}
    for path in unique:
        mine = parts[path]
        take = 1
        while take < min(len(mine), MAX_PARTS) and any(
                other != path and parts[other][-take:] == mine[-take:] for other in unique):
            take += 1
        out[path] = "/".join(mine[-take:]) or "/"
    return out


def scrub(value, home: str):
    """Every string inside ``value`` with the home folder written as ``~``, so no absolute home path leaves."""
    if isinstance(value, str):
        return value.replace(home, "~") if home and home != "/" else value
    if isinstance(value, list):
        return [scrub(v, home) for v in value]
    if isinstance(value, dict):
        return {k: scrub(v, home) for k, v in value.items()}
    return value


def strip_paths(text: str) -> str:
    """Every absolute path in ``text`` reduced to its last component. For error messages, which name files."""
    return _ABSOLUTE.sub(lambda m: m.group(1), text)
