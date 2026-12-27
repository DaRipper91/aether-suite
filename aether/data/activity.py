"""Activity source: recent events, newest first, from Aether's moves, your repositories and Mímir's journal.

Hexmind's status address gives no history, so it is not here. A source that cannot be read is named in
``notes`` and the others still show. Read only."""
from __future__ import annotations

import os
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aether.data import repos
from aether.data.source import DEFAULT_TIMEOUT, Source, get_json
from aether.moves import journal
from aether.refs.common import redact

LIMIT = 12
PER_REPO = 3
SINCE = "14.days"


def moves(root: Path) -> list[dict]:
    out = []
    for batch in journal.batches(root)[-LIMIT:]:
        try:
            when = datetime.strptime(batch[:15], "%Y%m%dT%H%M%S").replace(tzinfo=UTC).timestamp()
            plan = journal.load_plan(root, batch)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        state = journal.state(root, batch)
        tail = "" if state == "closed" else f" ({state or 'unfinished'})"
        out.append({"when": when, "source": "Aether", "text": f"{plan.kind}: {len(plan.ops)} step(s){tail}"})
    return out


def commits(projects: str) -> list[dict]:
    out = []
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
    for repo in repos.find(projects):
        try:
            text = subprocess.run([*repos._GIT, "-C", repo, "log", f"-{PER_REPO}", f"--since={SINCE}",
                                   "--no-show-signature", "--format=%ct%x09%s"], capture_output=True, check=True,
                                  timeout=repos.GIT_TIMEOUT, env=env).stdout.decode("utf-8", "replace")
        except (OSError, subprocess.SubprocessError):
            continue                                        # no commits yet, or unreadable
        for line in text.splitlines():
            stamp, _, subject = line.partition("\t")
            if stamp.isdigit():
                out.append({"when": float(stamp), "source": os.path.basename(repo), "text": redact(subject)[:100],
                            "path": repo})
    return out


def mimir(entries: list) -> list[dict]:
    out = []
    for e in entries[-LIMIT:]:
        try:
            when = time.mktime(time.strptime(e["ts"], "%Y-%m-%d %H:%M:%S"))
            what = f"{e['op']} {os.path.basename(str(e.get('path', '')))}".strip()
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        out.append({"when": when, "source": "Mímir", "text": redact(what)[:100]})
    return out


class ActivitySource(Source):
    name = "activity"

    def __init__(self, projects: str | Path, mimir_url: str = "http://127.0.0.1:8766", token: str = "",
                 moves_root: Path | None = None, timeout: float = DEFAULT_TIMEOUT) -> None:
        self._projects = str(projects)
        self._url = mimir_url.rstrip("/") + "/api/mimir/journal"
        self._token, self._timeout = token, timeout
        self._root = moves_root

    def _fetch(self) -> dict[str, Any]:
        notes: list[str] = []
        events: list[dict] = []
        readers = (("Aether's moves", lambda: moves(self._root or journal.default_root())),
                   ("repositories", lambda: commits(self._projects)),
                   ("Mímir", lambda: mimir(get_json(self._url, self._token, self._timeout,
                                                    header="X-Mimir-Token").get("entries", []))))
        for label, read in readers:
            try:
                events += read()
            except Exception:  # noqa: BLE001 - one unreadable source must not hide the rest
                notes.append(f"{label} not read")
        events.sort(key=lambda e: e["when"], reverse=True)
        return {"events": events[:LIMIT], "notes": notes}
