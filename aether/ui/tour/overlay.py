"""The tour overlay: a dimmed window, a spotlight on one control and a speech bubble beside it.

The overlay is a child of the main window and covers it. It owns the keyboard while it is open
(focus is pulled back if it wanders, and the window's own shortcuts are paused), so a stray
keystroke can never reach the terminal or an editor underneath. Everything is painted from
``Theme`` tokens; the pop-in rests when animations are off.
"""
from __future__ import annotations

import contextlib

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPainterPath, QPen, QPolygonF, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from aether.theme.tokens import Theme
from aether.ui.motion import Motion
from aether.ui.tour.anchors import Anchors
from aether.ui.tour.steps import Sections, Step

BUBBLE_W = 420
GAP = 18
PAD = 8  # spotlight margin around the target
TAIL = 14


class TourOverlay(QWidget):
    """Walk the user through ``steps``. ``finished(completed)`` fires once, when it closes."""

    finished = Signal(bool)

    def __init__(self, window: QMainWindow, theme: Theme, steps: list[Step], anchors: Anchors,
                 motion: Motion, start: int = 0) -> None:
        super().__init__(window)
        self._window, self._theme, self._steps = window, theme, steps
        self._anchors, self._motion = anchors, motion
        self._sections = Sections.of(steps)
        self._index = -1
        self._target: QRect | None = None
        self._bubble_rect = QRect()
        self._pop = 1.0
        self._closed = False
        self._paused: list[QShortcut] = []
        self.setObjectName("tourOverlay")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Guided tour")
        self.setGeometry(window.rect())

        self._bubble = QWidget(self)
        self._bubble.setObjectName("tourBubble")
        self._bubble.setFixedWidth(BUBBLE_W)
        lay = QVBoxLayout(self._bubble)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(8)

        top = QHBoxLayout()
        self._section = QLabel()
        self._counter = QLabel()
        self._counter.setAlignment(Qt.AlignmentFlag.AlignRight)
        top.addWidget(self._section, 1)
        top.addWidget(self._counter)
        lay.addLayout(top)

        self._title = QLabel()
        self._title.setWordWrap(True)
        self._body = QLabel()
        self._body.setWordWrap(True)
        self._body.setTextFormat(Qt.TextFormat.RichText)
        self._keys = QLabel()
        self._keys.setWordWrap(True)
        self._keys.setTextFormat(Qt.TextFormat.RichText)
        for label in (self._section, self._counter, self._title, self._body, self._keys):
            label.setStyleSheet("background: transparent;")
            label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        lay.addWidget(self._title)
        lay.addWidget(self._body)
        lay.addWidget(self._keys)

        row = QHBoxLayout()
        self._jump = QComboBox()
        self._jump.setAccessibleName("Jump to section")
        self._jump.addItem("Jump to…")
        self._jump.addItems(list(self._sections.first))
        self._jump.activated.connect(self._on_jump)
        self._back = QPushButton("Back")
        self._next = QPushButton("Next")
        self._close = QPushButton("Close")
        self._back.setAccessibleName("Previous step")
        self._next.setAccessibleName("Next step")
        self._close.setAccessibleName("Close the tour")
        self._back.clicked.connect(self.prev_step)
        self._next.clicked.connect(self.next_step)
        self._close.clicked.connect(lambda: self.close_tour(False))
        for w in (self._jump, self._back, self._next, self._close):
            w.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        row.addWidget(self._jump, 1)
        row.addWidget(self._back)
        row.addWidget(self._next)
        row.addWidget(self._close)
        lay.addLayout(row)

        self._anim = QVariantAnimation(self)
        self._anim.setDuration(180)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.valueChanged.connect(self._on_pop)

        window.installEventFilter(self)
        for sc in window.findChildren(QShortcut):  # the window's own keys wait while the tour is open
            if sc.isEnabled():
                sc.setEnabled(False)
                self._paused.append(sc)
        QApplication.instance().focusChanged.connect(self._on_focus_changed)

        self.show()
        self.raise_()
        self.setFocus()
        self.go(max(0, min(start, len(steps) - 1)))

    # --- navigation --------------------------------------------------------------------------
    @property
    def index(self) -> int:
        return self._index

    @property
    def step(self) -> Step:
        return self._steps[self._index]

    def next_step(self) -> None:
        if self._index >= len(self._steps) - 1:
            self.close_tour(True)
        else:
            self.go(self._index + 1)

    def prev_step(self) -> None:
        if self._index > 0:
            self.go(self._index - 1)

    def _on_jump(self, row: int) -> None:
        if row <= 0:
            return
        self.go(self._sections.first[self._jump.itemText(row)])
        self._jump.setCurrentIndex(0)
        self.setFocus()

    def go(self, index: int) -> None:
        if self._closed:
            return
        self._index = index
        step = self._steps[index]
        if step.view and step.view != self._current_view_id():
            self._window._switch_view(step.view)
        for action, arg in step.setup:
            self._anchors.setup(action, arg)
        last = index == len(self._steps) - 1
        self._section.setText(step.section.upper())
        self._counter.setText(f"{index + 1} / {len(self._steps)}")
        self._title.setText(f"<b>{step.title}</b>")
        self._body.setText(step.body)
        if step.keys:
            rows = "".join(f"<tr><td style='padding-right:12px'><b>{k}</b></td><td>{v}</td></tr>"
                           for k, v in step.keys)
            self._keys.setText(f"<table>{rows}</table>")
            self._keys.show()
        else:
            self._keys.hide()
        self._next.setText("Finish" if last else "Next")
        self._back.setEnabled(index > 0)
        self._bubble.setAccessibleName(f"Tour step {index + 1} of {len(self._steps)}: {step.title}")
        self._restyle()
        self._place()
        QTimer.singleShot(80, self, self._place)  # a guest's tab or view may settle a moment later
        if self._motion.enabled:
            self._anim.stop()
            self._anim.start()
        else:
            self._pop = 1.0
        self.update()

    def _current_view_id(self) -> str:
        views = ("dashboard", "room", "deck", "mimir", "workspace")
        i = self._window._stack.currentIndex()
        return views[i] if 0 <= i < len(views) else ""

    def _on_pop(self, value) -> None:
        self._pop = float(value)
        self.update()

    # --- layout ------------------------------------------------------------------------------
    def _restyle(self) -> None:
        t = self._theme
        mono = QColor(t.qcolor("fg_muted")).name()
        self._section.setStyleSheet(f"background: transparent; color: {t.hex('accent_gold')};"
                                    f" font-size: {t.font().pointSize() - 1}pt; letter-spacing: 2px;")
        self._counter.setStyleSheet(f"background: transparent; color: {mono};")
        self._title.setStyleSheet(f"background: transparent; color: {t.hex('fg_primary')};"
                                  f" font-size: {t.font().pointSize() + 3}pt;")
        self._body.setStyleSheet(f"background: transparent; color: {t.hex('fg_secondary')};")
        self._keys.setStyleSheet(f"background: transparent; color: {t.hex('accent_cyan')};")
        self._bubble.setStyleSheet("#tourBubble { background: transparent; }")

    def _place(self) -> None:
        if self._closed or self._index < 0:
            return
        self.setGeometry(self._window.rect())
        step = self.step
        self._target = self._anchors.resolve(step.anchor)
        self._bubble.layout().activate()
        h = self._bubble.sizeHint().height()
        self._bubble.resize(BUBBLE_W, h)
        area = self.rect().adjusted(12, 12, -12, -12)
        bw, bh = BUBBLE_W, h
        if self._target is None:
            x, y = (self.width() - bw) // 2, (self.height() - bh) // 2
        else:
            t = self._target.adjusted(-PAD, -PAD, PAD, PAD)
            options = (
                (t.right() + GAP, t.center().y() - bh // 2),           # right of it
                (t.left() - GAP - bw, t.center().y() - bh // 2),        # left of it
                (t.center().x() - bw // 2, t.bottom() + GAP),           # below it
                (t.center().x() - bw // 2, t.top() - GAP - bh),         # above it
            )
            x, y = options[0]
            for cx, cy in options:
                cx = max(area.left(), min(cx, area.right() - bw))
                cy = max(area.top(), min(cy, area.bottom() - bh))
                if not QRect(cx, cy, bw, bh).intersects(t):
                    x, y = cx, cy
                    break
            else:  # nowhere is clear: sit at the screen edge farthest from the target
                x = area.left() if t.center().x() > self.width() / 2 else area.right() - bw
                y = area.top() if t.center().y() > self.height() / 2 else area.bottom() - bh
        x = max(area.left(), min(x, area.right() - bw))
        y = max(area.top(), min(y, area.bottom() - bh))
        self._bubble_rect = QRect(x, y, bw, bh)
        self._bubble.move(x, y)
        self.update()

    # --- painting ----------------------------------------------------------------------------
    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's spelling
        t = self._theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        scrim = QColor(t.qcolor("bg_primary"))
        scrim.setAlpha(190)
        full = QPainterPath()
        full.addRect(QRectF(self.rect()))
        spot = None
        if self._target is not None:
            r = QRectF(self._target.adjusted(-PAD, -PAD, PAD, PAD))
            spot = QPainterPath()
            spot.addRoundedRect(r, 12, 12)
            full = full.subtracted(spot)
        p.fillPath(full, scrim)
        if spot is not None:
            for i in (3, 2, 1):  # soft glow
                glow = QColor(t.qcolor("accent_glow"))
                glow.setAlpha(int(70 / i))
                p.setPen(QPen(glow, 2.0 * i))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(spot)
            p.setPen(QPen(t.qcolor("accent_gold"), 2))
            p.drawPath(spot)

        p.setOpacity(self._pop)
        br = QRectF(self._bubble_rect)
        card = QPainterPath()
        card.addRoundedRect(br, 14, 14)
        if self._target is not None:
            card.addPolygon(self._tail(br, QRectF(self._target.adjusted(-PAD, -PAD, PAD, PAD))))
        fill = QColor(t.qcolor("bg_secondary"))
        fill.setAlpha(255)
        p.setPen(QPen(t.qcolor("accent_gold"), 1.5))
        p.setBrush(fill)
        p.drawPath(card.simplified())

    @staticmethod
    def _tail(bubble: QRectF, target: QRectF) -> QPolygonF:
        """A small triangle on the bubble's edge nearest the target, pointing at it."""
        c = target.center()
        if bubble.left() >= target.right():          # bubble is right of the target: tail on its left edge
            y = max(bubble.top() + 24, min(c.y(), bubble.bottom() - 24))
            return QPolygonF([QPointF(bubble.left(), y - TAIL / 2), QPointF(bubble.left() - TAIL, y),
                              QPointF(bubble.left(), y + TAIL / 2)])
        if bubble.right() <= target.left():          # left of it: tail on its right edge
            y = max(bubble.top() + 24, min(c.y(), bubble.bottom() - 24))
            return QPolygonF([QPointF(bubble.right(), y - TAIL / 2), QPointF(bubble.right() + TAIL, y),
                              QPointF(bubble.right(), y + TAIL / 2)])
        x = max(bubble.left() + 24, min(c.x(), bubble.right() - 24))
        if bubble.top() >= target.bottom():          # below it: tail on its top edge
            return QPolygonF([QPointF(x - TAIL / 2, bubble.top()), QPointF(x, bubble.top() - TAIL),
                              QPointF(x + TAIL / 2, bubble.top())])
        return QPolygonF([QPointF(x - TAIL / 2, bubble.bottom()), QPointF(x, bubble.bottom() + TAIL),
                          QPointF(x + TAIL / 2, bubble.bottom())])

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's spelling
        return self._window.size()

    # --- input -------------------------------------------------------------------------------
    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt's spelling
        key = event.key()
        K = Qt.Key
        if key == K.Key_Escape:
            self.close_tour(False)
        elif key in (K.Key_Right, K.Key_Down, K.Key_PageDown, K.Key_Space, K.Key_Return, K.Key_Enter):
            self.next_step()
        elif key in (K.Key_Left, K.Key_Up, K.Key_PageUp, K.Key_Backspace):
            self.prev_step()
        elif key == K.Key_Home:
            self.go(0)
        elif key == K.Key_End:
            self.go(len(self._steps) - 1)
        else:
            event.accept()  # swallow everything else: nothing underneath should hear it

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        event.accept()  # clicks on the dimmed window do nothing

    def wheelEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        event.accept()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt's spelling
        if obj is self._window and event.type() in (QEvent.Type.Resize, QEvent.Type.Move):
            self._place()
        return False

    def _on_focus_changed(self, _old, new) -> None:
        if self._closed or new is None or new is self or self.isAncestorOf(new):
            return
        self.setFocus()

    # --- closing -----------------------------------------------------------------------------
    def close_tour(self, completed: bool) -> None:
        if self._closed:
            return
        self._closed = True
        self._anim.stop()
        with contextlib.suppress(RuntimeError, TypeError):
            QApplication.instance().focusChanged.disconnect(self._on_focus_changed)
        self._window.removeEventFilter(self)
        for sc in self._paused:
            sc.setEnabled(True)
        self._paused.clear()
        self.hide()
        self.finished.emit(completed)
        self.deleteLater()
