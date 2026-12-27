"""Leftovers finder (tool J): what AI tools that are no longer installed left behind.

For every registry tool that is not installed, list the places it kept files that still exist, how
big they are, whether they hold logins (by file name; contents are never read), and whether
anything still points at them. A folder shared with an installed tool is never a leftover.
Everything here is a *candidate*: a tool run from an AppImage or a container looks uninstalled.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from aether.agentcfg.registry import Probe, Tool, installed_evidence, load_tools
from aether.refs.common import HOME, SCAN_LEVELS, is_secret_path, skip_dir

MAX_ENTRIES = 200_000


@dataclass
class Leftover:
    tool: str
    path: Path
    size_bytes: int
    last_modified: float
    holds_credentials: bool
    credential_files: list[str]
    entries: list[str]
    pointers: list[str] = field(default_factory=list)
    pointers_checked: bool = False
    how_found: str = "registry"        # registry | name match (detailed: known folders, deep: anywhere)

    @property
    def in_use_by_link(self) -> bool:
        return bool(self.pointers)


def _related(a: Path, b: Path) -> bool:
    return a == b or a in b.parents or b in a.parents


def measure(path: Path) -> tuple[int, float, list[str]]:
    """Total bytes, newest modification time, and the names of credential-looking files in a tree."""
    total, newest, creds = 0, 0.0, []
    seen = 0
    if path.is_file() or path.is_symlink():
        st = os.lstat(path)
        return st.st_size, st.st_mtime, ([str(path)] if is_secret_path(path) else [])
    for base, _dirs, files in os.walk(path):
        for name in files:
            seen += 1
            if seen > MAX_ENTRIES:
                return total, newest, creds
            p = os.path.join(base, name)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            total += st.st_size
            newest = max(newest, st.st_mtime)
            if is_secret_path(p):
                creds.append(p)
    return total, newest, creds


XDG_PARENTS = (".config", ".local/share", ".local/state", ".cache")


def _name_matches(tool: Tool, home: Path, level: str, skip: set[Path]) -> list[Path]:
    """Folders and files whose *name* is the tool's id, outside the places the registry already lists.

    detailed looks in the home folder and the XDG folders only; deep walks the whole home folder. A name
    match is weaker evidence than a registry path, so these rows say so."""
    # the id as a whole word: "crush-helper" and ".crush" match, "kstars_clines.svg" (for cline) does not
    word = re.compile(rf"(?<![a-z0-9]){re.escape(tool.id.lower())}(?![a-z0-9])")
    out: list[Path] = []

    def consider(p: Path) -> bool:
        if word.search(p.name.lower()) and p not in skip and not any(_related(p, q) for q in tool.paths):
            out.append(p)
            return True
        return False

    if level == "deep":
        for base, dirs, files in os.walk(home):
            rel = os.path.relpath(base, home)
            dirs[:] = [d for d in dirs if not skip_dir(rel, d, "deep")]
            # a matched folder is one row, not its contents
            dirs[:] = [d for d in dirs if not consider(Path(base) / d)]
            for name in files:
                consider(Path(base) / name)
    else:
        for parent in (".", *XDG_PARENTS):
            folder = home / parent
            try:
                for name in os.listdir(folder):
                    consider(folder / name)
            except OSError:
                continue
    return out


def find_leftovers(tools: list[Tool] | None = None, probe: Probe | None = None, index=None,
                   level: str = "normal", home: Path = HOME) -> dict:
    """Returns {"leftovers": [...], "installed": {id: evidence}, "shared": [(path, owners)], "missing_tools": [...]}

    ``level``: normal reports the paths the registry lists for each missing tool; detailed also reports
    folders in the home and XDG folders whose name is the tool's id; deep walks the whole home folder for
    such names. Name matches are weaker evidence and are labelled."""
    if level not in SCAN_LEVELS:
        raise ValueError(f"scan level must be one of {SCAN_LEVELS}, not {level!r}")
    tools = tools if tools is not None else load_tools()
    probe = probe or Probe()
    installed = {t.id: installed_evidence(t, probe) for t in tools}
    live = [t for t in tools if installed[t.id]]
    leftovers: list[Leftover] = []
    shared: list[tuple[str, list[str]]] = []
    claimed: set[Path] = set()
    for tool in tools:
        if installed[tool.id]:
            continue
        for p in tool.paths:
            if not os.path.lexists(p) or p in claimed:
                continue
            owners = [t.name for t in live if any(_related(p, q) for q in t.paths)]
            if owners:
                shared.append((str(p), owners))
                continue
            claimed.add(p)
            size, newest, found = measure(p)
            known = [str(c) for c in tool.credential_files if os.path.lexists(c) and _related(c, p)]
            creds = sorted(set(found) | set(known))
            entries = sorted(os.listdir(p))[:8] if p.is_dir() else []
            lo = Leftover(tool.name, p, size, newest, bool(creds), creds, entries)
            if index is not None:
                lo.pointers = [f"{h.kind}: {h.src}" for h in index.refs_to(p, 20)]
                lo.pointers_checked = True
            leftovers.append(lo)
        if level != "normal":
            for p in _name_matches(tool, Path(home), level, claimed):
                if p in claimed:
                    continue
                if any(_related(p, q) for t in live for q in t.paths):
                    continue
                claimed.add(p)
                size, newest, found = measure(p)
                entries = sorted(os.listdir(p))[:8] if p.is_dir() and not p.is_symlink() else []
                lo = Leftover(tool.name, p, size, newest, bool(found), sorted(found), entries,
                              how_found="name match")
                if index is not None:
                    lo.pointers = [f"{h.kind}: {h.src}" for h in index.refs_to(p, 20)]
                    lo.pointers_checked = True
                leftovers.append(lo)
    return {"leftovers": leftovers, "installed": installed, "shared": shared,
            "missing_tools": [t.name for t in tools if not installed[t.id]]}
