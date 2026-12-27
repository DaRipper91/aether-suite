"""Terminal view — a real VT100 screen emulator backed by pyte.

Replaces Aether-legacy's ANSI-stripping ``TerminalWidget``. Feeding the PTY output through
pyte keeps cursor movement, erases and colours, so full-screen CLIs (claude, codex, agy,
hexmind) render correctly instead of as a flat text dump.
"""
from __future__ import annotations

import time

import pyte
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFontMetrics, QKeyEvent, QPainter
from PySide6.QtWidgets import QWidget

from aether.core.bus import SignalBus
from aether.core.pty_worker import PTYWorker
from aether.theme.tokens import Theme

_DEFAULT_FG = "default"
_DEFAULT_BG = "default"

# pyte's colour names -> theme tokens (the ANSI set in aether/theme/tokens.py). pyte names yellow
# "brown", after the old VGA palette.
_ANSI_TOKENS = {
    "black": "ansi_black",
    "red": "ansi_red",
    "green": "ansi_green",
    "brown": "ansi_yellow",
    "blue": "ansi_blue",
    "magenta": "ansi_magenta",
    "cyan": "ansi_cyan",
    "white": "ansi_white",
    "brightblack": "ansi_bright_black",
    "brightred": "ansi_bright_red",
    "brightgreen": "ansi_bright_green",
    "brightbrown": "ansi_bright_yellow",
    "brightblue": "ansi_bright_blue",
    "brightmagenta": "ansi_bright_magenta",
    "brightcyan": "ansi_bright_cyan",
    "brightwhite": "ansi_bright_white",
}
_HEX = set("0123456789abcdefABCDEF")


SETTLE_S = 0.5


class TerminalWidget(QWidget):
    def __init__(self, theme: Theme, bus: SignalBus, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._bus = bus
        self._cols = 80
        self._rows = 24
        self._entered_at = float("-inf")  # when Enter was last pressed
        self._line_dirty = False   # typed since the last Enter, so the line may not be empty
        self._screen = pyte.Screen(self._cols, self._rows)
        self._stream = pyte.Stream(self._screen)
        self._worker = PTYWorker(parent=self)
        self._worker.data_ready.connect(self._on_data)
        self._worker.exited.connect(self._on_finished)

        # The stylesheet's mono rule for #terminalDisplay keeps the app-wide sans rule off this
        # widget; without the name, cells laid out by the width of "M" hold proportional glyphs.
        self.setObjectName("terminalDisplay")
        self.setFont(theme.font(mono=True))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAutoFillBackground(False)  # the pane's glass is the ground
        self.destroyed.connect(self._stop_worker)
        self._worker.start()

    def _stop_worker(self, _obj=None) -> None:
        self._worker.stop()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._stop_worker()
        super().closeEvent(event)

    def idle(self) -> bool:
        """True when the shell runs nothing and its input line is empty, so text sent to it cannot
        land in another program or join a half-typed command. Unsure counts as busy."""
        pid = self._worker.pid
        if self._line_dirty or pid is None or time.monotonic() - self._entered_at < SETTLE_S:
            return False
        try:
            with open(f"/proc/{pid}/task/{pid}/children", encoding="ascii") as fh:
                return not fh.read().strip()
        except OSError:
            return False

    @property
    def worker(self) -> PTYWorker:
        return self._worker

    def _on_data(self, text: str) -> None:
        self._stream.feed(text)
        self.update()

    def _on_finished(self) -> None:
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt override)
        painter = QPainter(self)
        painter.setFont(self.font())
        fm = QFontMetrics(self.font())
        cw = fm.horizontalAdvance("M")
        ch = fm.lineSpacing()
        fg_default = self._theme.qcolor("fg_primary")

        for y in range(self._rows):
            row = self._screen.buffer.get(y, {})
            for x in range(self._cols):
                char = row.get(x)
                if char is None:
                    continue
                bg = self._resolve(char.bg, self._theme.qcolor("bg_primary"))
                if char.bg != _DEFAULT_BG:
                    painter.fillRect(x * cw, y * ch, cw, ch, bg)
                fg = self._resolve(char.fg, fg_default) if not char.reverse else bg
                if char.reverse:
                    fg = self._resolve(char.bg, self._theme.qcolor("bg_primary"))
                painter.setPen(fg)
                painter.drawText(x * cw, y * ch + fm.ascent(), char.data)

    def _resolve(self, name: str, fallback: QColor) -> QColor:
        """A pyte colour as a QColor: one of the 16 names (themed), a 256/true colour that pyte
        gives as six hex digits (the program's own choice, passed through), or the fallback."""
        if name == _DEFAULT_FG:
            return fallback
        token = _ANSI_TOKENS.get(name)
        if token is not None:
            return self._theme.qcolor(token)
        if len(name) == 6 and set(name) <= _HEX:
            return QColor("#" + name)
        return fallback

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 (Qt override)
        text = event.text()
        mods = event.modifiers()
        key = event.key()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        if ctrl and not shift and Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
            # Ctrl+A..Z are the control characters 1..26: Ctrl+C interrupts, Ctrl+D ends input,
            # Ctrl+L clears, Ctrl+R searches history. (Ctrl+Shift+letter stays free for copy/paste.)
            self._worker.write(chr(key - Qt.Key.Key_A.value + 1))
            if key in (Qt.Key.Key_C, Qt.Key.Key_D, Qt.Key.Key_U):
                self._line_dirty = False      # these leave the line empty
            elif key != Qt.Key.Key_L:          # Ctrl+L redraws; others may recall or paste text
                self._line_dirty = True
            return
        if text and text.isprintable():
            self._worker.write(text)
            self._line_dirty = True
            return
        seq = {
            Qt.Key.Key_Return: "\r",
            Qt.Key.Key_Enter: "\r",
            Qt.Key.Key_Backspace: "\x7f",
            Qt.Key.Key_Tab: "\t",
            Qt.Key.Key_Up: "\x1b[A",
            Qt.Key.Key_Down: "\x1b[B",
            Qt.Key.Key_Right: "\x1b[C",
            Qt.Key.Key_Left: "\x1b[D",
            Qt.Key.Key_Escape: "\x1b",
            Qt.Key.Key_Backtab: "\x1b[Z",
            Qt.Key.Key_Home: "\x1b[H",
            Qt.Key.Key_End: "\x1b[F",
            Qt.Key.Key_Delete: "\x1b[3~",
            Qt.Key.Key_Insert: "\x1b[2~",
            Qt.Key.Key_PageUp: "\x1b[5~",
            Qt.Key.Key_PageDown: "\x1b[6~",
        }.get(key)
        if seq is not None:
            self._worker.write(seq)
            self._line_dirty = seq != "\r"      # Tab and the arrows can fill the line too
            if seq == "\r":
                self._entered_at = time.monotonic()   # the command may not have started yet
        super().keyPressEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt override)
        fm = QFontMetrics(self.font())
        cols = max(1, self.width() // fm.horizontalAdvance("M"))
        rows = max(1, self.height() // fm.lineSpacing())
        if (cols, rows) != (self._cols, self._rows):
            self._cols, self._rows = cols, rows
            self._screen.resize(rows, cols)
            self._worker.resize(rows, cols)
        super().resizeEvent(event)
