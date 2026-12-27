"""Deck view — embeds agentdeck's ``DeckWidget`` when it is installed.

The embed seam is one-way: Aether imports ``agentdeck.qt.DeckWidget``; agentdeck never
imports Aether. When agentdeck is not installed the view shows a "not installed" card instead,
so Aether stays a host that works with or without its guests.
"""
from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget

from aether.core.bus import SignalBus
from aether.theme.tokens import Theme
from aether.ui.views.placeholder import PlaceholderCard


def _load_deck_widget() -> type[QWidget] | None:
    try:
        from agentdeck.qt import DeckWidget
    except ImportError:
        return None
    return DeckWidget


class DeckView(QWidget):
    def __init__(self, theme: Theme, bus: SignalBus) -> None:
        super().__init__()
        self._theme = theme
        self._bus = bus
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        widget_cls = _load_deck_widget()
        if widget_cls is not None:
            self._embed = widget_cls(self)
            wire = getattr(self._embed, "openRequested", None)
            if wire is not None:
                wire.connect(self._on_open_requested)
            layout.addWidget(self._embed)
            return

        self._card = PlaceholderCard(
            "ᛞ",
            "Deck — agentdeck is not installed.",
            "Install it to browse your skills, subagents, MCP tools and commands in this tab.",
            "uv tool install 'agentdeck[qt]'",
        )
        layout.addWidget(self._card)

    def _on_open_requested(self, path: str) -> None:
        self._bus.open_file_in_editor.emit(path)
        self._bus.dock_requested.emit("workspace")
