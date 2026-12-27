"""The reference index: built once into SQLite, then queried.

A full scan of a large home folder takes minutes (measured: about 85 s to walk 1.5 million
entries, and about a minute for ripgrep), so a lookup never rescans: it reads the index.
``build`` makes it, ``refresh`` re-reads only files changed since, and queries ignore rows whose
source file is gone.

Edge kinds (see docs/MAP-AND-AGENT-CONFIG-DESIGN.md section 3):
  path       an absolute or ``~/`` path written in a text file            (exact)
  symlink    a link and where it points; broken links are marked          (exact)
  editable   a ``.pth`` / ``direct_url.json`` / ``__editable__`` entry    (exact)
  import     ``import x`` / ``from x import`` naming a local module       (probable: names can collide)
Secret files (by name, or where a credential pattern matched) are kept by path only: their lines
are never stored or returned.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from aether.refs.common import (
    ALWAYS_SKIP_NAMES,
    ALWAYS_SKIP_PREFIXES,
    HOME,
    MENTION_PATTERN,
    MENTION_RE,
    SCAN_LEVELS,
    SECRET_CONTENT_PATTERN,
    SECRET_CONTENT_RE,
    SKIP_DIR_NAMES,
    SKIP_FILE_GLOBS,
    SKIP_REL_PREFIXES,
    TRANSCRIPT_PREFIXES,
    is_secret_path,
    max_file_bytes,
    normalise_mention,
    redact,
    skip_dir,
    skip_file,
)

DEFAULT_DB = Path(os.environ.get("XDG_CACHE_HOME", HOME / ".cache")) / "aether" / "refs" / "index.sqlite3"
IMPORT_RE = re.compile(r"^\s*(?:from|import)\s+([A-Za-z_]\w*)")
SCHEMA = """
CREATE TABLE IF NOT EXISTS mentions(src TEXT NOT NULL, line INTEGER, kind TEXT NOT NULL, dst TEXT NOT NULL,
                                    aux TEXT, text TEXT);
CREATE INDEX IF NOT EXISTS m_dst ON mentions(dst);
CREATE INDEX IF NOT EXISTS m_src ON mentions(src);
CREATE TABLE IF NOT EXISTS secrets(path TEXT PRIMARY KEY, why TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
"""


@dataclass(frozen=True)
class Hit:
    kind: str          # path | symlink | editable | import
    confidence: str    # exact | probable
    src: str           # the file that holds the reference
    line: int | None
    dst: str           # what it points at
    text: str          # the matching line, already redacted; empty for secret files
    note: str = ""     # for example "broken link" or "secret file: path only"


def _rg() -> str | None:
    return shutil.which("rg")


def _rg_globs(level: str = "normal", extra_secret_names: bool = True) -> list[str]:
    globs: list[str] = []
    names = ALWAYS_SKIP_NAMES if level == "deep" else SKIP_DIR_NAMES | ALWAYS_SKIP_NAMES
    for name in sorted(names):
        globs += ["-g", f"!{name}"]
    if level == "deep":
        prefixes: tuple[str, ...] = ALWAYS_SKIP_PREFIXES
    else:
        prefixes = SKIP_REL_PREFIXES + ALWAYS_SKIP_PREFIXES + (TRANSCRIPT_PREFIXES if level == "normal" else ())
    for prefix in (*prefixes, ".git/objects", "*/.git/objects"):
        globs += ["-g", f"!{prefix}"]
    if level == "normal":
        for pat in SKIP_FILE_GLOBS:
            globs += ["-g", f"!{pat}"]
    if extra_secret_names:
        for pat in ("auth.json", ".netrc", ".npmrc", ".pypirc", "credentials*", "id_rsa*", "id_ed25519*",
                    ".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "*.kdbx", "*secret*", "*token*",
                    "*apikey*", "*api_key*", "*oauth*", "*cookie*", ".claude.json", "*.lock.json"):
            globs += ["-g", f"!{pat}"]
    return globs


def _rg_size(level: str) -> str:
    return "5M" if level == "deep" else "1M"


def iter_text_files(root: Path, level: str = "normal") -> Iterator[Path]:
    """Files worth reading: not in a skipped folder, not secret-named, small enough."""
    root = Path(root)
    for base, dirs, files in os.walk(root):
        rel = os.path.relpath(base, root)
        dirs[:] = [d for d in dirs if not skip_dir(rel, d, level)]
        for name in files:
            p = os.path.join(base, name)
            if is_secret_path(p) or skip_file(name, level) or os.path.islink(p):
                continue
            try:
                if os.stat(p).st_size > max_file_bytes(level):
                    continue
            except OSError:
                continue
            yield Path(p)


def _looks_binary(chunk: bytes) -> bool:
    return b"\0" in chunk


def scan_files_py(paths: Iterable[Path], home: Path = HOME,
                  level: str = "normal") -> tuple[list[tuple], list[tuple], set[str]]:
    """Pure-Python scan of text files. Returns (path rows, import rows, secret-bearing files).

    Row shape: (src, line, dst, text). Used for refresh and as the fallback when rg is missing."""
    mention_rows: list[tuple] = []
    import_rows: list[tuple] = []
    secret_files: set[str] = set()
    for p in paths:
        try:
            with open(p, "rb") as fh:
                head = fh.read(4096)
                if _looks_binary(head):
                    continue
                fh.seek(0)
                data = fh.read(max_file_bytes(level) + 1)
        except OSError:
            continue
        text = data.decode("utf-8", errors="replace")
        is_py = str(p).endswith(".py")
        for n, line in enumerate(text.splitlines(), 1):
            if SECRET_CONTENT_RE.search(line):
                secret_files.add(str(p))
                continue
            for m in MENTION_RE.finditer(line):
                mention_rows.append((str(p), n, normalise_mention(m.group(0), home), line.strip()[:200]))
            if is_py:
                im = IMPORT_RE.match(line)
                if im:
                    import_rows.append((str(p), n, "py:" + im.group(1), line.strip()[:200]))
    return mention_rows, import_rows, secret_files


def scan_mentions_rg(root: Path, home: Path = HOME, level: str = "normal") -> tuple[list[tuple], set[str]]:
    """Path mentions and secret-bearing files, found by ripgrep in one pass."""
    cmd = [_rg() or "rg", "-o", "-n", "--null", "--no-heading", "--hidden", "--no-ignore", "--no-messages",
           "--max-filesize", _rg_size(level), *_rg_globs(level),
           "-e", MENTION_PATTERN, "-e", SECRET_CONTENT_PATTERN, "."]
    proc = subprocess.Popen(cmd, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    rows: list[tuple] = []
    secret_files: set[str] = set()
    assert proc.stdout is not None
    for raw in proc.stdout:
        path_b, _, rest = raw.partition(b"\0")
        line_b, _, match_b = rest.partition(b":")
        src = str(Path(root) / path_b.decode("utf-8", "replace")[2:])
        match = match_b.rstrip(b"\n").decode("utf-8", "replace")
        if match.startswith(("/home/", "~/", "$HOME/", "${HOME}/")):
            with contextlib.suppress(ValueError):
                rows.append((src, int(line_b), normalise_mention(match, home), ""))
        else:  # a credential-shaped match: remember the file, drop the match
            secret_files.add(src)
    proc.wait()
    return rows, secret_files


def scan_imports_rg(root: Path, level: str = "normal") -> list[tuple]:
    cmd = [_rg() or "rg", "-o", "-n", "--null", "--no-heading", "--hidden", "--no-ignore", "--no-messages",
           "--max-filesize", _rg_size(level), *_rg_globs(level), "-g", "*.py",
           "-e", r"^\s*(?:from|import)\s+[A-Za-z_]\w*", "."]
    proc = subprocess.Popen(cmd, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    rows: list[tuple] = []
    assert proc.stdout is not None
    for raw in proc.stdout:
        path_b, _, rest = raw.partition(b"\0")
        line_b, _, match_b = rest.partition(b":")
        im = IMPORT_RE.match(match_b.decode("utf-8", "replace"))
        if im:
            src = str(Path(root) / path_b.decode("utf-8", "replace")[2:])
            with contextlib.suppress(ValueError):
                rows.append((src, int(line_b), "py:" + im.group(1), ""))
    proc.wait()
    return rows


def walk_links_and_secrets(root: Path, progress=lambda msg: None,
                           level: str = "normal") -> tuple[list[tuple], list[tuple]]:
    """Symlinks (src, dst, real, broken) and secret-named files (path), in one walk.

    Uses ``scandir`` so the file type comes with the directory listing instead of one extra
    ``lstat`` per entry, which matters across millions of entries."""
    links: list[tuple] = []
    secrets: list[tuple] = []
    root = str(root)
    stack: list[tuple[str, str]] = [(root, ".")]
    visited = 0
    while stack:
        base, rel = stack.pop()
        try:
            it = os.scandir(base)
        except OSError:
            continue
        with it:
            for entry in it:
                visited += 1
                if visited % 500_000 == 0:
                    progress(f"  ...{visited:,} entries")
                try:
                    if entry.is_symlink():
                        target = os.readlink(entry.path)
                        dst = os.path.normpath(target if os.path.isabs(target) else os.path.join(base, target))
                        real = os.path.realpath(entry.path)
                        links.append((entry.path, dst, real, 0 if os.path.exists(real) else 1))
                    elif entry.is_dir(follow_symlinks=False):
                        if not skip_dir(rel, entry.name, level):
                            stack.append((entry.path, f"{rel}/{entry.name}" if rel != "." else entry.name))
                    elif is_secret_path(entry.path):
                        secrets.append((entry.path, "secret-named file"))
                except OSError:
                    continue
    return links, secrets


def editable_installs(root: Path) -> list[tuple]:
    """Editable installs found in the usual site-packages folders: (src, dst)."""
    root = Path(root)
    sites: list[Path] = []
    for pattern in ("*/.venv/lib/python*/site-packages", "*/venv/lib/python*/site-packages",
                    ".local/lib/python*/site-packages", ".local/share/uv/tools/*/lib/python*/site-packages",
                    "Projects/*/.venv/lib/python*/site-packages"):
        sites += list(root.glob(pattern))
    rows: list[tuple] = []
    for site in dict.fromkeys(sites):
        for pth in site.glob("*.pth"):
            try:
                for line in pth.read_text(errors="replace").splitlines():
                    line = line.strip()
                    if line.startswith("/") and os.path.isdir(line):
                        rows.append((str(pth), line))
            except OSError:
                continue
        for du in site.glob("*.dist-info/direct_url.json"):
            try:
                info = json.loads(du.read_text())
            except (OSError, ValueError):
                continue
            url = info.get("url", "")
            if url.startswith("file://") and info.get("dir_info", {}).get("editable"):
                rows.append((str(du), url[len("file://"):]))
        for finder in site.glob("__editable__*.py"):
            try:
                for m in MENTION_RE.finditer(finder.read_text(errors="replace")):
                    rows.append((str(finder), normalise_mention(m.group(0), root)))
            except OSError:
                continue
    return rows


class RefIndex:
    def __init__(self, db_path: Path | str = DEFAULT_DB, root: Path | str = HOME, level: str = "normal") -> None:
        if level not in SCAN_LEVELS:
            raise ValueError(f"scan level must be one of {SCAN_LEVELS}, not {level!r}")
        self.root = Path(root)
        self.level = level
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.db_path)
        self.db.executescript(SCHEMA)

    # --- build -------------------------------------------------------------------------------
    def build(self, use_rg: bool | None = None, progress=lambda msg: None) -> dict[str, int]:
        use_rg = bool(_rg()) if use_rg is None else use_rg
        t0 = time.time()
        progress("walking for symlinks and secret-named files")
        links, secrets = walk_links_and_secrets(self.root, progress, self.level)
        progress(f"{len(links)} links; scanning text for paths")
        if use_rg:
            mention_rows, secret_files = scan_mentions_rg(self.root, self.root, self.level)
            progress(f"{len(mention_rows)} path mentions; scanning Python imports")
            import_rows = scan_imports_rg(self.root, self.level)
        else:
            files = iter_text_files(self.root, self.level)
            mention_rows, import_rows, secret_files = scan_files_py(files, self.root, self.level)
        editable = editable_installs(self.root)
        cur = self.db
        cur.execute("DELETE FROM mentions")
        cur.execute("DELETE FROM secrets")
        cur.executemany("INSERT INTO mentions(src,line,kind,dst,aux,text) VALUES(?,?,?,?,?,?)",
                        [(s, None, "symlink", d, real, "broken" if broken else "") for s, d, real, broken in links])
        cur.executemany("INSERT INTO mentions(src,line,kind,dst,aux,text) VALUES(?,?,?,?,?,?)",
                        [(s, ln, "path", d, None, redact(t)) for s, ln, d, t in mention_rows
                         if s not in secret_files])
        cur.executemany("INSERT INTO mentions(src,line,kind,dst,aux,text) VALUES(?,?,?,?,?,?)",
                        [(s, ln, "import", d, None, "") for s, ln, d, _t in import_rows if s not in secret_files])
        cur.executemany("INSERT INTO mentions(src,line,kind,dst,aux,text) VALUES(?,?,?,?,?,?)",
                        [(s, None, "editable", d, None, "") for s, d in editable])
        cur.executemany("INSERT OR REPLACE INTO secrets(path, why) VALUES(?,?)", secrets)
        cur.executemany("INSERT OR REPLACE INTO secrets(path, why) VALUES(?,?)",
                        [(p, "credential pattern in contents") for p in secret_files])
        cur.execute("INSERT OR REPLACE INTO meta VALUES('indexed_at', ?)", (str(t0),))
        cur.execute("INSERT OR REPLACE INTO meta VALUES('root', ?)", (str(self.root),))
        cur.execute("INSERT OR REPLACE INTO meta VALUES('scan', ?)", (self.level,))
        cur.commit()
        return {"links": len(links), "paths": len(mention_rows), "imports": len(import_rows),
                "editable": len(editable), "secret_files": len(secrets) + len(secret_files),
                "seconds": int(time.time() - t0)}

    def scan_mode(self) -> str | None:
        """'normal', 'detailed' or 'deep', whichever the index was built with; None when there is no index."""
        row = self.db.execute("SELECT v FROM meta WHERE k='scan'").fetchone()
        return row[0] if row else ("normal" if self.indexed_at() is not None else None)

    def indexed_at(self) -> float | None:
        row = self.db.execute("SELECT v FROM meta WHERE k='indexed_at'").fetchone()
        return float(row[0]) if row else None

    def refresh(self) -> dict[str, int]:
        """Re-read only files modified since the last build or refresh (python scanner)."""
        since = self.indexed_at()
        if since is None:
            return self.build()
        now = time.time()
        changed = [p for p in iter_text_files(self.root, self.level) if _mtime(p) > since]
        links, secrets = walk_links_and_secrets(self.root, level=self.level)
        mention_rows, import_rows, secret_files = scan_files_py(changed, self.root, self.level)
        cur = self.db
        cur.execute("DELETE FROM mentions WHERE kind='symlink'")
        cur.executemany("INSERT INTO mentions(src,line,kind,dst,aux,text) VALUES(?,?,?,?,?,?)",
                        [(s, None, "symlink", d, real, "broken" if broken else "") for s, d, real, broken in links])
        for p in changed:
            cur.execute("DELETE FROM mentions WHERE src=? AND kind IN ('path','import')", (str(p),))
            cur.execute("DELETE FROM secrets WHERE path=?", (str(p),))
        cur.executemany("INSERT INTO mentions(src,line,kind,dst,aux,text) VALUES(?,?,?,?,?,?)",
                        [(s, ln, "path", d, None, redact(t)) for s, ln, d, t in mention_rows if s not in secret_files])
        cur.executemany("INSERT INTO mentions(src,line,kind,dst,aux,text) VALUES(?,?,?,?,?,?)",
                        [(s, ln, "import", d, None, "") for s, ln, d, _t in import_rows if s not in secret_files])
        cur.executemany("INSERT OR REPLACE INTO secrets(path, why) VALUES(?,?)", secrets)
        cur.executemany("INSERT OR REPLACE INTO secrets(path, why) VALUES(?,?)",
                        [(p, "credential pattern in contents") for p in secret_files])
        cur.execute("INSERT OR REPLACE INTO meta VALUES('indexed_at', ?)", (str(now),))
        cur.commit()
        return {"changed_files": len(changed), "links": len(links)}

    # --- queries -----------------------------------------------------------------------------
    def _secret(self, path: str) -> bool:
        return self.db.execute("SELECT 1 FROM secrets WHERE path=?", (path,)).fetchone() is not None

    def _hit(self, row: tuple, kind_conf: dict[str, str], target: str | None = None) -> Hit:
        src, line, kind, dst, aux, text = row
        secret = self._secret(src)
        note = "secret file: path only" if secret else ("broken link" if text == "broken" else "")
        if kind == "symlink" and target is not None and not _under(dst, target) and aux and _under(aux, target):
            note = ("indirect: its target is itself a link that ends here; " + note).strip("; ")
        shown = "" if secret or kind == "symlink" else (text or _line_text(src, line))
        return Hit(kind, kind_conf.get(kind, "exact"), src, line, dst, shown, note)

    def refs_to(self, target: Path | str, limit: int = 500) -> list[Hit]:
        """Everything that points at ``target`` (a file or a folder)."""
        t = os.path.normpath(os.path.abspath(os.path.expanduser(str(target))))
        real = os.path.realpath(t)
        out: list[Hit] = []
        seen: set[tuple] = set()
        conf = {"import": "probable"}

        def add(rows):
            for row in rows:
                src = row[0]
                if src == t or src.startswith(t + "/"):
                    continue  # a file inside the target pointing at itself is not a reference to it
                if not os.path.lexists(src):
                    continue
                key = (src, row[1], row[2], row[3])
                if key not in seen:
                    seen.add(key)
                    out.append(self._hit(row, conf, t))

        for cand in dict.fromkeys((t, real)):
            q = ("SELECT src,line,kind,dst,aux,text FROM mentions WHERE kind!='import' AND "
                 "(dst=? OR (dst>=? AND dst<?) OR aux=? OR (aux>=? AND aux<?)) LIMIT ?")
            add(self.db.execute(q, (cand, cand + "/", cand + "0", cand, cand + "/", cand + "0", limit)))
        name = _module_name(Path(t))
        if name:
            add(self.db.execute("SELECT src,line,kind,dst,aux,text FROM mentions WHERE kind='import' AND dst=? LIMIT ?",
                                ("py:" + name, limit)))
        return out[:limit]

    def refs_from(self, source: Path | str, limit: int = 500) -> list[Hit]:
        """Everything ``source`` (a file, or every file in a folder) points at."""
        s = os.path.normpath(os.path.abspath(os.path.expanduser(str(source))))
        rows = self.db.execute(
            "SELECT src,line,kind,dst,aux,text FROM mentions "
            "WHERE kind!='import' AND (src=? OR (src>=? AND src<?)) LIMIT ?",
            (s, s + "/", s + "0", limit)).fetchall()
        return [self._hit(r, {}) for r in rows]

    def secret_paths(self) -> list[tuple[str, str]]:
        return self.db.execute("SELECT path, why FROM secrets ORDER BY path").fetchall()

    def stats(self) -> dict[str, int]:
        d = dict(self.db.execute("SELECT kind, COUNT(*) FROM mentions GROUP BY kind").fetchall())
        d["secret_files"] = self.db.execute("SELECT COUNT(*) FROM secrets").fetchone()[0]
        return d

    def close(self) -> None:
        self.db.close()


def _under(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder + "/")


def _line_text(src: str, line: int | None) -> str:
    """One line of a file, trimmed and redacted, for showing a hit in context."""
    if not line:
        return ""
    try:
        with open(src, encoding="utf-8", errors="replace") as fh:
            for n, text in enumerate(fh, 1):
                if n == line:
                    return redact(text.strip()[:200])
    except OSError:
        pass
    return ""


def _mtime(p: Path) -> float:
    try:
        return os.stat(p).st_mtime
    except OSError:
        return 0.0


def _module_name(path: Path) -> str | None:
    """The importable name of a Python file or package folder, if it is one."""
    if path.is_file() and path.suffix == ".py" and path.stem.isidentifier() and path.stem != "__init__":
        return path.stem
    if path.is_dir() and (path / "__init__.py").exists() and path.name.isidentifier():
        return path.name
    return None


def group_by_folder(hits: Iterable[Hit]) -> dict[str, list[Hit]]:
    groups: dict[str, list[Hit]] = defaultdict(list)
    for h in hits:
        groups[os.path.dirname(h.src)].append(h)
    return dict(sorted(groups.items()))
