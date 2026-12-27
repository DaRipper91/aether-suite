"""The similarity store: every part of every text document under a folder, in SQLite.

Each part keeps its digest (exact match) and a sample of its shingle hashes (near match). A lookup
asks which stored parts share sampled shingles with the parts of one document, then compares those
candidates in full. Sampling keeps the store small; the full comparison keeps the answer honest.
"""
from __future__ import annotations

import os
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path

from aether.docsim.parts import Part, shingles, split_parts
from aether.readdepth import READ_DEPTHS
from aether.readdepth import read_text as read_depth
from aether.refs.common import HOME, SCAN_LEVELS, is_secret_path, max_file_bytes, rel_join, skip_dir, skip_file

DEFAULT_DB = Path(os.environ.get("XDG_CACHE_HOME", HOME / ".cache")) / "aether" / "docsim" / "index.sqlite3"
TEXT_SUFFIXES = (".md", ".mdc", ".markdown", ".txt")
DEEP_SUFFIXES = (".rst", ".adoc", ".org", ".mdx", ".tex")   # the deep scan reads these text formats too
SAMPLE_MOD = 4         # long parts keep only shingle hashes divisible by this
SHORT_PART = 30        # parts with this many shingles or fewer keep all of them
# Documents shipped inside plugins, extensions, caches and app data are somebody else's text, and
# there are tens of thousands of copies; they are left out unless asked for.
BUNDLED_PARTS = frozenset({"plugins", "extensions", "marketplaces", ".tmp", "cache", "templates"})
BUNDLED_PREFIXES = (".local/share",)
INDEXES = (
    "CREATE INDEX IF NOT EXISTS p_digest ON parts(digest)",
    "CREATE INDEX IF NOT EXISTS p_file ON parts(file_id)",
    "CREATE INDEX IF NOT EXISTS sh_h ON sh(h)",
)
SCHEMA = """
CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, path TEXT UNIQUE, mtime REAL, size INTEGER);
CREATE TABLE IF NOT EXISTS parts(id INTEGER PRIMARY KEY, file_id INTEGER, idx INTEGER, line INTEGER,
                                 heading TEXT, digest INTEGER, nwords INTEGER);
CREATE TABLE IF NOT EXISTS sh(h INTEGER, part_id INTEGER);
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
"""


def is_bundled(rel: str) -> bool:
    parts = rel.replace(os.sep, "/").split("/")
    return bool(BUNDLED_PARTS & set(parts[:-1])) or any(rel == p or rel.startswith(p + "/") for p in BUNDLED_PREFIXES)


def iter_docs(root: Path, level: str = "normal") -> Iterator[Path]:
    include_bundled = level != "normal"
    suffixes = TEXT_SUFFIXES + (DEEP_SUFFIXES if level == "deep" else ())
    for base, dirs, files in os.walk(root):
        rel = os.path.relpath(base, root)
        dirs[:] = [d for d in dirs if not skip_dir(rel, d, level)
                   and (include_bundled or not is_bundled(rel_join(rel_join(rel, d), "x")))]
        for name in files:
            if name.lower().endswith(suffixes) and not skip_file(name, level):
                p = os.path.join(base, name)
                try:
                    # a symlink is the same document as its target, not a copy of it
                    if is_secret_path(p) or os.path.islink(p) or os.stat(p).st_size > max_file_bytes(level):
                        continue
                except OSError:
                    continue
                yield Path(p)


class DocStore:
    def __init__(self, db_path: Path | str = DEFAULT_DB, root: Path | str = HOME,
                 level: str = "normal", read: str = "standard", keywords: list[str] | None = None) -> None:
        """``level``: normal reads your own documents; detailed also reads documents shipped inside plugins,
        extensions, caches and app data (tens of thousands of copies on a busy machine); deep reads every
        text document it can, including caches and virtual environments, and more formats and larger files."""
        if level not in SCAN_LEVELS:
            raise ValueError(f"scan level must be one of {SCAN_LEVELS}, not {level!r}")
        if read not in READ_DEPTHS:
            raise ValueError(f"read depth must be one of {READ_DEPTHS}, not {read!r}")
        self.root = Path(root)
        self.level = level
        self.read = read
        self.keywords = keywords or []
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(db_path)
        self.db.executescript(SCHEMA)
        for stmt in INDEXES:
            self.db.execute(stmt)

    def _add(self, path: Path) -> int | None:
        """Store one document; returns its part count, or None when it could not be read as text."""
        got = read_depth(path, self.read, self.keywords)
        if got is None:
            return None
        text = got.text
        st = os.stat(path)
        cur = self.db.execute("INSERT OR REPLACE INTO files(path,mtime,size) VALUES(?,?,?)",
                              (str(path), st.st_mtime, st.st_size))
        file_id = cur.lastrowid
        parts = split_parts(text)
        for part in parts:
            pid = self.db.execute(
                "INSERT INTO parts(file_id,idx,line,heading,digest,nwords) VALUES(?,?,?,?,?,?)",
                (file_id, part.index, part.line, part.heading, part.digest, len(part.words))).lastrowid
            sh = shingles(part.words)
            keep = sh if len(sh) <= SHORT_PART else {h for h in sh if h % SAMPLE_MOD == 0}
            self.db.executemany("INSERT INTO sh VALUES(?,?)", [(h, pid) for h in keep])
        return len(parts)

    def _drop(self, path: str) -> None:
        row = self.db.execute("SELECT id FROM files WHERE path=?", (path,)).fetchone()
        if row:
            self.db.execute("DELETE FROM sh WHERE part_id IN (SELECT id FROM parts WHERE file_id=?)", (row[0],))
            self.db.execute("DELETE FROM parts WHERE file_id=?", (row[0],))
            self.db.execute("DELETE FROM files WHERE id=?", (row[0],))

    def build(self, progress=lambda msg: None) -> dict[str, int]:
        t0 = time.time()
        # Bulk load without indexes, then build them once: keeping a random-access index current while
        # tens of millions of rows go in was ten times slower.
        self.db.execute("PRAGMA synchronous=OFF")
        self.db.execute("PRAGMA cache_size=-200000")
        for name in ("p_digest", "p_file", "sh_h"):
            self.db.execute(f"DROP INDEX IF EXISTS {name}")
        for table in ("sh", "parts", "files"):
            self.db.execute(f"DELETE FROM {table}")
        n_files = n_parts = 0
        for path in iter_docs(self.root, self.level):
            added = self._add(path)
            if added is None:
                continue
            n_parts += added
            n_files += 1
            if n_files % 2000 == 0:
                progress(f"  ...{n_files:,} documents")
        progress("building indexes")
        for stmt in INDEXES:
            self.db.execute(stmt)
        self.db.execute("INSERT OR REPLACE INTO meta VALUES('indexed_at', ?)", (str(t0),))
        self.db.execute("INSERT OR REPLACE INTO meta VALUES('scan', ?)", (self.level,))
        self.db.execute("INSERT OR REPLACE INTO meta VALUES('read', ?)", (self.read,))
        self.db.commit()
        return {"documents": n_files, "parts": n_parts, "seconds": int(time.time() - t0)}

    def refresh(self) -> dict[str, int]:
        """Re-read documents whose modification time changed; drop ones that are gone."""
        known = {p: m for p, m in self.db.execute("SELECT path, mtime FROM files")}
        seen = set()
        changed = 0
        for path in iter_docs(self.root, self.level):
            seen.add(str(path))
            if known.get(str(path)) != os.stat(path).st_mtime:
                self._drop(str(path))
                self._add(path)
                changed += 1
        for gone in set(known) - seen:
            self._drop(gone)
        self.db.execute("INSERT OR REPLACE INTO meta VALUES('indexed_at', ?)", (str(time.time()),))
        self.db.commit()
        return {"changed": changed, "removed": len(set(known) - seen)}

    def read_mode(self) -> str | None:
        row = self.db.execute("SELECT v FROM meta WHERE k='read'").fetchone()
        return row[0] if row else ("standard" if self.indexed_at() is not None else None)

    def scan_mode(self) -> str | None:
        row = self.db.execute("SELECT v FROM meta WHERE k='scan'").fetchone()
        return row[0] if row else ("normal" if self.indexed_at() is not None else None)

    def indexed_at(self) -> float | None:
        row = self.db.execute("SELECT v FROM meta WHERE k='indexed_at'").fetchone()
        return float(row[0]) if row else None

    def document_parts(self, path: str) -> list[Part]:
        got = read_depth(path, self.read, self.keywords)
        return split_parts(got.text) if got is not None else []

    def candidates(self, part: Part, exclude_path: str, limit: int = 200) -> list[tuple[str, int]]:
        """(path, part index) of stored parts sharing at least two sampled shingles, or an identical digest."""
        out: dict[tuple[str, int], int] = {}
        for path, idx in self.db.execute(
                "SELECT f.path, p.idx FROM parts p JOIN files f ON f.id=p.file_id WHERE p.digest=? AND f.path!=?",
                (part.digest, exclude_path)):
            out[(path, idx)] = 10_000
        hashes = list(shingles(part.words))   # the query side is never sampled
        for i in range(0, len(hashes), 500):
            chunk = hashes[i:i + 500]
            marks = ",".join("?" * len(chunk))
            q = ("SELECT f.path, p.idx, COUNT(*) c FROM sh JOIN parts p ON p.id=sh.part_id "
                 f"JOIN files f ON f.id=p.file_id WHERE sh.h IN ({marks}) AND f.path!=? "
                 "GROUP BY p.id HAVING c>=2 ORDER BY c DESC LIMIT ?")
            for path, idx, c in self.db.execute(q, (*chunk, exclude_path, limit)):
                out[(path, idx)] = out.get((path, idx), 0) + c
        ranked = sorted(out.items(), key=lambda kv: -kv[1])
        return [k for k, _v in ranked[:limit]]

    def close(self) -> None:
        self.db.close()
