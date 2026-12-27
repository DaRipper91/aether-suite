"""Config explanations: every field in a realistic file has an entry, and no value is ever shown."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from aether import toolcli
from aether.explain.explain import detect, explain, formats

FIXTURES = {
    ".claude/settings.json": json.dumps({"disableAllHooks": False, "hooks": {"PreToolUse": [{"matcher": "Bash",
        "hooks": [{"type": "command", "command": "SECRETVALUE", "timeout": 5, "async": True, "if": "x"}]}]}}),
    ".codex/config.toml": 'model = "SECRETVALUE"\napproval_policy = "never"\n[projects."/home/u/a.b"]\n'
                          'trust_level = "trusted"\n[mcp_servers.x]\ncommand = "c"\n[features]\nhooks = true\n',
    "opencode.json": json.dumps({"$schema": "s", "model": "SECRETVALUE", "mcp": {"servers": {}},
                                 "instructions": ["a.md"], "agent": {}}),
    ".claude/skills/s/SKILL.md": "---\nname: s\ndescription: SECRETVALUE\nmetadata:\n  owner: me\n---\nbody\n",
    ".claude/agents/a.md": "---\nname: a\ndescription: SECRETVALUE\ntools: Read\nmodel: opus\n---\nbody\n",
    ".mcp.json": json.dumps({"mcpServers": {"x": {"type": "stdio", "command": "c", "args": ["SECRETVALUE"],
                                                  "env": {"TOKEN_NAME": "SECRETVALUE"}}}}),
}


def write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.mark.parametrize("name", FIXTURES)
def test_every_field_of_a_known_format_is_explained_without_its_value(tmp_path, name, capsys) -> None:
    path = write(tmp_path, name, FIXTURES[name])
    got = explain(path)
    assert not got.refused and got.fields and got.unknown == []
    assert toolcli.run(["explain", str(path), "--json"]) == 0
    assert "SECRETVALUE" not in capsys.readouterr().out


def test_every_format_has_a_source_and_every_row_says_something() -> None:
    specs = formats()
    assert set(specs) == {"claude-settings", "skill", "agent", "mcp", "codex", "opencode"}
    for spec in specs.values():
        assert spec["source"].startswith("https://")
        assert all(row and row[0] for row in spec["fields"].values()), spec["id"]


def test_an_unknown_field_is_said_to_be_unknown(tmp_path: Path) -> None:
    got = explain(write(tmp_path, "opencode.json", '{"notAThing": 1, "model": "m"}'))
    assert got.unknown == ["notAThing"]


def test_prose_broken_and_credential_files_are_refused(tmp_path: Path) -> None:
    assert "aether review" in explain(write(tmp_path, "AGENTS.md", "x")).refused
    assert "does not parse" in explain(write(tmp_path, "opencode.json", "{")).refused
    assert detect(tmp_path / "x.txt") == "" and explain(write(tmp_path, ".env", "A=1")).refused
