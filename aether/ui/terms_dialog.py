"""The Terms dialog (F2): what a harness, a session, a model and an agent are, and which is which."""
from __future__ import annotations

import html

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QTextBrowser, QVBoxLayout, QWidget

from aether.terms import TERMS
from aether.theme.tokens import Theme


def render_terms(color) -> str:
    dim, accent = color("fg_secondary"), color("accent_gold")
    out = ["<p>Four things are casually called <i>an agent</i>. Aether keeps them apart:</p>"]
    for t in TERMS:
        out.append(f"<p><b style='color:{accent}'>{html.escape(t.name)}</b><br>{html.escape(t.meaning)}"
                   f"<br><span style='color:{dim}'>e.g. {html.escape(t.examples)}</span>"
                   + (f"<br><span style='color:{dim}'>{html.escape(t.not_this)}</span>" if t.not_this else "")
                   + "</p>")
    return "".join(out)


class TermsDialog(QDialog):
    def __init__(self, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Terms: what things are called")
        self.setObjectName("termsDialog")
        self.resize(640, 640)
        view = QTextBrowser()
        view.setAccessibleName("Terms")
        view.setHtml(render_terms(theme.hex))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout = QVBoxLayout(self)
        layout.addWidget(view, 1)
        layout.addWidget(buttons)
