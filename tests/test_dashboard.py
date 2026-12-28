from __future__ import annotations

import html
import re
import socket
import time
from urllib.parse import quote

from aether.core.bus import SignalBus
from aether.data import Source
from aether.ui.views.dashboard import (
    DashboardView,
    render_agents,
    render_fleet,
    render_review,
    render_security,
    render_skills,
)
from aether.ui.views.mimir import MimirView, mimir_reachable


def _seen(markup: str) -> str:
    """What a card shows, without its markup."""
    return html.unescape(re.sub(r"<[^>]+>", "", markup.replace("<br>", "\n")))


class _Fake(Source):
    def __init__(self, name, data=None, error=""):
        self.name, self._data, self._error = name, data or {}, error

    def _fetch(self):
        if self._error:
            raise RuntimeError(self._error)
        return self._data


def _wait(qapp, cond, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end and not cond():
        qapp.processEvents()
        time.sleep(0.01)
    return cond()


def test_render_functions():
    fleet = {"hosts": {"asahi": {"kind": "linux", "arch": "aarch64", "pkg": "dnf",
                                 "snapshot": {"total": 3, "by_kind": {"skill": 2, "agent": 1},
                                              "mcp_servers": 1, "generated": "2026-10-20T10"}},
                       "desktop": {"snapshot": None}}}
    out = _seen(render_fleet(fleet))
    assert "asahi" in out and "3 items" in out and "no inventory snapshot" in out
    sec = {"flag_count": 2, "quarantined": 1, "journal_entries": 4, "running_agents": 0, "scanned_at": "t",
           "flags": [{"msg": "bad hook"}]}
    assert "2 flagged" in _seen(render_security(sec)) and "bad hook" in _seen(render_security(sec))
    ag = {"busy": True, "lead": "claude", "backend": "direct", "members": ["a"], "active_tasks": 2,
          "audit": False, "pending_plan_tasks": 3}
    assert "busy" in _seen(render_agents(ag)) and "3 tasks" in _seen(render_agents(ag))
    sk = {"total": 5, "by_kind": {"skill": 4, "agent": 1}, "verified_clean": 4, "enhanced": 2,
          "audit_totals": {"ERROR": 0, "HIGH": 1, "MED": 2, "LOW": 0}, "families": ["core", "reviews"]}
    sk_out = _seen(render_skills(sk))
    assert "5 total" in sk_out and "4 clean" in sk_out and "core, reviews" in sk_out


def test_one_failing_source_does_not_affect_the_others(qapp, theme):
    srcs = [(_Fake("a", {"x": 1}), lambda d: f"ok {d['x']}", "A", ""),
            (_Fake("b", error="boom"), lambda d: "never", "B", "mimir")]
    view = DashboardView(theme, SignalBus(), srcs)
    try:
        assert _wait(qapp, lambda: not view._inflight and view._cards["b"]._status.text() == "unavailable")
        assert view._cards["a"]._body.text() == "ok 1"
        assert "boom" in view._cards["b"]._body.text()
        assert not view._cards["b"]._retry.isHidden()
    finally:
        view.close()


def test_open_button_docks_the_source_view(qapp, theme):
    bus = SignalBus()
    docks: list[str] = []
    bus.dock_requested.connect(docks.append)
    view = DashboardView(theme, bus, [(_Fake("b", {}), lambda d: "", "B", "mimir")])
    try:
        view._cards["b"]._open.click()
        assert docks == ["mimir"]
    finally:
        view.close()


def test_close_stops_timer_and_pool(qapp, theme):
    view = DashboardView(theme, SignalBus(), [(_Fake("a", {}), lambda d: "", "A", "")])
    view.close()
    assert not view._timer.isActive()


# --- render_review --------------------------------------------------------------------------

_CLEAN_REVIEW = {"sources_down": [], "pending_plan_tasks": 0, "flags": [], "quarantined": 0,
                 "prs_checked": True, "prs": []}


def test_review_nothing_pending():
    assert "Nothing pending" in render_review(_CLEAN_REVIEW)


def test_review_source_down_is_named_not_silently_dropped():
    data = {**_CLEAN_REVIEW, "sources_down": ["Mímir"]}
    out = render_review(data)
    assert "Mímir" in out and "unavailable" in out
    assert "Nothing pending" not in out


def test_review_prs_not_yet_checked_never_claims_nothing_pending():
    data = {**_CLEAN_REVIEW, "prs_checked": False}
    out = render_review(data)
    assert "Check PRs" in out
    assert "Nothing pending" not in out


def test_review_prs_not_checked_shows_gh_note():
    data = {**_CLEAN_REVIEW, "prs_checked": False, "pr_note": "gh is not signed in"}
    assert "gh is not signed in" in render_review(data)


def test_review_hostile_pr_title_is_escaped():
    pr = {"number": 1, "title": "<script>alert(1)</script>", "url": "https://github.com/a/b/pull/1",
          "repository": {"nameWithOwner": "a/b"}}
    out = render_review({**_CLEAN_REVIEW, "prs": [pr]})
    assert "<script>" not in out
    assert "&lt;script&gt;" in out


def test_review_non_github_url_is_not_linked():
    pr = {"number": 1, "title": "t", "url": "https://evil.example.com/a/b/pull/1",
          "repository": {"nameWithOwner": "a/b"}}
    out = render_review({**_CLEAN_REVIEW, "prs": [pr]})
    assert "evil.example.com" not in out
    assert "href='url:" not in out


def test_review_github_url_is_linked():
    pr = {"number": 1, "title": "t", "url": "https://github.com/a/b/pull/1",
          "repository": {"nameWithOwner": "a/b"}}
    out = render_review({**_CLEAN_REVIEW, "prs": [pr]})
    assert "href='url:" in out


def test_follow_opens_only_github_urls(qapp, theme, monkeypatch):
    opened = []
    monkeypatch.setattr("aether.ui.views.dashboard.QDesktopServices.openUrl", lambda url: opened.append(url.toString()))
    view = DashboardView(theme, SignalBus(), [(_Fake("a", {}), lambda d: "", "A", "")])
    try:
        view.follow("url:" + quote("https://evil.example.com/x"))
        assert opened == []
        view.follow("url:" + quote("https://github.com/a/b/pull/1"))
        assert opened == ["https://github.com/a/b/pull/1"]
    finally:
        view.close()
    assert view._pool.activeThreadCount() == 0


def test_mimir_view_shows_card_not_web_when_service_is_down(qapp, theme, monkeypatch):
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()  # nothing is listening on this port now
    monkeypatch.setenv("MIMIR_PORT", str(port))
    assert not mimir_reachable()
    view = MimirView(theme, SignalBus())
    assert view._web is None
    assert "not running" in view._message.text()


def test_mimir_token_is_never_in_the_url(monkeypatch) -> None:
    from aether.ui.views.mimir import _get_mimir_url

    monkeypatch.setenv("MIMIR_TOKEN", "s3cret-token")
    assert "s3cret-token" not in _get_mimir_url()
    assert "?" not in _get_mimir_url()


def test_mimir_web_view_uses_in_memory_profile_and_closes_cleanly(qapp, theme, monkeypatch) -> None:
    import pytest

    from aether.ui.views import mimir as mimir_mod

    if not mimir_mod._HAS_WEBENGINE:
        pytest.skip("QtWebEngine not available")
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    monkeypatch.setenv("MIMIR_PORT", str(listener.getsockname()[1]))
    monkeypatch.setenv("MIMIR_TOKEN", "s3cret-token")
    view = MimirView(theme, SignalBus())
    try:
        assert view._web is not None
        assert view._profile.isOffTheRecord()  # the login cookie must never reach disk
        assert "s3cret-token" not in view._web.url().toString()
    finally:
        view.close()
        listener.close()
    for _ in range(20):  # let the queued page and profile deletions run, in order
        qapp.processEvents()
        time.sleep(0.01)
    assert view._web is None and view._profile is None


def test_default_agentic_dir_accepts_root_and_dir_env_vars(tmp_path, monkeypatch) -> None:
    from aether.ui.views.dashboard import default_agentic_dir

    root_p = tmp_path / "via_root"
    dir_p = tmp_path / "via_dir"
    monkeypatch.delenv("AETHER_AGENTIC_ROOT", raising=False)
    monkeypatch.setenv("AETHER_AGENTIC_DIR", str(dir_p))
    assert default_agentic_dir() == dir_p

    monkeypatch.setenv("AETHER_AGENTIC_ROOT", str(root_p))
    assert default_agentic_dir() == root_p


def test_security_card_shows_mimirs_own_flag_fields() -> None:
    """Mímir sends {level, title, detail, item}. The card used to print the bare word 'flag'."""
    sec = {"flag_count": 2, "quarantined": 0, "journal_entries": 0, "running_agents": 0, "scanned_at": "t",
           "flags": [{"level": "high", "title": "hook runs curl | sh", "detail": "d", "item": "x"},
                     {"level": "info", "title": "unsigned skill"}]}
    out = _seen(render_security(sec))
    assert "! [high] hook runs curl | sh" in out and "! [info] unsigned skill" in out
    assert "  ! flag" not in out
