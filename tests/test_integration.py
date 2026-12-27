"""End-to-end integration test: drive the full Aether shell.

Constructs the real main window with all three views and exercises the whole flow —
view switching, opening a file via the bus, editing, dirty tracking, saving, the Deck
embed, and theme hot-reload — the way a user (or an embedded widget) would.
"""
from __future__ import annotations

import pytest

from aether.core.bus import SignalBus
from aether.theme.tokens import Theme
from aether.ui.main_window import VIEWS, AetherMainWindow
from aether.ui.views.deck import _load_deck_widget


def _make_window(tmp_path, settings):
    settings.set("general", "workspace_root", str(tmp_path))
    theme = Theme(settings)
    bus = SignalBus()
    window = AetherMainWindow(settings, theme, bus)
    return window, settings, theme, bus


def test_view_switching_updates_stack_and_persists(qapp, tmp_path, settings) -> None:
    window, settings, theme, bus = _make_window(tmp_path, settings)
    seen: list[str] = []
    bus.view_changed.connect(lambda v: seen.append(v))
    try:
        for view_id in VIEWS:
            window._switch_view(view_id)
        assert seen == list(VIEWS)
        assert settings.get("general", "last_view") == VIEWS[-1]
    finally:
        window.shutdown()


def test_open_edit_save_flow(qapp, tmp_path, settings) -> None:
    window, settings, theme, bus = _make_window(tmp_path, settings)
    workspace = window._stack.widget(VIEWS.index("workspace"))
    try:
        f = tmp_path / "main.py"
        f.write_text("x = 1\n")
        bus.open_file_in_editor.emit(str(f))
        editor = workspace._tabs.widget(0)
        assert editor is not None
        assert editor.toPlainText() == "x = 1\n"

        editor.setPlainText("x = 2\n")
        assert editor._dirty

        assert editor.save()
        assert f.read_text() == "x = 2\n"
        assert not editor._dirty
    finally:
        window.shutdown()


def test_dirty_state_reaches_tree(qapp, tmp_path, settings) -> None:
    window, settings, theme, bus = _make_window(tmp_path, settings)
    workspace = window._stack.widget(VIEWS.index("workspace"))
    try:
        f = tmp_path / "dirty.py"
        f.write_text("pass\n")
        bus.open_file_in_editor.emit(str(f))
        editor = workspace._tabs.widget(0)

        editor.setPlainText("changed\n")
        assert str(f) in workspace._tree._delegate._dirty
    finally:
        window.shutdown()


@pytest.mark.skipif(_load_deck_widget() is None, reason="optional guest agentdeck[qt] is not installed")
def test_deck_view_embeds_widget(qapp, tmp_path, settings) -> None:
    window, settings, theme, bus = _make_window(tmp_path, settings)
    try:
        deck = window._stack.widget(VIEWS.index("deck"))
        assert hasattr(deck, "_embed")
    finally:
        window.shutdown()


def test_theme_hot_reload(qapp, tmp_path, settings) -> None:
    window, settings, theme, bus = _make_window(tmp_path, settings)
    try:
        before = theme.generate_stylesheet()
        settings.set("appearance", "current_theme", "Boreal Night")
        theme.refresh()
        window.setStyleSheet(theme.generate_stylesheet())
        after = theme.generate_stylesheet()
        assert before != after
        assert window.styleSheet() == after
    finally:
        window.shutdown()


def test_open_missing_file_shows_toast(qapp, tmp_path, settings) -> None:
    window, settings, theme, bus = _make_window(tmp_path, settings)
    toasts: list[tuple[str, str]] = []
    bus.show_toast.connect(lambda m, level: toasts.append((m, level)))
    try:
        bus.open_file_in_editor.emit(str(tmp_path / "nope.py"))
        assert any(level == "error" for _, level in toasts)
    finally:
        window.shutdown()
