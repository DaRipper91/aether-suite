"""Design coverage: surfaces a design review found outside the system now follow it.

Popups and stock controls (palette + QSS + generated icons), the stylesheet's fonts, the guest
placeholder cards, Mímir's "not running" state, terminal ANSI colours, the nav focus ring, the tree's
unsaved marker, size tokens, and the window restyling itself when the palette changes.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFocusEvent, QFontInfo, QPalette
from PySide6.QtWidgets import QApplication, QLabel

from aether.config.palettes import flat_palettes
from aether.core.bus import SignalBus
from aether.theme.contrast import contrast
from aether.theme.icons import icon_path
from aether.theme.tokens import ANSI, GEOMETRY, TYPE, Theme

# -- palette, stock controls, icons, fonts ---------------------------------------------------------


def test_qpalette_comes_from_tokens(theme: Theme) -> None:
    pal = theme.qpalette()
    role = QPalette.ColorRole
    assert pal.color(role.Window) == theme.qcolor("bg_primary")
    assert pal.color(role.Base) == theme.qcolor("bg_tertiary")
    assert pal.color(role.Text) == theme.qcolor("fg_primary")
    assert pal.color(role.Highlight) == theme.qcolor("accent_gold")
    assert pal.color(role.HighlightedText) == theme.qcolor("on_accent")
    assert pal.color(QPalette.ColorGroup.Disabled, role.Text) == theme.qcolor("fg_muted")


def test_stylesheet_reaches_menus_checkboxes_spinboxes_and_dropdowns(qapp, theme: Theme) -> None:
    css = theme.generate_stylesheet()
    for selector in ("QMenu {", "QMenu::item:selected", "QCheckBox::indicator:checked", "QSpinBox::up-arrow",
                     "QSpinBox::down-arrow", "QComboBox::down-arrow", "QComboBox QAbstractItemView"):
        assert selector in css, selector
    for shape in ("check", "chevron-up", "chevron-down"):
        assert f"{shape}-" in css


def test_icons_are_drawn_in_the_token_colour(qapp, theme: Theme) -> None:
    path = Path(icon_path("check", theme.hex("on_accent")))
    assert path.exists()
    assert theme.hex("on_accent").lower() in path.read_text()
    other = Path(icon_path("check", "#123456"))
    assert other != path and "#123456" in other.read_text()
    with pytest.raises(KeyError):
        icon_path("star", "#ffffff")


def test_stylesheet_font_stacks_are_not_double_quoted(qapp, theme: Theme) -> None:
    """The stacks already quote each family; wrapping the stack in quotes again made Qt drop it and
    fall back to its default sans everywhere, so no QSS font rule (mono fields, code) applied."""
    css = theme.generate_stylesheet()
    assert '""' not in css
    label = QLabel("x")
    label.setObjectName("placeholderCommand")
    label.setStyleSheet(css)
    label.ensurePolished()
    assert QFontInfo(label.font()).fixedPitch(), label.font().families()


def test_window_applies_the_palette_and_restyles_on_theme_change(qapp, tmp_path, settings) -> None:
    from aether.ui.main_window import AetherMainWindow

    settings.set("general", "workspace_root", str(tmp_path))
    theme = Theme(settings)
    window = AetherMainWindow(settings, theme, SignalBus())
    try:
        app = QApplication.instance()
        assert app.palette().color(QPalette.ColorRole.Window) == theme.qcolor("bg_primary")
        settings.set("appearance", "current_theme", "Boreal Night")
        boreal = flat_palettes()["Boreal Night"]
        assert theme.hex("bg_primary") == boreal[6]
        assert app.palette().color(QPalette.ColorRole.Window) == theme.qcolor("bg_primary")
        # The window's own stylesheet outranks the app's, so it has to follow the change itself.
        assert boreal[6] in window.styleSheet()
    finally:
        window.shutdown()


# -- placeholder cards and Mímir ---------------------------------------------------------------------


def test_deck_placeholder_is_a_card_with_its_command(qapp, theme, monkeypatch) -> None:
    from aether.ui.views.deck import DeckView

    monkeypatch.setattr("aether.ui.views.deck._load_deck_widget", lambda: None)
    view = DeckView(theme, SignalBus())
    card = view._card
    assert card.card.objectName() == "placeholderCard"
    assert "not installed" in card.title.text() and card.title.accessibleName()
    assert card.command.text() == "uv tool install 'agentdeck[qt]'"
    assert card.command.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse


def test_room_card_keeps_its_accessible_name(qapp, theme, monkeypatch) -> None:
    from aether.ui.views.room import RoomView

    monkeypatch.setattr("aether.ui.views.room._load_hexmind_widget", lambda: None)
    view = RoomView(theme, SignalBus())
    labels = [w for w in view.findChildren(QLabel) if "not installed" in w.text()]
    assert labels and labels[0].accessibleName()


def test_mimir_down_shows_the_card_with_command_and_retry(qapp, theme, monkeypatch) -> None:
    from aether.ui.views import mimir

    monkeypatch.setattr(mimir, "mimir_reachable", lambda timeout=0.3: False)
    view = mimir.MimirView(theme, SignalBus())
    try:
        assert view.card_visible()
        if mimir._HAS_WEBENGINE:
            assert "isn't running" in view._card.title.text()
            assert view._card.command.text() == "cd packages/mimir && uv run --no-sync python -m mimir serve"
            assert view._retry is not None and view._retry.text() == "Retry"
        else:
            assert view._card.command.text() == "python -m mimir open"
    finally:
        view.close()


def test_mimir_failed_load_falls_back_to_the_card(qapp, theme, monkeypatch) -> None:
    from aether.ui.views import mimir

    if not mimir._HAS_WEBENGINE:
        pytest.skip("QtWebEngine not installed: the card is the only state")
    view = mimir.MimirView(theme, SignalBus())
    try:
        view._card.hide()
        view._on_load_finished(False)
        assert view.card_visible()
        assert "isn't running" in view._card.title.text()
    finally:
        view.close()


# -- terminal ----------------------------------------------------------------------------------------


def test_terminal_ansi_names_resolve_through_tokens(qapp, theme) -> None:
    from aether.ui.workspace.terminal import TerminalWidget

    term = TerminalWidget(theme, SignalBus())
    try:
        fallback = theme.qcolor("fg_primary")
        assert term._resolve("red", fallback) == theme.qcolor("ansi_red")
        assert term._resolve("brown", fallback) == theme.qcolor("ansi_yellow")
        assert term._resolve("brightwhite", fallback) == theme.qcolor("ansi_bright_white")
        assert term._resolve("default", fallback) == fallback
        assert term._resolve("ff00aa", fallback).name() == "#ff00aa"  # 256/true colour from the program
        assert term._resolve("nonsense", fallback) == fallback
    finally:
        term.worker.stop()
        term.worker.wait(3000)


def test_ansi_colours_read_on_every_palette() -> None:
    dim = {"ansi_black", "ansi_bright_black"}  # dark and dim on purpose
    for name, slots in flat_palettes().items():
        for key, value in ANSI.items():
            if key not in dim:
                assert contrast(value, slots[6]) >= 3.0, f"{key} on {name}"


# -- nav focus ring and tree marker --------------------------------------------------------------------


def test_nav_focus_ring_is_for_keyboard_focus_only(qapp, theme, settings) -> None:
    from aether.ui.chrome import NavPill
    from aether.ui.motion import Motion

    pill = NavPill("ᚹ", "Workspace", "4", theme, Motion(settings))
    pill.show()
    pill.focusInEvent(QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.MouseFocusReason))
    assert not pill._keyboard_focus
    pill.focusInEvent(QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason))
    assert pill._keyboard_focus
    pill.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.TabFocusReason))
    assert not pill._keyboard_focus and not pill.shows_focus_ring()
    pill.close()


def test_unsaved_file_carries_a_marker_not_just_colour(qapp, qtbot, tmp_path, theme) -> None:
    from PySide6.QtWidgets import QStyleOptionViewItem

    from aether.ui.workspace.tree import DIRTY_MARK, WorkspaceTree

    f = tmp_path / "main.py"
    f.write_text("x = 1\n")
    tree = WorkspaceTree(str(tmp_path), theme, SignalBus())
    proxy, model = tree._proxy, tree._model
    qtbot.waitUntil(lambda: proxy.mapFromSource(model.index(str(f))).isValid(), timeout=3000)
    index = proxy.mapFromSource(model.index(str(f)))

    def text() -> str:
        option = QStyleOptionViewItem()
        tree._delegate.initStyleOption(option, index)
        return option.text

    assert DIRTY_MARK not in text()
    tree.set_file_dirty(str(f), True)
    assert text().endswith(DIRTY_MARK) and text().startswith("main.py")
    tree.set_file_dirty(str(f), False)
    assert DIRTY_MARK not in text()


# -- no raw sizes, no dead rules ---------------------------------------------------------------------------


def test_stylesheet_template_takes_radii_and_font_sizes_from_tokens() -> None:
    from aether.theme.tokens import _QSS

    raw = re.findall(r"(?:radius|font-size): \d+px", _QSS.template)
    assert raw == [], f"hardcoded in the QSS template: {raw}"


def test_stylesheet_resolves_the_size_tokens(qapp, theme: Theme) -> None:
    css = theme.generate_stylesheet()
    assert f"border-radius: {GEOMETRY['radius_button']}px" in css
    assert f"font-size: {TYPE['placeholder_title']}px" in css


def test_painted_chrome_uses_the_type_scale() -> None:
    import aether.ui.chrome as chrome
    import aether.ui.glass as glass

    for module in (chrome, glass):
        source = Path(module.__file__).read_text()
        assert not re.search(r"\.font\(\d", source), f"a painted font size bypasses TYPE in {module.__name__}"


def test_dead_rules_are_gone(qapp, theme: Theme) -> None:
    css = theme.generate_stylesheet()
    assert "navActive" not in css  # no widget sets it
    assert "focus-visible" not in css  # Qt stylesheets don't support it


def test_terminal_stays_monospace_under_the_app_stylesheet(qapp, theme: Theme) -> None:
    """Once the stylesheet's fonts applied, its `*` sans rule reached the terminal and spaced its
    cells for "M" around proportional glyphs. The terminal's own mono rule must win."""
    from aether.ui.workspace.terminal import TerminalWidget

    term = TerminalWidget(theme, SignalBus())
    try:
        term.setStyleSheet(theme.generate_stylesheet())
        term.ensurePolished()
        assert QFontInfo(term.font()).fixedPitch(), term.font().families()
    finally:
        term.worker.stop()
        term.worker.wait(3000)
