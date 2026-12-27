""":mod:`aether.termux_app`, driven through a stand-in for the ``termuxgui`` package."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import types
from pathlib import Path

import pytest

from aether import termux_app, textdash
from aether.config.palettes import DEFAULT_PALETTE, get_palette
from aether.data import Result
from aether.theme.contrast import contrast

ROOT = Path(__file__).resolve().parents[1]


class Ev:
    def __init__(self, type_: str, id_: int | None = None, value: object = None) -> None:
        self.type, self.id = type_, id_
        self.value = value if value is not None else ({} if id_ is None else {"id": id_})


class FakeView:
    count = 0

    def __init__(self, *args, **kwargs) -> None:
        FakeView.count += 1
        self.id = FakeView.count
        self.args, self.kwargs = args, kwargs
        self.text = args[1] if len(args) > 1 and isinstance(args[1], str) else ""
        self.calls: list[tuple] = []
        self.refreshing: list[bool] = []

    def settext(self, text):
        self.text = text

    def setrefreshing(self, flag):
        self.refreshing.append(flag)

    def __getattr__(self, name):  # settextsize, setwidth, setmargin ...: recorded, never failing
        return lambda *a, **k: self.calls.append((name, a, k))


class FakeActivity(FakeView):
    def __init__(self, conn) -> None:
        super().__init__(conn)
        self.theme: tuple | None = None

    def settheme(self, *colours):
        self.theme = colours


class FakeConn:
    def __init__(self, events=()) -> None:
        self._events = list(events)
        self.closed = False

    def events(self):
        yield from self._events

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True


def fake_tg(conn_factory=FakeConn) -> types.ModuleType:
    tg = types.ModuleType("termuxgui")
    tg.Activity = FakeActivity
    for cls in ("SwipeRefreshLayout", "NestedScrollView", "LinearLayout", "TextView", "Button"):
        setattr(tg, cls, type(cls, (FakeView,), {}))
    tg.Connection = conn_factory
    tg.Event = types.SimpleNamespace(refresh="refresh", click="click", destroy="destroy")
    return tg


def results(names):
    return {n: Result.success({}) for n in names}


@pytest.fixture
def fetched(monkeypatch):
    calls: list[list[str]] = []

    def fetch(names):
        calls.append(list(names))
        return {n: Result.success({"total": 1, "verified_clean": 1, "audit_totals": {}}) if n == "skills"
                else Result.failure("down") for n in names}

    monkeypatch.setattr(textdash, "fetch", fetch)
    return calls


def wait(screen: termux_app.Screen) -> None:
    for _ in range(200):
        if not screen._busy.is_set():
            return
        threading.Event().wait(0.01)
    raise AssertionError("refresh never finished")


def test_colours_are_signed_android_ints_and_readable() -> None:
    paint = termux_app.colours()
    assert all(-(1 << 31) <= v < 0 for v in paint.values())  # opaque ARGB is negative as a signed int
    assert termux_app.argb("#000000") == -16777216 and termux_app.argb("#ffffff") == -1
    slots = get_palette(DEFAULT_PALETTE)
    assert contrast(slots[0], slots[6]) >= 4.5 and contrast(slots[1], slots[6]) >= 4.5


def test_one_card_per_section_and_it_fills_in(fetched) -> None:
    screen = termux_app.Screen(fake_tg(), FakeConn(), ["skills", "repos"])
    assert set(screen.cards) == {"skills", "repos"}
    assert screen.activity.theme is not None
    screen.refresh()
    wait(screen)
    assert fetched == [["skills", "repos"]]
    assert screen.cards["skills"].text.startswith("1 total, 1 clean")
    assert screen.cards["repos"].text == "unavailable: down"
    assert screen.status.text.startswith("Updated ") and screen.pull.refreshing == [False]


def test_a_second_refresh_is_ignored_while_one_runs(fetched) -> None:
    screen = termux_app.Screen(fake_tg(), FakeConn(), ["skills"])
    screen._busy.set()
    assert screen.refresh() is False and fetched == []
    screen._busy.clear()
    assert screen.refresh() is True
    wait(screen)


def test_hostile_text_reaches_the_screen_as_plain_text(monkeypatch) -> None:
    hostile = Result.success({"events": [{"when": 0, "source": "r", "text": "\x1b]0;owned\x07\nline"}], "notes": []})
    monkeypatch.setattr(textdash, "fetch", lambda names: {"activity": hostile})
    screen = termux_app.Screen(fake_tg(), FakeConn(), ["activity"])
    screen.refresh()
    wait(screen)
    assert "\x1b" not in screen.cards["activity"].text and "\x07" not in screen.cards["activity"].text


def test_a_crashing_source_is_shown_and_the_screen_survives(monkeypatch) -> None:
    def boom(names):
        raise ValueError("\x1b[31mbad")

    monkeypatch.setattr(textdash, "fetch", boom)
    screen = termux_app.Screen(fake_tg(), FakeConn(), ["fleet"])
    screen.refresh()
    wait(screen)
    assert screen.status.text == "Refresh failed:  [31mbad" and screen.pull.refreshing == [False]
    assert not screen._stop.is_set()


def test_a_lost_plugin_ends_the_screen(monkeypatch) -> None:
    def gone(names):
        raise BrokenPipeError

    monkeypatch.setattr(textdash, "fetch", gone)
    screen = termux_app.Screen(fake_tg(), FakeConn(), ["fleet"])
    screen.refresh()
    wait(screen)
    assert screen._stop.is_set()


def test_events_pull_button_and_close(fetched) -> None:
    screen = termux_app.Screen(fake_tg(), FakeConn(), ["skills"])
    assert screen.handle(Ev("refresh", screen.pull.id)) is True
    wait(screen)
    assert screen.handle(Ev("click", screen.button.id)) is True
    wait(screen)
    assert len(fetched) == 2
    assert screen.handle(Ev("refresh", 9999)) is True  # someone else's view
    wait(screen)
    assert len(fetched) == 2
    assert screen.handle(Ev("destroy", value={"aid": 1, "finishing": False})) is True  # a rotation, not a close
    assert screen.handle(Ev("destroy", value={"aid": 1, "finishing": True})) is False


def test_run_loops_until_destroy_and_stops_the_timer(fetched) -> None:
    conn = FakeConn([Ev("destroy", value={"aid": 1, "finishing": True})])
    screen = termux_app.Screen(fake_tg(), conn, ["skills"])
    screen.run()
    wait(screen)
    assert screen._stop.is_set()


def test_main_without_the_package_or_plugin_says_what_to_install(monkeypatch, capsys) -> None:
    monkeypatch.setitem(sys.modules, "termuxgui", None)
    assert termux_app.main([]) == 1
    assert "pip install termuxgui" in capsys.readouterr().err

    def refuse():
        raise RuntimeError("no socket")

    monkeypatch.setitem(sys.modules, "termuxgui", fake_tg(refuse))
    assert termux_app.main([]) == 1
    assert "Termux:GUI app" in capsys.readouterr().err


def test_main_runs_a_screen_and_closes_the_connection(monkeypatch, fetched) -> None:
    conn = FakeConn([Ev("destroy", value={"aid": 1, "finishing": True})])
    monkeypatch.setitem(sys.modules, "termuxgui", fake_tg(lambda: conn))
    assert termux_app.main(["skills"]) == 0
    assert conn.closed and fetched[0] == ["skills"]


def test_unknown_section_is_refused(capsys) -> None:
    with pytest.raises(SystemExit):
        termux_app.main(["nope"])
    assert "unknown section" in capsys.readouterr().err


def test_it_imports_with_neither_pyside6_nor_termuxgui(tmp_path) -> None:
    code = ("import sys; sys.modules['PySide6'] = None; sys.modules['pyte'] = None; sys.modules['termuxgui'] = None; "
            "from aether import termux_app; raise SystemExit(termux_app.main([]))")
    env = {**os.environ, "HOME": str(tmp_path), "PYTHONPATH": str(ROOT)}
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
    assert done.returncode == 1 and "pip install termuxgui" in done.stderr
