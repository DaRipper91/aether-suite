"""Split instruction prose into directives: what each one tells an agent, and which files it sends it to."""
from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from aether.docsim.parts import split_parts
from aether.refs.common import redact

NEVER_RE = re.compile(r"\b(never|do not|don't|must not|mustn't|may not|cannot be|not allowed|forbidden|"
                      r"off-limits|without asking)\b", re.I)
DO_RE = re.compile(r"\b(always|must|should|required|ensure|prefer|make sure)\b|^\W*(use|run|add|keep|write|check|"
                   r"verify|ask|report|update|follow|read|open|create|stop|treat|state|confirm)\b", re.I)
READ_RE = re.compile(r"\b(read|see|consult|refer to|follow|check)\b[^.\n]{0,80}?(`[^`]+`|\S+\.(?:md|toml|json|ya?ml))",
                     re.I)
FIRST_RE = re.compile(r"\b(first|before)\b", re.I)
URL_RE = re.compile(r"https?://[^\s)>\]`\"']+")
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
CODE_RE = re.compile(r"`([^`\n]+)`")
SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z`\"*(])")
NOT_A_PATH_RE = re.compile(r"^/[\w-]+$|^(origin|upstream|hub)/|^(file://)?/path/to/")   # slash commands, git refs
PATHISH_RE = re.compile(r"^(~|\.{1,2})?/[\w.@+-]+(/[\w.@+*-]+)*/?$|^[\w.@+-]+(/[\w.@+-]+)+/?$|"
                        r"^[\w@+-][\w.@+-]*\.(md|toml|json|ya?ml|py|sh|fish|txt|cfg|ini)$")


@dataclass
class Reference:
    kind: str              # path | command | url
    text: str
    state: str             # ok | missing | broken link | not installed | not fetched
    resolved: str = ""


@dataclass
class Directive:
    line: int
    heading: str
    kind: str              # never | read-first | read | do | info
    text: str
    reads: list[str] = field(default_factory=list)      # files it sends the agent to (graph edges)


def check_path(text: str, base: Path, home: Path) -> Reference:
    raw = text.split("#", 1)[0].rstrip("/.,:;") or text
    p = Path(str(home) + raw[1:]) if raw.startswith("~") else Path(raw.removeprefix("file://"))
    p = p if p.is_absolute() else Path(os.path.normpath(base / p))
    if "*" in raw:
        anchor = Path(p.anchor)
        hit = next(iter(anchor.glob(str(p.relative_to(anchor)))), None)
        return Reference("path", text, "ok" if hit else "missing", str(p))
    if p.is_symlink() and not p.exists():
        return Reference("path", text, "broken link", str(p))
    if p.exists():
        return Reference("path", text, "ok", str(p))
    # a bare name such as AGENTS.md is usually a kind of file, not one particular file
    return Reference("path", text, "missing" if "/" in raw else "not beside it", str(p))


def references(text: str, base: Path, home: Path) -> list[Reference]:
    """Every file, URL and command the text names, checked once each. Nothing is run or fetched."""
    out: dict[tuple[str, str], Reference] = {}
    for url in URL_RE.findall(text):
        out[("url", url)] = Reference("url", url.rstrip(".,:;"), "not fetched")
    targets = [t for t in LINK_RE.findall(text) if "://" not in t or t.startswith("file://")]
    for t in targets:
        if not t.startswith("#") and not NOT_A_PATH_RE.match(t):
            out[("path", t)] = check_path(t, base, home)
    fenced = False
    commands: list[str] = []
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced and line.lstrip().strip("`~").strip() in ("bash", "sh", "fish", "console", "shell")
            continue
        if fenced:
            words = line.strip().removeprefix("$ ").split()
            if words and re.fullmatch(r"[a-z][\w.+-]*", words[0]):
                commands.append(words[0])
            continue
        for span in CODE_RE.findall(line):
            span = span.strip()
            if NOT_A_PATH_RE.match(span) and not Path(span).exists():
                continue
            if PATHISH_RE.match(span):
                first = span.split("/", 1)[0]
                if "/" in span and first not in ("", "~", ".", "..") and not Path(span.rstrip("/")).suffix \
                        and not (base / first).exists():
                    continue                                    # a setting or route name, such as a/b
                out.setdefault(("path", span), check_path(span, base, home))
            elif re.fullmatch(r"[a-z][\w.+-]*( [^<>]+)?", span) and " " in span:
                first = span.split()[0]
                # inline code is often a phrase: count it only when it looks like a command line
                if shutil.which(first) or re.search(r" (-|~/|\./|/)", span):
                    commands.append(first)
    builtins = {"cd", "export", "source", "set", "echo", "if", "for", "then", "fi", "done", "do", "end"}
    for name in commands:
        if name not in builtins:
            out[("command", name)] = Reference("command", name, "ok" if shutil.which(name) else "not installed")
    return list(out.values())


def classify_directive(text: str) -> str:
    if NEVER_RE.search(text):
        return "never"
    if READ_RE.search(text):
        return "read-first" if FIRST_RE.search(text) else "read"
    return "do" if DO_RE.search(text) else "info"


def split_directives(text: str, base: Path, home: Path) -> list[Directive]:
    """One directive per sentence, so "always do X. Never do Y." is two."""
    out = []
    for part in split_parts(text):
        if part.kind in ("frontmatter", "code"):
            continue
        body = re.sub(r"\*\*|__", "", re.sub(r"^\s*([-*+]|\d+[.)])\s+", "", part.text))
        for sentence in SENTENCE_RE.split(" ".join(body.split())):
            if len(sentence.split()) < 3:
                continue
            kind = classify_directive(sentence)
            reads = []
            if kind in ("read", "read-first"):
                reads = [r.resolved for r in references(sentence, base, home) if r.kind == "path" and r.state == "ok"]
            out.append(Directive(part.line, part.heading, kind, redact(sentence), reads))
    return out
