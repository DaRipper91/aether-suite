"""How much of a document a tool reads (the second setting, next to the scan level).

The scan level decides *which files* are looked at; the read depth decides *how much of each file* is read.

  glance    metadata, the title and the first 4 KB: the bare minimum to know what a file is
  standard  the first 200 KB (what the tools did before this setting existed)
  half      standard, then on to the first half of the document
  ends      the first half plus the last quarter, leaving out a trailing index, table of contents or
            glossary, which describe the document rather than say anything
  full      the whole document byte for byte, but only when a scan of the whole file finds one of the
            keywords or key phrases you gave; without keywords, or without a hit, it reads as ``ends``

Reading is bounded by ``HARD_CAP`` so a multi-gigabyte file can never be pulled into memory.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

READ_DEPTHS = ("glance", "standard", "half", "ends", "full")
GLANCE_BYTES = 4_096
STANDARD_BYTES = 200_000
HARD_CAP = 64_000_000
SCAN_CHUNK = 1_000_000
BACK_MATTER = re.compile(
    r"^(#{1,6}\s*)?(index|table of contents|contents|glossary(\s+of\s+terms)?|list of (figures|tables))\s*$",
    re.IGNORECASE | re.MULTILINE,
)


@dataclass
class Read:
    text: str
    depth: str            # the depth actually used (``full`` can fall back to ``ends``)
    bytes_read: int
    total: int
    note: str = ""


def _slice(path: str, start: int, length: int) -> bytes:
    with open(path, "rb") as fh:
        fh.seek(start)
        return fh.read(length)


def find_keywords(path: str, keywords: list[str]) -> list[str]:
    """Scan the whole file, in chunks, for the keywords (case-insensitive); returns the ones found."""
    pending = {k.lower().encode() for k in keywords if k.strip()}
    found: set[bytes] = set()
    if not pending:
        return []
    overlap = max(len(k) for k in pending) - 1
    tail = b""
    with open(path, "rb") as fh:
        while pending:
            chunk = fh.read(SCAN_CHUNK)
            if not chunk:
                break
            hay = (tail + chunk).lower()
            for k in list(pending):
                if k in hay:
                    found.add(k)
                    pending.discard(k)
            tail = hay[-overlap:] if overlap else b""
    return sorted(k.decode(errors="replace") for k in found)


def _drop_back_matter(text: str) -> str:
    """Cut a trailing index/contents/glossary section, if one starts in the last third of the text."""
    cut = None
    for m in BACK_MATTER.finditer(text):
        if m.start() >= len(text) * 2 // 3:
            cut = m.start()
            break
    return text if cut is None else text[:cut]


def _from_line_start(data: bytes) -> bytes:
    i = data.find(b"\n")
    return data[i + 1:] if i >= 0 else data


def read_text(path: str | os.PathLike[str], depth: str = "standard", keywords: list[str] | None = None) -> Read | None:
    """Read part or all of a text file according to ``depth``. None when it cannot be read or looks binary."""
    if depth not in READ_DEPTHS:
        raise ValueError(f"read depth must be one of {READ_DEPTHS}, not {depth!r}")
    path = str(path)
    try:
        total = os.path.getsize(path)
        head = _slice(path, 0, min(total, GLANCE_BYTES))
    except OSError:
        return None
    if b"\0" in head:
        return None
    note = ""
    used = depth
    if depth == "full":
        hits = find_keywords(path, keywords or [])
        if hits:
            note = "keyword found: " + ", ".join(hits)
        else:
            used = "ends"
            note = ("full needs a keyword (--keyword) and none was given: read as ends" if not keywords
                    else "none of the keywords occur in this file: read as ends")
    try:
        if used == "glance":
            data, text = head, None
        elif used == "standard":
            data, text = _slice(path, 0, min(total, STANDARD_BYTES)), None
        elif used == "half":
            data, text = _slice(path, 0, min(total, max(STANDARD_BYTES, total // 2), HARD_CAP)), None
        elif used == "ends":
            front = _slice(path, 0, min(total, max(STANDARD_BYTES, total // 2), HARD_CAP))
            tail_start = max(len(front), total - total // 4)
            if tail_start >= total or total <= len(front) + 1:
                data, text = front, None
            else:
                back = _from_line_start(_slice(path, tail_start, min(total - tail_start, HARD_CAP)))
                data = front
                text = (front.decode("utf-8", errors="replace") + "\n" +
                        _drop_back_matter(back.decode("utf-8", errors="replace")))
        else:  # full, with a keyword hit
            data, text = _slice(path, 0, min(total, HARD_CAP)), None
            if total > HARD_CAP:
                mb = HARD_CAP // 1_000_000
                note += f"; file is over {mb} MB, so only the first {mb} MB was read"
    except OSError:
        return None
    if text is None:
        text = data.decode("utf-8", errors="replace")
    got = len(text.encode("utf-8", errors="replace")) if used == "ends" and total > len(data) else len(data)
    if used in ("glance", "standard", "half") and len(data) < total:
        note = (note + "; " if note else "") + f"read {len(data):,} of {total:,} bytes"
    return Read(text, used, got, total, note)
