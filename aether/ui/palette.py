"""Command palette: Ctrl+P, type, Enter.

One box that reaches everything the window can do: switch view, open Settings, start the tour or
jump to a section of it, and open a file from the workspace folder by name. It is a child of the
main window and paints only from ``Theme`` tokens. Matching is by words: every word typed must
appear in the entry, in any order.

Ctrl+P rather than Ctrl+K on purpose: Hexmind's Room owns Ctrl+K inside the same window, and two
window-level shortcuts on one key cancel each other out.
"""
from __future__ import annotations

import os
import time
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QVBoxLayout, QWidget

from aether.theme.tokens import Theme
from aether.ui.workspace.tree import IGNORED_DIRS

MAX_ROWS = 10
MAX_FILES = 4000
SCAN_SECONDS = 0.4
CARD_W = 560


@dataclass(frozen=True)
class Command:
    label: str
    hint: str
    run: Callable[[], None]


def scan_files(root: str, limit: int = MAX_FILES, seconds: float = SCAN_SECONDS) -> list[str]:
    """Files under ``root`` (relative paths), skipping hidden and noise folders, bounded in count and time."""
    out: list[str] = []
    if not os.path.isdir(root):
        return out
    deadline = time.monotonic() + seconds
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in IGNORED_DIRS and not d.startswith("."))
        for name in sorted(files):
            if not name.startswith("."):
                out.append(os.path.relpath(os.path.join(base, name), root))
        if len(out) >= limit or time.monotonic() > deadline:
            break
    return out[:limit]


def match(commands: list[Command], query: str, limit: int = MAX_ROWS) -> list[Command]:
    """Commands whose label contains every word of ``query``, best first (prefix, then earliest)."""
    words = query.lower().split()
    if not words:
        return commands[:limit]
    scored = []
    for c in commands:
        low = c.label.lower()
        if all(w in low for w in words):
            scored.append((0 if low.startswith(words[0]) else 1, low.index(words[0]), len(low), c))
    scored.sort(key=lambda t: t[:3])
    return [t[3] for t in scored[:limit]]


class CommandPalette(QWidget):
    """The overlay. ``commands`` is a fixed list; ``files`` returns workspace-relative paths when asked."""

    def __init__(self, window: QMainWindow, theme: Theme, commands: list[Command],
                 files: Callable[[], list[str]], open_file: Callable[[str], None]) -> None:
        super().__init__(window)
        self._window, self._theme = window, theme
        self._commands = commands
        self._files = files
        self._open_file = open_file
        self._file_cache: list[str] | None = None
        self._shown: list[Command] = []
        self.setObjectName("commandPalette")
        self.setAccessibleName("Command palette")
        self.hide()

        card = QWidget(self)
        card.setObjectName("paletteCard")
        self._card = card
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        self._edit = QLineEdit()
        self._edit.setPlaceholderText("Type a command or a file name…   ↑ ↓ choose · Enter run · Esc close")
        self._edit.setAccessibleName("Command palette input")
        self._list = QListWidget()
        self._list.setAccessibleName("Command palette results")
        self._list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._list.itemActivated.connect(lambda _i: self.run_current())
        self._list.itemClicked.connect(lambda _i: self.run_current())
        self._empty = QLabel("No match")
        self._empty.setStyleSheet("background: transparent;")
        lay.addWidget(self._edit)
        lay.addWidget(self._list)
        lay.addWidget(self._empty)
        self._edit.textChanged.connect(self._refresh)
        self._edit.installEventFilter(self)
        window.installEventFilter(self)

    # --- open / close ------------------------------------------------------------------------
    def is_open(self) -> bool:
        return self.isVisible()

    def toggle(self) -> None:
        self.close_palette() if self.isVisible() else self.open_palette()

    def open_palette(self) -> None:
        self._file_cache = None  # rescan on every open: the folder may have changed
        self.setGeometry(self._window.rect())
        self._edit.clear()
        self._refresh()
        self.show()
        self.raise_()
        self._place()
        self._edit.setFocus()

    def close_palette(self) -> None:
        if self.isVisible():
            self.hide()
            self._window.setFocus()

    def _place(self) -> None:
        w = min(CARD_W, self.width() - 40)
        rows = max(1, min(self._list.count(), MAX_ROWS))
        h = 12 + self._edit.sizeHint().height() + 8 + rows * 30 + 24 + 12
        self._card.setGeometry(QRect((self.width() - w) // 2, max(40, self.height() // 6), w, h))
        self.update()

    # --- results -----------------------------------------------------------------------------
    def _all_entries(self, query: str) -> list[Command]:
        entries = list(self._commands)
        if len(query.strip()) >= 2:  # files only once there is something to match against
            if self._file_cache is None:
                self._file_cache = self._files()
            entries += [Command(f"Open file: {rel}", "", lambda r=rel: self._open_file(r)) for rel in self._file_cache]
        return entries

    def _refresh(self) -> None:
        query = self._edit.text()
        self._shown = match(self._all_entries(query), query)
        self._list.clear()
        for c in self._shown:
            item = QListWidgetItem(f"{c.label}    {c.hint}".rstrip())
            self._list.addItem(item)
        if self._shown:
            self._list.setCurrentRow(0)
        self._empty.setVisible(not self._shown)
        self._list.setVisible(bool(self._shown))
        self._place()

    @property
    def results(self) -> list[str]:
        return [c.label for c in self._shown]

    def move(self, delta: int) -> None:
        if self._shown:
            self._list.setCurrentRow((self._list.currentRow() + delta) % len(self._shown))

    def run_current(self) -> None:
        row = self._list.currentRow()
        if 0 <= row < len(self._shown):
            command = self._shown[row]
            self.close_palette()
            command.run()

    # --- events ------------------------------------------------------------------------------
    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt's spelling
        if obj is self._window and event.type() == QEvent.Type.Resize and self.isVisible():
            self.setGeometry(self._window.rect())
            self._place()
        elif obj is self._edit and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Tab):
                self.move(1)
                return True
            if key in (Qt.Key.Key_Up, Qt.Key.Key_Backtab):
                self.move(-1)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.run_current()
                return True
            if key == Qt.Key.Key_Escape:
                self.close_palette()
                return True
        return False

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        if not self._card.geometry().contains(event.position().toPoint()):
            self.close_palette()
        event.accept()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's spelling
        t = self._theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        scrim = QColor(t.qcolor("bg_primary"))
        scrim.setAlpha(150)
        p.fillRect(self.rect(), scrim)
        r = QRectF(self._card.geometry()).adjusted(-1, -1, 1, 1)
        path = QPainterPath()
        path.addRoundedRect(r, 14, 14)
        p.setPen(QPen(t.qcolor("accent_gold"), 1.5))
        p.setBrush(t.qcolor("bg_secondary"))
        p.drawPath(path)
