"""The walk-through data for one document: outline, references, directives, size, leftovers and gaps."""
from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from aether.agentcfg.resolver import load_rules, resolve, rule_tools
from aether.docsim.parts import FENCE_RE, HEADING_RE
from aether.refs.common import HOME, SECRET_CONTENT_RE, is_secret_path
from aether.review.directives import Directive, Reference, references, split_directives

EXPECTATIONS = Path(__file__).parent / "expectations.toml"
AGENT_NAMES = {"claude.md", "agents.md", "gemini.md", "claude.local.md", "agents.override.md", "qwen.md"}
TODO_RE = re.compile(r"\b(TODO|FIXME|TBD|XXX)\b")
MAX_BYTES = 1_000_000


@dataclass
class Section:
    level: int
    title: str
    line: int
    words: int = 0


@dataclass
class Gap:
    part: str
    source: str


@dataclass
class Walkthrough:
    path: str
    type: str                                                   # readme agent-instructions skill runbook plan other
    bytes: int = 0
    approx_tokens: int = 0                                      # characters / 4, an estimate
    outline: list[Section] = field(default_factory=list)
    references: list[Reference] = field(default_factory=list)
    directives: list[Directive] = field(default_factory=list)
    leftovers: list[str] = field(default_factory=list)
    gaps: list[Gap] = field(default_factory=list)
    loaded_by: dict[str, str] = field(default_factory=dict)     # tool -> how, when started in its folder
    over_cap: list[str] = field(default_factory=list)
    refused: str = ""


def document_type(path: Path, text: str) -> str:
    name = path.name.lower()
    if name in AGENT_NAMES or "/.claude/rules/" in str(path) or "/.agents/rules/" in str(path):
        return "agent-instructions"
    if name == "skill.md":
        return "skill"
    if name.startswith("readme"):
        return "readme"
    stem = path.stem.lower()
    if "runbook" in stem or "runbook" in str(path.parent).lower():
        return "runbook"
    if re.search(r"plan|design|roadmap", stem) or "/plans/" in str(path):
        return "plan"
    return "other"


def outline_of(text: str) -> tuple[list[Section], list[str]]:
    """Headings with the words under each, and the empty or repeated ones."""
    sections: list[Section] = []
    fenced = False
    for n, line in enumerate(text.splitlines(), 1):
        if FENCE_RE.match(line):
            fenced = not fenced
        m = None if fenced else HEADING_RE.match(line)
        if m:
            sections.append(Section(len(m.group(1)), m.group(2), n))
        elif sections:
            sections[-1].words += len(line.split())
    problems, seen = [], {}
    for i, s in enumerate(sections):
        has_child = i + 1 < len(sections) and sections[i + 1].level > s.level
        if not s.words and not has_child:
            problems.append(f"line {s.line}: empty section '{s.title}'")
        key = (s.level, s.title.lower())
        if key in seen:
            problems.append(f"line {s.line}: heading '{s.title}' repeats line {seen[key]}")
        seen.setdefault(key, s.line)
    return sections, problems


def gaps_of(kind: str, text: str, expectations: Path = EXPECTATIONS) -> list[Gap]:
    with open(expectations, "rb") as fh:
        rows = tomllib.load(fh)["expect"]
    low = text.lower()
    front = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    out = []
    for row in rows:
        if row["type"] != kind:
            continue
        if key := row.get("frontmatter"):
            found = bool(front and re.search(rf"^{key}\s*:\s*\S", front.group(1), re.M))
        else:
            found = any(word in low for word in row["any"])
        if not found:
            out.append(Gap(row["part"], row["source"]))
    return out


def loaded_by(path: Path, home: Path = HOME, env: dict[str, str] | None = None) -> tuple[dict[str, str], list[str]]:
    """Which tools load this file when started in its own folder, and which of them cut it short."""
    real = os.path.realpath(path)
    folder = path.parent
    if folder.name.startswith("."):
        folder = folder.parent                       # a global file is loaded from anywhere
    out: dict[str, str] = {}
    over: list[str] = []
    size = path.stat().st_size
    for tool in rule_tools():
        for step in resolve(tool, folder, home=home, env=env).steps:
            if step.loaded and step.real == real:
                out[tool] = step.why
                cap = load_rules(tool).get("project", {}).get("file_cap", 0)
                if cap and size > cap:
                    over.append(f"{tool} cuts it off after {cap:,} characters")
                break
    return out, over


def walk(path: str | os.PathLike[str], home: Path = HOME, env: dict[str, str] | None = None) -> Walkthrough:
    p = Path(os.path.abspath(path))
    result = Walkthrough(str(p), "other")
    if is_secret_path(p) or is_secret_path(os.path.realpath(p)):
        result.refused = "named like a credential file: not read"
    elif not p.is_file():
        result.refused = "not a file"
    elif p.stat().st_size > MAX_BYTES:
        result.refused = f"larger than {MAX_BYTES:,} bytes"
    if result.refused:
        return result
    text = p.read_text(encoding="utf-8", errors="replace")
    if "\0" in text:
        result.refused = "not a text file"
        return result
    if SECRET_CONTENT_RE.search(text):
        result.refused = "holds something shaped like a credential: not shown"
        return result
    result.type = document_type(p, text)
    result.bytes = p.stat().st_size
    result.approx_tokens = len(text) // 4
    result.outline, result.leftovers = outline_of(text)
    result.leftovers += [f"line {n}: {line.strip()[:80]}" for n, line in enumerate(text.splitlines(), 1)
                         if TODO_RE.search(line)]
    base = Path(os.path.realpath(p)).parent
    result.references = references(text, base, home)
    result.directives = split_directives(text, base, home)
    result.gaps = gaps_of(result.type, text)
    result.loaded_by, result.over_cap = loaded_by(p, home, env)
    return result
