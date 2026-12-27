"""The Map's document reviewer page: walk through one document, see where its text also lives, and
what points at it. Read-only, no AI: every note comes from the file itself or an index."""
from __future__ import annotations

import html
import os

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from aether.mapview.reviewdata import Review, read_by_agents
from aether.refs.common import HOME, redact
from aether.theme.tokens import Theme
from aether.ui.motion import Motion
from aether.ui.tour import TourOverlay
from aether.ui.tour.anchors import Anchors
from aether.ui.tour.steps import Step

PER_STEP = 6             # notes of one kind shown in a walk-through bubble
FAMILY_ROWS = 80


def _short(path: str) -> str:
    return "~" + path[len(str(HOME)):] if path.startswith(str(HOME) + os.sep) else path


def sections(review: Review) -> list[tuple[str, int, int]]:
    """(title, first line, last line) of each step: one per heading, or the whole file."""
    last = max(len(review.text.splitlines()), 1)
    outline = review.walk.outline
    if not outline:
        return [("Whole document", 1, last)]
    out = [("Before the first heading", 1, outline[0].line - 1)] if outline[0].line > 1 else []
    for here, after in zip(outline, [*outline[1:], None], strict=True):
        out.append((here.title, here.line, after.line - 1 if after else last))
    return out


def notes_for(review: Review, first: int, last: int) -> str:
    """What this stretch tells a reader to do, what it names that is missing, and its leftovers."""
    w = review.walk
    body = "\n".join(review.text.splitlines()[first - 1:last])
    out = []
    for kind, title in (("never", "Never"), ("read-first", "Read first"), ("read", "Read"), ("do", "Do")):
        hits = [d.text for d in w.directives if d.kind == kind and first <= d.line <= last]
        if hits:
            out.append(f"<b>{title}</b><br>" + "<br>".join(html.escape(t[:140]) for t in hits[:PER_STEP])
                       + (f"<br>and {len(hits) - PER_STEP} more" if len(hits) > PER_STEP else ""))
    bad = [r for r in w.references if r.state not in ("ok", "not fetched") and r.text in body]
    if bad:
        out.append("<b>Named but not found</b><br>" + "<br>".join(
            f"{html.escape(r.text)}: {r.state}" for r in bad[:PER_STEP]))
    left = [x for x in w.leftovers if x.startswith("line ") and first <= int(x.split(":")[0][5:]) <= last]
    if left:
        out.append("<b>Leftovers</b><br>" + "<br>".join(html.escape(redact(x)) for x in left[:PER_STEP]))
    quiet = "Nothing here tells a reader to do or avoid anything, and nothing it names is missing."
    return "<br><br>".join(out) or quiet


class _SectionAnchors(Anchors):
    """Spotlights lines of the preview; "lines:12:30"."""

    def __init__(self, window, preview: QPlainTextEdit) -> None:
        super().__init__(window)
        self._preview = preview

    def resolve(self, anchor: str | None) -> QRect | None:
        _kind, first, last = (anchor or "lines:1:1").split(":")
        view = self._preview
        document = view.document()
        start = QTextCursor(document.findBlockByNumber(int(first) - 1))
        view.verticalScrollBar().setValue(start.blockNumber())
        end = QTextCursor(document.findBlockByNumber(min(int(last), document.blockCount()) - 1))
        top = view.cursorRect(start).top()
        bottom = min(view.cursorRect(end).bottom(), view.viewport().height())
        if bottom <= top:
            bottom = view.viewport().height()
        at = view.viewport().mapTo(self._w, QPoint(0, top))
        return QRect(at.x(), at.y(), view.viewport().width(), max(bottom - top, 1))


class ReviewWidget(QWidget):
    selected = Signal(str)       # another document, or a referrer

    def __init__(self, theme: Theme, motion: Motion, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme, self._motion = theme, motion
        self.review: Review | None = None
        self.tour: TourOverlay | None = None
        self.title = QLabel("Select a text file on the Map, then tick Review.")
        self.title.setAccessibleName("Reviewed document")
        self.walk_button = QPushButton("Walk through")
        self.walk_button.setEnabled(False)
        self.walk_button.clicked.connect(self.start_walk)
        head = QHBoxLayout()
        head.addWidget(self.title, 1)
        head.addWidget(self.walk_button)
        self.notes = self._tree("Notes", ["Note", "Detail"])
        self.elsewhere = self._tree("Elsewhere", ["Where", "How alike"])
        self.used = self._tree("Who points here", ["File", "Line"])
        self.tabs = QTabWidget()
        self.tabs.setAccessibleName("Review answers")
        for widget, label in ((self.notes, "Walk-through"), (self.elsewhere, "Elsewhere"),
                              (self.used, "Who points here")):
            self.tabs.addTab(widget, label)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName("Document preview")
        self.preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.tabs)
        split.addWidget(self.preview)
        split.setSizes([300, 200])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(head)
        layout.addWidget(split, 1)

    def _tree(self, name: str, headers: list[str]) -> QTreeWidget:
        tree = QTreeWidget()
        tree.setAccessibleName(name)
        tree.setHeaderLabels(headers)
        tree.setColumnWidth(0, 420)
        tree.itemActivated.connect(self._pick)
        tree.itemClicked.connect(self._pick)
        return tree

    def _pick(self, item: QTreeWidgetItem, _column: int = 0) -> None:
        if path := item.data(0, Qt.ItemDataRole.UserRole):
            self.selected.emit(path)

    def waiting(self, path: str) -> None:
        self.clear()
        self.title.setText(f"Reading {os.path.basename(path)}…")

    def clear(self) -> None:
        self.close_walk()
        self.review = None
        self.walk_button.setEnabled(False)
        self.title.setText("Select a text file on the Map, then tick Review.")
        for tree in (self.notes, self.elsewhere, self.used):
            tree.clear()
        self.preview.clear()

    def show_review(self, review: Review) -> None:
        self.clear()
        self.review = review
        w = review.walk
        if w.refused:
            self.title.setText(f"{os.path.basename(w.path)}: {w.refused}")
            return
        self.title.setText(f"{os.path.basename(w.path)} · {w.type} · about {w.approx_tokens:,} tokens")
        self.preview.setPlainText(redact(review.text))
        self.walk_button.setEnabled(True)
        self._fill_notes(review)
        self._fill_elsewhere(review)
        self._fill_used(review)

    def _group(self, tree: QTreeWidget, title: str, rows: list[tuple[str, str]]) -> None:
        if not rows:
            return
        top = QTreeWidgetItem([f"{title} ({len(rows)})"])
        for first, second in rows:
            child = QTreeWidgetItem([first, second])
            child.setToolTip(0, first)
            top.addChild(child)
        tree.addTopLevelItem(top)
        top.setExpanded(True)

    def _fill_notes(self, review: Review) -> None:
        w = review.walk
        self._group(self.notes, "Loaded by", [(tool, how) for tool, how in w.loaded_by.items()])
        self._group(self.notes, "Cut off", [(line, "") for line in w.over_cap])
        self._group(self.notes, "Expected but missing", [(g.part, f"expected by: {g.source}") for g in w.gaps])
        self._group(self.notes, "Named but not found", [(r.text, r.state) for r in w.references
                                                        if r.state not in ("ok", "not fetched")])
        for kind, title in (("never", "Never"), ("read-first", "Read first"), ("read", "Read"), ("do", "Do")):
            self._group(self.notes, title, [(d.text, f"line {d.line}") for d in w.directives if d.kind == kind])
        self._group(self.notes, "Leftovers", [(redact(x), "") for x in w.leftovers])
        self._group(self.notes, "Outline", [("  " * (s.level - 1) + s.title, f"line {s.line} · {s.words} words")
                                            for s in w.outline])

    def _fill_elsewhere(self, review: Review) -> None:
        if review.similar_note:
            self.elsewhere.addTopLevelItem(QTreeWidgetItem([review.similar_note]))
            return
        docs = QTreeWidgetItem([f"Documents sharing text ({len(review.documents)})"])
        for path, n in list(review.documents.items())[:FAMILY_ROWS]:
            child = QTreeWidgetItem([_short(path), f"{n['same']} same · {n['near']} near · "
                                     f"{n['heading-differs']} differ" + (f" · {n['conflict']} may conflict"
                                                                         if n["conflict"] else "")])
            child.setData(0, Qt.ItemDataRole.UserRole, path)
            docs.addChild(child)
        self.elsewhere.addTopLevelItem(docs)
        docs.setExpanded(True)
        for report in review.reports[:FAMILY_ROWS]:           # the family view: one rule, every copy
            n = report.family
            files = len({m.path for m in report.all_matches}) + 1
            summary = f"in {files} files · {n['same']} identical · {n['near']} reworded" + (
                f" · {n['conflict']} may contradict (a guess)" if n["conflict"] else "")
            top = QTreeWidgetItem([f"line {report.part.line}: {redact(' '.join(report.part.text.split()))[:90]}",
                                   summary])
            for m in report.matches:
                word = {"same": "same", "near": f"near {m.score:.0%}", "heading-differs": "same heading, differs"}
                child = QTreeWidgetItem([f"{_short(m.path)}:{m.line}",
                                         word[m.kind] + (" · may contradict" if m.conflict else "")])
                child.setData(0, Qt.ItemDataRole.UserRole, m.path)
                child.setToolTip(0, redact(m.diff or m.their_text))
                if m.diff:
                    child.addChild(QTreeWidgetItem([redact(m.diff)]))
                top.addChild(child)
            self.elsewhere.addTopLevelItem(top)

    def _fill_used(self, review: Review) -> None:
        if review.used_note:
            self.used.addTopLevelItem(QTreeWidgetItem([review.used_note]))
        for folder, hits in review.used.items():
            top = QTreeWidgetItem([_short(folder)])
            for hit in hits:
                name = os.path.basename(hit.src)
                if read_by_agents(hit.src):
                    name += "  (indirect: agents load this file)"
                child = QTreeWidgetItem([name, str(hit.line or "")])
                child.setData(0, Qt.ItemDataRole.UserRole, hit.src)
                child.setToolTip(0, hit.text)
                top.addChild(child)
            self.used.addTopLevelItem(top)
            top.setExpanded(True)

    # --- guided walk-through -----------------------------------------------------------------
    def start_walk(self) -> None:
        if self.review is None or self.review.walk.refused or self.tour is not None:
            return
        name = os.path.basename(self.review.walk.path)
        steps = [Step(f"review-{n}", name, html.escape(title), notes_for(self.review, first, last),
                      anchor=f"lines:{first}:{last}")
                 for n, (title, first, last) in enumerate(sections(self.review))]
        window = self.window()
        self.tour = TourOverlay(window, self._theme, steps, _SectionAnchors(window, self.preview), self._motion)
        self.tour.finished.connect(self._walk_done)

    def _walk_done(self, _completed: bool) -> None:
        self.tour = None

    def close_walk(self) -> None:
        if self.tour is not None:
            self.tour.close_tour(False)
