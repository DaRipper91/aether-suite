"""The Map's diagram: columns of files, arrows from each to what it points at. Read-only."""
from __future__ import annotations

import os

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from aether.mapview.graph import Graph
from aether.theme.tokens import GEOMETRY, Theme

# Line style carries the kind as well as colour does.
KINDS = {"symlink": ("accent_lime", Qt.PenStyle.SolidLine), "path": ("accent_cyan", Qt.PenStyle.DashLine),
         "editable": ("accent_amber", Qt.PenStyle.DashDotLine), "import": ("fg_secondary", Qt.PenStyle.DotLine)}


class DiagramWidget(QWidget):
    """The selection is on the right; each column further left is one more step away."""

    selected = Signal(str)       # path

    def __init__(self, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self.graph = Graph()
        self._boxes: dict[str, QRectF] = {}
        self._current = ""
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Diagram")
        self.setMinimumSize(240, 160)

    def show_graph(self, graph: Graph) -> None:
        self.graph = graph
        self._current = graph.levels[0][0] if graph.levels else ""
        self._layout()
        self.update()

    def boxes(self) -> dict[str, QRectF]:
        return self._boxes

    def _layout(self) -> None:
        self._boxes = {}
        columns = len(self.graph.levels)
        if not columns:
            return
        width = self.width() / columns
        for depth, level in enumerate(self.graph.levels):
            height = self.height() / max(len(level), 1)
            left = self.width() - (depth + 1) * width
            for row, path in enumerate(level):
                box = min(height - 6, 34)
                self._boxes[path] = QRectF(left + 8, row * height + (height - box) / 2,
                                           max(min(width - 40, 280), 20), max(box, 4))

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._layout()
        super().resizeEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's spelling
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(self._theme.font())
        for src, dst, kind in self.graph.edges:
            a, b = self._boxes.get(src), self._boxes.get(dst)
            if a is None or b is None or a.right() >= b.left():
                continue        # only arrows that step toward the selection; same-column ones tangle
            token, style = KINDS.get(kind, KINDS["import"])
            p.setPen(QPen(self._theme.qcolor(token), 1.5, style))
            p.setBrush(Qt.BrushStyle.NoBrush)
            start, end = QPointF(a.right(), a.center().y()), QPointF(b.left(), b.center().y())
            bend = (end.x() - start.x()) / 2
            path = QPainterPath(start)
            path.cubicTo(start + QPointF(bend, 0), end - QPointF(bend, 0), end)
            p.drawPath(path)
            p.drawLine(end, end + QPointF(-7, -4))
            p.drawLine(end, end + QPointF(-7, 4))
        radius = GEOMETRY["radius_button"]
        for path_, rect in self._boxes.items():
            chosen = path_ == self._current
            wrong = path_ in self.graph.bad
            token = "accent_gold" if chosen else "accent_crimson" if wrong else "fg_secondary"
            p.setPen(QPen(self._theme.qcolor(token), 3 if chosen else 2 if wrong else 1))
            ground = self._theme.qcolor("bg_tertiary")
            p.setBrush(ground)
            p.drawRoundedRect(rect, radius, radius)
            p.setPen(self._theme.qcolor("fg_primary"))
            name = self.graph.labels.get(path_) or os.path.join(os.path.basename(os.path.dirname(path_)),
                                                                os.path.basename(path_))
            if wrong:
                name = "! " + name          # not by colour alone
            p.drawText(rect.adjusted(6, 0, -6, 0), Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, int(rect.width() - 12)))
        p.end()

    def select(self, path: str) -> None:
        if path in self._boxes:
            self._current = path
            self.update()
            self.selected.emit(path)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self.select(next((k for k, r in self._boxes.items() if r.contains(event.position())), ""))

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        order = list(self._boxes)
        key = event.key()
        if order and key in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Right):
            step = 1 if key in (Qt.Key.Key_Down, Qt.Key.Key_Left) else -1
            here = order.index(self._current) if self._current in order else 0
            self.select(order[(here + step) % len(order)])
        else:
            super().keyPressEvent(event)
