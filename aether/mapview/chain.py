"""The chain view: how the master instruction files flow on this machine, read from the files.

sources (``~/.config/ai/src``) -> generator (``bin/ai-rules``) -> built files -> the links each agent reads.
A built file is checked two ways: edited after it was installed, and behind its source. Nothing is
run and nothing is written."""
from __future__ import annotations

import hashlib
import json
import os
import pwd
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from aether.mapview.graph import Graph

# Where each agent looks for its user-wide instruction file, and which built file ``ai-rules`` wants there.
CONSUMERS = ((".claude/CLAUDE.md", "Claude Code", "master.md"), (".codex/AGENTS.md", "Codex", "agents.md"),
             (".gemini/GEMINI.md", "Gemini / Antigravity", "agents.md"),
             (".config/opencode/AGENTS.md", "OpenCode", "agents.md"),
             (".config/opencode/OPENCODE.md", "OpenCode (OPENCODE.md)", "agents.md"),
             (".opencode/AGENTS.md", "OpenCode (home)", "agents.md"), (".cursorrules", "Cursor", "agents.md"),
             ("AGENTS.md", "any agent started under home", ""), ("CLAUDE.md", "Claude Code under home", ""),
             ("GEMINI.md", "Gemini under home", ""))
OUTPUTS = {"master.md": ("src/core.md", "src/claude.md"), "agents.md": ("src/core.md",)}   # plus the device overlay


@dataclass
class Chain:
    graph: Graph
    facts: dict[str, list[str]] = field(default_factory=dict)     # path -> lines for the inspector
    summary: list[str] = field(default_factory=list)


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes() if path.is_file() else None
    except OSError:
        return None


def _device(root: Path) -> tuple[str, str]:
    """(device name, overlay path inside ``root``) as ai-rules would pick them; empty when unknown."""
    name = (_read(root / ".device") or b"").decode("utf-8", "replace").strip()
    try:
        table = tomllib.loads((_read(root / "devices.toml") or b"").decode())["device"]
        return name, table[name]["overlay"]
    except (KeyError, ValueError, TypeError):
        return name, ""


def _state(root: Path, name: str, overlay: str, record: dict) -> list[str]:
    """What is wrong with a built file; empty when it matches."""
    built = _read(root / name)
    if built is None:
        return ["not built yet"]
    wrong = []
    was = record.get(name, {}).get("sha256")
    if was and was != hashlib.sha256(built).hexdigest():
        wrong.append("edited after it was installed")
    parts = [_read(root / part) for part in (*OUTPUTS[name], overlay or "missing")]
    if None in parts:
        wrong.append("a source file is missing")
    else:
        parts[-1] = parts[-1].partition(b"\n")[2]                  # the overlay's "verified:" line is dropped
        if built.partition(b"\n")[2] != b"\n---\n\n".join(parts):   # the first line is the build stamp
            wrong.append("does not match its source")
    return wrong


def _facts(path: Path) -> list[str]:
    try:
        info = path.lstat()
    except OSError:
        return ["missing"]
    try:
        owner = pwd.getpwuid(info.st_uid).pw_name
    except KeyError:
        owner = str(info.st_uid)
    if path.is_symlink():
        return [f"link to {os.readlink(path)}", f"owner {owner}"]
    return ["a real file (a copy, not a link)", f"owner {owner}", "editable" if info.st_mode & 0o200 else "read-only"]


def _projects(folder: Path) -> list[str]:
    """How each project's CLAUDE.md relates to its AGENTS.md."""
    linked, separate, claude_only, agents_only = [], [], [], []
    try:
        entries = sorted(p for p in folder.iterdir() if p.is_dir())
    except OSError:
        return []
    for project in entries:
        claude, agents = project / "CLAUDE.md", project / "AGENTS.md"
        if claude.is_file() and agents.is_file():
            (linked if claude.samefile(agents) else separate).append(project.name)
        elif claude.is_file():
            claude_only.append(project.name)
        elif agents.is_file():
            agents_only.append(project.name)
    groups = (("CLAUDE.md and AGENTS.md are one file", linked), ("Two separate files that can drift", separate),
              ("CLAUDE.md only", claude_only), ("AGENTS.md only", agents_only))
    return [f"{label} ({len(names)}): {', '.join(names)}" for label, names in groups if names]


def build(home: Path | str | None = None) -> Chain:
    home = Path(home or Path.home())
    root = home / ".config" / "ai"
    device, overlay = _device(root)
    try:
        record = json.loads(_read(root / "state" / "installed.json") or b"{}").get("outputs", {})
    except (ValueError, AttributeError):
        record = {}
    chain = Chain(Graph())
    graph = chain.graph

    def add(path: Path, label: str, facts: list[str]) -> str:
        key = str(path)
        graph.labels[key] = label
        chain.facts[key] = facts
        return key

    outputs = []
    for name in OUTPUTS:
        if (root / name).exists():
            wrong = _state(root, name, overlay, record)
            key = add(root / name, name, _facts(root / name) + (wrong or ["matches its source"]))
            outputs.append(key)
            if wrong:
                graph.bad.add(key)
                chain.summary.append(f"{name}: {'; '.join(wrong)}")
            else:
                chain.summary.append(f"{name}: matches its source")

    links = []
    for relative, agent, wanted in CONSUMERS:
        path = home / relative
        if not os.path.lexists(path):
            continue
        real = os.path.realpath(path)
        key = add(path, agent, [f"read by {agent}"] + _facts(path))
        links.append(key)
        if real in outputs:
            graph.edges.append((real, key, "symlink"))
            if wanted and Path(real).name != wanted:
                graph.bad.add(key)
                chain.facts[key].append(f"ai-rules wants {wanted} here")
                chain.summary.append(f"{agent}: reads {Path(real).name}, ai-rules wants {wanted}")
        elif not os.path.exists(real):
            graph.bad.add(key)
            chain.summary.append(f"{agent}: broken link")
        else:
            chain.summary.append(f"{agent}: reads its own file, not a built one")

    generator = root / "bin" / "ai-rules"
    sources = []
    if generator.is_file():
        stage = add(generator, "ai-rules", ["builds from committed sources"] + _facts(generator))
        for relative in ("src/core.md", "src/claude.md", overlay):
            if relative and (root / relative).is_file():
                key = add(root / relative, relative, ["source: edit this one"] + _facts(root / relative))
                sources.append(key)
                graph.edges.append((key, stage, "path"))
        graph.edges += [(stage, output, "path") for output in outputs]
        graph.levels = [links, outputs, [stage], sources]           # levels[0] is drawn on the right
    else:
        graph.levels = [links, outputs] if outputs else [links]
    graph.levels = [level for level in graph.levels if level]
    if not graph.levels:
        graph.reason = "No instruction files found for any agent."
    elif device:
        chain.summary.insert(0, f"Device: {device}")
    chain.summary += _projects(home / "Projects")
    return chain
