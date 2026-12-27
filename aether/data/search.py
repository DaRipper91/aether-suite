"""Find in files, through ``rg``. No Qt. Fixed text, not a pattern; hidden and ignored files are skipped."""
from __future__ import annotations

import os
import subprocess
import threading

from aether.refs.common import is_secret_path, redact

LIMIT = 500
TIMEOUT = 20.0
_RG = ["rg", "--no-config", "--line-number", "--no-heading", "--null", "--color=never", "--fixed-strings",
       "--smart-case", "--max-columns=200", "--max-columns-preview", "--max-count=20"]


def search(folder: str, query: str, limit: int = LIMIT, timeout: float = TIMEOUT) -> tuple[list[tuple], str]:
    """([(path, line, text)], note). A file that holds secrets is listed once, without its text."""
    if not query.strip():
        return [], ""
    if not os.path.isdir(folder):
        return [], "That folder is not there."
    try:
        proc = subprocess.Popen([*_RG, "-e", query, "--", folder], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    except OSError:
        return [], "Find in files needs rg (ripgrep), which was not found."
    hits: list[tuple] = []
    secret: set[str] = set()
    note = ""
    late = threading.Event()

    def stop() -> None:
        late.set()
        proc.kill()

    timer = threading.Timer(timeout, stop)
    timer.start()
    try:
        for raw in proc.stdout:
            path, _, rest = raw.decode("utf-8", "replace").rstrip("\n").partition("\0")
            number, _, text = rest.partition(":")
            if not number.isdigit():
                continue
            if is_secret_path(path):
                if path not in secret:
                    secret.add(path)
                    hits.append((path, 0, "(holds secrets: text not shown)"))
            else:
                hits.append((path, int(number), redact(text.strip())))
            if len(hits) >= limit:
                note = f"Stopped at {limit} matches."
                break
    finally:
        timer.cancel()
        proc.kill()
        proc.stdout.close()
        proc.wait()
    if late.is_set():
        note = "Stopped after taking too long: search a smaller folder."
    return hits, note
