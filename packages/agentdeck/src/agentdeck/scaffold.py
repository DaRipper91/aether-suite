"""Scaffolding and template engine for creating new agents, skills, commands, and chains.

Routes creation through agentdeck's plan → confirm → backup safety invariants.
Sanitises names, verifies path containment, and prevents directory traversal.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .chain import chain_roots
from .model import Kind
from .plan import Conflict, Plan

# Valid item names: alphanumeric, dashes, and underscores.
# Never allow path separators, dots, or whitespace.
NAME_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]*$")


@dataclass(frozen=True)
class TemplateTarget:
    kind: Kind
    provider: str  # "claude", "codex", "agy", "gemini", "hexmind"
    label: str
    description: str


SUPPORTED_TARGETS: list[TemplateTarget] = [
    TemplateTarget(Kind.AGENT, "claude", "Claude Agent", "Claude Markdown agent with frontmatter (~/.claude/agents/)"),
    TemplateTarget(Kind.SKILL, "claude", "Claude Skill", "Claude skill folder with SKILL.md (~/.claude/skills/)"),
    TemplateTarget(Kind.COMMAND, "claude", "Claude Command", "Claude slash command (~/.claude/commands/)"),
    TemplateTarget(Kind.AGENT, "codex", "Codex Agent", "Codex agent TOML (~/.codex/agents/)"),
    TemplateTarget(Kind.SKILL, "codex", "Codex Skill", "Codex skill folder with SKILL.md (~/.codex/skills/)"),
    TemplateTarget(Kind.AGENT, "agy", "Agy Agent", "Gemini CLI / agy agent (~/.gemini/agents/)"),
    TemplateTarget(Kind.SKILL, "agy", "Agy Skill", "Gemini CLI / agy skill (~/.gemini/config/skills/)"),
    TemplateTarget(Kind.COMMAND, "gemini", "Gemini Command", "Gemini slash command TOML (~/.gemini/commands/)"),
    TemplateTarget(
        Kind.CHAIN, "hexmind", "Hexmind Chain", "Hexmind multi-agent pipeline TOML (~/.config/hexmind/chains/)"
    ),
]


def validate_name(name: str) -> str:
    """Validate item name. Returns sanitized name or raises ValueError."""
    cleaned = name.strip()
    if not cleaned:
        raise ValueError("Item name cannot be empty")
    if ".." in cleaned or "/" in cleaned or "\\" in cleaned:
        raise ValueError("Item name cannot contain directory traversal characters")
    if not NAME_PATTERN.match(cleaned):
        raise ValueError(
            f"Invalid item name '{cleaned}'. Names must start with an alphanumeric "
            "character and contain only letters, numbers, hyphens, and underscores."
        )
    return cleaned


def resolve_destination(
    kind: Kind,
    provider: str,
    name: str,
    base_dir: Path | None = None,
) -> tuple[Path, Path]:
    """Resolve destination file path and its enclosing root directory.

    Returns (target_file_path, enclosing_root_dir).
    Ensures target_file_path is strictly contained within enclosing_root_dir.
    """
    valid_name = validate_name(name)
    home = Path.home()

    if kind is Kind.CHAIN or provider == "hexmind":
        roots = chain_roots()
        root = base_dir or (roots[0] if roots else home / ".config" / "hexmind" / "chains")
        target = root / f"{valid_name}.toml"
        _check_containment(target, root)
        return target, root

    if provider == "claude":
        root = base_dir or (home / ".claude")
        if kind is Kind.AGENT:
            target = root / "agents" / f"{valid_name}.md"
        elif kind is Kind.SKILL:
            target = root / "skills" / valid_name / "SKILL.md"
        elif kind is Kind.COMMAND:
            target = root / "commands" / f"{valid_name}.md"
        else:
            raise ValueError(f"Claude does not support creating {kind} items")
        _check_containment(target, root)
        return target, root

    if provider == "codex":
        root = base_dir or (home / ".codex")
        if kind is Kind.AGENT:
            # Codex agent is strictly TOML (snake_case convention)
            snake_name = valid_name.replace("-", "_")
            target = root / "agents" / f"{snake_name}.toml"
        elif kind is Kind.SKILL:
            target = root / "skills" / valid_name / "SKILL.md"
        else:
            raise ValueError(f"Codex does not support creating {kind} items")
        _check_containment(target, root)
        return target, root

    if provider == "agy":
        root = base_dir or (home / ".gemini")
        if kind is Kind.AGENT:
            target = root / "agents" / f"{valid_name}.agent.md"
        elif kind is Kind.SKILL:
            target = root / "config" / "skills" / valid_name / "SKILL.md"
        else:
            raise ValueError(f"Agy does not support creating {kind} items")
        _check_containment(target, root)
        return target, root

    if provider == "gemini":
        root = base_dir or (home / ".gemini")
        if kind is Kind.COMMAND:
            target = root / "commands" / f"{valid_name}.toml"
        else:
            raise ValueError(f"Gemini does not support creating {kind} items")
        _check_containment(target, root)
        return target, root

    raise ValueError(f"Unknown provider '{provider}' for kind '{kind}'")


def _check_containment(target: Path, root: Path) -> None:
    """Ensure target path does not escape root directory."""
    target_res = target.resolve()
    root_res = root.resolve()
    # Check that target is inside root or would be inside root when created
    try:
        target_res.relative_to(root_res)
    except ValueError:
        raise ValueError(f"Path traversal detected: {target} escapes root {root}") from None


def render_template(kind: Kind, provider: str, name: str, description: str) -> str:
    """Render initial content template for the specified kind and provider."""
    valid_name = validate_name(name)
    desc = description.strip() or f"{valid_name} component"

    if kind is Kind.CHAIN or provider == "hexmind":
        return (
            f'name = "{valid_name}"\n'
            f'description = "{desc}"\n\n'
            f'[[stages]]\n'
            f'name = "stage-1"\n'
            f'agent = "opencode"\n'
            f'instructions = """\n'
            f'Execute initial stage for {valid_name}.\n'
            f'"""\n'
        )

    if provider == "claude":
        if kind is Kind.AGENT:
            return (
                f"---\n"
                f"name: {valid_name}\n"
                f"description: {desc}\n"
                f"---\n\n"
                f"You are {valid_name}. {desc}\n"
            )
        if kind is Kind.SKILL:
            return (
                f"---\n"
                f"name: {valid_name}\n"
                f"description: {desc}\n"
                f"---\n\n"
                f"# {valid_name}\n\n"
                f"{desc}\n"
            )
        if kind is Kind.COMMAND:
            return (
                f"---\n"
                f"description: {desc}\n"
                f"---\n\n"
                f"# Prompt\n\n"
                f"Execute {valid_name}: {desc}\n"
            )

    if provider == "codex":
        if kind is Kind.AGENT:
            snake_name = valid_name.replace("-", "_")
            return (
                f'name = "{snake_name}"\n'
                f'description = "{desc}"\n'
                f'developer_instructions = """\n'
                f'You are {snake_name}. {desc}\n'
                f'"""\n'
            )
        if kind is Kind.SKILL:
            return (
                f"---\n"
                f"name: {valid_name}\n"
                f"description: {desc}\n"
                f"---\n\n"
                f"# {valid_name}\n\n"
                f"{desc}\n"
            )

    if provider == "agy":
        if kind is Kind.AGENT:
            return (
                f"---\n"
                f"name: {valid_name}\n"
                f"description: {desc}\n"
                f"---\n\n"
                f"You are {valid_name}. {desc}\n"
            )
        if kind is Kind.SKILL:
            return (
                f"---\n"
                f"name: {valid_name}\n"
                f"description: {desc}\n"
                f"---\n\n"
                f"# {valid_name}\n\n"
                f"{desc}\n"
            )

    if provider == "gemini" and kind is Kind.COMMAND:
        return (
            f'description = "{desc}"\n'
            f'prompt = """\n'
            f'{desc}\n'
            f'"""\n'
        )

    raise ValueError(f"No template available for {kind} under {provider}")


def plan_create_item(
    kind: Kind,
    provider: str,
    name: str,
    description: str = "",
    base_dir: Path | None = None,
) -> tuple[Plan, Path]:
    """Generate a Plan to create a new item from template.

    Fails with Conflict if the target file already exists.
    """
    valid_name = validate_name(name)
    target_path, _ = resolve_destination(kind, provider, valid_name, base_dir=base_dir)

    if target_path.exists():
        raise Conflict(f"Target already exists: {target_path}")

    content = render_template(kind, provider, valid_name, description)
    plan = Plan(summary=f"create {kind} '{valid_name}' in {provider}")
    plan.write(target_path, content)
    return plan, target_path
