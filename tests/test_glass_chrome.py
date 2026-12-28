"""The glass look: tokens, motion clock, backdrop, panes, nav rail, bar, toast, pill tabs."""
from __future__ import annotations

import time

from PySide6.QtWidgets import QWidget

from aether.config.settings import SettingsStore
from aether.core.bus import SignalBus
from aether.theme.tokens import Theme
from aether.ui.chrome import NavRail, PillTabWidget, PowerlineBar, ToastCard
from aether.ui.glass import Backdrop, PaneFrame, mark_pane, pane_of
from aether.ui.main_window import VIEWS, AetherMainWindow
from aether.ui.motion import Motion


def _spin(qapp, seconds=0.05):
    end = time.time() + seconds
    while time.time() < end:
        qapp.processEvents()
        time.sleep(0.005)


def test_alpha_tokens_match_the_design_system():
    t = Theme.tokens_for("Aether Core")
    assert t["bg_glass"] == "#a6261245" and t["bg_glass_rgba"] == "rgba(38, 18, 69, 166)"
    assert t["bg_window_glass"] == "#cc1a0b2e"  # bg-primary at 80%
    assert t["accent_glow"] == "#66c9a84c"  # accent-gold at 40%
    assert t["aurora_a"] == f"#47{t['accent_purple'].lstrip('#')}" and t["aurora_b"] == "#38e0d0ff"
    assert t["glass_highlight"] == "#1fffffff" and t["on_accent"] == t["bg_primary"]


def test_glass_and_animations_default_on(qapp, settings):
    assert settings.get("appearance", "glass") is True
    assert settings.get("appearance", "animations") is True


def test_motion_rests_when_animations_are_off(qapp, settings):
    motion = Motion(settings)
    try:
        assert motion._timer.isActive() and motion.enabled
        settings.set("appearance", "animations", False)
        assert not motion._timer.isActive()
        assert motion.seconds() == 0.0 and motion.breathe() == 1.0 and motion.shimmer() == -1.0
        settings.set("appearance", "animations", True)
        assert motion._timer.isActive()
    finally:
        motion.stop()
    assert not motion._timer.isActive()


def test_focus_moves_the_focused_pane_and_titles_light_up(qapp, settings, theme):
    motion = Motion(settings)
    backdrop = Backdrop(theme, settings, motion)
    a, b = QWidget(), QWidget()
    fa, fb = PaneFrame("A", a, theme), PaneFrame("B", b, theme)
    from PySide6.QtWidgets import QHBoxLayout
    lay = QHBoxLayout(backdrop)
    lay.addWidget(fa)
    lay.addWidget(fb)
    backdrop.show()
    try:
        assert pane_of(a) is fa
        backdrop._on_focus_changed(None, a)
        assert backdrop.focused_pane() is fa and fa._bar._focused and not fb._bar._focused
        backdrop._on_focus_changed(a, b)
        assert backdrop.focused_pane() is fb and fb._bar._focused and not fa._bar._focused
        backdrop._on_focus_changed(b, None)  # focus left the window: the last pane stays lit
        assert backdrop.focused_pane() is fb
    finally:
        backdrop.close()
        motion.stop()


def test_backdrop_paints_in_every_mode_without_error(qapp, settings, theme):
    motion = Motion(settings)
    backdrop = Backdrop(theme, settings, motion)
    pane = mark_pane(QWidget(backdrop))
    pane.setGeometry(20, 20, 200, 120)
    backdrop.resize(400, 300)
    backdrop.show()
    try:
        for glass in (True, False):
            for anim in (True, False):
                settings.set("appearance", "glass", glass)
                settings.set("appearance", "animations", anim)
                image = backdrop.grab().toImage()
                assert not image.isNull()
        # glass off paints a solid pane: its centre is fully opaque bg_primary
        settings.set("appearance", "glass", False)
        centre = backdrop.grab().toImage().pixelColor(120, 80)
        assert centre.name() == theme.hex("bg_primary")
    finally:
        backdrop.close()
        motion.stop()


def test_nav_rail_marks_one_active_view_and_emits(qapp, settings, theme):
    motion = Motion(settings)
    rail = NavRail([(v, "ᚨ", v.title(), "") for v in VIEWS], theme, motion)
    seen: list[str] = []
    rail.viewRequested.connect(seen.append)
    try:
        rail.set_current("mimir")
        assert [v for v, b in rail.buttons.items() if b.isChecked()] == ["mimir"]
        rail.buttons["deck"].click()
        assert seen == ["deck"]
        asked: list[bool] = []
        rail.settingsRequested.connect(lambda: asked.append(True))
        rail.settings_button.click()
        assert asked == [True] and not rail.settings_button.isCheckable()
    finally:
        motion.stop()


def test_powerline_theme_segment_is_a_button(qapp, theme):
    bar = PowerlineBar(theme)
    bar.resize(900, 32)
    bar.set_state(view="Workspace", branch="main", root="~/x", theme_name="Aether Core", host="asahi · arm64")
    bar.grab()  # lays the segments out
    clicks: list[bool] = []
    bar.themeClicked.connect(lambda: clicks.append(True))
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=QPoint(int(bar._theme_rect.center().x()), 16))
    QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=QPoint(20, 16))  # the view segment is not a button
    assert clicks == [True]


def test_toast_levels_and_drain(qapp, settings, theme):
    motion = Motion(settings)
    host = QWidget()
    host.resize(800, 600)
    host.show()
    toast = ToastCard(theme, motion, host)
    try:
        toast.show_message("Theme applied: Aether Core", "success")
        assert toast.isVisible() and toast.message() == "Theme applied: Aether Core"
        assert toast.level() == "success"
        toast.show_message("odd", "no-such-level")
        assert toast.level() == "info"  # unknown levels fall back rather than crash
        toast.grab()
    finally:
        toast.stop()
        motion.stop()
        host.close()


def test_pill_tabs_emit_close_requests(qapp, settings, theme):
    motion = Motion(settings)
    tabs = PillTabWidget(theme, motion)
    tabs.setTabsClosable(True)
    closed: list[int] = []
    tabs.tabCloseRequested.connect(closed.append)
    tabs.addTab(QWidget(), "a.py")
    tabs.addTab(QWidget(), "b.py")
    tabs.resize(500, 200)
    tabs.show()
    try:
        _spin(qapp)
        button = tabs.tabBar().tabButton(1, tabs.tabBar().ButtonPosition.RightSide)
        assert button is not None
        button.click()
        assert closed == [1]
        tabs.grab()
    finally:
        motion.stop()
        tabs.close()


def test_main_window_has_every_view_and_stops_its_clock(qapp, tmp_path):
    settings = SettingsStore()
    settings.set("general", "workspace_root", str(tmp_path))
    bus = SignalBus()
    window = AetherMainWindow(settings, Theme(settings), bus)
    window.show()
    try:
        assert len(window._nav_buttons) == len(VIEWS) == 8
        bus.show_toast.emit("hello", "info")
        assert window._toast.message() == "hello"
        assert window._motion._timer.isActive()
    finally:
        window.shutdown()
    assert not window._motion._timer.isActive()
