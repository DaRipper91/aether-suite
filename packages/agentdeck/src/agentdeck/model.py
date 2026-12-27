"""Core data model and filesystem locations."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

# ---------------------------------------------------------------------------
# Secret masking (display only — never feed these into config hashes).
# Mask every value of an env/headers map and secret-looking keys as a short
# sha256 fingerprint: equal values produce equal masks (no phantom diffs),
# rotated values differ (a rotation still shows as a change), and neither
# the old nor the new secret is ever revealed. See docs/plans/2026-09-25-agentdeck-fixes.md Task 3.
# `args` stays visible on purpose: it usually carries the paths/flags a user
# needs to debug a server invocation.
# ---------------------------------------------------------------------------

_SECRET_MAPS = {"env", "environment", "headers"}
_SECRET_WORDS = ("token", "secret", "password", "apikey", "api_key", "auth")


def masked(value: str) -> str:
    """A non-reversible fingerprint for one hidden value."""
    if isinstance(value, str) and value:
        return f"<masked:{hashlib.sha256(value.encode('utf-8')).hexdigest()[:4]}>"
    return "<masked>"


def mask_secrets(value, parent: str = ""):
    """A copy of a config block with env/header maps and secret-looking values replaced by fingerprints."""
    if isinstance(value, dict):
        if parent.lower() in _SECRET_MAPS:
            return {k: masked(v) for k, v in value.items()}
        return {k: mask_secrets(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [mask_secrets(v, parent) for v in value]
    if isinstance(value, str) and any(w in parent.lower() for w in _SECRET_WORDS):
        return masked(value)
    return value

_JSONC_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/', re.DOTALL)
_TRAILING_COMMA = re.compile(r",(\s*[}\]])")


def strip_jsonc(text: str) -> str:
    """Drop // and /* */ comments (but not lookalikes inside strings) and trailing commas,
    so `json.loads` can read a .jsonc file. Comments don't survive a round-trip through
    `json.dump`, so a tool that writes .jsonc back out (unlike .toml, via tomlkit) loses them."""
    text = _JSONC_TOKEN.sub(lambda m: m.group(0) if m.group(0).startswith('"') else "", text)
    return _TRAILING_COMMA.sub(r"\1", text)


class Kind(StrEnum):
    SKILL = "skill"
    AGENT = "agent"
    COMMAND = "command"
    MCP = "mcp"
    PLUGIN = "plugin"
    CHAIN = "chain"
    RULES = "rules"


@dataclass
class Item:
    kind: Kind
    name: str
    provider: str
    scope: str  # "global" | "project:<path>" | "plugin:<name>" | "synced"
    path: str  # file/dir on disk; for MCP, the config file holding it
    description: str = ""
    enabled: bool = True
    readonly: bool = False  # managed by something else (plugin, claude.ai sync)
    warnings: list[str] = field(default_factory=list)
    extra: dict = field(default_factory=dict)

    @property
    def id(self) -> str:
        return f"{self.provider}:{self.kind}:{self.scope}:{self.name}"


def _xdg(var: str, default: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / default)


def data_dir() -> Path:
    return _xdg("XDG_DATA_HOME", ".local/share") / "agentdeck"


def config_file() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config") / "agentdeck" / "config.toml"


def state_file() -> Path:
    """agentdeck's own state: {"disabled": {id: record}, "tags": {id: [..]}, "favorites": {id: true}}."""
    return data_dir() / "state.json"


def load_state() -> dict:
    import json

    try:
        data = json.loads(state_file().read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def disabled_records() -> tuple[list[dict], list[str]]:
    """Valid disabled-item records plus recoverable state-file warnings."""
    records = load_state().get("disabled") or {}
    if not isinstance(records, dict):
        return [], ["state.json: 'disabled' is not an object; ignoring it"]
    valid, warnings = [], []
    for key, record in records.items():
        if not isinstance(record, dict):
            warnings.append(f"state.json: disabled record {key!r} is not an object; ignoring it")
            continue
        kind = record.get("kind")
        fields = ("provider", "name", "scope", "path")
        if kind not in {str(k) for k in Kind} or any(not isinstance(record.get(f), str) for f in fields):
            warnings.append(f"state.json: disabled record {key!r} is missing required fields; ignoring it")
            continue
        if "stash" in record and not isinstance(record["stash"], str):
            warnings.append(f"state.json: disabled record {key!r} has an invalid stash path; ignoring it")
            continue
        valid.append(record)
    return valid, warnings


def short(path: str | Path) -> str:
    home = str(Path.home())
    p = str(path)
    return "~" + p[len(home):] if p == home or p.startswith(home + "/") else p


def project_roots() -> list[Path]:
    """Directories searched for per-project `.claude/` folders and `.mcp.json` files.

    Reads `project_roots` from `config.toml`. A string value is wrapped in a list;
    a non-list/non-strings value is ignored with a warning. On a TOML parse error,
    a warning is printed to stderr and the default `~/Projects` is returned.
    """
    import sys
    import tomllib

    cfg = config_file()
    try:
        raw = tomllib.loads(cfg.read_text())
    except FileNotFoundError:
        roots = None
    except (OSError, tomllib.TOMLDecodeError) as e:
        print(f"agentdeck: warning: {cfg} is not valid TOML ({e}); using default project roots",
              file=sys.stderr)
        roots = None
    else:
        roots = raw.get("project_roots")

    if isinstance(roots, str):
        roots = [roots]
    if not isinstance(roots, list) or not all(isinstance(r, str) for r in roots or []):
        if roots is not None:
            print(f"agentdeck: warning: `project_roots` in {cfg} must be a list of strings; ignoring",
                  file=sys.stderr)
        roots = ["~/Projects"]
    return [Path(r).expanduser() for r in roots]


def load_hexmind_skills() -> list:
    """Load hexmind-installed skills from ~/.claude/skills/ directory.

    Scans the hexmind skills directory and returns Item objects that can be
    displayed alongside agentdeck items when both tools are installed.

    Returns:
        list[Item]: List of hexmind skill items, or empty list if hexmind not installed.
    """
    from pathlib import Path

    from ..model import Item, Kind

    skills_dir = Path.home() / ".claude" / "skills"
    if not skills_dir.is_dir():
        return []

    hexmind_items = []
    for skill_path in sorted(skills_dir.iterdir()):
        if not skill_path.is_dir():
            continue
        # Skip hidden directories and common non-skill dirs
        if skill_path.name.startswith("."):
            continue
        skill_md = skill_path / "SKILL.md"
        if not skill_md.is_file():
            continue

        try:
            text = skill_md.read_text(errors="replace").lstrip("\ufeff").replace("\r\n", "\n")
            if not text.startswith("---"):
                # No frontmatter; try to parse name from directory name
                meta = {}
                body = text
            else:
                end = text.find("\n---", 3)
                if end == -1:
                    meta = {}
                    body = text
                else:
                    body = text[end + 4 :].lstrip("-\n")
                    import yaml
                    try:
                        meta = yaml.load(text[3:end], Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader)) or {}
                    except Exception:
                        meta = {}

            name = meta.get("name", skill_path.name)
            description = ""
            if not description and body:
                desc = next((ln.strip("# ") for ln in body.splitlines() if ln.strip()), "")
                description = str(desc).strip()

            # Determine provider from the skill directory name or contents
            provider = "opencode"  # default, could be enhanced

            item = Item(
                kind=Kind.SKILL,
                name=str(name),
                provider=provider,
                scope="global",
                path=str(skill_path),
                description=description,
                warnings=[],
                extra={"hexmind_skill": True, "source_path": str(skill_path)},
            )
            hexmind_items.append(item)
        except Exception:
            # Don't crash on malformed skills
            continue

    return hexmind_items
