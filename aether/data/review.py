"""Review source: everything waiting on you, gathered from other sources plus GitHub PRs.

Read-only. It never approves, merges or dispatches anything; it only reports and links out.
PR search is opt-in per fetch (``ask_prs``), bounded by a timeout, and cached for a while so the
dashboard's 15-second refresh does not hit GitHub on every tick.
"""
from __future__ import annotations

import json
import subprocess
import time
from typing import Any

from aether.data.agents import HexmindSource
from aether.data.security import MimirSource
from aether.data.source import Source

PR_TIMEOUT = 10.0
PR_KEEP = 10 * 60
PR_LIMIT = 50
PR_FIELDS = "repository,number,title,url,isDraft,updatedAt"


def _prs() -> tuple[list[dict[str, Any]], str, bool]:
    """Open, non-draft PRs on the user's own repositories. Returns (prs, note, limit_reached)."""
    try:
        done = subprocess.run(
            ["gh", "search", "prs", "--owner=@me", "--state=open", "--json", PR_FIELDS,
             "--limit", str(PR_LIMIT)],
            capture_output=True, check=True, timeout=PR_TIMEOUT,
        )
    except FileNotFoundError:
        return [], "gh is not installed", False
    except subprocess.TimeoutExpired:
        return [], "gh search prs took too long", False
    except subprocess.CalledProcessError as exc:
        stderr = exc.stderr.decode("utf-8", "replace") if exc.stderr else ""
        if "not logged" in stderr.lower() or "auth" in stderr.lower():
            return [], "gh is not signed in", False
        return [], "gh search prs failed", False
    try:
        rows = json.loads(done.stdout)
    except ValueError:
        return [], "gh search prs returned bad output", False
    open_prs = [r for r in rows if not r.get("isDraft")]
    return open_prs, "", len(rows) >= PR_LIMIT


class ReviewSource(Source):
    """Combines Mímir flags, a Hexmind pending plan and (on request) open GitHub PRs.

    If ``mimir`` or ``hexmind`` is down, the other still shows, and a short note names the one
    that is down — it never reports "nothing to review" just because a source failed, or because
    PRs have not been checked yet.
    """

    name = "review"

    def __init__(self, mimir: MimirSource, hexmind: HexmindSource) -> None:
        self._mimir = mimir
        self._hexmind = hexmind
        self._want_prs = False
        self._prs: tuple[float, list[dict[str, Any]], str, bool] | None = None

    def ask_prs(self) -> None:
        """The next fetch may contact GitHub for open pull requests."""
        self._want_prs = True

    def _fetch(self) -> dict[str, Any]:
        down: list[str] = []

        mimir = self._mimir.fetch()
        flags: list[dict[str, str]] = []
        quarantined = 0
        if mimir.ok:
            flags = mimir.data.get("flags", [])
            quarantined = mimir.data.get("quarantined", 0)
        else:
            down.append("Mímir")

        hexmind = self._hexmind.fetch()
        pending_plan_tasks = 0
        if hexmind.ok:
            pending_plan_tasks = hexmind.data.get("pending_plan_tasks", 0)
        else:
            down.append("Hexmind")

        if self._want_prs:
            self._want_prs = False
            self._prs = (time.time(), *_prs())
        prs, pr_note, pr_limit_reached, prs_checked = [], "", False, False
        if self._prs is not None:
            at, rows, pr_note, pr_limit_reached = self._prs
            prs_checked = time.time() - at < PR_KEEP
            if prs_checked:
                prs = rows

        return {
            "flags": flags,
            "quarantined": quarantined,
            "pending_plan_tasks": pending_plan_tasks,
            "sources_down": down,
            "prs": prs,
            "prs_checked": prs_checked,
            "pr_note": pr_note,
            "pr_limit_reached": pr_limit_reached,
        }
