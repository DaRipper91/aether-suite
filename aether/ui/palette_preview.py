"""Palette preview — a live miniature of the riced Aether shell in any palette.

Draws straight from ``Theme.tokens_for``, so it can never drift from how the real host colours
itself, and no hex literal lives in a view. The Settings dialog shows it for whichever theme the
combo currently points at — before anything is written to the settings store.

The miniature is drawn solid (as with Glass effects off) so every region is exactly its token's
colour: the floating nav rail with the active pill, the files / editor / terminal panes with the
focused editor outlined in gold and its tab filled, and the powerline bar. Tests sample the centre
of each named region in ``regions()``.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPolygonF
from PySide6.QtWidgets import QWidget

from aether.config.palettes import DEFAULT_PALETTE, get_palette
from aether.theme.tokens import GEOMETRY, TYPE, Theme

_MARGIN = 10
_TITLE_H = 28  # space above the mockup for the "Aether" title
_GAP = 4
_NAV_W = 58
_BAR_H = 14
_SLOT_H = 12
_SLOT_Y = 120
_RADIUS = GEOMETRY["radius_window"] // 2  # the shell's window radius, at the miniature's half scale


class PalettePreview(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._name = DEFAULT_PALETTE
        self.setMinimumSize(360, 140)

    def palette_name(self) -> str:
        return self._name

    def set_palette(self, name: str) -> None:
        self._name = name
        self.update()

    def tokens(self) -> dict[str, str]:
        return Theme.tokens_for(self._name)

    # -- layout ----------------------------------------------------------------------------

    def _frames(self) -> dict[str, QRect]:
        """The mockup's boxes: nav rail, the three panes and the bar."""
        w = self.width()
        top = _TITLE_H
        bar_y = _SLOT_Y - _GAP - _BAR_H
        body_h = bar_y - _GAP - top
        nav = QRect(_MARGIN, top, _NAV_W, body_h)
        files_x = nav.right() + 1 + _GAP
        files = QRect(files_x, top, 78, body_h)
        right_x = files.right() + 1 + _GAP
        right_w = w - _MARGIN - right_x
        editor_h = body_h * 3 // 5
        editor = QRect(right_x, top, right_w, editor_h)
        terminal = QRect(right_x, editor.bottom() + 1 + _GAP, right_w, body_h - editor_h - _GAP)
        bar = QRect(_MARGIN, bar_y, w - 2 * _MARGIN, _BAR_H)
        return {"nav": nav, "files": files, "editor": editor, "terminal": terminal, "bar": bar}

    def regions(self) -> dict[str, QRect]:
        """Named rectangles the preview paints in one token each; tests sample their centres."""
        f = self._frames()
        nav, files, editor, terminal, bar = f["nav"], f["files"], f["editor"], f["terminal"], f["bar"]
        regions = {
            "bg": QRect(files.right() + 1, files.top() + 20, _GAP, 10),
            "nav": QRect(nav.x() + 6, nav.bottom() - 14, nav.width() - 12, 8),
            "active_pill": QRect(nav.x() + 5, nav.y() + 8, nav.width() - 10, 12),
            "nav_idle": QRect(nav.x() + 12, nav.y() + 28, 26, 3),
            "pane_border": QRect(files.x(), files.y() + 12, 1, files.height() - 24),
            "pane": QRect(files.x() + 8, files.bottom() - 16, files.width() - 16, 8),
            "files_line": QRect(files.x() + 8, files.y() + 10, 40, 4),
            "focus_border": QRect(editor.x(), editor.y() + 10, 2, editor.height() - 20),
            "tab_active": QRect(editor.x() + 6, editor.y() + 5, 40, 10),
            "editor_line1": QRect(editor.x() + 10, editor.y() + 21, 90, 4),
            "editor_line2": QRect(editor.x() + 10, editor.y() + 29, 64, 4),
            "terminal_prompt": QRect(terminal.x() + 8, terminal.y() + 8, 54, 4),
            "bar": QRect(bar.center().x() - 20, bar.y() + 4, 40, bar.height() - 8),
            "bar_view": QRect(bar.x(), bar.y(), 44, bar.height()),
            "bar_theme": QRect(bar.right() - 98, bar.y(), 44, bar.height()),
            "bar_host": QRect(bar.right() - 44, bar.y(), 45, bar.height()),
        }
        slot_w = (self.width() - 2 * _MARGIN) // 7
        for i in range(7):
            regions[f"swatch{i}"] = QRect(_MARGIN + i * slot_w, _SLOT_Y, slot_w, _SLOT_H)
        return regions

    # -- painting --------------------------------------------------------------------------

    @staticmethod
    def _box(p: QPainter, rect: QRect, fill: QColor, border: QColor, width: int = 1) -> None:
        """A rounded pane: the border colour underneath, the fill inset by ``width``."""
        outer = QPainterPath()
        outer.addRoundedRect(QRectF(rect), _RADIUS, _RADIUS)
        p.fillPath(outer, border)
        inner = QPainterPath()
        inner.addRoundedRect(QRectF(rect).adjusted(width, width, -width, -width), _RADIUS - 1, _RADIUS - 1)
        p.fillPath(inner, fill)

    @staticmethod
    def _pill(p: QPainter, rect: QRect, color: QColor) -> None:
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect), rect.height() / 2, rect.height() / 2)
        p.fillPath(path, color)

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt override)
        tokens = self.tokens()

        def color(key: str) -> QColor:
            return QColor(tokens[key])

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), color("bg_primary"))
        self._draw_title(p, color)

        f = self._frames()
        r = self.regions()

        self._box(p, f["nav"], color("bg_secondary"), color("border_color"))
        self._pill(p, r["active_pill"], color("accent_gold"))
        for i in range(3):
            p.fillRect(r["nav_idle"].translated(0, i * 10), color("fg_muted"))

        self._box(p, f["files"], color("bg_primary"), color("border_color"))
        p.fillRect(r["files_line"], color("accent_gold"))
        p.fillRect(r["files_line"].translated(0, 9).adjusted(0, 0, -10, 0), color("fg_secondary"))

        self._box(p, f["editor"], color("bg_primary"), color("accent_gold"), width=2)
        self._pill(p, r["tab_active"], color("accent_gold"))
        p.fillRect(r["editor_line1"], color("fg_primary"))
        p.fillRect(r["editor_line2"], color("fg_secondary"))

        self._box(p, f["terminal"], color("bg_primary"), color("border_color"))
        p.fillRect(r["terminal_prompt"], color("fg_secondary"))

        bar = f["bar"]
        self._box(p, bar, color("bg_secondary"), color("border_color"))
        self._segment(p, r["bar_view"], color("accent_gold"), right_side=False)
        self._segment(p, r["bar_theme"], color("accent_cyan"), right_side=True)
        self._segment(p, r["bar_host"], color("accent_lime"), right_side=True)

        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        slots = get_palette(self._name)
        for i in range(7):
            p.fillRect(r[f"swatch{i}"], QColor(slots[i]))
        p.end()

    @staticmethod
    def _segment(p: QPainter, rect: QRect, fill: QColor, *, right_side: bool) -> None:
        """A powerline segment: a box with a chevron on its inner side."""
        r = QRectF(rect)
        a = 5.0
        mid = r.center().y()
        if right_side:
            pts = [QPointF(r.left(), r.top()), QPointF(r.right() + 1, r.top()), QPointF(r.right() + 1, r.bottom() + 1),
                   QPointF(r.left(), r.bottom() + 1), QPointF(r.left() - a, mid)]
        else:
            pts = [QPointF(r.left(), r.top()), QPointF(r.right() + 1, r.top()), QPointF(r.right() + 1 + a, mid),
                   QPointF(r.right() + 1, r.bottom() + 1), QPointF(r.left(), r.bottom() + 1)]
        path = QPainterPath()
        path.addPolygon(QPolygonF(pts))
        p.fillPath(path, fill)

    def _draw_title(self, painter: QPainter, color) -> None:
        title = QFont(self.font())
        title.setBold(True)
        title.setPixelSize(TYPE["nav_item"])
        painter.setFont(title)
        painter.setPen(color("accent_gold"))
        painter.drawText(_MARGIN, 20, "ᛞ Aether")
        painter.setPen(color("fg_secondary"))
        painter.drawText(self.width() // 2, 20, self._name)
