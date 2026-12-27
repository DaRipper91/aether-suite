"""The card a view shows when its guest isn't available.

One component for every "not installed / not running" state, so each says the same three things the
same way (design system, "Writing"): what's missing, why it matters here, and the exact command that
fixes it, in a selectable monospace block. An optional action button (Retry) covers states that can
fix themselves. Styled entirely by the QSS (``#placeholderCard`` and friends).
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


class PlaceholderCard(QWidget):
    """A centred card: rune, title, body, command, optional action."""

    action_triggered = Signal()

    def __init__(self, rune: str, title: str, body: str, command: str = "",
                 action: str | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)

        self.card = QFrame(self)
        self.card.setObjectName("placeholderCard")
        self.card.setMaximumWidth(560)
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(12)

        self.rune = QLabel(rune)
        self.rune.setObjectName("placeholderRune")
        self.rune.setAccessibleName("")  # decorative
        layout.addWidget(self.rune)

        self.title = QLabel(title)
        self.title.setObjectName("placeholderTitle")
        self.title.setWordWrap(True)
        self.title.setAccessibleName(title)
        layout.addWidget(self.title)

        self.body = QLabel(body)
        self.body.setObjectName("placeholderBody")
        self.body.setWordWrap(True)
        layout.addWidget(self.body)

        self.command = QLabel(command)
        self.command.setObjectName("placeholderCommand")
        self.command.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.command.setVisible(bool(command))
        layout.addWidget(self.command)

        self.action: QPushButton | None = None
        if action:
            self.action = QPushButton(action)
            self.action.setObjectName("placeholderAction")
            self.action.setCursor(Qt.CursorShape.PointingHandCursor)
            self.action.clicked.connect(self.action_triggered)
            buttons = QHBoxLayout()
            buttons.addStretch(1)
            buttons.addWidget(self.action)
            layout.addLayout(buttons)

        row.addWidget(self.card, 1)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(1)

    def set_text(self, title: str, body: str, command: str = "") -> None:
        self.title.setText(title)
        self.title.setAccessibleName(title)
        self.body.setText(body)
        self.command.setText(command)
        self.command.setVisible(bool(command))
