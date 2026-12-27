"""Repos board source: branch, uncommitted work, ahead and behind for every repository, and CI on request.

Local facts come from ``git status``, which changes nothing and contacts no server. CI state asks GitHub
through ``gh``, so it is fetched only after ``ask_ci`` (the card's button) and kept for a while."""
from __future__ import annotations

import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from aether.data.source import Source

DEPTH = 3
MAX_REPOS = 100
GIT_TIMEOUT = 5.0
CI_TIMEOUT = 15.0
CI_KEEP = 10 * 60
# a repository's own config must not make looking at it run a program
_GIT = ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null"]


def find(root: str, depth: int = DEPTH) -> list[str]:
    """Repositories under ``root``. Does not look inside one, or follow links, or enter dot folders."""
    if os.path.isdir(os.path.join(root, ".git")):
        return [root]
    if not depth:
        return []
    try:
        with os.scandir(root) as found:
            below = sorted(e.path for e in found if e.is_dir(follow_symlinks=False) and not e.name.startswith("."))
    except OSError:
        return []
    return [repo for path in below for repo in find(path, depth - 1)][:MAX_REPOS]


def status(repo: str) -> dict[str, Any]:
    out: dict[str, Any] = {"path": repo, "branch": "?", "dirty": 0, "ahead": 0, "behind": 0, "upstream": False,
                           "error": "", "ci": ""}
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
    try:
        text = subprocess.run([*_GIT, "-C", repo, "status", "--porcelain=v2", "--branch"], capture_output=True,
                              check=True, timeout=GIT_TIMEOUT, env=env).stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        out["error"] = "git took too long"
        return out
    except (OSError, subprocess.SubprocessError):
        out["error"] = "git could not read it"
        return out
    for line in text.splitlines():
        if line.startswith("# branch.head "):
            out["branch"] = line[14:]
        elif line.startswith("# branch.ab "):
            ahead, behind = line[12:].split()
            out.update(ahead=int(ahead), behind=-int(behind), upstream=True)
        elif not line.startswith("#"):
            out["dirty"] += 1
    return out


def ci_state(repo: str, branch: str) -> str:
    """The newest GitHub Actions run of ``branch``: passed, failed, running, "" for none, or why not."""
    try:
        done = subprocess.run(["gh", "run", "list", f"--branch={branch}", "--limit", "1", "--json",
                               "status,conclusion"], cwd=repo, capture_output=True, check=True, timeout=CI_TIMEOUT)
        runs = json.loads(done.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return "unknown"
    if not runs:
        return ""
    if runs[0].get("status") != "completed":
        return "running"
    return {"success": "passed", "failure": "failed"}.get(runs[0].get("conclusion"), runs[0].get("conclusion", ""))


class ReposSource(Source):
    name = "repos"

    def __init__(self, root: str | Path) -> None:
        self._root = str(root)
        self._want_ci = False
        self._ci: dict[tuple[str, str], tuple[float, str]] = {}

    def ask_ci(self) -> None:
        """The next fetch may contact GitHub."""
        self._want_ci = True

    def _fetch(self) -> dict[str, Any]:
        if not os.path.isdir(self._root):
            raise RuntimeError(f"{self._root} is not there")
        ask, self._want_ci = self._want_ci, False
        with ThreadPoolExecutor(8) as pool:
            rows = list(pool.map(status, find(self._root)))
            if ask:
                wanted = [(r["path"], r["branch"]) for r in rows if r["upstream"]]
                now = time.time()
                for key, state in zip(wanted, pool.map(lambda k: ci_state(*k), wanted), strict=True):
                    self._ci[key] = (now, state)
        for row in rows:
            at, state = self._ci.get((row["path"], row["branch"]), (0.0, ""))
            row["ci"] = state if time.time() - at < CI_KEEP else ""
            row["name"] = os.path.relpath(row["path"], self._root) if row["path"] != self._root \
                else os.path.basename(self._root)
        return {"root": self._root, "repos": rows, "ci_asked": bool(self._ci)}
