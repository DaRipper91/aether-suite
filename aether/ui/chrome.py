"""Painted glass chrome: the nav rail, the powerline bar, toasts and pill tabs.

Everything here draws with ``Theme`` tokens only. Animated parts (the active pill's shimmer,
the toast's slide) read ``Motion`` and rest when animations are off. The glass behind the rail
and bar is painted by ``glass.Backdrop``; these widgets paint what sits on it.
"""
from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QAbstractButton, QTabBar, QTabWidget, QVBoxLayout, QWidget

from aether.theme.tokens import TYPE, Theme
from aether.ui.glass import CHROME, RADIUS, mark_pane
from aether.ui.motion import Motion

TOAST_MS = 2500


def _alpha(color: QColor, factor: float) -> QColor:
    out = QColor(color)
    out.setAlpha(max(0, min(255, int(color.alpha() * factor))))
    return out


def _shimmer(p: QPainter, path: QPainterPath, rect: QRectF, theme: Theme, position: float) -> None:
    """A soft highlight sweeping left to right across ``rect``, clipped to ``path``."""
    if position < 0:
        return
    x = rect.left() - rect.width() * 0.3 + position * rect.width() * 1.6
    g = QLinearGradient(QPointF(x - rect.width() * 0.15, 0), QPointF(x + rect.width() * 0.15, 0))
    highlight = theme.qcolor("glass_highlight")
    g.setColorAt(0.0, _alpha(highlight, 0.0))
    g.setColorAt(0.5, highlight)
    g.setColorAt(1.0, _alpha(highlight, 0.0))
    p.save()
    p.setClipPath(path)
    p.fillRect(rect, g)
    p.restore()


# --- nav rail -----------------------------------------------------------------------------------

class NavPill(QAbstractButton):
    """One rail entry: a round rune badge, the name, and a shortcut hint on the right."""

    HEIGHT = 46

    def __init__(self, rune: str, name: str, hint: str, theme: Theme, motion: Motion,
                 checkable: bool = True) -> None:
        super().__init__()
        self._rune, self._name, self._hint = rune, name, hint
        self._theme, self._motion = theme, motion
        self._hover = False
        self._keyboard_focus = False
        self.setCheckable(checkable)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(self.HEIGHT)
        self.setText(name)  # for accessibility and for tests that read the label
        motion.tick.connect(self._on_tick)

    def _on_tick(self) -> None:
        if self.isChecked() and self.isVisible():
            self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's spelling
        return QSize(180, self.HEIGHT)

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def focusInEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        # The ring is for keyboard users. Focus that arrives any other way (a click, the window
        # opening) draws nothing, so a focused pill never looks like a second active one.
        self._keyboard_focus = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason,
                                                  Qt.FocusReason.ShortcutFocusReason)
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._keyboard_focus = False
        super().focusOutEvent(event)

    def shows_focus_ring(self) -> bool:
        return self.hasFocus() and self._keyboard_focus

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's spelling
        t = self._theme
        active = self.isChecked()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        if self._motion.enabled and self.isDown():       # press to 98%
            p.translate(rect.center())
            p.scale(0.98, 0.98)
            p.translate(-rect.center())
        elif self._motion.enabled and self._hover:       # lift 1px
            p.translate(0, -1)
        pill = QPainterPath()
        pill.addRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        if active:
            for i in range(1, 4):  # glow-soft
                glow = QPainterPath()
                grow = i * 1.5
                glow.addRoundedRect(rect.adjusted(-grow, -grow, grow, grow), rect.height() / 2 + grow,
                                    rect.height() / 2 + grow)
                p.setPen(QPen(_alpha(t.qcolor("accent_glow"), 0.7 / i), 1.5))
                p.drawPath(glow)
            p.setPen(QPen(t.qcolor("accent_gold"), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(pill)
            _shimmer(p, pill, rect, t, self._motion.shimmer())
        elif self._hover:
            p.fillPath(pill, t.qcolor("bg_tertiary"))
            p.setPen(QPen(t.qcolor("border_color"), 1))
            p.drawPath(pill)

        badge = QRectF(rect.left() + 6, rect.center().y() - 14, 28, 28)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(t.qcolor("accent_gold" if active else "bg_tertiary"))
        p.drawEllipse(badge)
        rune_font = QFont(t.font(TYPE["nav_badge"], bold=True))
        p.setFont(rune_font)
        p.setPen(t.qcolor("on_accent" if active else "accent_gold"))
        p.drawText(badge, Qt.AlignmentFlag.AlignCenter, self._rune)

        p.setFont(t.font(TYPE["nav_item"], bold=True))
        p.setPen(t.qcolor("accent_gold" if active else "fg_muted"))
        if self._hover and not active:
            p.setPen(t.qcolor("fg_primary"))
        p.drawText(QRectF(badge.right() + 12, rect.top(), rect.width() - 80, rect.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._name)
        p.setFont(t.font(TYPE["nav_key"]))
        p.setPen(t.qcolor("fg_muted"))
        p.drawText(QRectF(rect.right() - 40, rect.top(), 30, rect.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self._hint)
        if self.shows_focus_ring():
            # Dashed and inset, so it reads as focus, not as the active pill's solid gold edge.
            ring = QPen(t.qcolor("accent_gold"), 1.5, Qt.PenStyle.DashLine)
            ring.setDashPattern([3, 2])
            p.setPen(ring)
            p.setBrush(Qt.BrushStyle.NoBrush)
            inner = rect.adjusted(3, 3, -3, -3)
            p.drawRoundedRect(inner, inner.height() / 2, inner.height() / 2)


class NavRail(QWidget):
    """The floating rail: brand, one pill per view, a dashed rule, Settings at the bottom."""

    settingsRequested = Signal()
    helpRequested = Signal()
    viewRequested = Signal(str)
    WIDTH = 216
    BRAND_HEIGHT = 52

    def __init__(self, views: list[tuple[str, str, str, str]], theme: Theme, motion: Motion) -> None:
        super().__init__()
        self._theme = theme
        self.setObjectName("navRail")
        self.setFixedWidth(self.WIDTH)
        self.buttons: dict[str, NavPill] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, self.BRAND_HEIGHT + 10, 14, 14)
        layout.setSpacing(6)
        for index, (view_id, rune, name, tooltip) in enumerate(views, start=1):
            pill = NavPill(rune, name, str(index), theme, motion)
            pill.setToolTip(tooltip)
            pill.clicked.connect(lambda _=False, v=view_id: self.viewRequested.emit(v))
            layout.addWidget(pill)
            self.buttons[view_id] = pill
        layout.addStretch(1)
        layout.addSpacing(14)
        self.help_button = NavPill("?", "Help", "F1", theme, motion, checkable=False)
        self.help_button.setObjectName("helpButton")
        self.help_button.setToolTip("Guided tour of every view and control (F1)")
        self.help_button.clicked.connect(self.helpRequested)
        layout.addWidget(self.help_button)
        self.settings_button = NavPill("ᛝ", "Settings", "^,", theme, motion, checkable=False)
        self.settings_button.setObjectName("settingsButton")
        self.settings_button.setToolTip("Aether environment and appearance settings (Ctrl+,)")
        self.settings_button.clicked.connect(self.settingsRequested)
        layout.addWidget(self.settings_button)
        mark_pane(self, CHROME)

    def set_current(self, view_id: str) -> None:
        for vid, button in self.buttons.items():
            button.setChecked(vid == view_id)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's spelling
        t = self._theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont(t.font(TYPE["nav_brand"], bold=True))
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2)
        p.setFont(font)
        brand = QRect(0, 0, self.width(), self.BRAND_HEIGHT)
        p.setPen(t.qcolor("accent_glow"))  # the brand glows
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            p.drawText(brand.translated(dx, dy), Qt.AlignmentFlag.AlignCenter, "ᛞ · AETHER")
        p.setPen(t.qcolor("accent_gold"))
        p.drawText(brand, Qt.AlignmentFlag.AlignCenter, "ᛞ · AETHER")
        dashed = QPen(t.qcolor("border_color"), 1, Qt.PenStyle.DashLine)
        p.setPen(dashed)
        p.drawLine(14, self.BRAND_HEIGHT, self.width() - 14, self.BRAND_HEIGHT)
        y = self.settings_button.geometry().top() - 12
        p.drawLine(14, y, self.width() - 14, y)


# --- powerline bar ------------------------------------------------------------------------------

class PowerlineBar(QWidget):
    """Filled segments joined by chevrons: view and branch on the left, root, theme, host right."""

    themeClicked = Signal()
    HEIGHT = 32
    NOTCH = 11

    def __init__(self, theme: Theme) -> None:
        super().__init__()
        self._theme = theme
        self.setObjectName("powerlineBar")
        self.setFixedHeight(self.HEIGHT)
        self._view = self._branch = self._root = self._theme_name = self._host = ""
        self._theme_rect = QRectF()
        mark_pane(self, CHROME)

    def set_state(self, **kw: str) -> None:
        for key, value in kw.items():
            setattr(self, f"_{key}", value)
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        if self._theme_rect.contains(QPointF(event.position())):
            self.themeClicked.emit()
        super().mousePressEvent(event)

    def _segment(self, p: QPainter, x: float, text: str, fill: str, ink: str,
                 left_notch: bool, right_notch: bool) -> float:
        """Draw one filled segment starting at x; returns its right edge."""
        t = self._theme
        fm = p.fontMetrics()
        pad = 14
        notches = (self.NOTCH if left_notch else 0) + (self.NOTCH if right_notch else 0)
        width = fm.horizontalAdvance(text) + pad * 2 + notches
        h, n = float(self.height()), float(self.NOTCH)
        pts = [QPointF(x, 0), QPointF(x + width - (n if right_notch else 0), 0)]
        if right_notch:
            pts += [QPointF(x + width, h / 2)]
        pts += [QPointF(x + width - (n if right_notch else 0), h), QPointF(x, h)]
        if left_notch:
            pts += [QPointF(x + n, h / 2)]
        path = QPainterPath()
        path.addPolygon(QPolygonF(pts))
        path.closeSubpath()
        p.fillPath(path, t.qcolor(fill))
        p.setPen(t.qcolor(ink))
        p.drawText(QRectF(x + (n if left_notch else 0), 0, width, h),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "  " + text)
        return x + width - (n if right_notch else 0)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's spelling
        t = self._theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), RADIUS, RADIUS)
        p.setClipPath(clip)  # the bar's ends take the window radius
        p.setFont(t.font(TYPE["bar"], mono=True, bold=True))

        x = 0.0
        x = self._segment(p, x, f"ᚹ  {self._view.upper()}", "accent_gold", "on_accent", False, True)
        if self._branch:
            p.setFont(t.font(TYPE["bar"], mono=True, bold=False))
            self._segment(p, x - 2, self._branch, "bg_tertiary", "fg_primary", True, True)
            p.setFont(t.font(TYPE["bar"], mono=True, bold=True))

        # right side, laid out right to left
        fm = p.fontMetrics()
        host_text = self._host
        theme_text = f"ᛜ  {self._theme_name.upper()}"
        host_w = fm.horizontalAdvance(host_text) + 28 + self.NOTCH
        theme_w = fm.horizontalAdvance(theme_text) + 28 + 2 * self.NOTCH
        right = float(self.width())
        host_x = right - host_w
        theme_x = host_x - theme_w + self.NOTCH
        self._theme_rect = QRectF(theme_x, 0, theme_w, self.height())
        self._segment(p, theme_x, theme_text, "accent_cyan", "on_accent", True, True)
        self._segment(p, host_x, host_text, "accent_lime", "on_accent", True, False)
        p.setFont(t.font(TYPE["bar"], mono=True))
        p.setPen(t.qcolor("fg_secondary"))
        p.drawText(QRectF(0, 0, theme_x - 8, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self._root)


# --- toast --------------------------------------------------------------------------------------

_LEVELS = {  # level -> (rune, accent token)
    "info": ("ᛞ", "accent_gold"),
    "success": ("ᛟ", "accent_lime"),
    "error": ("ᚾ", "accent_crimson"),
}


class ToastCard(QWidget):
    """Glass notification: a rune badge, one sentence, and a drain bar that empties in 2.5s."""

    HEIGHT = 56

    def __init__(self, theme: Theme, motion: Motion, parent: QWidget) -> None:
        super().__init__(parent)
        self._theme, self._motion = theme, motion
        self._text, self._level, self._progress = "", "info", 1.0
        self.setObjectName("toast")
        self.setFixedHeight(self.HEIGHT)
        self._drain = QVariantAnimation(self)
        self._drain.setStartValue(1.0)
        self._drain.setEndValue(0.0)
        self._drain.setDuration(TOAST_MS)
        self._drain.valueChanged.connect(self._on_progress)
        self._drain.finished.connect(self.hide)
        self._slide = QPropertyAnimation(self, b"pos", self)
        self._slide.setDuration(520)
        self._slide.setEasingCurve(QEasingCurve.Type.OutBack)
        self.hide()

    def message(self) -> str:
        return self._text

    def level(self) -> str:
        return self._level

    def _on_progress(self, value) -> None:
        self._progress = float(value)
        self.update()

    def show_message(self, text: str, level: str = "info") -> None:
        self._text, self._level = text, level if level in _LEVELS else "info"
        self._progress = 1.0
        font = self._theme.font(TYPE["toast"], bold=True)  # the font paintEvent draws with
        fm = QFontMetrics(font)
        width = min(max(fm.horizontalAdvance(text) + 120, 240), max(240, self.parentWidget().width() - 40))
        self.setFixedWidth(width)
        rest = QPoint(self.parentWidget().width() - width - 24, 24)
        self.raise_()
        self.show()
        if self._motion.enabled:
            self._slide.stop()
            self._slide.setStartValue(QPoint(self.parentWidget().width(), rest.y()))
            self._slide.setEndValue(rest)
            self._slide.start()
        else:
            self.move(rest)
        self._drain.stop()
        self._drain.start()

    def stop(self) -> None:
        self._drain.stop()
        self._slide.stop()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's spelling
        t = self._theme
        rune, token = _LEVELS[self._level]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        card = QPainterPath()
        card.addRoundedRect(rect, RADIUS, RADIUS)
        body = t.qcolor("bg_glass")
        body.setAlpha(235)  # a toast floats over content, so keep it denser than the chrome
        p.fillPath(card, body)
        border = "border_color" if self._level == "info" else token
        p.setPen(QPen(t.qcolor(border), 1))
        p.drawPath(card)
        badge = QRectF(rect.left() + 12, rect.center().y() - 14, 28, 28)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(t.qcolor(token))
        p.drawEllipse(badge)
        p.setFont(t.font(TYPE["toast_badge"], bold=True))
        p.setPen(t.qcolor("on_accent"))
        p.drawText(badge, Qt.AlignmentFlag.AlignCenter, rune)
        p.setFont(t.font(TYPE["toast"], bold=True))
        p.setPen(t.qcolor("fg_primary" if self._level == "info" else token))
        p.drawText(QRectF(badge.right() + 12, rect.top(), rect.width() - 70, rect.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._text)
        p.setClipPath(card)  # the 2px drain bar along the bottom
        p.fillRect(QRectF(rect.left(), rect.bottom() - 2, rect.width() * self._progress, 2), t.qcolor(token))


# --- pill tabs ----------------------------------------------------------------------------------

class _CloseButton(QAbstractButton):
    """A round close button drawn in the tab's own ink; never Qt's stock icon."""

    def __init__(self, bar: PillTabBar) -> None:
        super().__init__(bar)
        self._bar = bar
        self._hover = False
        self.setFixedSize(16, 16)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(lambda: bar.tabCloseRequested.emit(bar.tabAt(self.pos())))

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's spelling
        t = self._bar.theme
        index = self._bar.tabAt(self.pos())
        selected = index == self._bar.currentIndex()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._hover and not selected:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(t.qcolor("bg_tertiary"))
            p.drawEllipse(self.rect())
        p.setPen(QPen(t.qcolor("on_accent" if selected else ("fg_primary" if self._hover else "fg_muted")), 1.5))
        c, d = self.rect().center(), 3.5
        p.drawLine(QPointF(c.x() - d, c.y() - d), QPointF(c.x() + d, c.y() + d))
        p.drawLine(QPointF(c.x() - d, c.y() + d), QPointF(c.x() + d, c.y() - d))


class PillTabBar(QTabBar):
    """Outlined idle pills, a filled gold selected pill with a shimmer sweep."""

    def __init__(self, theme: Theme, motion: Motion) -> None:
        super().__init__()
        self.theme = theme
        self._motion = motion
        self._hover = -1
        self.setDrawBase(False)
        self.setExpanding(False)
        self.setMouseTracking(True)
        motion.tick.connect(self._on_tick)

    def _on_tick(self) -> None:
        if self.count() and self.isVisible():
            self.update()

    def tabInserted(self, index: int) -> None:  # noqa: N802 - Qt's spelling
        super().tabInserted(index)
        if self.tabsClosable():
            self.setTabButton(index, QTabBar.ButtonPosition.RightSide, _CloseButton(self))

    def tabSizeHint(self, index: int) -> QSize:  # noqa: N802 - Qt's spelling
        # Measured in the font paintEvent uses (mono 13), plus the pill padding and close button.
        text = QFontMetrics(self.theme.font(TYPE["tab"], mono=True)).horizontalAdvance(self.tabText(index))
        return QSize(text + 14 + (28 if self.tabsClosable() else 12) + 20, 38)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._hover = self.tabAt(event.position().toPoint())
        self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._hover = -1
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's spelling
        t = self.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(t.font(TYPE["tab"], mono=True))
        for i in range(self.count()):
            rect = QRectF(self.tabRect(i)).adjusted(3, 4, -3, -4)
            pill = QPainterPath()
            pill.addRoundedRect(rect, rect.height() / 2, rect.height() / 2)
            selected = i == self.currentIndex()
            if selected:
                for k in range(1, 4):  # glow-soft
                    glow = QPainterPath()
                    grow = k * 1.5
                    glow.addRoundedRect(rect.adjusted(-grow, -grow, grow, grow), rect.height() / 2 + grow,
                                        rect.height() / 2 + grow)
                    p.setPen(QPen(_alpha(t.qcolor("accent_glow"), 0.6 / k), 1.5))
                    p.drawPath(glow)
                p.fillPath(pill, t.qcolor("accent_gold"))
                _shimmer(p, pill, rect, t, self._motion.shimmer())
                ink = "on_accent"
            else:
                if i == self._hover:
                    p.fillPath(pill, t.qcolor("bg_tertiary"))
                p.setPen(QPen(t.qcolor("border_color"), 1))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(pill)
                ink = "fg_primary" if i == self._hover else "fg_muted"
            p.setPen(t.qcolor(ink))
            text_rect = rect.adjusted(14, 0, -28 if self.tabsClosable() else -12, 0)
            p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       p.fontMetrics().elidedText(self.tabText(i), Qt.TextElideMode.ElideRight,
                                                     int(text_rect.width())))


class PillTabWidget(QTabWidget):
    def __init__(self, theme: Theme, motion: Motion, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setTabBar(PillTabBar(theme, motion))
        self.setDocumentMode(True)
