"""One file in, what it is, what it is about and where it could go. Shared by the CLI and the Map."""
from __future__ import annotations

import os
from pathlib import Path

from aether.agentcfg.registry import load_tools
from aether.refs.common import HOME
from aether.sorter.classify import Classification, classify
from aether.sorter.place import Placement, place
from aether.sorter.subject import Subject, extract_subject


def known_names(projects: str | os.PathLike[str]) -> dict[str, str]:
    """Lowercase project and tool names; a project maps to its folder, a tool to ""."""
    names: dict[str, str] = {}
    if os.path.isdir(projects):
        names = {d.lower(): os.path.join(projects, d) for d in os.listdir(projects)
                 if os.path.isdir(os.path.join(projects, d)) and not d.startswith((".", "_"))}
    for tool in load_tools():
        names.setdefault(tool.id, "")
    return names


def suggest(path: str | os.PathLike[str], home: Path = HOME) -> tuple[Classification, Subject, Placement]:
    """Read-only apart from the folder-profile cache."""
    names = known_names(home / "Projects")
    c = classify(path)
    subject = extract_subject(c, names)
    return c, subject, place(path, c, subject, {k: v for k, v in names.items() if v}, home=home)
