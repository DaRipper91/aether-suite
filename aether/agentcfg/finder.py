"""Agent-config finder (tool D): every agent instruction and configuration file under a folder.

Skills are collapsed into one row per skills folder, because a home folder can hold thousands.
Each file is reported with its real path (symlinks resolved), the tool it belongs to, its role and
its scope. Names only: this reads no file contents, so secrets are never touched.
"""
from __future__ import annotations

import fnmatch
import os
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from aether.agentcfg.registry import Tool, load_tools
from aether.readdepth import read_text
from aether.refs.common import HOME, MENTION_RE, SCAN_LEVELS, is_secret_path, normalise_mention, skip_dir

# file name -> (role, tool hint)
NAME_RULES: dict[str, tuple[str, str]] = {
    "AGENTS.md": ("instructions", "any"), "AGENTS.override.md": ("instructions", "codex"),
    "CLAUDE.md": ("instructions", "claude-code"), "CLAUDE.local.md": ("instructions", "claude-code"),
    "GEMINI.md": ("instructions", "gemini-cli"), "QWEN.md": ("instructions", "qwen-code"),
    "CRUSH.md": ("instructions", "crush"), "CONVENTIONS.md": ("instructions", "aider"),
    ".cursorrules": ("rules", "cursor"), ".clinerules": ("rules", "cline"), ".windsurfrules": ("rules", "windsurf"),
    "copilot-instructions.md": ("instructions", "copilot-cli"),
    "opencode.json": ("config", "opencode"), ".mcp.json": ("mcp", "any"), ".aider.conf.yml": ("config", "aider"),
    "SKILL.md": ("skill", "any"), "MEMORY.md": ("memory", "any"),
}
# (parent folder name, glob) -> role
PARENT_RULES = (
    (".cursor/rules", "*.mdc", "rules", "cursor"), (".claude/agents", "*.md", "agent", "claude-code"),
    (".claude/commands", "*.md", "command", "claude-code"), (".claude/rules", "*.md", "rules", "claude-code"),
    (".claude", "settings*.json", "config", "claude-code"), (".codex", "config.toml", "config", "codex"),
    (".codex/agents", "*.toml", "agent", "codex"), (".gemini", "settings.json", "config", "gemini-cli"),
)


# A file under one of these folders ships inside a plugin, extension or cache: it is somebody else's
# content stored in the tool's folder, not the user's own configuration.
BUNDLED_PARTS = frozenset({"plugins", "extensions", "marketplaces", "cache", ".tmp", "templates"})


@dataclass
class AgentFile:
    path: str
    real: str
    role: str
    tool: str
    scope: str            # global | project | nested | bundled
    size: int
    is_symlink: bool
    also_via: list[str] = field(default_factory=list)
    title: str = ""                                          # detailed and deep: the first heading or line
    imports: list[str] = field(default_factory=list)         # detailed and deep: paths and @imports it names
    note: str = ""                                           # detailed and deep: why contents were not read


def _peek(path: str, depth: str = "standard", keywords: list[str] | None = None) -> tuple[str, list[str], str]:
    """First meaningful line and the paths a file names. Credential-looking files are never opened."""
    if is_secret_path(path):
        return "", [], "credential-looking file name: contents not read"
    got = read_text(path, depth, keywords)
    if got is None:
        return "", [], "unreadable or not text"
    text = got.text
    title = next((ln.strip().lstrip("# ").strip()[:100] for ln in text.splitlines() if ln.strip()), "")
    names = {normalise_mention(m.group(0)) for m in MENTION_RE.finditer(text)}
    names |= {ln.strip()[1:].split()[0] for ln in text.splitlines()
              if ln.strip().startswith("@") and len(ln.strip()) > 1 and "/" in ln.strip()[:40]}
    return title, sorted(names)[:30], got.note


@dataclass
class SkillFamily:
    root: str
    count: int
    tool: str


def _classify(path: str, name: str) -> tuple[str, str] | None:
    if name in NAME_RULES:
        return NAME_RULES[name]
    norm = path.replace(os.sep, "/")
    for parent, pattern, role, tool in PARENT_RULES:
        if fnmatch.fnmatch(name, pattern) and norm.endswith(f"/{parent}/{name}"):
            return role, tool
    return None


def _owner(path: str, tools: list[Tool], hint: str) -> str:
    if hint != "any":
        return hint
    p = Path(path)
    for t in tools:
        for q in (*t.paths, *t.skills, *t.agents):
            if p == q or q in p.parents:
                return t.id
    return "project"


def find_agent_files(root: Path = HOME, tools: list[Tool] | None = None, collapse_skills: bool = True,
                     home: Path = HOME, level: str = "normal", read: str | None = None,
                     keywords: list[str] | None = None) -> dict:
    """``level`` (which files): normal prunes caches and transcripts; detailed also walks the transcript and
    backup folders; deep walks everything that can hold text. ``read`` (how much of each file): None reads no
    contents at all (names only); otherwise a depth from ``aether.readdepth`` (title and named paths)."""
    if level not in SCAN_LEVELS:
        raise ValueError(f"scan level must be one of {SCAN_LEVELS}, not {level!r}")
    tools = tools if tools is not None else load_tools(home=home)
    root = Path(root)
    found: dict[str, AgentFile] = {}
    by_real: dict[str, list[str]] = defaultdict(list)
    families: dict[str, int] = defaultdict(int)
    family_tool: dict[str, str] = {}
    for base, dirs, files in os.walk(root):
        rel = os.path.relpath(base, root)
        dirs[:] = [d for d in dirs if not skip_dir(rel, d, level)]
        for name in files:
            p = os.path.join(base, name)
            hit = _classify(p, name)
            if hit is None:
                continue
            role, hint = hit
            if role == "skill" and collapse_skills:
                fam = os.path.dirname(os.path.dirname(p))
                families[fam] += 1
                family_tool.setdefault(fam, _owner(fam, tools, hint))
                continue
            try:
                st = os.lstat(p)
            except OSError:
                continue
            real = os.path.realpath(p)
            tool = _owner(p, tools, hint)
            in_tool_home = any(q == Path(p) or q in Path(p).parents for t in tools for q in t.paths)
            bundled = bool(BUNDLED_PARTS & set(Path(p).relative_to(root).parts[:-1])) if in_tool_home else False
            scope = ("bundled" if bundled else "global") if (in_tool_home or Path(p).parent == home) else "project"
            found[p] = AgentFile(p, real, role, tool, scope, st.st_size, os.path.islink(p))
            if read and not os.path.islink(p):
                found[p].title, found[p].imports, found[p].note = _peek(p, read, keywords)
            by_real[real].append(p)
    for paths in by_real.values():
        if len(paths) > 1:
            for p in paths:
                found[p].also_via = [q for q in paths if q != p]
    for p, f in found.items():
        if f.scope != "project":
            continue
        # nested = a file of the same name higher up in the SAME git repository (the repo root is the
        # nearest folder holding .git; without one there is no nesting to speak of)
        name, here = os.path.basename(p), Path(p).parent
        repo = next((d for d in (here, *here.parents) if (d / ".git").exists()), None)
        if repo is None or repo == here:      # no repo, or this IS the repo's root file
            continue
        for d in here.parents:
            if os.path.join(d, name) in found:
                f.scope = "nested"
                break
            if d == repo:
                break
    return {"files": sorted(found.values(), key=lambda f: f.path),
            "skill_families": sorted((SkillFamily(r, n, family_tool.get(r, "project")) for r, n in families.items()),
                                     key=lambda s: -s.count)}
