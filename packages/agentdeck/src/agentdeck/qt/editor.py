"""In-app code editor with line numbers, theme-aware syntax highlighting, and plan-backed persistence.

Ported and enhanced from Aether ui/workspace/editor.py with adherence to Jules' rules:
- Cached QColor objects (no hex parsing inside paint loops)
- Hoisted QPainter states
- Full accessibility support (AccessibleTextRole, AccessibleName)
- Plan-backed atomic file saving with conflict detection
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRect, QRegularExpression, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QKeySequence,
    QPainter,
    QShortcut,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextFormat,
)
from PySide6.QtWidgets import QInputDialog, QPlainTextEdit, QTextEdit, QWidget

from ..plan import Plan
from .themes import THEMES

_KEYWORDS = (
    "and", "as", "assert", "break", "class", "continue", "def", "del", "elif", "else",
    "except", "False", "finally", "for", "from", "global", "if", "import", "in", "is",
    "lambda", "None", "nonlocal", "not", "or", "pass", "raise", "return", "True", "try",
    "while", "with", "yield", "self", "true", "false",
)


class DeckSyntaxHighlighter(QSyntaxHighlighter):
    """Syntax highlighter for Markdown, YAML frontmatter, TOML, and Python/script bodies."""

    def __init__(self, theme_dict: dict[str, str], parent=None) -> None:
        super().__init__(parent)
        self._theme = theme_dict
        self._rules: list[tuple[QRegularExpression, QTextCharFormat]] = []
        self._cached_colors: dict[str, QColor] = {}
        self.update_theme(theme_dict)

    def _color(self, name: str, fallback: str = "#ECE6D6") -> QColor:
        if name not in self._cached_colors:
            raw = self._theme.get(name, fallback)
            self._cached_colors[name] = QColor(raw)
        return self._cached_colors[name]

    def update_theme(self, theme_dict: dict[str, str]) -> None:
        self._theme = theme_dict
        self._cached_colors.clear()
        self._rules = []

        # Color mappings from theme
        fg_keyword = self._color("primary", "#D4AF37")
        fg_string = self._color("secondary", "#C9B98A")
        fg_comment = self._color("placeholder", "#9A9A9A")
        fg_number = self._color("warning", "#F0B429")
        fg_header = self._color("primary", "#D4AF37")
        fg_toml_table = self._color("accent", "#D4AF37")
        fg_yaml_delim = self._color("warning", "#F0B429")

        # Rules
        # Numbers
        self._add_rule(r"\b\d+(\.\d+)?\b", fg_number)
        # Keywords
        for kw in _KEYWORDS:
            self._add_rule(rf"\b{kw}\b", fg_keyword, bold=True)
        # Strings (double and single quoted)
        self._add_rule(r'"[^"\\]*(\\.[^"\\]*)*"', fg_string)
        self._add_rule(r"'[^'\\]*(\\.[^'\\]*)*'", fg_string)
        # Comments (# to end of line)
        self._add_rule(r"#.*$", fg_comment, italic=True)
        # Markdown headings
        self._add_rule(r"^#+.*$", fg_header, bold=True)
        # Markdown bold
        self._add_rule(r"\*\*.*?\*\*", fg_string, bold=True)
        # TOML tables: [table] or [[array_of_tables]]
        self._add_rule(r"^\s*\[\[?[^\]]+\]\]?", fg_toml_table, bold=True)
        # YAML frontmatter delimiters
        self._add_rule(r"^---$", fg_yaml_delim, bold=True)
        # YAML keys: key:
        self._add_rule(r"^\s*[a-zA-Z0-9_-]+(?=\s*:)", fg_keyword)
        # TOML keys: key =
        self._add_rule(r"^\s*[a-zA-Z0-9_-]+(?=\s*=)", fg_keyword)

        self.rehighlight()

    def _add_rule(
        self,
        pattern: str,
        color: QColor,
        bold: bool = False,
        italic: bool = False,
    ) -> None:
        fmt = QTextCharFormat()
        fmt.setForeground(color)
        if bold:
            fmt.setFontWeight(QFont.Weight.Bold)
        if italic:
            fmt.setFontItalic(True)
        self._rules.append((QRegularExpression(pattern), fmt))

    def highlightBlock(self, text: str) -> None:  # noqa: N802
        for regex, fmt in self._rules:
            it = regex.globalMatch(text)
            while it.hasNext():
                match = it.next()
                self.setFormat(match.capturedStart(), match.capturedLength(), fmt)


class LineNumberArea(QWidget):
    """Left margin displaying line numbers for CodeEditor."""

    def __init__(self, editor: CodeEditor) -> None:
        super().__init__(editor)
        self._editor = editor

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(self._editor.line_number_area_width(), 0)

    def paintEvent(self, event) -> None:  # noqa: N802
        self._editor.line_number_area_paint_event(event)


class CodeEditor(QPlainTextEdit):
    """QPlainTextEdit with cached line numbers, syntax highlighting, and plan-based persistence."""

    dirty_changed = Signal(bool)

    def __init__(self, theme_name: str = "workshop-gray", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("deckCodeEditor")
        self.setAccessibleName("Code Editor")
        self.setPlaceholderText("Edit file content…")

        mono = QFont("monospace")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPointSize(10)
        self.setFont(mono)

        self._theme_name = theme_name
        self._theme_dict = THEMES.get(theme_name, THEMES["workshop-gray"])
        self._cached_bg_primary = QColor(self._theme_dict.get("background", "#1F1F1F"))
        self._cached_bg_current_line = QColor(self._theme_dict.get("surface", "#262626"))
        self._cached_fg_muted = QColor(self._theme_dict.get("placeholder", "#9A9A9A"))

        self._file_path: Path | None = None
        self._orig_content: str = ""
        self._dirty: bool = False
        self._ignore_changes: bool = False

        self._highlighter = DeckSyntaxHighlighter(self._theme_dict, self.document())
        self._line_area = LineNumberArea(self)

        self.blockCountChanged.connect(self._update_line_area_width)
        self.updateRequest.connect(self._update_line_area)
        self.cursorPositionChanged.connect(self._highlight_current_line)
        self.document().contentsChanged.connect(self._on_contents_changed)

        self._update_line_area_width(0)
        self._highlight_current_line()

        # Keyboard aids
        self._find_shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        self._find_shortcut.activated.connect(self._prompt_find)
        self._goto_shortcut = QShortcut(QKeySequence("Ctrl+G"), self)
        self._goto_shortcut.activated.connect(self._prompt_goto_line)

    @property
    def file_path(self) -> Path | None:
        return self._file_path

    @property
    def is_dirty(self) -> bool:
        return self._dirty

    def set_theme(self, theme_name: str) -> None:
        self._theme_name = theme_name
        self._theme_dict = THEMES.get(theme_name, THEMES["workshop-gray"])
        self._cached_bg_primary = QColor(self._theme_dict.get("background", "#1F1F1F"))
        self._cached_bg_current_line = QColor(self._theme_dict.get("surface", "#262626"))
        self._cached_fg_muted = QColor(self._theme_dict.get("placeholder", "#9A9A9A"))
        self._highlighter.update_theme(self._theme_dict)
        self._line_area.update()
        self._highlight_current_line()

    def load_file(self, path: Path | str, content: str | None = None) -> bool:
        """Load file from disk (or supplied content) into editor."""
        p = Path(path).resolve()
        try:
            raw = content if content is not None else p.read_text(encoding="utf-8")
        except OSError:
            return False

        self._ignore_changes = True
        try:
            self.setPlainText(raw)
        finally:
            self._ignore_changes = False

        self._file_path = p
        self._orig_content = raw
        self._set_dirty(False)
        return True

    def save_plan(self) -> tuple[Plan, str]:
        """Generate a Plan to atomically save buffer content to disk."""
        if not self._file_path:
            raise ValueError("No file path set for editor save")
        new_content = self.toPlainText()
        p = Plan(summary=f"save edits to {self._file_path.name}")
        p.replace(self._file_path, self._orig_content, new_content)
        return p, new_content

    def mark_saved(self, saved_content: str | None = None) -> None:
        """Mark editor clean after successful plan apply."""
        self._orig_content = saved_content if saved_content is not None else self.toPlainText()
        self._set_dirty(False)

    def revert(self) -> None:
        """Discard uncommitted edits and revert buffer to disk state."""
        self._ignore_changes = True
        try:
            self.setPlainText(self._orig_content)
        finally:
            self._ignore_changes = False
        self._set_dirty(False)

    def _set_dirty(self, dirty: bool) -> None:
        if self._dirty != dirty:
            self._dirty = dirty
            self.dirty_changed.emit(dirty)

    def _on_contents_changed(self) -> None:
        if self._ignore_changes:
            return
        is_modified = self.toPlainText() != self._orig_content
        self._set_dirty(is_modified)

    def _prompt_find(self) -> None:
        text, ok = QInputDialog.getText(self, "Find", "Search for:")
        if ok and text:
            found = self.find(text)
            if not found:
                # wrap around
                cursor = self.textCursor()
                cursor.movePosition(cursor.MoveOperation.Start)
                self.setTextCursor(cursor)
                self.find(text)

    def _prompt_goto_line(self) -> None:
        line, ok = QInputDialog.getInt(self, "Go to line", "Line number:", 1, 1, max(1, self.blockCount()))
        if ok:
            block = self.document().findBlockByLineNumber(line - 1)
            cursor = self.textCursor()
            cursor.setPosition(block.position())
            self.setTextCursor(cursor)
            self.centerCursor()

    def line_number_area_width(self) -> int:
        digits = 1
        max_num = max(1, self.blockCount())
        while max_num >= 10:
            max_num /= 10
            digits += 1
        return 18 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_line_area_width(self, _: int) -> None:
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)

    def _update_line_area(self, rect: QRect, dy: int) -> None:
        if dy:
            self._line_area.scroll(0, dy)
        else:
            self._line_area.update(0, rect.y(), self._line_area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_line_area_width(0)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        cr = self.contentsRect()
        self._line_area.setGeometry(QRect(cr.left(), cr.top(), self.line_number_area_width(), cr.height()))

    def _highlight_current_line(self) -> None:
        extra = []
        if not self.isReadOnly():
            sel = QTextEdit.ExtraSelection()
            sel.format.setBackground(self._cached_bg_current_line)
            sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
            sel.cursor = self.textCursor()
            sel.cursor.clearSelection()
            extra.append(sel)
        self.setExtraSelections(extra)

    def line_number_area_paint_event(self, event) -> None:  # noqa: N802
        painter = QPainter(self._line_area)
        painter.fillRect(event.rect(), self._cached_bg_primary)
        painter.setPen(self._cached_fg_muted)

        block = self.firstVisibleBlock()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        line_height = self.fontMetrics().height()

        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                number = str(block.blockNumber() + 1)
                painter.drawText(
                    0,
                    top,
                    self._line_area.width() - 5,
                    line_height,
                    Qt.AlignmentFlag.AlignRight,
                    number,
                )
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
