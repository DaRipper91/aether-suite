"""Where does this file belong? Up to three folders, each with its reasons; never moves anything.

Three sources, as in the design: references (the file names a project or imports its modules), folder
profiles (the words of the files already there) and rules (what a tool dictates). Profiles are cached.
"""
from __future__ import annotations

import json
import math
import os
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from aether.docsim.parts import split_parts, words_of
from aether.docsim.similar import similarity
from aether.refs.common import HOME, SECRET_CONTENT_RE, SKIP_DIR_NAMES, is_secret_path
from aether.sorter.classify import Classification
from aether.sorter.subject import STOP, Subject

ROOTS = ("Projects", "Documents", "Scripts", "Desktop")
MAX_FOLDERS = 400
FILES_PER_FOLDER = 25
READ_CHARS = 4000
TEXT_SUFFIXES = {".md", ".txt", ".py", ".sh", ".fish", ".toml", ".yaml", ".yml", ".json", ".kt", ".ts", ".js",
                 ".go", ".rs", ".c", ".h", ".cpp", ".rst", ".org", ".conf", ".ini"}
MIN_SCORE = 0.12           # below this a profile match is not worth suggesting
DUPLICATE = 0.6
PROFILE_WEIGHT = 0.5       # shared words alone never outrank an import of the project


@dataclass
class Suggestion:
    folder: str
    score: float
    confidence: str                                  # high | medium | low
    reasons: list[str] = field(default_factory=list)
    neighbours: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)


@dataclass
class Placement:
    suggestions: list[Suggestion] = field(default_factory=list)
    new_folder: str = ""                             # suggested only when nothing scores well
    notes: list[str] = field(default_factory=list)


def _words(text: str) -> Counter:
    return Counter(w for w in words_of(text) if len(w) >= 3 and w not in STOP and not w.isdigit())


def _text(path: Path) -> str:
    """The start of a text file, or nothing for anything credential-like."""
    if is_secret_path(path) or path.is_symlink() or path.suffix.lower() not in TEXT_SUFFIXES:
        return ""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read(READ_CHARS)
    except OSError:
        return ""
    return "" if "\0" in text or SECRET_CONTENT_RE.search(text) else text


def folders(home: Path = HOME) -> list[Path]:
    """Candidate folders: two levels under the usual places. Hidden and noise folders are left out."""
    out: list[Path] = []
    level = [home / name for name in ROOTS if (home / name).is_dir()]
    for _depth in range(3):
        below: list[Path] = []
        for d in level:
            if len(out) >= MAX_FOLDERS:
                return out
            out.append(d)
            try:
                below += sorted(c for c in d.iterdir() if c.is_dir() and not c.is_symlink()
                                and not c.name.startswith(".") and c.name not in SKIP_DIR_NAMES)
            except OSError:
                continue
        level = below
    return out


def _files(folder: Path) -> list[Path]:
    try:
        found = sorted(f for f in folder.iterdir() if f.is_file() and not f.name.startswith("."))
    except OSError:
        return []
    return found[:FILES_PER_FOLDER]


def profiles(home: Path = HOME, cache: Path | None = None) -> dict[str, Counter]:
    """Words per folder, re-read only when the folder's own modification time changes."""
    cache = cache or Path(os.environ.get("XDG_CACHE_HOME") or home / ".cache") / "aether" / "sorter" / "profiles.json"
    try:
        old = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    new: dict[str, dict] = {}
    for folder in folders(home):
        key, stamp = str(folder), folder.stat().st_mtime
        if old.get(key, {}).get("mtime") == stamp:
            new[key] = old[key]
            continue
        words: Counter = Counter()
        for f in _files(folder):
            words.update(set(_words(f.stem.replace("_", " ").replace("-", " ") + "\n" + _text(f))))
        if words:
            new[key] = {"mtime": stamp, "words": dict(words.most_common(150))}
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(new), encoding="utf-8")
    return {k: Counter(v["words"]) for k, v in new.items()}


def _profile_scores(subject: Subject, prof: dict[str, Counter]) -> dict[str, tuple[float, list[str]]]:
    """Cosine of the file's terms against each folder, rare words counting for more."""
    mine = {t.word: t.weight for t in subject.terms}
    df = Counter(w for words in prof.values() for w in words)
    idf = {w: math.log((len(prof) + 1) / (df.get(w, 0) + 1)) + 0.1 for w in mine}
    norm = math.sqrt(sum((mine[w] * idf[w]) ** 2 for w in mine)) or 1.0
    out = {}
    for folder, words in prof.items():
        hit = [w for w in mine if w in words]
        if len(hit) < 2:
            continue
        theirs = {w: math.log1p(words[w]) * idf[w] for w in hit}
        size = math.sqrt(sum(math.log1p(n) ** 2 for _w, n in words.most_common(len(mine) * 2))) or 1.0
        score = sum(mine[w] * idf[w] * theirs[w] / idf[w] for w in hit) / (norm * size)
        out[folder] = (min(score, 1.0), sorted(hit, key=lambda w: -mine[w] * idf[w])[:6])
    return out


def _duplicates(path: Path, folder: Path) -> list[str]:
    mine = split_parts(_text(path))
    if not mine:
        return []
    out = []
    for other in _files(folder):
        if other == path:
            continue
        theirs = split_parts(_text(other))
        same = sum(1 for p in mine if any(similarity(p.words, t.words) >= DUPLICATE for t in theirs))
        if same * 2 >= len(mine):
            out.append(f"{other.name}: {same} of {len(mine)} parts are the same or nearly")
    return out[:3]


def place(path: str | os.PathLike[str], c: Classification, subject: Subject, project_names: dict[str, str],
          home: Path = HOME, cache: Path | None = None) -> Placement:
    p = Path(os.path.abspath(path))
    result = Placement()
    if c.kind == "agentic":
        result.notes.append(f"an agent file ({c.detail}): the tool that reads it decides where it lives, so it "
                            "is left to the organiser (not built yet)")
        return result
    scores: dict[str, float] = {}
    reasons: dict[str, list[str]] = {}

    def add(folder: str, value: float, why: str) -> None:
        scores[folder] = scores.get(folder, 0.0) + value
        reasons.setdefault(folder, []).append(why)

    for module in subject.local_modules:
        if folder := project_names.get(module.lower()):
            add(folder, 0.6, f"imports `{module}`, which lives in this project")
    for name in subject.projects:
        if (folder := project_names.get(name)) and name not in {m.lower() for m in subject.local_modules}:
            add(folder, 0.25, f"mentions {name}")
    for folder, (value, words) in _profile_scores(subject, profiles(home, cache)).items():
        if value >= MIN_SCORE or folder in scores:
            add(folder, value * PROFILE_WEIGHT, "files there share the words " + ", ".join(words))
    here = str(p.parent)
    for folder, value in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:3]:
        files = [f for f in _files(Path(folder)) if f != p]
        confidence = "high" if value >= 0.6 else "medium" if value >= 0.3 else "low"
        if len(files) < 3:
            confidence = "low"
            reasons[folder].append(f"weak evidence: only {len(files)} other file(s) there")
        if folder == here:
            reasons[folder].append("it is already here")
        result.suggestions.append(Suggestion(folder, round(value, 2), confidence, reasons[folder],
                                             [f.name for f in files[:5]], _duplicates(p, Path(folder))))
    if not result.suggestions and subject.terms:
        parent = home / ("Documents" if c.kind in ("document", "data", "media") else "Projects")
        result.new_folder = str(parent / "-".join(t.word for t in subject.terms[:2]))
        result.notes.append("nothing scores well, so a new folder is suggested instead of a poor match")
    return result
