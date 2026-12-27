"""Code editor — a QPlainTextEdit with line numbers and theme-driven highlighting.

Ported from Aether-legacy ``aether/ui/editor/code_editor.py`` per ``docs/PLAN.md`` keeper 1.
Fixes: the fake ``aether_core.py`` starter file is gone, ``save`` refuses a relative path in the
the CWD, the Ctrl+Enter "run in shell" binding is removed, and every colour comes from the
theme instead of hardcoded hex.
"""
from __future__ import annotations

import os

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QKeySequence, QPainter, QShortcut, QTextFormat
from PySide6.QtWidgets import QPlainTextEdit, QTextEdit, QWidget

from aether.core.bus import SignalBus
from aether.theme.tokens import Theme
from aether.ui.editor.highlighter import AetherHighlighter


class LineNumberArea(QWidget):
    def __init__(self, editor: CodeEditor) -> None:
        super().__init__(editor)
        self._editor = editor  # type: ignore[assignment]

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt override)
        return QSize(self._editor.line_number_area_width(), 0)

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt override)
        self._editor.line_number_area_paint_event(event)


class CodeEditor(QPlainTextEdit):
    dirty_changed = Signal(bool)

    def __init__(self, theme: Theme, bus: SignalBus, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._bus = bus
        self._file_path: str | None = None
        self._dirty = False
        self.setObjectName("codeEditor")
        self.setPlaceholderText("Write your code here...")
        self.setAccessibleName("Code Editor")
        self.setFont(theme.font(mono=True))

        self._highlighter = AetherHighlighter(theme, self.document())
        self._line_area = LineNumberArea(self)

        self.blockCountChanged.connect(self._update_line_area_width)
        self.updateRequest.connect(self._update_line_area)
        self.cursorPositionChanged.connect(self._highlight_current_line)
        self.document().contentsChanged.connect(self._on_contents_changed)

        self._update_line_area_width(0)
        self._highlight_current_line()

        # Ctrl+S saves this buffer. Scoped to the editor, so it never fires from the terminal or a guest.
        self._save_shortcut = QShortcut(QKeySequence.StandardKey.Save, self)
        self._save_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self._save_shortcut.activated.connect(self.save_with_feedback)

    @property
    def file_path(self) -> str | None:
        return self._file_path

    @property
    def is_dirty(self) -> bool:
        return self._dirty

    def open_file(self, path: str) -> bool:
        """Load an absolute path into the editor. Returns False on read failure."""
        path = os.path.abspath(path)
        try:
            with open(path, encoding="utf-8") as f:
                content = f.read()
        except OSError:
            return False
        self.setPlainText(content)
        self._file_path = path
        self._set_dirty(False)
        return True

    def goto_line(self, line: int) -> None:
        block = self.document().findBlockByNumber(max(line - 1, 0))
        if block.isValid():
            cursor = self.textCursor()
            cursor.setPosition(block.position())
            self.setTextCursor(cursor)
            self.centerCursor()

    def save(self) -> bool:
        """Write the buffer to ``file_path``. Refuses a relative path or no path at all."""
        if not self._file_path or not os.path.isabs(self._file_path):
            return False
        try:
            with open(self._file_path, "w", encoding="utf-8") as f:
                f.write(self.toPlainText())
        except OSError:
            return False
        self._set_dirty(False)
        return True

    def save_with_feedback(self) -> bool:
        """Save, then say so: a success toast, or an error toast when the write fails."""
        name = os.path.basename(self._file_path or "") or "buffer"
        if not self._file_path:
            self._bus.show_toast.emit("Nothing to save: this buffer has no file", "error")
            return False
        if not self._dirty:
            self._bus.show_toast.emit(f"{name} has no unsaved changes", "info")
            return True
        if self.save():
            self._bus.show_toast.emit(f"Saved {name}", "success")
            return True
        self._bus.show_toast.emit(f"Could not save {self._file_path}", "error")
        return False

    def discard(self) -> None:
        """Drop unsaved changes without writing them to disk."""
        self._set_dirty(False)

    def _set_dirty(self, dirty: bool) -> None:
        if dirty == self._dirty:
            return
        self._dirty = dirty
        self.dirty_changed.emit(dirty)
        if self._file_path:
            self._bus.file_status_changed.emit(self._file_path, dirty)

    def _on_contents_changed(self) -> None:
        self._set_dirty(True)

    def _line_color(self):
        return self._theme.qcolor("bg_secondary")

    def _fg_muted_color(self):
        return self._theme.qcolor("fg_muted")

    def line_number_area_width(self) -> int:
        digits = 1
        max_num = max(1, self.blockCount())
        while max_num >= 10:
            max_num /= 10
            digits += 1
        return 15 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_line_area_width(self, _: int) -> None:
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)

    def _update_line_area(self, rect, dy) -> None:
        if dy:
            self._line_area.scroll(0, dy)
        else:
            self._line_area.update(0, rect.y(), self._line_area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_line_area_width(0)

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt override)
        super().resizeEvent(event)
        cr = self.contentsRect()
        self._line_area.setGeometry(QRect(cr.left(), cr.top(), self.line_number_area_width(), cr.height()))

    def _highlight_current_line(self) -> None:
        extra = []
        if not self.isReadOnly():
            sel = QTextEdit.ExtraSelection()
            sel.format.setBackground(self._line_color())
            sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
            sel.cursor = self.textCursor()
            sel.cursor.clearSelection()
            extra.append(sel)
        self.setExtraSelections(extra)

    def line_number_area_paint_event(self, event) -> None:  # noqa: N802 (Qt override)
        painter = QPainter(self._line_area)
        painter.setPen(self._fg_muted_color())

        block = self.firstVisibleBlock()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                number = str(block.blockNumber() + 1)
                painter.drawText(0, top, self._line_area.width() - 5,
                                 self.fontMetrics().height(), Qt.AlignmentFlag.AlignRight, number)
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
