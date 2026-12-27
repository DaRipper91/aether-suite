"""Archive tags and git bundles, and whether each is also on a remote. No Qt; changes nothing.

A bundle is judged against the remote-tracking branches, so it is as fresh as the last fetch. Tags need
the server's own list, which is asked for only when ``remotes`` is true."""
from __future__ import annotations

import os
import subprocess
from datetime import date
from pathlib import Path

from aether.data import repos
from aether.refs.common import SKIP_DIR_NAMES

BUNDLE_DEPTH = 4
MAX_BUNDLES = 200
REMOTE_TIMEOUT = 20.0

ON_REMOTE, ONLY_HERE, NOT_CHECKED, UNKNOWN, DIFFERS = \
    "on a remote", "only here", "not checked", "unknown", "differs on the remote"


def _git(repo: str | None, *args: str, timeout: float = repos.GIT_TIMEOUT) -> str | None:
    """Output, or None when git could not say."""
    where = ["-C", repo] if repo else []
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}
    try:
        return subprocess.run([*repos._GIT, *where, *args], capture_output=True, check=True, timeout=timeout,
                              env=env, stdin=subprocess.DEVNULL).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return None


def tags(repo: str, remotes: bool = False) -> list[dict]:
    text = _git(repo, "for-each-ref", "--format=%(refname:short)%09%(objectname)%09%(creatordate:short)",
                "refs/tags/archive")
    local = [line.split("\t") for line in (text or "").splitlines()]
    if not local:
        return []
    names = (_git(repo, "remote") or "").split()
    listed: list[dict[str, str]] = []
    failed = False
    if remotes:
        for remote in names:
            got = _git(repo, "ls-remote", "--tags", "--", remote, timeout=REMOTE_TIMEOUT)
            if got is None:
                failed = True
                continue
            listed.append({ref: sha for sha, ref in (x.split("\t", 1) for x in got.splitlines() if "\t" in x)})
    out = []
    for name, sha, made in local:
        ref = f"refs/tags/{name}"
        if not names:
            state = ONLY_HERE
        elif not remotes:
            state = NOT_CHECKED
        elif any(r.get(ref) == sha for r in listed):
            state = ON_REMOTE
        elif any(ref in r for r in listed):
            state = DIFFERS
        else:
            state = UNKNOWN if failed else ONLY_HERE
        out.append({"repo": repo, "kind": "tag", "name": name, "date": made, "state": state})
    return out


def bundles(root: str, depth: int = BUNDLE_DEPTH) -> list[str]:
    """``*.bundle`` files under ``root``, not entering dot folders or noise."""
    out: list[str] = []
    todo = [(root, 0)]
    while todo and len(out) < MAX_BUNDLES:
        folder, level = todo.pop()
        try:
            with os.scandir(folder) as found:
                for e in found:
                    if e.is_file(follow_symlinks=False) and e.name.endswith(".bundle"):
                        out.append(e.path)
                    elif level < depth and e.is_dir(follow_symlinks=False) and not e.name.startswith(".") \
                            and e.name not in SKIP_DIR_NAMES:
                        todo.append((e.path, level + 1))
        except OSError:
            continue
    return sorted(out)


def bundle(path: str, known: list[str]) -> dict:
    """Whether every head in the bundle is already in some repository's remote-tracking branches."""
    row = {"repo": "", "kind": "bundle", "name": path, "date": "", "state": UNKNOWN}
    try:
        row["date"] = date.fromtimestamp(os.stat(path).st_mtime).isoformat()
    except OSError:
        return row
    heads = [line.split()[0] for line in (_git(None, "bundle", "list-heads", path) or "").splitlines() if line]
    if not heads:
        return row
    for repo in known:
        if any(_git(repo, "cat-file", "-e", sha) is None for sha in heads):
            continue
        row["repo"] = repo
        pushed = all(_git(repo, "for-each-ref", "--count=1", f"--contains={sha}", "refs/remotes") for sha in heads)
        row["state"] = ON_REMOTE if pushed else ONLY_HERE
        if pushed:
            break
    return row


def collect(projects: str | Path, home: str | Path, remotes: bool = False) -> list[dict]:
    """Every checkpoint, those not known to be safe elsewhere first."""
    found = repos.find(str(projects))
    rows = [row for repo in found for row in tags(repo, remotes)]
    rows += [bundle(path, found) for path in bundles(str(home))]
    order = {ONLY_HERE: 0, DIFFERS: 1, UNKNOWN: 2, NOT_CHECKED: 3, ON_REMOTE: 4}
    return sorted(rows, key=lambda r: (order[r["state"]], r["repo"], r["name"]))
