"""Turn a RouteMap into the rows the agent path map draws: one row per folder or file, in tree order."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePath

from aether.agentcfg.routes import RouteMap


@dataclass
class Mark:
    step: int | None = None          # loading order, on a file the agent loads
    walked: bool = False             # a folder it looks in
    hop: bool = False                # a symlink target on the way to a loaded file
    skipped: bool = False            # there but cut off, not loaded
    dashed: bool = False             # the rule behind it is unverified
    why: str = ""


@dataclass
class RouteRow:
    path: str
    depth: int = 0
    label: str = ""
    marks: dict[str, Mark] = field(default_factory=dict)


def rows(route: RouteMap, tools: list[str], observed: bool = False) -> list[RouteRow]:
    """Predicted and observed are never mixed: ``observed`` picks which of the two is drawn."""
    found: dict[str, RouteRow] = {}

    def mark(path: str, tool: str) -> Mark:
        row = found.setdefault(path, RouteRow(path))
        return row.marks.setdefault(tool, Mark())

    for tool in tools:
        agent = route.agents.get(tool)
        if agent is None:
            continue
        if observed:
            for n, path in enumerate(agent.observed.paths if agent.observed else [], 1):
                m = mark(path, tool)
                m.step, m.why = m.step or n, "a recorded session read it"
            continue
        for folder in agent.walked:
            mark(folder, tool).walked = True
        order = 0
        for leg in agent.predicted:
            m = mark(leg.path, tool)
            m.why, m.dashed = f"{leg.why}; {leg.when}" + (f" (rule {leg.status})" if leg.status else ""), leg.dashed
            if not leg.loaded:
                m.skipped = True
                continue
            order += 1
            m.step = m.step or order
            for hop in [*leg.hops, leg.real]:
                if hop != leg.path:
                    target = mark(hop, tool)
                    target.hop, target.dashed = True, leg.dashed
    ordered = sorted(found.values(), key=lambda r: PurePath(r.path).parts)
    for row in ordered:
        parents = [str(p) for p in PurePath(row.path).parents if str(p) in found]
        row.depth = len(parents)
        row.label = row.path[len(parents[0]):].lstrip("/") if parents else row.path
    return ordered
