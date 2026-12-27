"""Find and fix instruction files that load more than once, or not at all.

``diagnose`` runs the resolver for every tool for one folder and turns what it sees into findings. A fix
is judged over that folder *and* a sample of the user's project folders, because a link that is redundant
in one folder can be the only way a tool reaches the file in another. A fix never runs by itself: it
describes the exact change (``detail``) and its measured effect, and :func:`apply` does it only when the
caller says so. Both kinds of fix can be undone: a link is moved to the Trash, and a settings file is
copied to a backup first.
"""
from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from aether.agentcfg.resolver import Route, _instruction_files_mode, load_rules, resolve, rule_tools
from aether.refs.common import HOME

MAX_SAMPLES = 40


@dataclass
class Fix:
    id: str
    label: str
    kind: str                                  # "trash" or "setting"
    target: str                                # the link to trash, or the settings file to edit
    detail: str                                # the exact change, in words
    reduces: int = 0                           # (tool, folder) pairs that stop loading the file twice
    loses: list[str] = field(default_factory=list)      # "tool in folder" pairs that stop reading it at all
    checked: int = 0                           # folders the effect was measured over
    value: str = ""                            # for a setting: the new value
    key: tuple[str, ...] = ()                  # for a setting: the path of keys inside the file


@dataclass
class Finding:
    id: str
    severity: str                              # "problem" or "info"
    title: str
    body: str
    tools: list[str] = field(default_factory=list)
    fixes: list[Fix] = field(default_factory=list)


def _short(p: str | Path, home: Path) -> str:
    s = str(p)
    return "~" + s[len(str(home)):] if s.startswith(str(home)) else s


def sample_folders(start: str | Path, home: Path = HOME) -> list[Path]:
    """The folder asked about, the home folder and the user's project folders (git roots under Projects)."""
    out: list[Path] = [Path(os.path.abspath(start)), home]
    projects = home / "Projects"
    if projects.is_dir():
        for child in sorted(projects.iterdir()):
            if child.is_dir() and not child.name.startswith("."):
                out.append(child)
                if len(out) >= MAX_SAMPLES:
                    break
    seen: set[Path] = set()
    return [p for p in out if not (p in seen or seen.add(p))]


def routes_for(start: str | Path, home: Path = HOME, env: dict[str, str] | None = None,
               claude_mode: str | None = None) -> dict[str, Route]:
    return {t: resolve(t, start, home=home, env=env, claude_mode=claude_mode if t == "claude-code" else None)
            for t in rule_tools()}


def _loads(route: Route, real: str) -> int:
    return sum(1 for s in route.steps if s.loaded and s.real == real)


def diagnose(start: str | Path, home: Path = HOME, env: dict[str, str] | None = None,
             samples: list[Path] | None = None) -> list[Finding]:
    folders = samples if samples is not None else sample_folders(start, home)
    routes = routes_for(start, home, env)
    sampled = {str(f): (routes if str(f) == str(Path(os.path.abspath(start))) else routes_for(f, home, env))
               for f in folders}
    findings: list[Finding] = []

    per_real: dict[str, dict[str, list]] = {}
    for tool, route in routes.items():
        for s in route.steps:
            if s.loaded:
                per_real.setdefault(s.real, {}).setdefault(tool, []).append(s)
    for real, by_tool in per_real.items():
        repeats = {t: steps for t, steps in by_tool.items() if len(steps) > 1}
        if not repeats:
            continue
        counts = ", ".join(f"{t} {len(by_tool[t])}x" for t in sorted(by_tool))
        lines = [f"{_short(real, home)} is read more than once here ({counts})."]
        for t, steps in sorted(repeats.items()):
            lines.append(f"  {t}: " + ", ".join(_short(s.path, home) for s in steps))
        finding = Finding(f"dup:{real}", "problem", f"{_short(real, home)} loads more than once", "\n".join(lines),
                          sorted(repeats))
        candidates: dict[str, None] = {}
        for steps in repeats.values():
            for s in steps[1:]:
                if os.path.islink(s.path):
                    candidates[s.path] = None
        for path in candidates:
            finding.fixes.append(_trash_fix(path, real, sampled, home, env))
        if "claude-code" in repeats:
            cfg = _claude_setting_fix(start, home, sampled, real)
            if cfg:
                finding.fixes.append(cfg)
        finding.fixes.sort(key=lambda f: (len(f.loses), -f.reduces))
        findings.append(finding)

    for tool, route in routes.items():
        for s in route.steps:
            if not s.loaded and "same file as" in s.why:
                readers = sorted(t for t, r in routes.items() if t != tool
                                 and any(x.path == s.path and x.loaded for x in r.steps))
                f = Finding(
                    f"dropped:{tool}:{s.path}", "info", f"{_short(s.path, home)} does nothing for {tool}",
                    f"{tool} drops it here because it is the same file as one it already loaded. "
                    + (f"Still read by: {', '.join(readers)}." if readers else
                       "No other tool reads it either, so the link is unused for this folder."), [tool])
                if not readers and os.path.islink(s.path):
                    f.fixes.append(_trash_fix(s.path, s.real, sampled, home, env))
                findings.append(f)
        if route.weakest == "unverified" and route.steps:
            findings.append(Finding(
                f"unverified:{tool}", "info", f"{tool}: the order rests on a rule that is not verified",
                "Treat the list as a prediction. `aether verify` checks it against real sessions for "
                "harnesses that record them (Claude Code does).", [tool]))
    findings += _broken_links(start, home)
    return sorted(findings, key=lambda f: (f.severity != "problem", f.title))


def _trash_fix(path: str, real: str, sampled: dict[str, dict[str, Route]], home: Path,
               env: dict[str, str] | None = None) -> Fix:
    """Measure by running the prediction again with the link hidden, not by subtracting it: a harness
    may fall back to another file (OpenCode reads CLAUDE.md when AGENTS.md is missing)."""
    reduces, loses = 0, []
    gone = frozenset({path})
    for folder, routes in sampled.items():
        for tool, route in routes.items():
            before = _loads(route, real)
            if before == 0:
                continue
            after = _loads(resolve(tool, folder, home=home, env=env, hidden=gone), real)
            if before > 1 and after < before:
                reduces += 1
            if before >= 1 and after == 0:
                loses.append(f"{tool} in {_short(folder, home)}")
    detail = (f"Move the link {_short(path, home)} (it points at {_short(real, home)}) to the Trash. The master "
              "file itself is not touched. Undo: restore the link from the Trash.")
    return Fix(f"trash:{path}", f"Move {_short(path, home)} to the Trash", "trash", path, detail, reduces, loses,
               len(sampled))


def _claude_setting_fix(start, home: Path, sampled: dict[str, dict[str, Route]], real: str) -> Fix | None:
    p = load_rules("claude-code")["project"]
    if _instruction_files_mode(p, Path(os.path.abspath(start)), home) != "claude-md-and-agents-md":
        return None
    reduces, loses = 0, []
    for folder in sampled:
        before = sampled[folder]["claude-code"]
        after = resolve("claude-code", folder, home=home, claude_mode="claude-md")
        if _loads(before, real) > 1 and _loads(after, real) < _loads(before, real):
            reduces += 1
        # only files that live in the folder itself count: the user file, the auto-memory file and the
        # home-folder link that is the very repeat being removed are not "this project's instructions"
        inside = str(folder) + os.sep
        had = [s for s in before.steps if s.loaded and s.path.startswith(inside)]
        left = [s for s in after.steps if s.loaded and s.path.startswith(inside)]
        if had and not left:
            loses.append(f"claude-code in {_short(folder, home)}")
    if not reduces:
        return None
    detail = ("In ~/.claude/settings.json set pluginConfigs > cc-plugin-agents-md@builtin > options > "
              "instructionFiles to \"claude-md\" (now \"claude-md-and-agents-md\"). A dated copy of the file is "
              "kept next to it first. Side effect: Claude Code then ignores every AGENTS.md.")
    return Fix("setting:claude-md", "Make Claude Code read CLAUDE.md files only", "setting",
               str(home / ".claude" / "settings.json"), detail, reduces, loses, len(sampled), "claude-md",
               tuple(p["instruction_files_key"]))


def _broken_links(start, home: Path) -> list[Finding]:
    out: list[Finding] = []
    names = ("CLAUDE.md", "AGENTS.md", "GEMINI.md", "CLAUDE.local.md", "AGENTS.override.md")
    d = Path(os.path.abspath(start))
    for folder in [d, *d.parents]:
        for n in names:
            p = folder / n
            if os.path.islink(p) and not p.exists():
                out.append(Finding(
                    f"broken:{p}", "problem", f"{_short(p, home)} is a broken link",
                    f"It points at {os.readlink(p)}, which does not exist, so a tool that looks here loads "
                    "nothing from it.", [], [Fix(f"trash:{p}", f"Move {_short(p, home)} to the Trash", "trash", str(p),
                                                 f"Move the broken link {_short(p, home)} to the Trash. Undo: "
                                                 "restore it from the Trash.")]))
        if folder == home:
            break
    return out


def apply(fix: Fix, home: Path = HOME) -> str:
    """Do one fix. Raises ValueError when it cannot be done safely; changes nothing in that case."""
    if fix.kind == "trash":
        return _trash(Path(fix.target), home)
    if fix.kind == "setting":
        return _set_setting(Path(fix.target), fix.key, fix.value)
    raise ValueError(f"unknown fix kind {fix.kind!r}")


def _trash(path: Path, home: Path) -> str:
    if not os.path.islink(path):
        raise ValueError(f"{path} is not a link; only links are moved to the Trash from here")
    from aether import moves
    from aether.moves.zones import default_zones

    zones = default_zones(str(home))
    state = Path(os.environ.get("XDG_STATE_HOME") or home / ".local" / "state") / "aether" / "moves"
    plan = moves.plan_trash([path], index=None, zones=zones)
    # the person chose this fix, having been told it is a link where a tool looks
    try:
        result = moves.apply(plan, confirm=plan.plan_id, zones=zones, journal_root=state,
                             acks={"hidden-place", "tool-dictated", "no-index", "other-drive"})
    except moves.PlanStale as exc:
        raise ValueError(str(exc)) from exc
    if not result.complete:
        raise ValueError(next(s.error for s in result.steps if s.status == "failed"))
    return f"Moved {path} to the Trash (take it back with: aether undo)."


def _set_setting(path: Path, key: tuple[str, ...], value: str) -> str:
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path} is not readable JSON ({exc}); nothing was changed") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path} does not hold a JSON object; nothing was changed")
    backup = path.with_name(f"{path.name}.aether-bak-{time.strftime('%Y%m%d-%H%M%S')}")
    if path.exists():
        shutil.copy2(path, backup)
    node = data
    for k in key[:-1]:
        nxt = node.get(k)
        if not isinstance(nxt, dict):
            nxt = node[k] = {}
        node = nxt
    node[key[-1]] = value
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return f"Set {' > '.join(key)} to {value!r} in {path}. Copy of the old file: {backup.name}."
