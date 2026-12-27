"""The doctor: findings, measured fixes, and fixes that can be undone."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from aether.agentcfg import doctor
from aether.agentcfg.doctor import apply, diagnose, sample_folders
from aether.agentcfg.resolver import resolve


def w(path: Path, text: str = "x\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def link(path: Path, target: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(target)


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    """The user's setup: one master file, linked from every place a harness looks."""
    h = tmp_path / "home"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    master = w(h / ".config" / "ai" / "master.md", "master")
    for p in (".claude/CLAUDE.md", "CLAUDE.md", "AGENTS.md", ".codex/AGENTS.md", ".gemini/GEMINI.md",
              ".config/opencode/AGENTS.md"):
        link(h / p, master)
    w(h / ".claude" / "settings.json", json.dumps(
        {"keep": 1, "pluginConfigs": {"cc-plugin-agents-md@builtin": {"options": {"instructionFiles":
                                                                                    "claude-md-and-agents-md"}}}}))
    (h / "Projects" / "plain").mkdir(parents=True)
    (h / "Projects" / "agents-only").mkdir()
    w(h / "Projects" / "agents-only" / "AGENTS.md", "project rules")
    return h


def _dup(findings):
    return next(f for f in findings if f.id.startswith("dup:"))


def test_one_master_file_behind_many_links_is_one_finding_naming_each_tool(home) -> None:
    f = _dup(diagnose(home, home))
    assert f.severity == "problem" and "master.md" in f.title
    assert set(f.tools) - {"gemini-cli", "antigravity"} == {"claude-code", "codex", "opencode"}
    assert "~/AGENTS.md" in f.body and "~/.claude/CLAUDE.md" in f.body


def test_trashing_the_home_agents_link_is_measured_across_project_folders_and_loses_nothing(home) -> None:
    fix = next(x for x in _dup(diagnose(home, home)).fixes if x.target == str(home / "AGENTS.md"))
    assert fix.kind == "trash" and fix.reduces >= 3 and fix.loses == [] and fix.checked >= 3
    assert "master file itself is not touched" in fix.detail


def test_the_claude_setting_fix_reports_the_projects_that_would_lose_their_agents_md(home) -> None:
    fix = next(x for x in _dup(diagnose(home, home)).fixes if x.kind == "setting")
    assert fix.value == "claude-md" and fix.key[-1] == "instructionFiles"
    assert any("agents-only" in s for s in fix.loses)                       # AGENTS.md-only project goes dark
    assert not any("plain" in s for s in fix.loses)      # a project with no file of its own loses nothing of its own
    assert len(fix.loses) == 1
    best = _dup(diagnose(home, home)).fixes[0]
    assert best.kind == "trash"                                              # the harmless fix is listed first


def test_nothing_to_report_when_each_file_loads_once(tmp_path) -> None:
    h = tmp_path / "h"
    w(h / ".claude" / "CLAUDE.md")
    w(h / "repo" / "CLAUDE.md")
    assert [f for f in diagnose(h / "repo", h) if f.severity == "problem"] == []


def test_a_broken_link_is_a_problem_with_a_trash_fix(tmp_path) -> None:
    h = tmp_path / "h"
    (h / "repo").mkdir(parents=True)
    link(h / "repo" / "CLAUDE.md", h / "missing.md")
    f = next(x for x in diagnose(h / "repo", h) if x.id.startswith("broken:"))
    assert "broken link" in f.title and f.fixes[0].kind == "trash"


def test_apply_trash_moves_only_the_link_to_the_trash_and_can_be_restored(home, tmp_path) -> None:
    master = home / ".config" / "ai" / "master.md"
    fix = next(x for x in _dup(diagnose(home, home)).fixes if x.target == str(home / "AGENTS.md"))
    msg = apply(fix, home)
    assert "Trash" in msg and not (home / "AGENTS.md").exists() and master.read_text() == "master"
    trashed = tmp_path / "share" / "Trash"
    assert (trashed / "files" / "AGENTS.md").is_symlink()
    assert "Path=" in (trashed / "info" / "AGENTS.md.trashinfo").read_text()
    again = [f for f in diagnose(home, home) if f.id.startswith("dup:")]
    assert not again or all(home / "AGENTS.md" != Path(x.target) for x in again[0].fixes)


def test_apply_refuses_to_trash_a_real_file(home) -> None:
    real = w(home / "real.md")
    with pytest.raises(ValueError, match="not a link"):
        apply(doctor.Fix("x", "x", "trash", str(real), "x"), home)
    assert real.exists()


def test_apply_setting_keeps_other_keys_and_writes_a_dated_backup(home) -> None:
    fix = next(x for x in _dup(diagnose(home, home)).fixes if x.kind == "setting")
    msg = apply(fix, home)
    cfg = json.loads((home / ".claude" / "settings.json").read_text())
    assert cfg["keep"] == 1
    assert cfg["pluginConfigs"]["cc-plugin-agents-md@builtin"]["options"]["instructionFiles"] == "claude-md"
    backups = list((home / ".claude").glob("settings.json.aether-bak-*"))
    assert len(backups) == 1 and json.loads(backups[0].read_text())["pluginConfigs"]
    assert backups[0].name in msg
    assert len([s for s in resolve("claude-code", home, home=home, env={}).steps if s.loaded]) == 1


def test_apply_setting_refuses_a_file_that_is_not_json_and_changes_nothing(home) -> None:
    settings = home / ".claude" / "settings.json"
    settings.write_text("{ not json")
    with pytest.raises(ValueError, match="not readable JSON"):
        apply(doctor.Fix("s", "s", "setting", str(settings), "", value="claude-md", key=("a", "b")), home)
    assert settings.read_text() == "{ not json" and not list(settings.parent.glob("*.aether-bak-*"))


def test_sample_folders_start_with_the_asked_folder_then_home_then_projects(home) -> None:
    got = sample_folders(home / "Projects" / "plain", home)
    assert got[0] == home / "Projects" / "plain" and got[1] == home
    assert home / "Projects" / "agents-only" in got and len(got) == len(set(got))


def test_a_fix_is_measured_by_running_the_prediction_again_so_a_fallback_is_not_counted_as_a_gain(home) -> None:
    """OpenCode reads CLAUDE.md when AGENTS.md is missing: trashing ~/AGENTS.md does not stop its repeat."""
    first = _dup(diagnose(home, home))
    fix = next(x for x in first.fixes if x.target == str(home / "AGENTS.md"))
    assert "opencode" in first.tools
    apply(fix, home)
    again = _dup(diagnose(home, home))                      # OpenCode still repeats, through CLAUDE.md now
    assert "opencode" in again.tools and "claude-code" not in again.tools
    nxt = next(x for x in again.fixes if x.target == str(home / "CLAUDE.md"))
    assert nxt.reduces >= 1 and nxt.loses == []
