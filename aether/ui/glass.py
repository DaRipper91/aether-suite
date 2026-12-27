"""Glass panes over a dotted wallpaper with a slow aurora.

``Backdrop`` is the window's central widget. It paints the wallpaper, then, beneath its
children, each registered pane's shadow, glass, lit edge, border and (for the focused pane) a
breathing glow. Panes are plain widgets tagged with ``mark_pane``; their content stays
transparent so the glass shows through. With the ``glass`` setting off, panes are solid and
flat; with ``animations`` off, nothing moves.

Qt cannot blur what is behind a widget, so the aurora is soft by construction (wide radial
gradients) rather than blurred.
"""
from __future__ import annotations

import weakref

import shiboken6
from PySide6.QtCore import QEvent, QMetaObject, QObject, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from aether.config.settings import SettingsStore
from aether.theme.tokens import GEOMETRY, TYPE, Theme
from aether.ui.motion import Motion

RADIUS = GEOMETRY["radius_window"]
GAP = GEOMETRY["gap_window"]
EDGE = GEOMETRY["gap_outer"]
DOT_STEP = 22

WINDOW = "window"
CHROME = "chrome"

_PANES: weakref.WeakKeyDictionary[QWidget, str] = weakref.WeakKeyDictionary()


class _PaneWatcher(QObject):
    """Repaints the backdrop when a pane appears or changes shape.

    Qt already invalidates a parent when a child hides, moves or resizes, so only a pane being
    laid out and shown needs a nudge. The nudge is *queued*: this filter also runs while widgets
    are being destroyed, and calling into a half-destroyed ``Backdrop`` from here crashed the
    process intermittently."""

    _EVENTS = {QEvent.Type.Show, QEvent.Type.Resize}

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt's spelling
        if event.type() in self._EVENTS and isinstance(obj, QWidget) and obj.isVisible():
            backdrop = find_backdrop(obj)
            if backdrop is not None and shiboken6.isValid(backdrop):
                QMetaObject.invokeMethod(backdrop, "update", Qt.ConnectionType.QueuedConnection)
        return False


_WATCHER = _PaneWatcher()


def mark_pane(widget: QWidget, kind: str = WINDOW) -> QWidget:
    """Tag a widget as a pane: the nearest ``Backdrop`` ancestor paints glass behind it."""
    _PANES[widget] = kind
    widget.installEventFilter(_WATCHER)
    return widget


def find_backdrop(widget: QWidget) -> Backdrop | None:
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, Backdrop):
            return parent
        parent = parent.parentWidget()
    return None


def pane_of(widget: QWidget | None) -> QWidget | None:
    """The nearest window-kind pane that contains ``widget`` (or is it)."""
    while widget is not None:
        if _PANES.get(widget) == WINDOW:
            return widget
        widget = widget.parentWidget()
    return None


def _alpha(color: QColor, factor: float) -> QColor:
    out = QColor(color)
    out.setAlpha(max(0, min(255, int(color.alpha() * factor))))
    return out


def panes_in(root: QWidget) -> list[QWidget]:
    """The visible panes inside ``root``."""
    return [w for w in list(_PANES) if shiboken6.isValid(w) and w.isVisible() and root.isAncestorOf(w)]


class Backdrop(QWidget):
    def __init__(self, theme: Theme, settings: SettingsStore, motion: Motion) -> None:
        super().__init__()
        self.setObjectName("centralWidget")
        self._theme = theme
        self._settings = settings
        self._motion = motion
        self.bare = False  # paint the wallpaper only (the entrance's background)
        self._focused: QWidget | None = None
        self._dots: QPixmap | None = None
        motion.tick.connect(self.update)
        settings.changed.connect(self._on_settings_changed)
        app = QApplication.instance()
        if app is not None:
            app.focusChanged.connect(self._on_focus_changed)

    @property
    def glass(self) -> bool:
        return bool(self._settings.get("appearance", "glass"))

    def _on_settings_changed(self, category: str, key: str, _value: object) -> None:
        if category == "appearance":
            self._dots = None
            self.update()

    def _on_focus_changed(self, _old: QWidget | None, new: QWidget | None) -> None:
        pane = pane_of(new)
        if pane is None or not self.isAncestorOf(pane):
            return  # focus left to a dialog or another window: keep the last focused pane lit
        if pane is not self._focused:
            previous, self._focused = self._focused, pane
            for w in (previous, pane):
                setter = getattr(w, "set_focused", None) if w is not None and shiboken6.isValid(w) else None
                if setter:
                    setter(w is pane)
            self.update()

    def focused_pane(self) -> QWidget | None:
        return self._focused

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._dots = None
        super().resizeEvent(event)

    # --- painting ---------------------------------------------------------------------------

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's spelling
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = self._theme
        glass = self.glass
        p.fillRect(self.rect(), t.qcolor("bg_primary"))
        if glass:
            self._paint_wallpaper(p)
        for widget, kind in [] if self.bare else list(_PANES.items()):
            if not shiboken6.isValid(widget) or not widget.isVisible() or not self.isAncestorOf(widget):
                continue
            top_left = widget.mapTo(self, QPoint(0, 0))
            rect = QRectF(top_left.x(), top_left.y(), widget.width(), widget.height())
            self._paint_pane(p, rect, kind, widget is self._focused and kind == WINDOW, glass)

    def _paint_wallpaper(self, p: QPainter) -> None:
        t = self._theme
        w, h = self.width(), self.height()
        if self._dots is None or self._dots.size() != self.size():
            self._dots = QPixmap(self.size())
            self._dots.fill(Qt.GlobalColor.transparent)
            dp = QPainter(self._dots)
            dp.setPen(QPen(_alpha(t.qcolor("border_color"), 0.55), 2))
            for x in range(DOT_STEP // 2, w, DOT_STEP):
                for y in range(DOT_STEP // 2, h, DOT_STEP):
                    dp.drawPoint(x, y)
            dp.end()
        p.drawPixmap(0, 0, self._dots)

        d = self._motion.drift()
        span = max(w, h)
        blooms = (
            (QPointF(w * (0.22 + 0.08 * d), h * (0.62 - 0.06 * d)), span * 0.55, t.qcolor("aurora_a")),
            (QPointF(w * (0.78 - 0.08 * d), h * (0.30 + 0.06 * d)), span * 0.45, t.qcolor("aurora_b")),
            (QPointF(w * 0.95, h * 0.02), span * 0.35, t.qcolor("accent_glow")),
        )
        for center, radius, color in blooms:
            g = QRadialGradient(center, radius)
            g.setColorAt(0.0, color)
            g.setColorAt(1.0, _alpha(color, 0.0))
            p.fillRect(self.rect(), g)

    def _paint_pane(self, p: QPainter, rect: QRectF, kind: str, focused: bool, glass: bool) -> None:
        t = self._theme
        path = QPainterPath()
        path.addRoundedRect(rect, RADIUS, RADIUS)
        if glass:
            for i in range(1, 8):  # a soft drop shadow: stacked, growing, fainter rounded rects
                grow = i * 3.0
                shadow = QPainterPath()
                shadow.addRoundedRect(rect.adjusted(-grow, -grow + 10, grow, grow + 10), RADIUS + grow, RADIUS + grow)
                p.fillPath(shadow, QColor(0, 0, 0, 16))
            body = t.qcolor("bg_window_glass" if kind == WINDOW else "bg_glass")
        else:
            body = t.qcolor("bg_primary" if kind == WINDOW else "bg_secondary")
            body.setAlpha(255)
        p.fillPath(path, body)

        if glass:
            inner = rect.adjusted(0.5, 0.5, -0.5, -0.5)
            p.setPen(QPen(_alpha(t.qcolor("glass_highlight"), 0.5), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(inner, RADIUS, RADIUS)  # the faint inner rim
            p.setPen(QPen(t.qcolor("glass_highlight"), 1))
            y = rect.top() + 1.5  # the lit top edge
            p.drawLine(QPointF(rect.left() + RADIUS, y), QPointF(rect.right() - RADIUS, y))

        if focused:
            if glass:
                strength = 0.55 + 0.45 * self._motion.breathe()
                for i in range(1, 6):
                    glow = QPainterPath()
                    grow = i * 2.5
                    glow.addRoundedRect(rect.adjusted(-grow, -grow, grow, grow), RADIUS + grow, RADIUS + grow)
                    p.setPen(QPen(_alpha(t.qcolor("accent_glow"), strength * (1.0 - i / 6.0) * 0.9), 2.5))
                    p.drawPath(glow)
            p.setPen(QPen(t.qcolor("accent_gold"), 2))
            p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), RADIUS - 1, RADIUS - 1)
        else:
            p.setPen(QPen(t.qcolor("border_color"), 1))
            p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), RADIUS, RADIUS)


# --- PaneFrame: a titled glass window around a content widget ------------------------------------

class _TitleBar(QWidget):
    HEIGHT = 34

    def __init__(self, title: str, theme: Theme) -> None:
        super().__init__()
        self._title = title.upper()
        self._theme = theme
        self._focused = False
        self.setFixedHeight(self.HEIGHT)

    def set_focused(self, focused: bool) -> None:
        self._focused = focused
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's spelling
        t = self._theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(t.qcolor("border_color"), 1))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
        font = QFont(t.font(TYPE["pane_title"], bold=True))
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2)
        p.setFont(font)
        if self._focused:  # the focused window's title glows
            p.setPen(t.qcolor("accent_glow"))
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                p.drawText(14 + dx, 0 + dy, self.width() - 80, self.height(),
                           Qt.AlignmentFlag.AlignVCenter, f"ᛜ  {self._title}")
        p.setPen(t.qcolor("accent_gold"))
        p.drawText(14, 0, self.width() - 80, self.height(), Qt.AlignmentFlag.AlignVCenter, f"ᛜ  {self._title}")
        colors = ("accent_lime", "accent_amber", "accent_crimson") if self._focused else ("bg_tertiary",) * 3
        p.setPen(Qt.PenStyle.NoPen)
        for i, key in enumerate(colors):  # three status dots; decoration, not buttons
            p.setBrush(t.qcolor(key))
            p.drawEllipse(QPointF(self.width() - 58 + i * 16, self.height() / 2), 4.5, 4.5)


class PaneFrame(QWidget):
    """A floating glass window: a title bar over ``content``. The Backdrop paints the glass."""

    def __init__(self, title: str, content: QWidget, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.title = title
        self._bar = _TitleBar(title, theme)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)  # inside the 1px border
        layout.setSpacing(0)
        layout.addWidget(self._bar)
        layout.addWidget(content, 1)
        self.content = content
        mark_pane(self)

    def set_focused(self, focused: bool) -> None:
        self._bar.set_focused(focused)
