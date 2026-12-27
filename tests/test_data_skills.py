"""Tests for the Qt-free SkillsSource data provider."""
from __future__ import annotations

import json

import pytest

from aether.data import SkillsSource


@pytest.fixture
def agentic(tmp_path):
    (tmp_path / "rip-it-apart-family" / "core-set").mkdir(parents=True)
    (tmp_path / "rip-it-apart-family" / "sec-set").mkdir(parents=True)
    (tmp_path / "rip-it-apart-family" / ".hidden").mkdir(parents=True)
    ledger = [
        {
            "kind": "skill",
            "name": "s1",
            "path": "/secret/home/s1.md",
            "enhanced": True,
            "audit": {"ERROR": 0, "HIGH": 0, "MED": 1, "LOW": 0},
        },
        {
            "kind": "agent",
            "name": "a1",
            "path": "/secret/home/a1.toml",
            "enhanced": False,
            "audit": {"ERROR": 1, "HIGH": 2, "MED": 0, "LOW": 3},
        },
    ]
    (tmp_path / "ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
    return tmp_path


def test_skills_source_summarizes_ledger_and_families(agentic):
    res = SkillsSource(agentic).fetch()
    assert res.ok
    assert res.data["total"] == 2
    assert res.data["by_kind"] == {"skill": 1, "agent": 1}
    assert res.data["enhanced"] == 1
    assert res.data["verified_clean"] == 1
    assert res.data["audit_totals"] == {"ERROR": 1, "HIGH": 2, "MED": 1, "LOW": 3}
    assert res.data["families"] == ["core-set", "sec-set"]


def test_skills_source_never_leaks_paths(agentic):
    text = json.dumps(SkillsSource(agentic).fetch().data)
    assert "/secret/home" not in text


def test_skills_source_missing_ledger_degrades(tmp_path):
    res = SkillsSource(tmp_path).fetch()
    assert not res.ok and res.error
