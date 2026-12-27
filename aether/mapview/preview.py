"""The first lines of a file for the inspector. Secret-bearing files are never shown."""
from __future__ import annotations

import os
import stat

from aether.refs.common import SECRET_CONTENT_RE, is_secret_path

MAX_BYTES = 64_000
MAX_LINES = 40


def preview(path: str) -> tuple[str, str]:
    """(text, reason). ``text`` is empty when ``reason`` says why nothing is shown."""
    real = os.path.realpath(path)      # a harmless-looking link may lead to a secret file
    if is_secret_path(path) or is_secret_path(real):
        return "", "Secret file: path only."
    try:
        if not stat.S_ISREG(os.stat(real).st_mode):   # a pipe or socket would block the window
            return "", "No preview for this kind of entry."
        with open(real, "rb") as fh:
            data = fh.read(MAX_BYTES)
    except OSError:
        return "", "Cannot be read."
    if b"\0" in data:
        return "", "Binary file."
    text = data.decode("utf-8", errors="replace")
    if SECRET_CONTENT_RE.search(text):
        return "", "Looks like it holds a credential: not shown."
    return "\n".join(text.splitlines()[:MAX_LINES]), "" if text else "Empty file."
