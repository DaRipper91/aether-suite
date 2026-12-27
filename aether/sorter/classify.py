"""Classify a file by content first, name second."""
from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from aether.agentcfg.finder import _classify as agent_classify
from aether.refs.common import SECRET_CONTENT_RE, is_secret_path

READ_BYTES = 8192

MAGIC: tuple[tuple[bytes, int, str, str], ...] = (   # (signature, offset, kind, what)
    (b"\x89PNG\r\n\x1a\n", 0, "media", "PNG image"), (b"\xff\xd8\xff", 0, "media", "JPEG image"),
    (b"GIF8", 0, "media", "GIF image"), (b"RIFF", 0, "media", "RIFF media (WebP/WAV/AVI)"),
    (b"%PDF-", 0, "document", "PDF document"), (b"SQLite format 3\0", 0, "data", "SQLite database"),
    (b"\x7fELF", 0, "binary", "ELF executable or library"), (b"PK\x03\x04", 0, "archive", "ZIP-based archive"),
    (b"\x1f\x8b", 0, "archive", "gzip archive"), (b"\xfd7zXZ\x00", 0, "archive", "xz archive"),
    (b"\x28\xb5\x2f\xfd", 0, "archive", "zstd archive"), (b"BZh", 0, "archive", "bzip2 archive"),
    (b"7z\xbc\xaf\x27\x1c", 0, "archive", "7z archive"), (b"ustar", 257, "archive", "tar archive"),
    (b"\xed\xab\xee\xdb", 0, "installer", "RPM package"),
    (b"!<arch>\n", 0, "installer", "ar archive (deb or static lib)"),
    (b"OggS", 0, "media", "Ogg media"), (b"ID3", 0, "media", "MP3 audio"), (b"fLaC", 0, "media", "FLAC audio"),
)
ZIP_KINDS = {".apk": ("installer", "Android package"), ".jar": ("code", "Java archive"),
             ".docx": ("document", "Word document"), ".xlsx": ("document", "Excel workbook"),
             ".odt": ("document", "OpenDocument text"), ".pptx": ("document", "PowerPoint deck"),
             ".epub": ("document", "e-book")}
INTERPRETERS = {"python": "Python", "python3": "Python", "bash": "Bash", "sh": "POSIX shell", "zsh": "Zsh",
                "fish": "Fish", "node": "JavaScript (Node)", "ruby": "Ruby", "perl": "Perl", "lua": "Lua",
                "env": ""}
CODE_SUFFIX = {".py": "Python", ".sh": "Bash", ".bash": "Bash", ".fish": "Fish", ".zsh": "Zsh", ".js": "JavaScript",
               ".mjs": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript", ".jsx": "JavaScript",
               ".kt": "Kotlin", ".kts": "Kotlin", ".java": "Java", ".go": "Go", ".rs": "Rust", ".c": "C",
               ".h": "C", ".cpp": "C++", ".hpp": "C++", ".cs": "C#", ".rb": "Ruby", ".lua": "Lua", ".pl": "Perl",
               ".swift": "Swift", ".gd": "GDScript", ".qml": "QML", ".sql": "SQL", ".css": "CSS", ".html": "HTML",
               ".gradle": "Gradle", ".mk": "Make", ".cmake": "CMake"}
SCRIPT_LANGS = {"Python", "Bash", "Fish", "Zsh", "Perl", "Ruby", "Lua", "POSIX shell", "JavaScript (Node)"}
DOC_SUFFIX = {".md", ".markdown", ".mdx", ".rst", ".txt", ".adoc", ".org", ".tex", ".rtf"}
CONFIG_SUFFIX = {".toml", ".yaml", ".yml", ".json", ".ini", ".conf", ".cfg", ".service", ".timer", ".desktop",
                 ".rules", ".properties", ".xml"}
DATA_SUFFIX = {".csv", ".tsv", ".jsonl", ".ndjson", ".parquet", ".db", ".sqlite", ".sqlite3", ".pkl", ".npy"}
MEDIA_SUFFIX = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico", ".bmp", ".mp3", ".wav", ".flac", ".ogg",
                ".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4a"}
INSTALLER_SUFFIX = {".apk", ".rpm", ".deb", ".appimage", ".msi", ".exe", ".run", ".flatpakref", ".flatpak"}
ARCHIVE_SUFFIX = {".zip", ".tar", ".gz", ".tgz", ".xz", ".zst", ".bz2", ".7z", ".rar", ".img", ".iso"}


@dataclass
class Classification:
    path: str
    kind: str                  # folder script code document config data media archive installer log
    #                            binary agentic secret-file unknown
    detail: str = ""           # "Python script", "TOML config", "agent instructions (codex)" ...
    language: str = ""
    readable: bool = False     # True when the contents may be read for a subject
    evidence: list[str] = field(default_factory=list)


def _text_head(path: Path) -> tuple[bytes, bool]:
    try:
        with open(path, "rb") as fh:
            head = fh.read(READ_BYTES)
    except OSError:
        return b"", False
    return head, b"\0" not in head


def classify(path: str | os.PathLike[str]) -> Classification:
    p = Path(path)
    c = Classification(str(p), "unknown")
    if p.is_dir():
        c.kind, c.detail = "folder", "folder"
        return c
    if not p.exists():
        c.detail = "does not exist"
        return c
    if is_secret_path(p):
        c.kind, c.detail = "secret-file", "named like a credential file: contents are not read"
        c.evidence.append("file name matches the secret-name rules")
        return c
    suffix = p.suffix.lower()
    head, texty = _text_head(p)
    if texty and SECRET_CONTENT_RE.search(head.decode("utf-8", "replace")):
        c.kind, c.detail = "secret-file", "contains something that looks like a credential: contents are not read"
        c.evidence.append("a credential pattern matched in the first bytes")
        return c
    agent = agent_classify(str(p), p.name)
    if agent and texty:
        c.kind, c.detail, c.readable = "agentic", f"agent {agent[0]} ({agent[1]})", True
        c.evidence.append(f"file name is a known agent file: {p.name}")
        return c

    for sig, off, kind, what in MAGIC:                     # binary formats: content decides
        if head[off:off + len(sig)] == sig:
            c.kind, c.detail = kind, what
            c.evidence.append(f"magic bytes: {what}")
            if kind == "archive" and suffix in ZIP_KINDS:
                c.kind, c.detail = ZIP_KINDS[suffix]
                c.evidence.append(f"extension {suffix}")
            if suffix == ".appimage" or (kind == "binary" and suffix in INSTALLER_SUFFIX):
                c.kind, c.detail = "installer", "AppImage"
            return c
    if not texty:
        c.kind, c.detail = "binary", "binary data"
        c.evidence.append("contains NUL bytes and no known signature")
        return c

    text = head.decode("utf-8", "replace")
    c.readable = True
    first = text.splitlines()[0] if text else ""
    if first.startswith("#!"):
        parts = first[2:].split()
        interp = os.path.basename(parts[0]) if parts else ""
        if interp == "env" and len(parts) > 1:
            interp = parts[1]
        c.kind, c.language = "script", INTERPRETERS.get(interp, interp.capitalize())
        c.detail = f"{c.language} script"
        c.evidence.append(f"shebang: {first[:60]}")
        return c
    if suffix in CODE_SUFFIX:
        c.language = CODE_SUFFIX[suffix]
        executable = os.access(p, os.X_OK)
        c.kind = "script" if (executable and c.language in SCRIPT_LANGS) else "code"
        c.detail = f"{c.language} {'script' if c.kind == 'script' else 'source'}"
        c.evidence.append(f"extension {suffix}" + (", executable bit set" if executable else ""))
        return c
    if suffix in CONFIG_SUFFIX or p.name.startswith("."):
        parsed = _parse_config(text if len(head) < READ_BYTES else p.read_text(errors="replace"), suffix)
        if parsed or suffix in CONFIG_SUFFIX:
            c.kind, c.detail = "config", f"{suffix.lstrip('.').upper() or 'dotfile'} config"
            c.evidence.append(parsed or f"extension {suffix}")
            return c
    if suffix in DATA_SUFFIX:
        c.kind, c.detail = "data", f"{suffix.lstrip('.')} data"
        c.evidence.append(f"extension {suffix}")
        return c
    if suffix == ".log" or _looks_like_log(text):
        c.kind, c.detail = "log", "log file"
        c.evidence.append("extension .log" if suffix == ".log" else "lines start with timestamps")
        return c
    if suffix in DOC_SUFFIX or suffix == "":
        c.kind, c.detail = "document", f"{suffix.lstrip('.') or 'plain text'} document"
        c.evidence.append(f"extension {suffix}" if suffix else "no extension, plain text")
        return c
    if suffix in MEDIA_SUFFIX:
        c.kind, c.detail = "media", f"{suffix.lstrip('.')} media"
        c.evidence.append(f"extension {suffix}")
        return c
    c.kind, c.detail = "document", "text file"
    c.evidence.append("readable text, unknown extension")
    return c


def _parse_config(text: str, suffix: str) -> str:
    """Name the format when the text really parses as it; empty when it does not."""
    try:
        if suffix == ".json":
            json.loads(text)
            return "parses as JSON"
        if suffix == ".toml":
            tomllib.loads(text)
            return "parses as TOML"
    except (ValueError, tomllib.TOMLDecodeError):
        return ""
    return ""


def _looks_like_log(text: str) -> bool:
    import re
    lines = [ln for ln in text.splitlines()[:20] if ln.strip()]
    stamp = re.compile(r"^\[?\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}|^\w{3}\s+\d+\s+\d{2}:\d{2}:\d{2}")
    return len(lines) >= 5 and sum(bool(stamp.match(ln)) for ln in lines) >= len(lines) * 0.8
