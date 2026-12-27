"""The opening motion: the rail slides in, windows spring up one after another, then the bar rises.

Qt layouts own their widgets' geometry, so nothing real is moved. An overlay that ignores the mouse
pictures the finished window, plays those pictures into place over the bare wallpaper, and removes itself."""
from __future__ import annotations

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QEvent, QPoint, QPointF, QRect, Qt, QVariantAnimation
from PySide6.QtGui import QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QWidget

from aether.ui.glass import Backdrop, panes_in

# The design system's motion-enter, its stagger and its rise.
ENTER_MS = 520
STAGGER_MS = 60
RISE = 10
FROM_SCALE = 0.97
SLIDE = 40


def spring() -> QEasingCurve:
    """ease-spring: cubic-bezier(0.34, 1.56, 0.64, 1), a small overshoot."""
    curve = QEasingCurve(QEasingCurve.Type.BezierSpline)
    curve.addCubicBezierSegment(QPointF(0.34, 1.56), QPointF(0.64, 1.0), QPointF(1.0, 1.0))
    return curve


class Entrance(QWidget):
    def __init__(self, backdrop: Backdrop, rail: QWidget, bar: QWidget) -> None:
        super().__init__(backdrop)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._backdrop, self._rail, self._bar = backdrop, rail, bar
        self._ground = QPixmap()
        self._pieces: list[tuple[str, QRect, QPixmap, int]] = []  # (kind, where, picture, delay)
        self._curve = spring()
        self._at = 0
        self.done = False
        self._clock = QVariantAnimation(self)
        self._clock.setStartValue(0)
        self._clock.valueChanged.connect(self._step)
        self._clock.finished.connect(self.finish)
        backdrop.installEventFilter(self)

    def start(self) -> None:
        self._capture()
        total = ENTER_MS + max((p[3] for p in self._pieces), default=0)
        self._clock.setEndValue(total)
        self._clock.setDuration(total)
        self.show()
        self.raise_()
        self._clock.start()

    def pieces(self) -> list[tuple[str, int]]:
        """(kind, delay) of everything that moves, in the order it arrives."""
        return [(kind, delay) for kind, _rect, _picture, delay in self._pieces]

    def _capture(self) -> None:
        back = self._backdrop
        self.hide()
        self.setGeometry(back.rect())
        whole = back.grab()
        ratio = whole.devicePixelRatio()
        ground = QPixmap(whole.size())
        ground.setDevicePixelRatio(ratio)
        back.bare = True  # the wallpaper with no panes on it
        back.render(ground, QPoint(), QRegion(), QWidget.RenderFlag.DrawWindowBackground)
        back.bare = False
        self._ground = ground

        found = []
        for pane in panes_in(back):
            seen = pane.visibleRegion().boundingRect()  # a pane scrolled out of sight has none
            if seen.isEmpty():
                continue
            rect = QRect(pane.mapTo(back, seen.topLeft()), seen.size())
            kind = "rail" if pane is self._rail else "bar" if pane is self._bar else "window"
            found.append((kind, rect))
        found.sort(key=lambda f: (f[1].top(), f[1].left()))
        windows = [f for f in found if f[0] == "window"]
        order = [(f, 0) for f in found if f[0] == "rail"]
        order += [(f, (i + 1) * STAGGER_MS) for i, f in enumerate(windows)]
        order += [(f, (len(windows) + 1) * STAGGER_MS) for f in found if f[0] == "bar"]
        self._pieces = []
        for (kind, rect), delay in order:
            source = QRect(round(rect.x() * ratio), round(rect.y() * ratio),
                           round(rect.width() * ratio), round(rect.height() * ratio))
            picture = whole.copy(source)
            picture.setDevicePixelRatio(ratio)
            self._pieces.append((kind, rect, picture, delay))

    def _step(self, value: object) -> None:
        self._at = int(value)  # type: ignore[arg-type]
        self.update()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's spelling
        # A compositor often resizes a window just after showing it: picture it again, same clock.
        if watched is self._backdrop and event.type() == QEvent.Type.Resize and not self.done \
                and self._clock.state() == QAbstractAnimation.State.Running:
            self._capture()
            self.show()
            self.raise_()
        return False

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's spelling
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(0, 0, self._ground)
        for kind, rect, picture, delay in self._pieces:
            t = max(0.0, min(1.0, (self._at - delay) / ENTER_MS))
            if t <= 0:
                continue
            away = 1.0 - self._curve.valueForProgress(t)  # 1 at the start, briefly below 0, then 0
            p.save()
            p.setOpacity(min(1.0, t * 2.5))
            if kind == "rail":
                p.translate(-SLIDE * away, 0)
            else:
                p.translate(0, RISE * away)
                if kind == "window":
                    centre = QPointF(rect.center())
                    scale = 1.0 - (1.0 - FROM_SCALE) * away
                    p.translate(centre)
                    p.scale(scale, scale)
                    p.translate(-centre)
            p.drawPixmap(rect.topLeft(), picture)
            p.restore()

    def finish(self) -> None:
        if self.done:
            return
        self.done = True
        self._clock.stop()
        self._backdrop.removeEventFilter(self)
        self.hide()
        self._pieces = []
        self.deleteLater()
