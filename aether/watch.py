"""Notice new files in a few chosen places. No Qt; moves nothing.

Only the folders' own top level is listed, on a timer. What was there when watching began is never
reported, and a file is reported once it has stopped changing."""
from __future__ import annotations

import json
import os
from fnmatch import fnmatch
from pathlib import Path

from aether.agentcfg.finder import _classify
from aether.mapview.layout import Rules

PARTIAL = (".part", ".crdownload", ".partial", ".tmp", ".download", "~")


def default_state() -> Path:
    state = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return Path(state) / "aether" / "watch.json"


class Watcher:
    def __init__(self, state_file: Path | None = None) -> None:
        self._file = state_file or default_state()
        try:
            data = json.loads(self._file.read_text(encoding="utf-8"))
            self._known = {k: set(v) for k, v in data.items()}
        except (OSError, ValueError, AttributeError, TypeError):
            self._known = {}
        self._pending: dict[str, tuple[int, int]] = {}

    def poll(self, kind: str, folder: str) -> list[str]:
        """Paths that appeared in ``folder`` since watching began and have settled."""
        key = f"{kind}:{folder}"
        try:
            with os.scandir(folder) as found:
                now = {e.name: e for e in found if not e.name.endswith(PARTIAL) and not e.name.startswith(".aether-")}
        except OSError:
            return []
        if key not in self._known:
            self._known[key] = set(now)
            self._save()
            return []
        known = self._known[key]
        out, changed = [], bool(known - set(now))
        known &= set(now)
        for name in sorted(set(now) - known):
            try:
                st = now[name].stat(follow_symlinks=False)
            except OSError:
                continue
            stamp, path = (st.st_size, st.st_mtime_ns), f"{kind}:{now[name].path}"
            if self._pending.get(path) != stamp:
                self._pending[path] = stamp
                continue
            del self._pending[path]
            known.add(name)
            changed = True
            out.append(now[name].path)
        if changed:
            self._save()
        return out

    def _save(self) -> None:
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = self._file.with_suffix(".tmp")
            tmp.write_text(json.dumps({k: sorted(v) for k, v in self._known.items()}), encoding="utf-8")
            os.replace(tmp, self._file)
        except OSError:
            pass                                     # the next start takes a fresh baseline


def stray(path: str, rules: Rules) -> tuple[str, str] | None:
    """(what it is, where a layout rule says it belongs or "") for an agent file out of its place."""
    name = os.path.basename(path)
    skill = os.path.isdir(path) and os.path.isfile(os.path.join(path, "SKILL.md"))
    hit = ("skill folder", "") if skill else _classify(path, name)
    if hit is None:
        return None
    what = hit[0] if skill else f"{hit[0]} file"
    for pattern, folder in rules.named:
        if fnmatch(name, pattern):
            if path == folder or path.startswith(folder.rstrip("/") + "/"):
                return None
            return what, folder
    return what, ""
