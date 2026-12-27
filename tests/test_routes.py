"""Route data for the path map: walked folders, numbered legs, shared nodes, predicted kept from observed."""
from __future__ import annotations

from pathlib import Path

from aether.agentcfg.routes import build
from tests.test_antigravity import conversation, w


def repo(tmp_path: Path) -> Path:
    project = tmp_path / "p"
    (project / ".git").mkdir(parents=True)
    master = w(tmp_path / "master.md")
    w(project / "sub" / "AGENTS.md")
    (tmp_path / ".gemini").mkdir()
    (tmp_path / ".gemini" / "GEMINI.md").symlink_to(master)
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex" / "AGENTS.md").symlink_to(master)
    return project


def test_walk_hops_and_what_agents_share(tmp_path: Path) -> None:
    project = repo(tmp_path)
    m = build(project / "sub", tools=["antigravity", "codex"], home=tmp_path, env={})
    agy = m.agents["antigravity"]
    assert agy.walked == [str(project), str(project / "sub")]
    assert [leg.order for leg in agy.predicted] == [1, 2] and agy.predicted[0].hops == [str(tmp_path / "master.md")]
    assert m.shared[str(tmp_path / "master.md")] == ["antigravity", "codex"]
    assert m.shared[str(project / "sub" / "AGENTS.md")] == ["antigravity", "codex"]
    assert agy.observed is None and agy.observed_note == ""                    # not asked for


def test_observed_is_separate_from_predicted_and_says_why_when_missing(tmp_path: Path) -> None:
    project = repo(tmp_path)
    conversation(tmp_path, project / "sub", ["user_global"])
    m = build(project / "sub", tools=["antigravity", "codex", "gemini-cli"], observed=True, home=tmp_path, env={})
    agy = m.agents["antigravity"]
    assert agy.observed and agy.observed.paths == [str(tmp_path / ".gemini" / "GEMINI.md")]
    assert len(agy.predicted) == 2                                             # unchanged by the observation
    assert "combined text" in m.agents["codex"].observed_note
    assert "no session reader" in m.agents["gemini-cli"].observed_note
