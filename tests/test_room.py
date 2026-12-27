from __future__ import annotations

import pytest

from aether.core.bus import SignalBus
from aether.ui.views.room import RoomView, _load_hexmind_widget

_REQUIRE_HEXMIND = pytest.mark.skipif(
    _load_hexmind_widget() is None,
    reason="optional guest hexmind[qt] is not installed",
)


@_REQUIRE_HEXMIND
def test_room_widget_loads_when_installed(qapp) -> None:
    assert _load_hexmind_widget() is not None


@_REQUIRE_HEXMIND
def test_room_view_embeds_widget(qapp, theme) -> None:
    view = RoomView(theme, SignalBus())
    assert hasattr(view, "_embed")


@_REQUIRE_HEXMIND
def test_the_placeholder_is_gone(qapp, theme) -> None:
    """The point of the whole exercise. A card reading "not available yet" would still satisfy
    "hasattr(view, '_embed') is False" and every other check except this one, so assert on what the
    user would actually see: the placeholder's text, anywhere in the view."""
    view = RoomView(theme, SignalBus())
    from PySide6.QtWidgets import QLabel

    labels = [w.text() for w in view.findChildren(QLabel)]
    assert not any("not installed" in text or "not available" in text for text in labels), labels


@_REQUIRE_HEXMIND
def test_open_file_requested_wires_to_the_editor(qapp, theme) -> None:
    """The same bus signal Deck uses, so a path double-clicked in a Hexmind task title opens in the
    Workspace exactly as a deck item does."""
    bus = SignalBus()
    opens: list[str] = []
    bus.open_file_in_editor.connect(opens.append)
    view = RoomView(theme, bus)
    view._embed.openFileRequested.emit("hexmind/core.py")
    assert opens == ["hexmind/core.py"]


def test_a_checkout_without_the_room_extra_still_opens(qapp, theme, monkeypatch) -> None:
    """`aether[room]` is optional, so the ImportError path is the normal state of a base install.
    Without the card, a missing dependency would take the whole window down at startup instead of
    leaving one tab empty — which is the whole reason _load_hexmind_widget catches ImportError."""
    import builtins

    real_import = builtins.__import__

    def blocked(name, *args, **kwargs):
        if name.startswith("hexmind"):
            raise ImportError(f"No module named {name!r}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", blocked)
    monkeypatch.setattr("aether.ui.views.room._load_hexmind_widget", lambda: None)

    view = RoomView(theme, SignalBus())

    assert not hasattr(view, "_embed")
    from PySide6.QtWidgets import QLabel

    labels = [w.text() for w in view.findChildren(QLabel)]
    assert any("not installed" in text for text in labels), labels
    card = next(w for w in view.findChildren(QLabel) if "not installed" in w.text())
    assert card.accessibleName(), "it is the only thing in the tab, so it needs a name a screen reader can read"


def test_the_placeholder_explains_what_to_install(qapp, theme, monkeypatch) -> None:
    """A card that says "not available yet" with no next step is a dead end. The user needs to be
    told which extra to install."""
    monkeypatch.setattr("aether.ui.views.room._load_hexmind_widget", lambda: None)
    view = RoomView(theme, SignalBus())
    from PySide6.QtWidgets import QLabel

    text = " ".join(w.text() for w in view.findChildren(QLabel))
    assert "hexmind.qt.HexmindWidget" in text, text
    assert "pip install 'aether-suite[room]'" in text, f"the card must give the command, not just the name: {text}"
    assert "hexmind[qt]" in text, f"and say which extra of hexmind's it pulls: {text}"
    assert "once Hexmind ships" not in text, "Hexmind ships it; a user told to wait would wait forever"


@pytest.mark.parametrize("attribute", ["_theme", "_bus"])
def test_the_placeholder_path_still_initialises_the_view(qapp, theme, monkeypatch, attribute) -> None:
    """The placeholder branch returns early, so it is the one that can quietly skip setup the live
    branch does — and RoomView is built before anything else in the window. `_embed` is
    deliberately absent here; everything else must not be."""
    monkeypatch.setattr("aether.ui.views.room._load_hexmind_widget", lambda: None)
    view = RoomView(theme, SignalBus())
    assert hasattr(view, attribute), f"the placeholder path skipped {attribute}"
    assert not hasattr(view, "_embed"), "and it must not pretend to have embedded anything"


@_REQUIRE_HEXMIND
def test_closing_the_view_closes_the_guest(qapp, theme) -> None:
    """`QWidget.close()` does not send a close event to children, so the host has to close the
    embedded widget explicitly. A guest that owns a worker thread — Hexmind's room does — otherwise
    takes the process down at exit with "QThread: Destroyed while thread is still running", which
    is an abort: no traceback, no test failure, just a core dump at session end.

    This is not hypothetical. Before this, Aether's suite failed 4 runs out of 5 on an unmodified
    checkout — two core dumps and two unrelated-looking failures in the tree view, which were the
    same abort seen through different windows.
    """
    view = RoomView(theme, SignalBus())
    embed = view._embed
    assert hasattr(embed, "_room") and embed._room.isRunning(), "the guest has a live thread to leak"

    view.close()

    assert not embed._room.isRunning(), "the guest's thread outlived the view"


@_REQUIRE_HEXMIND
def test_shutdown_closes_the_views_not_just_its_own_workers(qapp, theme, tmp_path, settings) -> None:
    """`AetherMainWindow.shutdown()` stops the terminal PTY threads. It did not know a view could
    be hosting a thread of its own, and `window.close()` would not have reached the guest either."""
    from aether.ui.main_window import VIEWS, AetherMainWindow

    settings.set("general", "workspace_root", str(tmp_path))
    window = AetherMainWindow(settings, theme, SignalBus())
    room = window._stack.widget(VIEWS.index("room"))
    assert hasattr(room, "_embed"), "precondition: the Room tab is live, not a placeholder"
    thread = room._embed._room

    window.shutdown()

    assert not thread.isRunning(), "shutdown() left an embedded widget's thread running"
