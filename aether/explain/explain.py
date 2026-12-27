"""Explain each field a known config file sets. Field names only: values are never read out."""
from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from aether.refs.common import is_secret_path

FORMATS = Path(__file__).parent / "formats.toml"
# below these, keys are the user's own names or data: the parent's explanation covers them
MAX_DEPTH = 6


@dataclass
class Field:
    path: str                  # dotted, with [] for list entries
    type: str
    does: str = ""             # empty when the knowledge base has no entry
    default: str = ""
    if_wrong: str = ""


@dataclass
class Explanation:
    path: str
    format: str = ""
    title: str = ""
    source: str = ""
    note: str = ""
    fields: list[Field] = field(default_factory=list)
    refused: str = ""

    @property
    def unknown(self) -> list[str]:
        return [f.path for f in self.fields if not f.does]


def formats(path: Path = FORMATS) -> dict[str, dict]:
    with open(path, "rb") as fh:
        return {f["id"]: f for f in tomllib.load(fh)["format"]}


def detect(path: Path) -> str:
    name, text = path.name.lower(), str(path).replace(os.sep, "/").lower()
    if name == "skill.md":
        return "skill"
    if "/agents/" in text and name.endswith(".md") and "/.claude/" in text:
        return "agent"
    if name == ".mcp.json":
        return "mcp"
    if name in ("settings.json", "settings.local.json") and "/.claude/" in text:
        return "claude-settings"
    if name == "config.toml" and "/.codex/" in text:
        return "codex"
    if name in ("opencode.json", "opencode.jsonc"):
        return "opencode"
    return ""


def _frontmatter(text: str) -> dict:
    """The keys of a YAML front matter block: top level, and one nested level. No YAML library needed."""
    m = re.match(r"^---\n(.*?)\n---\s*(\n|$)", text, re.S)
    if not m:
        return {}
    out: dict = {}
    parent = ""
    for line in m.group(1).splitlines():
        if top := re.match(r"^([A-Za-z_][\w.-]*)\s*:(.*)$", line):
            parent = top.group(1)
            out[parent] = top.group(2).strip()
        elif (sub := re.match(r"^  ([A-Za-z_][\w.-]*)\s*:", line)) and parent and out[parent] in ("", {}):
            out[parent] = {**(out[parent] or {}), sub.group(1): ""}
    return out


def _load(path: Path, kind: str) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    if kind in ("skill", "agent"):
        return _frontmatter(text)
    if kind == "codex":
        return tomllib.loads(text)
    try:
        data = json.loads(text)
    except ValueError:
        data = json.loads(re.sub(r"^\s*//.*$", "", text, flags=re.M))
    return data if isinstance(data, dict) else {}


def _entry(rows: dict[str, list[str]], path: str) -> list[str] | None:
    """The row for a dotted path; ``*`` in a row stands for any one name."""
    if path in rows:
        return rows[path]
    for pattern, row in rows.items():
        if "*" in pattern and re.fullmatch(re.escape(pattern).replace(r"\*", r"[^.\[\]]+"), path):
            return row
    return None


def _has_below(rows: dict, path: str) -> bool:
    """Is there a row for something inside ``path``?"""
    here = re.findall(r"\[\]|[^.\[\]]+", path)
    for pattern in rows:
        parts = re.findall(r"\[\]|[^.\[\]]+", pattern)
        if len(parts) > len(here) and all(a in ("*", b) for a, b in zip(parts, here, strict=False)):
            return True
    return False


def _walk(node: object, path: str, rows: dict, out: dict[str, Field], depth: int = 0) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            # a name holding a dot or a slash is data (a project path, a model id), not a field
            name = str(key) if re.fullmatch(r"[\w$-]+", str(key)) else "<name>"
            here = f"{path}.{name}" if path else name
            row = _entry(rows, here)
            if here not in out:
                out[here] = Field(here, type(value).__name__, *(row or []))
            if depth < MAX_DEPTH and _has_below(rows, here):
                _walk(value, here, rows, out, depth + 1)
    elif isinstance(node, list):
        for item in node:
            if isinstance(item, dict):
                _walk(item, path + "[]", rows, out, depth + 1)


def explain(path: str | os.PathLike[str], formats_file: Path = FORMATS) -> Explanation:
    p = Path(os.path.abspath(path))
    result = Explanation(str(p))
    kind = detect(p)
    if is_secret_path(p) or is_secret_path(os.path.realpath(p)):
        result.refused = "named like a credential file: not read"
    elif not kind:
        result.refused = ("not a known config format. For instruction text such as AGENTS.md use `aether review`")
    elif not p.is_file():
        result.refused = "not a file"
    if result.refused:
        return result
    spec = formats(formats_file)[kind]
    result.format, result.title, result.source, result.note = kind, spec["title"], spec["source"], spec["note"]
    try:
        data = _load(p, kind)
    except (OSError, ValueError, tomllib.TOMLDecodeError) as exc:
        result.refused = f"does not parse: {type(exc).__name__}"
        return result
    out: dict[str, Field] = {}
    _walk(data, "", spec["fields"], out)
    result.fields = list(out.values())
    return result
