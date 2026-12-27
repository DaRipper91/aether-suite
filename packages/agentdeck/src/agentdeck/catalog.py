"""A saved catalog of what scanning reads from each markdown file, so unchanged files are not read again.

Only the frontmatter, the first body line and the warnings are kept, which is all a scan shows. Editing reads
the file itself. An entry is used only while the file's size, modification time and change time are the same;
deleting the catalog is always safe."""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable
from pathlib import Path

VERSION = 1
_entries: dict[str, list] | None = None
_used: set[str] = set()
_dirty = False


def path() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "agentdeck" / "catalog.json"


def _load() -> dict[str, list]:
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
        if data["version"] == VERSION and isinstance(data["files"], dict):
            return data["files"]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {}


def begin() -> None:
    """Start a full scan: read the saved catalog and forget which entries were used."""
    global _entries, _dirty
    _entries, _dirty = _load(), False
    _used.clear()


def lookup(file: Path, read: Callable[[Path], tuple[dict, str, list[str]]]) -> tuple[dict, str, list[str]]:
    """(frontmatter, first body line, warnings) for `file`, from the catalog when the file has not changed."""
    global _dirty
    if _entries is None:
        begin()
    try:
        st = file.stat()
    except OSError:
        return read(file)
    key, stamp = str(file), [st.st_mtime_ns, st.st_size, st.st_ctime_ns]
    hit = _entries.get(key)
    if hit and hit[0] == stamp:
        _used.add(key)
        return dict(hit[1]), hit[2], list(hit[3])
    meta, body, warns = read(file)
    first = next((line for line in body.splitlines() if line.strip()), "")
    try:  # keep it only if it comes back from JSON exactly as it went in (YAML dates, say, do not)
        same = json.loads(json.dumps(meta)) == meta
    except (TypeError, ValueError):
        same = False
    if same:
        _entries[key] = [stamp, meta, first, warns]
        _used.add(key)
        _dirty = True
    return dict(meta), first, list(warns)


def save() -> None:
    """Write the entries this scan used, if anything changed. A catalog that cannot be written is skipped."""
    if _entries is None:
        return
    keep = {k: v for k, v in _entries.items() if k in _used}
    if not _dirty and len(keep) == len(_entries):
        return
    target = path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, suffix=".tmp")  # mode 600
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"version": VERSION, "files": keep}, fh)
        os.replace(tmp, target)
    except OSError:
        pass
