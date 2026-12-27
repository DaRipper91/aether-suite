"""Route data for the agent path map (tool L): where each harness walks, what it loads, and what is shared.

No drawing here. Predicted routes come from the resolver; observed ones come from the newest session
each harness recorded for the same start folder. The two are kept apart and never merged.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from aether.agentcfg.resolver import RULES_DIR, Step, _walk_dirs, load_rules, resolve, rule_tools
from aether.agentcfg.verify import SESSION_READERS, verify
from aether.refs.common import HOME

SEARCH_SESSIONS = 40       # how far back to look for a session started in the folder


@dataclass
class Leg:
    """One numbered step of a predicted route."""
    order: int
    path: str
    real: str
    hops: list[str]            # link chain from path to real
    via: str                   # the importing file
    when: str
    why: str
    status: str
    loaded: bool

    @property
    def dashed(self) -> bool:
        """Drawn dashed and labelled: the rule behind it is not verified."""
        return self.status == "unverified"


@dataclass
class Observed:
    session: str
    started: str
    paths: list[str]


@dataclass
class AgentRoute:
    tool: str
    walked: list[str]                          # folders checked, most general first
    predicted: list[Leg] = field(default_factory=list)
    observed: Observed | None = None
    observed_note: str = ""                    # why there is no observed route


@dataclass
class RouteMap:
    start: str
    target: str
    agents: dict[str, AgentRoute] = field(default_factory=dict)
    shared: dict[str, list[str]] = field(default_factory=dict)      # folder or file -> agents (two or more)


def _leg(s: Step) -> Leg:
    return Leg(s.order, s.path, s.real, s.hops, s.via, s.when, s.why, s.status, s.loaded)


def _observed(tool: str, start: str, home: Path, env: dict[str, str] | None) -> tuple[Observed | None, str]:
    if tool not in SESSION_READERS:
        return None, "no session reader for this harness"
    if tool == "codex":
        return None, "Codex records the combined text, not file paths (`aether verify codex` compares it)"
    want = os.path.realpath(start)
    for c in verify(tool, limit=SEARCH_SESSIONS, home=home, env=env):
        o = c.observed
        if os.path.realpath(o.cwd) == want and o.launch:
            return Observed(o.session, o.started, [p for _kind, p in o.launch] + list(o.on_demand)), ""
    return None, "no recent session started in this folder"


def build(start: str | os.PathLike[str], target: str | os.PathLike[str] | None = None,
          tools: list[str] | None = None, observed: bool = False, home: Path = HOME,
          env: dict[str, str] | None = None, rules_dir: Path = RULES_DIR) -> RouteMap:
    cwd = os.path.abspath(start)
    out = RouteMap(cwd, os.path.abspath(target) if target else "")
    users: dict[str, set[str]] = {}
    for tool in tools or rule_tools(rules_dir):
        route = resolve(tool, cwd, target, home=home, env=env, rules_dir=rules_dir)
        bound = load_rules(tool, rules_dir).get("project", {}).get("bound", "filesystem")
        walked = [str(d) for d in reversed(_walk_dirs(Path(cwd), bound, home))]
        agent = AgentRoute(tool, walked, [_leg(s) for s in route.steps])
        if observed:
            agent.observed, agent.observed_note = _observed(tool, cwd, home, env)
        out.agents[tool] = agent
        # what the map highlights: the folders walked, and each loaded file with its link hops
        for node in [*walked, *(n for leg in agent.predicted if leg.loaded for n in (leg.path, *leg.hops, leg.real))]:
            users.setdefault(node, set()).add(tool)
    out.shared = {node: sorted(t) for node, t in sorted(users.items()) if len(t) > 1}
    return out
