"""The tool registry: one TOML file per AI tool or CLI, in ``aether/agentcfg/tools/``.

Each entry says how to tell the tool is installed, every place it keeps files, which of those hold
logins, which files are instructions, and which locations the tool *dictates* (it only looks
there, so such a file is linked, never moved). ``verified_on`` is empty when a rule was only
observed on this machine and not checked against the tool's documentation.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from aether.refs.common import HOME

TOOLS_DIR = Path(__file__).parent / "tools"
EXTRA_BIN_DIRS = (".local/bin", ".npm-global/bin", ".local/share/pnpm/bin", ".cargo/bin", ".bun/bin", "go/bin")


@dataclass(frozen=True)
class Tool:
    id: str
    name: str
    binaries: tuple[str, ...]
    packages: dict[str, tuple[str, ...]]
    paths: tuple[Path, ...]
    credential_files: tuple[Path, ...]
    global_instructions: tuple[Path, ...]
    project_instructions: tuple[str, ...]
    skills: tuple[Path, ...]
    agents: tuple[Path, ...]
    dictated: tuple[Path, ...]
    verified_on: str = ""
    source: str = ""
    notes: str = ""

    @property
    def verified(self) -> bool:
        return bool(self.verified_on)


def _paths(values: list[str], home: Path) -> tuple[Path, ...]:
    return tuple(home / v[2:] if v.startswith("~/") else Path(v) for v in values)


def load_tools(directory: Path = TOOLS_DIR, home: Path = HOME) -> list[Tool]:
    tools: list[Tool] = []
    for f in sorted(Path(directory).glob("*.toml")):
        d = tomllib.loads(f.read_text(encoding="utf-8"))
        tools.append(Tool(
            id=d["id"], name=d["name"], binaries=tuple(d.get("binaries", [])),
            packages={k: tuple(v) for k, v in d.get("packages", {}).items()},
            paths=_paths(d.get("paths", []), home), credential_files=_paths(d.get("credential_files", []), home),
            global_instructions=_paths(d.get("global_instructions", []), home),
            project_instructions=tuple(d.get("project_instructions", [])),
            skills=_paths(d.get("skills", []), home), agents=_paths(d.get("agents", []), home),
            dictated=_paths(d.get("dictated", []), home),
            verified_on=d.get("verified_on", ""), source=d.get("source", ""), notes=d.get("notes", ""),
        ))
    return tools


@dataclass
class Probe:
    """How installation is checked. Replaceable so tests need no real tools."""
    which: Callable[[str], str | None] = field(default=lambda name: _which(name))
    rpm: Callable[[str], bool] = field(default=lambda pkg: _rpm(pkg))


def _which(name: str, home: Path = HOME) -> str | None:
    extra = os.pathsep.join(str(home / d) for d in EXTRA_BIN_DIRS) + os.pathsep + "/usr/local/bin"
    return shutil.which(name, path=os.environ.get("PATH", "") + os.pathsep + extra)


def _rpm(pkg: str) -> bool:
    if not shutil.which("rpm"):
        return False
    return subprocess.run(["rpm", "-q", "--quiet", pkg], capture_output=True).returncode == 0


def installed_evidence(tool: Tool, probe: Probe | None = None) -> list[str]:
    """Why the tool counts as installed; an empty list means it was not found."""
    probe = probe or Probe()
    found = []
    for b in tool.binaries:
        path = probe.which(b)
        if path:
            found.append(f"binary {b} at {path}")
    for pkg in tool.packages.get("rpm", ()):
        if probe.rpm(pkg):
            found.append(f"rpm package {pkg}")
    return found
