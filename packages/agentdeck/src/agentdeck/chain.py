"""Chain Engine: Data model, TOML parser/serializer, DAG validation, and plan ops for Hexmind relay chains.

Hexmind's chain TOML format extended without breaking backwards compatibility:
- `name` (string)
- `description` (string)
- `[[stages]]`
    - `name` (string)
    - `instructions` (string)
    - `agent` (string, e.g. "opencode", "claude")
    - `from` (string, agent file or item ID, e.g. "code-implementer")
    - `skills` (list of strings, e.g. ["rapid-tdd-loop"])
    - `command` (string, e.g. "/review")
    - `depends_on` (list of strings, stage names)
    - `domain` (string, e.g. "research", "ui", "docs", "review", "implementation")
    - `gate` (boolean)
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .model import Item, Kind, config_file, data_dir
from .plan import Plan


@dataclass
class ChainStage:
    name: str
    instructions: str = ""
    agent: str = ""
    from_agent: str = ""  # 'from' in TOML
    skills: list[str] = field(default_factory=list)
    command: str = ""
    depends_on: list[str] = field(default_factory=list)
    domain: str = ""
    gate: bool = False

    def to_dict(self) -> dict:
        d: dict = {"name": self.name}
        if self.from_agent:
            d["from"] = self.from_agent
        if self.agent:
            d["agent"] = self.agent
        if self.domain:
            d["domain"] = self.domain
        if self.gate:
            d["gate"] = True
        if self.skills:
            d["skills"] = list(self.skills)
        if self.command:
            d["command"] = self.command
        if self.depends_on:
            d["depends_on"] = list(self.depends_on)
        if self.instructions:
            d["instructions"] = self.instructions
        return d


@dataclass
class Chain:
    name: str
    path: Path
    description: str = ""
    stages: list[ChainStage] = field(default_factory=list)
    scope: str = "global"
    warnings: list[str] = field(default_factory=list)
    raw_text: str = ""

    @property
    def id(self) -> str:
        return f"chain:{self.name}"

    def stage_names(self) -> list[str]:
        return [s.name for s in self.stages]

    def to_toml(self) -> str:
        """Serialize chain to clean, formatted Hexmind TOML."""
        lines = [
            f'name = "{self.name}"',
            f'description = "{self.description}"\n',
        ]
        for s in self.stages:
            lines.append("[[stages]]")
            lines.append(f'name = "{s.name}"')
            if s.from_agent:
                lines.append(f'from = "{s.from_agent}"')
            if s.agent:
                lines.append(f'agent = "{s.agent}"')
            if s.domain:
                lines.append(f'domain = "{s.domain}"')
            if s.gate:
                lines.append("gate = true")
            if s.skills:
                skills_quoted = ", ".join(f'"{sk}"' for sk in s.skills)
                lines.append(f"skills = [{skills_quoted}]")
            if s.command:
                lines.append(f'command = "{s.command}"')
            if s.depends_on:
                deps_quoted = ", ".join(f'"{d}"' for d in s.depends_on)
                lines.append(f"depends_on = [{deps_quoted}]")
            if s.instructions:
                if "\n" in s.instructions:
                    lines.append('instructions = """')
                    lines.append(s.instructions.strip())
                    lines.append('"""')
                else:
                    lines.append(f'instructions = "{s.instructions}"')
            lines.append("")
        return "\n".join(lines).strip() + "\n"


def chain_roots() -> list[Path]:
    """All locations where chains are discovered: ~/.config/hexmind/chains and ai-armory/chains."""
    roots: list[Path] = []

    # 1. ~/.config/hexmind/chains
    hexmind_cfg = Path.home() / ".config" / "hexmind" / "chains"
    if hexmind_cfg.is_dir():
        roots.append(hexmind_cfg)

    # 2. ai-armory/chains
    from .providers.peer import find_armory_dir

    armory = find_armory_dir()
    if armory and (armory / "chains").is_dir():
        roots.append(armory / "chains")

    # 3. Project roots from config
    cfg_path = config_file()
    if cfg_path.exists():
        try:
            cfg = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
            for r in cfg.get("project_roots", []):
                p_hex = Path(r).expanduser() / ".config" / "hexmind" / "chains"
                if p_hex.is_dir() and p_hex not in roots:
                    roots.append(p_hex)
                p_c = Path(r).expanduser() / "chains"
                if p_c.is_dir() and p_c not in roots:
                    roots.append(p_c)
        except Exception:
            pass

    return roots


def default_chain_dir() -> Path:
    """The default save folder for new user chains."""
    d = Path.home() / ".config" / "hexmind" / "chains"
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_chain(path: Path) -> Chain:
    """Parse a single chain TOML file into a Chain object."""
    text = path.read_text(encoding="utf-8")
    data = tomllib.loads(text)

    name = str(data.get("name") or path.stem)
    description = str(data.get("description") or "")
    stages: list[ChainStage] = []

    for s in data.get("stages", []):
        if not isinstance(s, dict):
            continue
        stage_name = str(s.get("name") or "")
        instructions = str(s.get("instructions") or "").strip()
        agent = str(s.get("agent") or "")
        from_agent = str(s.get("from") or "")
        command = str(s.get("command") or "")
        domain = str(s.get("domain") or "")
        gate = bool(s.get("gate", False))

        raw_skills = s.get("skills") or []
        skills = [str(x) for x in raw_skills] if isinstance(raw_skills, list) else []

        raw_deps = s.get("depends_on") or []
        depends_on = [str(x) for x in raw_deps] if isinstance(raw_deps, list) else []

        stages.append(
            ChainStage(
                name=stage_name,
                instructions=instructions,
                agent=agent,
                from_agent=from_agent,
                skills=skills,
                command=command,
                depends_on=depends_on,
                domain=domain,
                gate=gate,
            )
        )

    scope = "armory" if "ai-armory" in str(path) else "global"
    chain = Chain(
        name=name,
        path=path,
        description=description,
        stages=stages,
        scope=scope,
        raw_text=text,
    )
    chain.warnings = doctor_check_chain(chain)
    return chain


def doctor_check_chain(chain: Chain, catalog: list[Item] | None = None) -> list[str]:
    """Validate a chain definition: structural sanity, catalog references, and DAG cycle detection."""
    warns: list[str] = []

    if not chain.name:
        warns.append("Chain has no name")
    if not chain.description:
        warns.append("Chain has no description")
    if not chain.stages:
        warns.append("Chain has no stages")
        return warns

    # 1. Stage names and uniqueness
    names = [s.name for s in chain.stages]
    if len(names) != len(set(names)):
        warns.append("Chain contains duplicate stage names")

    # 2. Stage completeness and DAG sanity
    stage_set = set(names)
    for idx, s in enumerate(chain.stages, start=1):
        if not s.name:
            warns.append(f"Stage #{idx} is missing a name")
        if not (s.agent or s.from_agent or s.command):
            warns.append(f"Stage '{s.name or idx}' specifies no agent, from, or command")

        for dep in s.depends_on:
            if dep == s.name:
                warns.append(f"Stage '{s.name}' depends on itself")
            elif dep not in stage_set:
                warns.append(f"Stage '{s.name}' depends on non-existent stage '{dep}'")

    # 3. Cycle detection in DAG
    visited: set[str] = set()
    rec_stack: set[str] = set()

    def has_cycle(node: str) -> bool:
        visited.add(node)
        rec_stack.add(node)
        stage_obj = next((st for st in chain.stages if st.name == node), None)
        if stage_obj:
            for neighbor in stage_obj.depends_on:
                if neighbor in stage_set:
                    if neighbor not in visited:
                        if has_cycle(neighbor):
                            return True
                    elif neighbor in rec_stack:
                        return True
        rec_stack.remove(node)
        return False

    for name in names:
        if name not in visited and has_cycle(name):
            warns.append(f"Dependency cycle detected involving stage '{name}'")
            break

    # 4. Catalog cross-referencing (checks referenced agents, skills, commands)
    if catalog is not None:
        agents = {i.name for i in catalog if i.kind is Kind.AGENT}
        skills = {i.name for i in catalog if i.kind is Kind.SKILL}
        commands = {i.name.removeprefix("/"): i for i in catalog if i.kind is Kind.COMMAND}

        for s in chain.stages:
            if s.from_agent and s.from_agent not in agents:
                warns.append(f"Stage '{s.name}' references agent '{s.from_agent}' not found in catalog")
            for sk in s.skills:
                if sk not in skills:
                    warns.append(f"Stage '{s.name}' references skill '{sk}' not found in catalog")
            if s.command:
                c_name = s.command.removeprefix("/")
                if c_name not in commands:
                    warns.append(f"Stage '{s.name}' references command '{s.command}' not found in catalog")

    return warns


def scan_chains(
    roots: list[Path] | None = None,
    catalog: list[Item] | None = None,
) -> list[Chain]:
    """Discover and parse all chain TOML files across known chain roots."""
    found: list[Chain] = []
    seen_paths: set[Path] = set()

    search_roots = roots if roots is not None else chain_roots()
    for root in search_roots:
        if not root.is_dir():
            continue
        for toml_file in sorted(root.glob("*.toml")):
            if toml_file in seen_paths or toml_file.name.startswith("."):
                continue
            seen_paths.add(toml_file)
            try:
                chain = load_chain(toml_file)
                if catalog:
                    chain.warnings = doctor_check_chain(chain, catalog)
                found.append(chain)
            except Exception as e:
                # Malformed chain: still record as warning
                c = Chain(
                    name=toml_file.stem,
                    path=toml_file,
                    warnings=[f"Malformed TOML in {toml_file.name}: {e}"],
                )
                found.append(c)

    return sorted(found, key=lambda c: c.name)


def plan_save_chain(chain: Chain, dst_path: Path | None = None) -> Plan:
    """Build a plan to create or overwrite a chain file with backup and undo."""
    target = dst_path or chain.path
    new_content = chain.to_toml()
    p = Plan(summary=f"save chain '{chain.name}'")

    if target.exists():
        try:
            old_content = target.read_text(encoding="utf-8")
        except OSError:
            old_content = ""
        p.replace(target, old=old_content, content=new_content)
    else:
        p.write(target, content=new_content)

    return p


def plan_delete_chain(chain: Chain) -> Plan:
    """Build a plan to delete a chain file, safely moving it to trash."""
    trash = data_dir() / "trash" / f"{datetime.now():%Y%m%d-%H%M%S-%f}" / chain.path.name
    p = Plan(summary=f"delete chain '{chain.name}'")
    p.move(chain.path, trash)
    return p


def plan_create_chain(
    name: str,
    description: str,
    stages: list[ChainStage] | None = None,
    directory: Path | None = None,
) -> tuple[Chain, Plan]:
    """Create a new chain and construct its creation plan."""
    save_dir = directory or default_chain_dir()
    path = save_dir / f"{name}.toml"
    initial_stages = stages or [
        ChainStage(
            name="step-1",
            instructions="Execute initial phase.",
            agent="opencode",
            domain="research",
        )
    ]
    chain = Chain(name=name, path=path, description=description, stages=initial_stages)
    p = Plan(summary=f"create chain '{name}'")
    p.write(path, content=chain.to_toml())
    return chain, p
