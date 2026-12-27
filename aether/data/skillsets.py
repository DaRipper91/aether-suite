"""Skill sets source: which skills make up each rip-it-apart set, and where each one is.

This device is read live, per tool. Other devices are read from their last inventory snapshot, so they are only
as fresh as that. A copy is "same" when its file matches one the repository holds, else "differs". Read only."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from aether.data.source import Source

TOOLS = {"claude": ".claude", "agy": ".agents", "codex": ".codex", "gemini": ".gemini"}
MISSING, SAME, DIFFERS = "missing", "same", "differs"


def normalize(name: str) -> str:
    """As ``armory/bin/ai-inventory`` names things, plus the ``.2`` of a variant copy."""
    name = re.sub(r"(\.agent)?\.(md|toml)$", "", name)
    return re.sub(r"\.\d+$", "", name).lower().replace("_", "-").strip()


# The status banner ``agentic/tools/build_repo.py`` puts into the repository's copy; installed ones lack it.
_BANNERS = (rb"\n?<!-- ai-agentic:status:begin -->.*?<!-- ai-agentic:status:end -->\n\n",
            rb"(?m)\A# AI_Agentic status:.*\n(?:# (?:Lineage|Static audit|Divergent).*\n)*")


def _sha(path: Path) -> str:
    """Hash of the file without that banner."""
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    for banner in _BANNERS:
        data = re.sub(banner, b"", data, count=1, flags=re.S if banner.startswith(rb"\n") else 0)
    return hashlib.sha256(data).hexdigest()[:16]


def family(agentic: Path) -> dict[str, dict[tuple[str, str], set[str]]]:
    """set name -> {(kind, name): hashes of every copy in the repository}."""
    root = agentic / "rip-it-apart-family"
    out: dict[str, dict[tuple[str, str], set[str]]] = {}
    for group in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")):
        members: dict[tuple[str, str], set[str]] = {}
        for skill in sorted(group.glob("skills/*/SKILL.md")):
            members.setdefault(("skill", normalize(skill.parent.name)), set()).add(_sha(skill))
        for agent in sorted(group.glob("agents/*")):
            if agent.suffix in (".md", ".toml"):
                members.setdefault(("agent", normalize(agent.name)), set()).add(_sha(agent))
        if members:
            out[group.name] = members
    return out


def _local(home: Path) -> dict[str, dict[tuple[str, str], str]]:
    """tool -> {(kind, name): hash} for what this device has now. Only Claude Code takes these agents."""
    out: dict[str, dict[tuple[str, str], str]] = {}
    for tool, folder in TOOLS.items():
        base = home / folder
        if not base.is_dir():
            continue
        found = {("skill", normalize(p.parent.name)): _sha(p) for p in base.glob("skills/*/SKILL.md")}
        if tool == "claude":
            found.update({("agent", normalize(p.name)): _sha(p) for p in base.glob("agents/*.md")})
        out[tool] = found
    return out


def _snapshots(armory: Path) -> dict[str, tuple[str, dict[tuple[str, str], set[str]]]]:
    out = {}
    for path in sorted((armory / "inventory").glob("*.json")):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            have: dict[tuple[str, str], set[str]] = {}
            for item in doc["items"]:
                have.setdefault((item["kind"], normalize(item["name"])), set()).add(item.get("sha", ""))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        out[path.stem] = (str(doc.get("generated", ""))[:10], have)
    return out


class SkillSetsSource(Source):
    name = "skillsets"

    def __init__(self, agentic_dir: str | Path, armory_dir: str | Path, home: str | Path | None = None) -> None:
        self._agentic, self._armory = Path(agentic_dir), Path(armory_dir)
        self._home = Path(home) if home else Path.home()

    def _fetch(self) -> dict[str, Any]:
        local, snapshots = _local(self._home), _snapshots(self._armory)
        sets = []
        for set_name, members in family(self._agentic).items():
            rows = []
            for (kind, name), hashes in sorted(members.items(), key=lambda kv: (kv[0][0], kv[0][1])):
                where: dict[str, str] = {}
                for tool, have in local.items():
                    if kind == "agent" and tool != "claude":
                        continue
                    sha = have.get((kind, name))
                    where[tool] = MISSING if sha is None else SAME if sha in hashes else DIFFERS
                for host, (_date, have) in snapshots.items():
                    shas = have.get((kind, name))
                    where[host] = MISSING if shas is None else SAME if shas & hashes else DIFFERS
                rows.append({"kind": kind, "name": name, "where": where})
            sets.append({"name": set_name, "members": rows, "summary": _summary(rows, [*local, *snapshots])})
        return {"sets": sets, "tools": list(local), "hosts": {h: d for h, (d, _) in snapshots.items()}}


def _summary(members: list[dict], places: list[str]) -> dict[str, dict[str, int]]:
    """place -> {present, total, differs}: what ``tally`` says, so a client need not re-implement it."""
    out = {}
    for place in places:
        present, total, differs = tally(members, place)
        out[place] = {"present": present, "total": total, "differs": differs}
    return out


def tally(members: list[dict], place: str) -> tuple[int, int, int]:
    """(present, of how many that apply, how many of those differ) for one tool or host."""
    states = [m["where"][place] for m in members if place in m["where"]]
    return sum(s != MISSING for s in states), len(states), sum(s == DIFFERS for s in states)
