"""The user's layout rules, and what on the Map breaks them. No Qt; reads names, never moves anything.

The rules live in ``~/.config/aether/layout.toml``. Without the file the two defaults apply: repositories
live under ``~/Projects``, and a git worktree sits beside its repository."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path

from aether.mapview.scan import Node

TEMPLATE = """# Aether layout rules. Boxes on the Map that break one are marked by the "Layout rules" overlay.

# Folder your git repositories live under. "" turns the rule off.
projects = "~/Projects"

# A git worktree sits in the same folder as its repository.
worktrees_beside_repo = true

# Places the rules say nothing about.
ignore = []

# Your own rules: files or folders whose name matches belong under a folder.
# [[rule]]
# match = "*.iso"
# under = "~/Images"
"""


@dataclass(frozen=True)
class Rules:
    home: str
    projects: str
    worktrees_beside_repo: bool = True
    ignore: tuple[str, ...] = ()
    named: tuple[tuple[str, str], ...] = ()      # (name pattern, folder it belongs under)
    error: str = ""                              # why the file was not used


def file_for(home: str | None = None) -> Path:
    home = home or os.path.expanduser("~")
    return Path(os.environ.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")) / "aether" / "layout.toml"


def load(home: str | None = None) -> Rules:
    home = os.path.abspath(home or os.path.expanduser("~"))

    def full(path: str) -> str:
        if path == "~" or path.startswith("~/"):
            path = home + path[1:]
        return os.path.normpath(os.path.join(home, path))

    default = Rules(home, os.path.join(home, "Projects"))
    try:
        data = tomllib.loads(file_for(home).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as exc:
        return Rules(home, default.projects, error=f"layout.toml was not read: {exc}")
    projects = data.get("projects", "~/Projects")
    named = tuple((r["match"], full(r["under"])) for r in data.get("rule", [])
                  if isinstance(r, dict) and isinstance(r.get("match"), str) and isinstance(r.get("under"), str))
    return Rules(home, full(projects) if isinstance(projects, str) and projects else "",
                 data.get("worktrees_beside_repo", True) is True,
                 tuple(full(p) for p in data.get("ignore", []) if isinstance(p, str)), named)


def write_template(home: str | None = None) -> Path:
    """The rules file, made with the commented defaults if it is not there."""
    path = file_for(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(path, "x", encoding="utf-8") as fh:
            fh.write(TEMPLATE)
    except FileExistsError:
        pass
    return path


def _under(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


def _hidden(path: str, home: str) -> bool:
    """Inside a dot folder: tools keep their own clones there."""
    return any(part.startswith(".") for part in os.path.relpath(path, home).split("/") if part != "..")


def _worktree_of(node: Node) -> str:
    """The repository a worktree belongs to, or "" (a submodule also has a ``.git`` file)."""
    try:
        with open(os.path.join(node.path, ".git"), encoding="utf-8", errors="replace") as fh:
            line = fh.readline(4096).strip()
    except OSError:
        return ""
    if not line.startswith("gitdir:") or "/.git/worktrees/" not in line:
        return ""
    found = line.removeprefix("gitdir:").strip().split("/.git/worktrees/")[0]
    return os.path.normpath(os.path.join(node.path, found))


def check(root: Node, rules: Rules) -> dict[str, str]:
    """Path -> why it is out of place, for everything under ``root`` that breaks a rule."""
    out: dict[str, str] = {}
    todo = [(root, False)]                      # (node, inside a repository)
    while todo:
        node, in_repo = todo.pop()
        if any(_under(node.path, p) for p in rules.ignore):
            continue
        git = next((c for c in node.children if c.name == ".git"), None)
        hidden = _hidden(node.path, rules.home)
        if git is not None and not hidden and node.path != rules.home:
            if git.kind == "dir":
                if rules.projects and not in_repo and not _under(node.path, rules.projects):
                    out[node.path] = f"repository outside {_tilde(rules.projects, rules.home)}"
            elif rules.worktrees_beside_repo and (main := _worktree_of(node)) \
                    and os.path.dirname(main) != os.path.dirname(node.path):
                out[node.path] = f"worktree not beside {_tilde(main, rules.home)}"
        if not in_repo and not hidden:
            for pattern, folder in rules.named:
                if node is not root and fnmatch(node.name, pattern) and not _under(node.path, folder):
                    out.setdefault(node.path, f"belongs under {_tilde(folder, rules.home)}")
        inside = in_repo or git is not None
        todo += [(c, inside) for c in node.children if c.name != ".git"]
    return out


def marks(folder: Node, rules: Rules) -> dict[str, str]:
    """``check`` plus, for each folder on the way down, how much it holds that is out of place."""
    found = check(folder, rules)
    counts: dict[str, int] = {}
    for path in found:
        parent = os.path.dirname(path)
        while _under(parent, folder.path) and parent != os.path.dirname(parent):
            counts[parent] = counts.get(parent, 0) + 1
            parent = os.path.dirname(parent)
    return {**{p: f"holds {n} out of place" for p, n in counts.items()}, **found}


def _tilde(path: str, home: str) -> str:
    return "~" + path[len(home):] if _under(path, home) else path
