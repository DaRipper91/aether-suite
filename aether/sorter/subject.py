"""Find what a file is about, deterministically, and say where each clue came from."""
from __future__ import annotations

import ast
import math
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from aether.readdepth import read_text
from aether.refs.common import MENTION_RE, SECRET_CONTENT_RE, normalise_mention
from aether.sorter.classify import Classification

MAX_READ = 200_000
WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9]{2,}")
CAMEL_RE = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])")
STOP = frozenset({
    "https", "http", "www", "com", "org", "github", "html", "yaml", "toml", "json",
    "the", "and", "for", "are", "but", "not", "you", "all", "any", "can", "had", "her", "was", "one",
    "our", "out", "has", "have", "this", "that", "with", "from", "they", "will", "would", "there",
    "their", "what", "about", "which", "when", "your", "said", "them", "been", "were", "into", "more",
    "some", "than", "then", "these", "those", "only", "also", "just", "like", "over", "such", "here",
    "very", "make", "made", "does", "done", "each", "other", "should", "could", "must", "may", "use",
    "used", "using", "usage", "run", "runs", "file", "files", "else", "elif", "def", "class", "return",
    "import", "print", "true", "false", "none", "null", "self", "args", "kwargs", "set", "get", "new",
    "see", "note", "notes", "todo", "example", "examples", "default", "option", "options", "value",
    "values", "name", "names", "type", "types", "path", "paths", "line", "lines", "text", "data",
    "info", "version", "section", "list", "item", "items", "step", "steps", "etc", "via", "per", "its",
})
SOURCE_WEIGHT = {"file name": 3.0, "title": 3.0, "heading": 2.0, "docstring": 2.0, "identifier": 1.5, "body": 1.0}


@dataclass
class Term:
    word: str
    weight: float
    sources: list[str]


@dataclass
class Subject:
    title: str = ""
    terms: list[Term] = field(default_factory=list)
    projects: list[str] = field(default_factory=list)     # known project or tool names it mentions
    local_modules: list[str] = field(default_factory=list)  # imports that match a project's package name
    paths: list[str] = field(default_factory=list)        # paths it names
    repo: str = ""                                          # the git repo it sits in
    notes: list[str] = field(default_factory=list)
    read: str = ""                                          # how much of the file was read, and why


def _split_identifier(name: str) -> list[str]:
    out = []
    for chunk in re.split(r"[_\-\s.]+", name):
        out += CAMEL_RE.findall(chunk)
    return [w.lower() for w in out if len(w) >= 3]


def _terms_from(text: str, weight_of: float) -> Counter:
    c: Counter = Counter()
    for w in WORD_RE.findall(text):
        for piece in (_split_identifier(w) if any(ch.isupper() for ch in w[1:]) else [w.lower()]):
            if piece not in STOP and len(piece) >= 3 and not piece.isdigit():
                c[piece] += weight_of
    return c


def _python_facts(text: str) -> tuple[str, list[str], list[str]]:
    """(docstring first line, identifier words, imported top-level names)"""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return "", [], []
    doc = (ast.get_docstring(tree) or "").strip().splitlines()
    idents, imports = [], []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            idents += _split_identifier(node.name)
        elif isinstance(node, ast.Import):
            imports += [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            imports.append(node.module.split(".")[0])
    return (doc[0] if doc else ""), idents, sorted(set(imports))


def _code_meaning(text: str, python: bool) -> str:
    """The human-written parts of source code: docstrings and comments. Variable names and
    keywords say little about the subject, so they are left out."""
    chunks: list[str] = []
    if python:
        try:
            tree = ast.parse(text)
            for node in ast.walk(tree):
                if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    doc = ast.get_docstring(node)
                    if doc:
                        chunks.append(doc)
        except (SyntaxError, ValueError):
            pass
    for line in text.splitlines():
        m = re.search(r"(?:^|\s)(?:#|//|--)\s+(.+)$", line)
        if m and not line.lstrip().startswith("#!"):
            chunks.append(m.group(1))
    return "\n".join(chunks)


def _header_comment(text: str) -> str:
    for line in text.splitlines()[:15]:
        s = line.strip()
        if s.startswith("#!") or not s:
            continue
        return s.lstrip("#/ -*").strip() if s.startswith(("#", "//", "--", "/*", "*")) else ""
    return ""


def _title_of(c: Classification, text: str, path: Path) -> tuple[str, str]:
    """(title, where it came from)"""
    if c.language == "Python" or path.suffix == ".py":
        doc, _i, _m = _python_facts(text)
        if doc:
            return doc, "docstring"
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":                    # frontmatter name / description
        for ln in lines[1:20]:
            if ln.startswith(("name:", "title:")):
                return ln.split(":", 1)[1].strip().strip("\"'"), "title"
    for ln in lines[:40]:
        m = re.match(r"^#{1,3}\s+(.+?)\s*#*$", ln)
        if m:
            return m.group(1), "title"
    if c.kind in ("script", "code"):
        hdr = _header_comment(text)
        if hdr:
            return hdr, "docstring"
    if c.kind in ("config", "data", "log"):
        return "", ""        # the first line of a config or log is not a title
    for ln in lines:
        if ln.strip():
            return ln.strip()[:100], "body"
    return "", ""


def extract_subject(c: Classification, project_names: Mapping[str, str] | None = None,
                    doc_freq: Mapping[str, int] | None = None, n_docs: int = 0, depth: str = "standard",
                    keywords: list[str] | None = None) -> Subject:
    """``project_names`` maps a lowercase project or tool name to the folder it lives in; ``doc_freq`` and
    ``n_docs`` (optional) down-weight words that appear in many documents. ``depth`` sets how much of the file
    is read (see ``aether.readdepth``); ``keywords`` matter only for depth ``full``."""
    s = Subject()
    path = Path(c.path)
    names = project_names or {}
    scores: dict[str, float] = {}
    why: dict[str, set[str]] = {}

    def add(counter: Counter, source: str) -> None:
        for w, n in counter.items():
            boost = 1 + math.log1p(n) * 0.3 if source == "body" else 1   # repeated body words count a little more
            scores[w] = scores.get(w, 0.0) + n * SOURCE_WEIGHT[source] * boost
            why.setdefault(w, set()).add(source)

    add(_terms_from(" ".join(_split_identifier(path.stem)), 1), "file name")
    s.repo = _git_root(path)
    if not c.readable:
        s.notes.append("contents not read" + (f" ({c.detail})" if c.detail else ""))
    else:
        got = read_text(path, depth, keywords)
        text = got.text if got else ""
        if got:
            extra = f" ({got.note})" if got.note and not got.note.startswith("read ") else ""
            s.read = f"{got.depth}: {got.bytes_read:,} of {got.total:,} bytes{extra}"
        text = "\n".join(ln for ln in text.splitlines() if not SECRET_CONTENT_RE.search(ln))
        s.title, src = _title_of(c, text, path)
        if s.title:
            add(_terms_from(s.title, 1), "title" if src != "docstring" else "docstring")
        for ln in text.splitlines():
            m = re.match(r"^#{1,6}\s+(.+?)\s*#*$", ln)
            if m and c.kind in ("document", "agentic"):
                add(_terms_from(m.group(1), 1), "heading")
        if path.suffix == ".py" or c.language == "Python":
            doc, idents, imports = _python_facts(text)
            add(Counter(idents), "identifier")
            s.local_modules = [m for m in imports if m.lower() in names]
        if c.kind in ("script", "code"):
            add(_terms_from(_code_meaning(text, path.suffix == ".py" or c.language == "Python"), 1), "docstring")
        else:
            add(_terms_from(text, 1), "body")
        s.paths = sorted({normalise_mention(m.group(0)) for m in MENTION_RE.finditer(text)})[:20]
        low = set(w.lower() for w in WORD_RE.findall(text)) | {path.stem.lower()}
        s.projects = sorted(n for n in names if n in low)[:10]
    for w in list(scores):
        if doc_freq and n_docs:
            scores[w] *= math.log((n_docs + 1) / (doc_freq.get(w, 0) + 1)) + 0.1
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:12]
    s.terms = [Term(w, round(v, 1), sorted(why[w])) for w, v in ranked]
    return s


def _git_root(path: Path) -> str:
    for parent in [path.parent, *path.parent.parents]:
        if (parent / ".git").exists():
            return str(parent)
        if parent == Path.home() or parent == parent.parent:
            break
    return ""
