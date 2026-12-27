"""The guided tour: it must cover the whole window, and it must drive like a tour.

The coverage tests are the point of the file. They read the window's own tables (views, shortcuts,
settings, dashboard cards, the guests' toolbar actions and tabs) and fail when something exists that
no step mentions, so the tour cannot quietly fall behind the program it explains.
"""
from __future__ import annotations

import re

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QShortcut
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTabWidget

from aether.config.settings import SETTINGS_SCHEMA
from aether.core.bus import SignalBus
from aether.theme.tokens import Theme
from aether.ui.main_window import VIEW_META, VIEWS, AetherMainWindow
from aether.ui.settings_dialog import APP_STATE_KEYS
from aether.ui.tour import TourOverlay, build_steps
from aether.ui.tour.anchors import Anchors
from aether.ui.tour.steps import HELP_KEY, SETTING_HELP
from aether.ui.views.dashboard import default_sources
from aether.ui.views.deck import _load_deck_widget
from aether.ui.views.room import _load_hexmind_widget


def _text(steps) -> str:
    """Everything a step says, with markup removed, for 'is this mentioned' checks."""
    parts = []
    for s in steps:
        parts += [s.title, s.body, *(k for k, _ in s.keys), *(v for _, v in s.keys)]
    return re.sub(r"<[^>]+>", " ", " ".join(parts)).replace("&amp;", "&")


@pytest.fixture
def steps():
    return build_steps(VIEW_META, SETTINGS_SCHEMA, APP_STATE_KEYS)


@pytest.fixture
def window(qapp, tmp_path, settings):
    settings.set("general", "workspace_root", str(tmp_path))
    settings.set("general", "tour_seen", True)  # keep the first-run toast out of the way
    w = AetherMainWindow(settings, Theme(settings), SignalBus())
    w.resize(1280, 800)
    w.show()
    qapp.processEvents()
    yield w
    if w._tour is not None:
        w._tour.close_tour(False)
    w.shutdown()


# --- coverage: nothing the program has may be missing from the script --------------------------

def test_step_ids_are_unique(steps) -> None:
    ids = [s.id for s in steps]
    assert len(ids) == len(set(ids))


def test_every_view_has_a_rail_step_and_its_own_section(steps) -> None:
    ids = {s.id for s in steps}
    for view in VIEWS:
        assert f"rail-{view}" in ids, view
        assert any(s.view == view for s in steps), f"no step shows the {view} view"
    sections = {s.section for s in steps}
    for name in ("Dashboard", "Room", "Deck", "Mímir", "Workspace", "Config", "Map", "Settings"):
        assert name in sections


def test_every_editable_setting_is_explained(steps) -> None:
    text = _text(steps)
    for category, defs in SETTINGS_SCHEMA.items():
        for d in defs:
            if d.key in APP_STATE_KEYS:
                continue
            assert d.key in SETTING_HELP, f"{category}/{d.key} has no help text in SETTING_HELP"
            assert any(s.id == f"setting-{d.key}" and d.label in s.title for s in steps), d.key
    assert "setting-last_view" not in {s.id for s in steps}
    assert "setting-tour_seen" not in {s.id for s in steps}
    assert text


def test_every_window_shortcut_is_documented(window, steps) -> None:
    documented = {k.replace(" ", "") for s in steps for k, _ in s.keys}
    documented |= {part.strip().replace(" ", "") for s in steps for k, _ in s.keys for part in re.split(r"[/→]", k)}
    missing = sorted({sc.key().toString() for sc in window.findChildren(QShortcut)
                      if sc.key().toString().replace(" ", "") not in documented})
    assert not missing, f"shortcuts that exist but are in no tour step: {missing}"


def test_every_dashboard_card_is_explained(steps) -> None:
    text = _text(steps)
    for _source, _render, title, _open in default_sources():
        assert title in text, title


def test_every_cli_flag_is_explained(steps) -> None:
    text = _text(steps)
    for flag in ("--check", "--version"):
        assert flag in text


def test_guest_toolbar_actions_are_all_explained(qapp, steps) -> None:
    cls = _load_deck_widget()
    if cls is None:
        pytest.skip("agentdeck is not installed")
    deck = cls()
    text = _text(steps)
    for label, action in deck.actions_by_label.items():
        assert label.rstrip("…") in text, f"Deck action {label!r} is not in the tour"
        assert action.shortcut().toString() in text, f"Deck key for {label!r} is not in the tour"
    for page in ("Catalog", "Chains", "Devices", "Doctor", "History", "Settings"):
        assert page in text
    for flt in ("kind:", "scope:", "provider:", "tag:", "enabled:", "warn:", "fav:", "sync:", "used:"):
        assert flt in text
    deck.close()


def test_guest_room_tabs_are_all_explained(qapp, steps) -> None:
    cls = _load_hexmind_widget()
    if cls is None:
        pytest.skip("hexmind is not installed")
    room = cls()
    tabs = [w for w in room.findChildren(QTabWidget) if w.accessibleName() == "Room views"]
    assert tabs, "the Room's tab widget lost its accessible name; the tour cannot find it"
    text = _text(steps)
    for i in range(tabs[0].count()):
        assert tabs[0].tabText(i) in text, tabs[0].tabText(i)
    room.close()


# --- behaviour: opens, drives, closes, leaves nothing behind ----------------------------------

def test_f1_opens_the_tour_and_esc_closes_it(window, qapp) -> None:
    QTest.keyClick(window, Qt.Key.Key_F1)
    qapp.processEvents()
    assert window._tour is not None and window._tour.isVisible()
    QTest.keyClick(window._tour, Qt.Key.Key_Escape)
    qapp.processEvents()
    assert window._tour is None


def test_help_pill_shows_the_key_and_opens_the_tour(window, qapp) -> None:
    assert window._rail.help_button.text() == "Help"
    assert HELP_KEY in window._rail.help_button.toolTip()
    window._rail.help_button.click()
    qapp.processEvents()
    assert window._tour is not None


def test_arrows_walk_the_steps_and_home_end_jump(window, qapp, steps) -> None:
    window.start_tour()
    tour = window._tour
    assert tour.index == 0
    QTest.keyClick(tour, Qt.Key.Key_Right)
    QTest.keyClick(tour, Qt.Key.Key_Right)
    assert tour.index == 2
    QTest.keyClick(tour, Qt.Key.Key_Left)
    assert tour.index == 1
    QTest.keyClick(tour, Qt.Key.Key_End)
    assert tour.index == len(steps) - 1
    QTest.keyClick(tour, Qt.Key.Key_Home)
    assert tour.index == 0


def test_finishing_reports_completed_and_closing_early_does_not(window, qapp, steps) -> None:
    seen: list[bool] = []
    window.start_tour()
    window._tour.finished.connect(seen.append)
    window._tour.go(len(steps) - 1)
    window._tour.next_step()
    qapp.processEvents()
    assert seen == [True] and window._tour is None
    window.start_tour()
    window._tour.finished.connect(seen.append)
    window._tour.close_tour(False)
    assert seen == [True, False]


def test_every_step_shows_and_every_host_anchor_resolves(window, qapp, steps) -> None:
    window.start_tour()
    tour = window._tour
    anchors = Anchors(window)
    for i, step in enumerate(steps):
        tour.go(i)
        qapp.processEvents()
        tour._place()
        assert tour._bubble_rect.isValid()
        assert window.rect().contains(tour._bubble_rect), f"{step.id}: bubble leaves the window"
        if step.anchor and step.anchor.split(":")[0] in ("rail", "bar", "toast", "view", "card", "pane"):
            assert anchors.resolve(step.anchor) is not None, f"{step.id}: {step.anchor} did not resolve"


def test_bubble_never_covers_the_thing_it_explains(window, qapp, steps) -> None:
    window.start_tour()
    tour = window._tour
    for i, step in enumerate(steps):
        tour.go(i)
        qapp.processEvents()
        tour._place()
        t = tour._target
        if t is not None and t.width() < window.width() * 0.6 and t.height() < window.height() * 0.6:
            assert not tour._bubble_rect.intersects(t), f"{step.id}: bubble covers its target"


def test_jump_list_goes_to_a_section(window, qapp, steps) -> None:
    window.start_tour()
    tour = window._tour
    row = tour._jump.findText("Workspace")
    tour._on_jump(row)
    assert tour.step.section == "Workspace"


def test_tour_pauses_window_shortcuts_and_restores_them(window, qapp) -> None:
    shortcuts = window.findChildren(QShortcut)
    window.start_tour()
    assert all(not s.isEnabled() for s in shortcuts)
    window._tour.close_tour(False)
    qapp.processEvents()
    assert all(s.isEnabled() for s in shortcuts)


def test_focus_cannot_wander_out_of_the_tour(window, qapp) -> None:
    window.start_tour()
    tour = window._tour
    window._rail.settings_button.setFocus()
    qapp.processEvents()
    focus = QApplication.focusWidget()
    assert focus is tour or tour.isAncestorOf(focus)


def test_a_second_request_does_not_stack_a_second_tour(window, qapp) -> None:
    window.start_tour()
    first = window._tour
    window.start_tour()
    assert window._tour is first
    assert len(window.findChildren(TourOverlay)) == 1


def test_first_run_offers_the_tour_once_and_never_opens_it(qapp, tmp_path, settings) -> None:
    settings.set("general", "workspace_root", str(tmp_path))
    bus = SignalBus()
    toasts: list[str] = []
    bus.show_toast.connect(lambda m, _l="info": toasts.append(m))
    w = AetherMainWindow(settings, Theme(settings), bus)
    try:
        assert settings.get("general", "tour_seen") is False
        w._offer_tour()
        assert settings.get("general", "tour_seen") is True
        assert any("F1" in m for m in toasts)
        assert w._tour is None
        toasts.clear()
        w._offer_tour()
        assert toasts == []
    finally:
        w.shutdown()


def test_tour_flag_is_not_a_user_setting(qapp, settings) -> None:
    from aether.ui.settings_dialog import SettingsDialog
    dlg = SettingsDialog(settings)
    assert ("general", "tour_seen") not in dlg._fields
    assert ("general", "last_view") not in dlg._fields


def test_f1_opens_at_the_current_view_and_the_help_pill_at_the_top(window, qapp) -> None:
    window._switch_view("workspace")
    window.start_tour_here()
    assert window._tour.step.id == "ws"
    window._tour.close_tour(False)
    qapp.processEvents()
    window._rail.help_button.click()
    qapp.processEvents()
    assert window._tour.index == 0
    window._tour.close_tour(False)
    qapp.processEvents()
    window._switch_view("dashboard")
    window.start_tour_here()
    assert window._tour.step.id == "dash"


def test_every_view_has_a_context_step_for_f1(steps) -> None:
    from aether.ui.tour.steps import CONTEXT_STEP_IDS
    ids = {s.id for s in steps}
    assert set(CONTEXT_STEP_IDS) == set(VIEWS)
    for step_id in CONTEXT_STEP_IDS.values():
        assert step_id in ids
