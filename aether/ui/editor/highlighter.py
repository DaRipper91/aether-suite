"""Python/Markdown syntax highlighter using theme tokens.

Ported from Aether-legacy ``aether/ui/editor/highlighter.py``. The legacy highlighter hardcoded
six hex colours; this one reads every colour from the theme so a palette switch restyles the
editor too.
"""
from __future__ import annotations

from PySide6.QtCore import QRegularExpression
from PySide6.QtGui import QFont, QSyntaxHighlighter, QTextCharFormat

from aether.theme.tokens import Theme

_KEYWORDS = (
    "and", "as", "assert", "break", "class", "continue", "def", "del", "elif", "else",
    "except", "False", "finally", "for", "from", "global", "if", "import", "in", "is",
    "lambda", "None", "nonlocal", "not", "or", "pass", "raise", "return", "True", "try",
    "while", "with", "yield", "self",
)


class AetherHighlighter(QSyntaxHighlighter):
    def __init__(self, theme: Theme, parent=None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._rules: list[tuple[QRegularExpression, QTextCharFormat]] = []
        self.refresh()

    def refresh(self) -> None:
        """Rebuild the rules from the current theme tokens."""
        self._rules = []
        self._add(QRegularExpression(r"\b\d+\b"), "syntax_number")
        for word in _KEYWORDS:
            self._add(QRegularExpression(rf"\b{word}\b"), "syntax_keyword", bold=True)
        self._add(QRegularExpression(r"\".*\""), "syntax_string")
        self._add(QRegularExpression(r"\'.*\'"), "syntax_string")
        self._add(QRegularExpression(r"#.*"), "syntax_comment", italic=True)
        self._add(QRegularExpression(r"\bdef\s+(\w+)"), "syntax_function")
        self._add(QRegularExpression(r"\bclass\s+(\w+)"), "syntax_class")
        self._add(QRegularExpression(r"^#+.*"), "md_header", bold=True)
        self._add(QRegularExpression(r"\*\*.*\*\*"), "md_bold", bold=True)
        self._add(QRegularExpression(r"\[.*\]\(.*\)"), "syntax_function")

    def _add(self, pattern: QRegularExpression, token: str, bold: bool = False, italic: bool = False) -> None:
        fmt = QTextCharFormat()
        fmt.setForeground(self._theme.qcolor(token))
        if bold:
            fmt.setFontWeight(QFont.Weight.Bold)
        if italic:
            fmt.setFontItalic(True)
        self._rules.append((pattern, fmt))

    def highlightBlock(self, text: str) -> None:  # noqa: N802 (Qt override)
        for pattern, fmt in self._rules:
            it = pattern.globalMatch(text)
            while it.hasNext():
                match = it.next()
                self.setFormat(match.capturedStart(), match.capturedLength(), fmt)
