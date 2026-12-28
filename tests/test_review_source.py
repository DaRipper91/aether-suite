"""ReviewSource: combines Mímir and Hexmind, and (on request) open GitHub PRs. No Qt here."""
from __future__ import annotations

import subprocess

from aether.data.review import PR_LIMIT, ReviewSource
from aether.data.source import Source


class _Fake(Source):
    def __init__(self, name, data=None, error=""):
        self.name, self._data, self._error = name, data or {}, error

    def _fetch(self):
        if self._error:
            raise RuntimeError(self._error)
        return self._data


def test_each_source_down_is_named_and_the_other_still_shows():
    mimir = _Fake("mimir", error="connection refused")
    hexmind = _Fake("hexmind", {"pending_plan_tasks": 2})
    data = ReviewSource(mimir, hexmind).fetch().data
    assert data["sources_down"] == ["Mímir"]
    assert data["pending_plan_tasks"] == 2

    mimir_ok = _Fake("mimir", {"flags": [{"msg": "x"}], "quarantined": 1})
    hexmind_down = _Fake("hexmind", error="timed out")
    data = ReviewSource(mimir_ok, hexmind_down).fetch().data
    assert data["sources_down"] == ["Hexmind"]
    assert len(data["flags"]) == 1 and data["quarantined"] == 1


def test_prs_not_yet_checked_by_default():
    data = ReviewSource(_Fake("mimir", {}), _Fake("hexmind", {})).fetch().data
    assert data["prs_checked"] is False
    assert data["prs"] == []


def test_ask_prs_runs_gh_and_filters_drafts(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        out = ('[{"isDraft": false, "number": 1, "title": "fix it", "url": "https://github.com/a/b/pull/1", '
               '"repository": {"nameWithOwner": "a/b"}}, '
               '{"isDraft": true, "number": 2, "title": "wip", "url": "https://github.com/a/b/pull/2", '
               '"repository": {"nameWithOwner": "a/b"}}]')
        return subprocess.CompletedProcess(cmd, 0, stdout=out.encode(), stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    source = ReviewSource(_Fake("mimir", {}), _Fake("hexmind", {}))
    source.ask_prs()
    data = source.fetch().data
    assert data["prs_checked"] is True
    assert len(data["prs"]) == 1 and data["prs"][0]["number"] == 1
    assert calls and calls[0][:3] == ["gh", "search", "prs"]


def test_gh_failing_becomes_a_note_not_an_error(monkeypatch):
    def fake_run(cmd, **kwargs):
        raise FileNotFoundError("no gh")

    monkeypatch.setattr(subprocess, "run", fake_run)
    source = ReviewSource(_Fake("mimir", {}), _Fake("hexmind", {}))
    source.ask_prs()
    data = source.fetch().data
    assert data["prs_checked"] is True
    assert data["prs"] == []
    assert "not installed" in data["pr_note"]


def test_gh_signed_out_becomes_a_note(monkeypatch):
    def fake_run(cmd, **kwargs):
        raise subprocess.CalledProcessError(1, cmd, stderr=b"To authenticate, run gh auth login")

    monkeypatch.setattr(subprocess, "run", fake_run)
    source = ReviewSource(_Fake("mimir", {}), _Fake("hexmind", {}))
    source.ask_prs()
    data = source.fetch().data
    assert "signed in" in data["pr_note"]


def test_pr_limit_reached_is_reported(monkeypatch):
    rows = [{"isDraft": False, "number": i, "title": "t", "url": "https://github.com/a/b/pull/1",
             "repository": {"nameWithOwner": "a/b"}} for i in range(PR_LIMIT)]

    def fake_run(cmd, **kwargs):
        import json
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(rows).encode(), stderr=b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    source = ReviewSource(_Fake("mimir", {}), _Fake("hexmind", {}))
    source.ask_prs()
    data = source.fetch().data
    assert data["pr_limit_reached"] is True
