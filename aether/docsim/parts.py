"""Split a text document into comparable parts, and normalise them for matching."""
from __future__ import annotations

import re
import zlib
from dataclasses import dataclass

MIN_WORDS = 4          # shorter parts are too generic to match ("Notes", "Usage")
SHINGLE = 3            # words per shingle
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
LIST_RE = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+")
FENCE_RE = re.compile(r"^\s*(```|~~~)")
STRIP_RE = re.compile(r"[`*_~>#|\[\]()]|^\s*([-*+]|\d+[.)])\s+")
WORD_RE = re.compile(r"[a-z0-9][a-z0-9'./_-]*")


@dataclass(frozen=True)
class Part:
    index: int
    heading: str      # the heading it sits under, normalised
    kind: str         # frontmatter | paragraph | item | code
    line: int         # first line, 1-based
    text: str         # original text
    words: tuple[str, ...]

    @property
    def norm(self) -> str:
        return " ".join(self.words)

    @property
    def digest(self) -> int:
        return zlib.crc32(self.norm.encode())


def words_of(text: str) -> tuple[str, ...]:
    cleaned = "\n".join(STRIP_RE.sub(" ", line) for line in text.splitlines())
    return tuple(WORD_RE.findall(cleaned.lower()))


def shingles(words: tuple[str, ...], k: int = SHINGLE) -> set[int]:
    if len(words) < k:
        return {zlib.crc32(" ".join(words).encode())} if words else set()
    return {zlib.crc32(" ".join(words[i:i + k]).encode()) for i in range(len(words) - k + 1)}


def jaccard(a: set[int], b: set[int]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def split_parts(text: str) -> list[Part]:
    """Headings label the parts under them; paragraphs, list items and fenced blocks are the parts."""
    lines = text.splitlines()
    parts: list[Part] = []
    heading = ""
    buf: list[str] = []
    start = 1
    kind = "paragraph"
    in_code = False

    def flush() -> None:
        nonlocal buf, kind
        if buf:
            body = "\n".join(buf).strip()
            w = words_of(body)
            if len(w) >= MIN_WORDS:
                parts.append(Part(len(parts), heading, kind, start, body, w))
        buf, kind = [], "paragraph"

    i = 0
    if lines and lines[0].strip() == "---":      # frontmatter is one part
        for j in range(1, len(lines)):
            if lines[j].strip() == "---":
                buf, kind, start = lines[1:j], "frontmatter", 1
                flush()
                i = j + 1
                break
    while i < len(lines):
        line = lines[i]
        n = i + 1
        if FENCE_RE.match(line):
            if in_code:
                buf.append(line)
                in_code = False
                flush()
            else:
                flush()
                in_code, kind, start = True, "code", n
                buf = [line]
        elif in_code:
            buf.append(line)
        elif (m := HEADING_RE.match(line)):
            flush()
            heading = " ".join(words_of(m.group(2)))
        elif not line.strip():
            flush()
        elif LIST_RE.match(line) and not line.startswith((" ", "\t")):
            flush()
            buf, kind, start = [line], "item", n
        else:
            if not buf:
                start = n
            buf.append(line)
        i += 1
    flush()
    return parts
