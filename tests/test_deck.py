from __future__ import annotations

import pytest
from PySide6.QtWidgets import QWidget

from aether.core.bus import SignalBus
from aether.ui.views.deck import DeckView, _load_deck_widget

_REQUIRE_AGENTDECK = pytest.mark.skipif(
    _load_deck_widget() is None,
    reason="optional guest agentdeck[qt] is not installed",
)


@_REQUIRE_AGENTDECK
def test_deck_widget_loads_when_installed(qapp) -> None:
    assert _load_deck_widget() is not None


@_REQUIRE_AGENTDECK
def test_deck_view_embeds_widget(qapp, theme) -> None:
    view = DeckView(theme, SignalBus())
    assert hasattr(view, "_embed")


@_REQUIRE_AGENTDECK
def test_open_requested_wires_to_workspace(qapp, theme) -> None:
    bus = SignalBus()
    opens: list[str] = []
    docks: list[str] = []
    bus.open_file_in_editor.connect(lambda p: opens.append(p))
    bus.dock_requested.connect(lambda d: docks.append(d))
    view = DeckView(theme, bus)
    view._embed.openRequested.emit("/tmp/tool.py")
    assert opens == ["/tmp/tool.py"]
    assert docks == ["workspace"]


def test_deck_view_embeds_widget_without_open_requested_signal(qapp, theme, monkeypatch) -> None:
    """DeckView must guard the optional openRequested signal like RoomView guards openFileRequested."""

    class SignalLessDeckStub(QWidget):
        pass

    monkeypatch.setattr("aether.ui.views.deck._load_deck_widget", lambda: SignalLessDeckStub)
    view = DeckView(theme, SignalBus())
    assert isinstance(view._embed, SignalLessDeckStub)
