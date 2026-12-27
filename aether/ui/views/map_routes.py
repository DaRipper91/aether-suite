"""The Map's agent path page: the folders and files each agent goes through. Read-only.

One lane per agent on the left, each with its own colour and line pattern; a box per folder or file,
striped with the colours of the agents that reach it and lettered with the step they load it at."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from aether.agentcfg.routes import RouteMap
from aether.mapview.agentfiles import AGENTS
from aether.mapview.routeview import RouteRow, rows
from aether.refs.common import HOME
from aether.theme.tokens import GEOMETRY, Theme

# Colour, and a line pattern so the lanes still read without it.
STYLES = {"claude-code": ("accent_amber", Qt.PenStyle.SolidLine), "codex": ("accent_cyan", Qt.PenStyle.DashLine),
          "gemini-cli": ("accent_purple", Qt.PenStyle.DotLine), "opencode": ("accent_lime", Qt.PenStyle.DashDotLine),
          "antigravity": ("md_bold", Qt.PenStyle.DashDotDotLine)}
ROW, LANE, INDENT = 30, 16, 18


def badges(row: RouteRow) -> str:
    out = []
    for tool, mark in row.marks.items():
        word = AGENTS.get(tool, tool)
        if mark.step:
            word += str(mark.step)
        elif mark.skipped:
            word += " cut off"
        out.append(word)
    return "  ".join(out)


class _Canvas(QWidget):
    selected = Signal(str)

    def __init__(self, theme: Theme) -> None:
        super().__init__()
        self._theme = theme
        self.rows: list[RouteRow] = []
        self.current = -1
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Agent paths")

    def show_rows(self, new: list[RouteRow]) -> None:
        self.rows, self.current = new, -1
        self.setMinimumHeight(ROW * len(new) + 4)
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's spelling
        return QSize(320, ROW * len(self.rows) + 4)

    def box(self, index: int) -> QRectF:
        left = 8 + LANE * len(STYLES) + INDENT * self.rows[index].depth
        return QRectF(left, index * ROW + 3, max(self.width() - left - 8, 40), ROW - 6)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's spelling
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(self._theme.font())
        for lane, (tool, (token, style)) in enumerate(STYLES.items()):
            at = [i for i, r in enumerate(self.rows) if tool in r.marks]
            if not at:
                continue
            x = 12 + lane * LANE
            colour = self._theme.qcolor(token)
            p.setPen(QPen(colour, 2, style))
            p.drawLine(QPointF(x, at[0] * ROW + ROW / 2), QPointF(x, at[-1] * ROW + ROW / 2))
            p.setPen(QPen(colour, 2))
            for i in at:
                loaded = self.rows[i].marks[tool].step is not None
                p.setBrush(colour if loaded else Qt.BrushStyle.NoBrush)      # filled: it loads this
                p.drawEllipse(QPointF(x, i * ROW + ROW / 2), 4, 4)
        radius = GEOMETRY["radius_button"]
        metrics = p.fontMetrics()
        for i, row in enumerate(self.rows):
            rect = self.box(i)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self._theme.qcolor("bg_tertiary"))
            p.drawRoundedRect(rect, radius, radius)
            width = rect.width() / max(len(row.marks), 1)
            for n, tool in enumerate(row.marks):                # shared by several agents: stripes
                tint = self._theme.qcolor(STYLES.get(tool, ("fg_muted", None))[0])
                tint.setAlphaF(0.16)
                p.setBrush(tint)
                p.drawRect(QRectF(rect.left() + n * width, rect.top(), width, rect.height()).adjusted(1, 2, -1, -2))
            chosen = i == self.current
            pen = QPen(self._theme.qcolor("accent_gold" if chosen else "fg_secondary"), 3 if chosen else 1)
            if any(m.dashed for m in row.marks.values()):
                pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect, radius, radius)
            tags = badges(row) + ("  [unverified]" if any(m.dashed for m in row.marks.values()) else "")
            room = rect.width() - 20
            tag_width = min(metrics.horizontalAdvance(tags), room * 0.55)
            p.setPen(self._theme.qcolor("fg_primary"))
            name = row.label.replace(str(HOME), "~", 1) if row.label.startswith(str(HOME)) else row.label
            p.drawText(rect.adjusted(8, 0, -tag_width - 14, 0), Qt.AlignmentFlag.AlignVCenter,
                       metrics.elidedText(name, Qt.TextElideMode.ElideMiddle, int(room - tag_width - 6)))
            p.drawText(rect.adjusted(0, 0, -8, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       metrics.elidedText(tags, Qt.TextElideMode.ElideRight, int(tag_width) + 1))
        p.end()

    def select(self, index: int) -> None:
        if 0 <= index < len(self.rows):
            self.current = index
            self.update()
            self.selected.emit(self.rows[index].path)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self.select(int(event.position().y() // ROW))

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down) and self.rows:
            step = 1 if event.key() == Qt.Key.Key_Down else -1
            self.select((max(self.current, 0 if step > 0 else 1) + (step if self.current >= 0 else 0))
                        % len(self.rows))
        else:
            super().keyPressEvent(event)


class AgentPathsWidget(QWidget):
    selected = Signal(str)       # path
    changed = Signal()           # redrawn

    def __init__(self, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.route: RouteMap | None = None
        self.agent_boxes: dict[str, QCheckBox] = {}
        bar = QHBoxLayout()
        for tool, badge in AGENTS.items():
            box = QCheckBox(badge)
            box.setChecked(True)
            box.setToolTip(tool)
            box.setAccessibleName(f"Show the route of {tool}")
            box.toggled.connect(self._draw)
            self.agent_boxes[tool] = box
            bar.addWidget(box)
        self.observed = QCheckBox("Observed")
        self.observed.setToolTip("Draw what a recorded session read, instead of what the rules predict")
        self.observed.toggled.connect(self._draw)
        bar.addWidget(self.observed)
        bar.addStretch(1)
        self.canvas = _Canvas(theme)
        self.canvas.selected.connect(self.selected)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.canvas)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(bar)
        layout.addWidget(scroll, 1)

    def ticked(self) -> list[str]:
        return [tool for tool, box in self.agent_boxes.items() if box.isChecked()]

    def show_route(self, route: RouteMap) -> None:
        self.route = route
        self._draw()

    def _draw(self, *_args) -> None:
        if self.route is None:
            return
        self.canvas.show_rows(rows(self.route, self.ticked(), self.observed.isChecked()))
        self.changed.emit()
