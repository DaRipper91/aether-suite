"""Shared rules for the reference engine: where not to look, and what counts as a secret."""
from __future__ import annotations

import os
import re
from pathlib import Path

HOME = Path(os.path.expanduser("~"))

# Directory names that are noise: caches, third-party code, build output, the trash.
SKIP_DIR_NAMES = frozenset({
    ".cache", "node_modules", ".venv", "venv", "env", ".git", "__pycache__", ".rustup", ".npm",
    "target", ".gradle", ".pnpm-store", "site-packages", ".tox", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", "dist-packages", ".Trash", "Trash", ".steam", "Steam", ".wine", ".ccache",
})
# Paths under the home folder (slash-separated, relative) that are noise as a whole.
SKIP_REL_PREFIXES = (
    ".cargo/registry", ".local/share/Trash", ".local/share/Steam", ".local/share/pnpm/store",
    ".local/share/containers", ".local/share/flatpak", ".var/app", ".config/Code/CachedData",
    ".local/share/uv", "snap", ".bun/install/cache",
    # icon, theme and font trees hold hundreds of thousands of symlinks and no agent files
    ".local/share/icons", ".icons", ".themes", ".local/share/themes", ".local/share/fonts", ".fonts",
)
# Transcripts, snapshots and backups kept by the agent tools themselves. A normal scan skips them; the
# detailed and deep scans read them too.
TRANSCRIPT_PREFIXES = (
    ".claude/file-history", ".claude/backups", ".claude/shell-snapshots", ".claude/todos", ".claude/debug",
    ".codex/sessions", ".codex/archived_sessions", ".codex/log", ".gemini/tmp",
    ".local/share/opencode/storage", ".local/share/opencode/log", ".local/state/opencode",
)
SCAN_LEVELS = ("normal", "detailed", "deep")
# Nothing reads these, at any level: deleted files are not references, git objects are compressed binary.
ALWAYS_SKIP_NAMES = frozenset({".Trash", "Trash"})
ALWAYS_SKIP_PREFIXES = (".local/share/Trash",)
MAX_FILE_BYTES_DEEP = 5_000_000
# Session transcripts, logs and backups only *mention* paths: a chat that talks about a file is not a
# pointer to it. They are left out of the index (session logs get their own reader in the resolver).
SKIP_FILE_GLOBS = ("*.jsonl", "*.log", "*.bak*", "*.backup*", "*.orig", "*.rej")
SKIP_FILE_SUFFIXES = (".jsonl", ".log", ".orig", ".rej")
SKIP_FILE_SUBSTR = (".bak", ".backup")
MAX_FILE_BYTES = 1_000_000

# File names whose contents are never read into an index or shown.
SECRET_NAME_RE = re.compile(
    r"(^|/)(auth\.json|\.netrc|\.npmrc|\.pypirc|credentials(\.[a-z]+)?|id_(rsa|ed25519|ecdsa|dsa)(\.pub)?"
    r"|\.env(\..*)?|.*\.(pem|key|p12|pfx|kdbx|keystore|jks)|.*(secret|token|apikey|api_key|oauth|cookies?)[^/]*"
    r"|\.claude\.json|.*\.lock\.json)$",
    re.IGNORECASE,
)
# Content that looks like a credential. A heuristic, so it can miss; a file where it matches is
# treated as secret-bearing and listed by path only.
SECRET_CONTENT_PATTERN = (
    r"\bsk-[A-Za-z0-9_-]{20,}|\bghp_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{30,}|\bAIza[0-9A-Za-z_-]{30,}"
    r"|\bxox[baprs]-[A-Za-z0-9-]{10,}|\bAKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\."
    r"|(?i:api[_-]?key|token|secret|password|passwd)['\"]?\s*[:=]\s*['\"]?[A-Za-z0-9_/+=-]{20,}"
)
SECRET_CONTENT_RE = re.compile(SECRET_CONTENT_PATTERN)

# A path written in text: absolute under /home/<user>, or starting ~/ , $HOME/ , ${HOME}/ .
MENTION_PATTERN = r"(?:/home/[A-Za-z0-9_.-]+|~|\$HOME|\$\{HOME\})(?:/[A-Za-z0-9_.@+=,~%-]+)+"
MENTION_RE = re.compile(MENTION_PATTERN)


def is_secret_path(path: str | os.PathLike[str]) -> bool:
    """True when the file name says it holds credentials."""
    return bool(SECRET_NAME_RE.search(str(path).replace(os.sep, "/")))


def looks_secret(text: str) -> bool:
    return bool(SECRET_CONTENT_RE.search(text))


def redact(text: str) -> str:
    """Remove anything credential-shaped from a line before it is stored or shown."""
    return SECRET_CONTENT_RE.sub("[redacted]", text)


def normalise_mention(raw: str, home: Path = HOME) -> str:
    """Turn ``~/x``, ``$HOME/x`` and ``${HOME}/x`` into an absolute path; strip trailing punctuation."""
    for prefix in ("${HOME}", "$HOME", "~"):
        if raw.startswith(prefix + "/"):
            raw = str(home) + raw[len(prefix):]
            break
    return raw.rstrip(".,-=+~%@")


def max_file_bytes(level: str = "normal") -> int:
    return MAX_FILE_BYTES_DEEP if level == "deep" else MAX_FILE_BYTES


def skip_file(name: str, level: str = "normal") -> bool:
    """Transcripts, logs and backups: read from the detailed level up, left out of a normal scan."""
    if level != "normal":
        return False
    return name.endswith(SKIP_FILE_SUFFIXES) or any(s in name for s in SKIP_FILE_SUBSTR)


def rel_join(rel_dir: str, name: str) -> str:
    """``rel_dir`` + ``name`` as a slash path relative to the walk root ('.' and '' mean the root itself).
    Never use ``lstrip("./")`` for this: it strips *characters*, so it eats the dot of ``.local``."""
    return name if rel_dir in ("", ".") else f"{rel_dir}/{name}"


def skip_dir(rel_dir: str, name: str, level: str = "normal") -> bool:
    """Should the walk prune this directory? ``rel_dir`` is its parent relative to the root.

    normal   skips caches, third-party code, build output, icon and app data, and agent transcripts
    detailed also reads the transcripts, snapshots and backups
    deep     reads everything that can hold text, except what no level reads: the Trash (deleted files)
             and git object stores (compressed binary)"""
    rel = rel_join(rel_dir, name)
    if name in ALWAYS_SKIP_NAMES or any(rel == p or rel.startswith(p + "/") for p in ALWAYS_SKIP_PREFIXES):
        return True
    if name == "objects" and rel_dir.endswith(".git"):
        return True
    if level == "deep":
        return False
    if name in SKIP_DIR_NAMES:
        return True
    prefixes = SKIP_REL_PREFIXES + (TRANSCRIPT_PREFIXES if level == "normal" else ())
    return any(rel == p or rel.startswith(p + "/") for p in prefixes)
