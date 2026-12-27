"""Room view — hosts Hexmind's chat/team/task-board widget.

The embed seam is one-way: Aether imports ``hexmind.qt.HexmindWidget``; Hexmind never imports
Aether. Hexmind ships it, so this is the live path — ``aether[room]`` pulls ``hexmind[qt]``.

The placeholder card below is still the fallback, and still worth keeping: it is what a checkout
without the ``room`` extra shows, and it is the reason ``_load_hexmind_widget`` catches ImportError
at all. Without the card, a missing optional dependency would take the whole window down at
startup instead of leaving one tab empty.
"""
from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget

from aether.core.bus import SignalBus
from aether.theme.tokens import Theme
from aether.ui.views.placeholder import PlaceholderCard


def _load_hexmind_widget() -> type[QWidget] | None:
    try:
        from hexmind.qt import HexmindWidget
    except ImportError:
        return None
    return HexmindWidget


class RoomView(QWidget):
    def __init__(self, theme: Theme, bus: SignalBus) -> None:
        super().__init__()
        self._theme = theme
        self._bus = bus
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        widget_cls = _load_hexmind_widget()
        if widget_cls is not None:
            self._embed = widget_cls(self)
            # A path double-clicked in a task title goes to the same bus signal Deck uses, so the
            # Workspace opens it exactly as it opens a deck item. Hexmind's signal is optional —
            # an older hexmind.qt without it still embeds, it just cannot ask.
            wire = getattr(self._embed, "openFileRequested", None)
            if wire is not None:
                wire.connect(self._on_open_requested)
            layout.addWidget(self._embed)
            return

        # This card is the *base install* state: the base aether-suite install pulls no hexmind at
        # all, so this is what a user without the room extra sees. It used to say the widget was "not
        # available yet" and to wait for Hexmind to ship it — which it did, months and three
        # versions ago. A user following that sentence would wait forever.
        self._card = PlaceholderCard(
            "ᚱ",
            "Room — Hexmind is not installed.",
            "Install the room extra to embed Hexmind's team in this tab. "
            "It pulls hexmind[qt], which provides hexmind.qt.HexmindWidget.",
            "pip install 'aether-suite[room]'",
        )
        self._card.title.setAccessibleName("Room placeholder: Hexmind is not installed")
        layout.addWidget(self._card)

    def _on_open_requested(self, path: str) -> None:
        self._bus.open_file_in_editor.emit(path)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        """Close the guest on the way out.

        QWidget.close() does not send a close event to children, so without this the embedded
        Hexmind widget is never told to stop its worker thread and Qt aborts the process at exit
        with "QThread: Destroyed while thread is still running". The shell calls this from its own
        shutdown(); the widget also stops on QApplication.aboutToQuit, so there are two paths to a
        clean exit and only one way to fail loudly.
        """
        embed = getattr(self, "_embed", None)
        if embed is not None:
            embed.close()
        super().closeEvent(event)
