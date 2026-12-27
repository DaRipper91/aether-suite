"""Map view: a folder as a treemap, an inspector beside it and a terminal that follows along.

Rename, move, new folder, trash and undo go through ``aether.moves``: each shows its plan first and
changes nothing until Apply. The one thing sent anywhere else is ``cd`` to its own terminal, and only
while that shell is idle with an empty line.
"""
from __future__ import annotations

import contextlib
import html
import os
import shlex
import threading
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QObject,
    QPointF,
    QRectF,
    QRunnable,
    QStorageInfo,
    Qt,
    QThreadPool,
    QTimer,
    QUrl,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QCursor, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTextBrowser,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from aether import moves
from aether.agentcfg.leftovers import find_leftovers
from aether.agentcfg.registry import load_tools
from aether.agentcfg.routes import build as build_routes
from aether.config.settings import SettingsStore
from aether.core.bus import SignalBus
from aether.mapview import layout, snapshot
from aether.mapview.agentfiles import collect as collect_agent_files
from aether.mapview.agentfiles import folders
from aether.mapview.chain import Chain
from aether.mapview.chain import build as build_chain
from aether.mapview.graph import MAX_DEPTH, walk
from aether.mapview.marks import cycles, duplicates
from aether.mapview.observed import observed_files
from aether.mapview.overlay import STALE_DAYS, age_days, git_changes
from aether.mapview.preview import preview
from aether.mapview.reviewdata import review
from aether.mapview.scan import Node, scan
from aether.mapview.treemap import squarify
from aether.mapview.whereused import LIMIT, associated, where_used
from aether.moves import kdeconnect, prefs, upkeep
from aether.moves.types import PhoneCopyOp
from aether.moves.zones import DRIVES, under
from aether.refs.index import DEFAULT_DB, RefIndex
from aether.sorter.suggest import suggest
from aether.theme.tokens import GEOMETRY, Theme
from aether.ui.glass import PaneFrame
from aether.ui.motion import Motion
from aether.ui.views.map_agents import AgentFilesWidget
from aether.ui.views.map_graph import DiagramWidget
from aether.ui.views.map_moves import PlanDialog
from aether.ui.views.map_review import ReviewWidget
from aether.ui.views.map_routes import AgentPathsWidget
from aether.ui.views.map_trash import TrashDialog
from aether.ui.workspace.terminal import TerminalWidget

HOME = str(Path.home())
MAX_BOXES = 150          # smaller entries are folded into one "more" box
WAIT_MS = 15_000
MIN_W, MIN_H = 92, 40    # a box smaller than this cannot show its name and size; it is listed instead
LIST_W, ROW_H = 280, 24
MENU_ROWS = 30                      # subfolders listed in a drop menu before the picker takes over
GLIDE_MS, FLASH_MS = 180, 700        # one-off motion after an action, never a running clock


def _short(p: str) -> str:
    return "~" + p[len(HOME):] if p == HOME or p.startswith(HOME + os.sep) else p


def human(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def drive_folders(volumes=None) -> list[str]:
    """Where other drives are mounted right now."""
    volumes = QStorageInfo.mountedVolumes() if volumes is None else volumes
    return sorted(v.rootPath() for v in volumes if any(under(v.rootPath(), d) for d in DRIVES))


def pick_folder(parent: QWidget, title: str, start: str) -> str:
    """A folder picker with every mounted drive one click away. "" when cancelled."""
    dialog = QFileDialog(parent, title, start)
    dialog.setFileMode(QFileDialog.FileMode.Directory)
    dialog.setOptions(QFileDialog.Option.ShowDirsOnly | QFileDialog.Option.DontUseNativeDialog)
    dialog.setSidebarUrls([QUrl.fromLocalFile(p) for p in (HOME, *drive_folders())])
    return dialog.selectedFiles()[0] if dialog.exec() else ""


def subfolders(folder: str) -> list[str]:
    """The visible folders directly inside ``folder``, by name. Links are left out."""
    try:
        with os.scandir(folder) as found:
            return sorted((e.path for e in found if e.is_dir(follow_symlinks=False) and not e.name.startswith(".")),
                          key=str.casefold)
    except OSError:
        return []


class TreemapWidget(QWidget):
    """One folder level. Click selects; double-click or Enter opens; Backspace goes up."""

    selected = Signal(object)    # Node
    opened = Signal(object)      # Node (a folder)
    up = Signal()
    action = Signal(str)         # "rename", "move", "mkdir", "trash" or "undo"
    dragged = Signal(object, object)     # Node dropped on a folder's Node

    KEYS = {Qt.Key.Key_R: "rename", Qt.Key.Key_M: "move", Qt.Key.Key_N: "mkdir", Qt.Key.Key_Delete: "trash",
            Qt.Key.Key_T: "trash"}      # a Mac keyboard's "delete" is Backspace

    def __init__(self, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._nodes: list[Node] = []
        self._boxes: list[tuple[QRectF, Node]] = []
        self._current = -1
        self.hidden_count = 0
        self.protected: set[str] = set()   # paths the user marked; drawn with a padlock
        self._big = 0                      # boxes drawn by size; those after are rows in the side list
        self._scroll, self._list = 0, QRectF()
        self._pressed, self._press_at, self._drag_to = -1, QPointF(), None     # _drag_to: pointer while dragging
        self._overlay = ""                 # "", "git", "age", "dups" or "cycles"
        self._git: dict[str, str] = {}
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Treemap")
        self.setMouseTracking(True)
        self.setMinimumSize(240, 160)
        self.animate = True                # the "Action animations" setting
        self._folder, self._sizes = "", {}
        self._from: dict[str, QRectF] = {}
        self._changed: set[str] = set()
        self._drop_on = -1                 # the folder box under that drag
        self._drop_hint = False            # a file from outside is being dragged over the Map
        self._glide = self._motion(GLIDE_MS)
        self._flash = self._motion(FLASH_MS)

    def _motion(self, ms: int) -> QVariantAnimation:
        animation = QVariantAnimation(self)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setDuration(ms)
        animation.valueChanged.connect(lambda _v: self.update())
        animation.finished.connect(self.update)
        return animation

    def _set_motion(self, folder: Node, before: dict[str, QRectF]) -> None:
        """Where each box starts from, and which ones are new or resized since this folder was last shown."""
        sizes = {n.path: n.size for n in folder.children}
        same, old = folder.path == self._folder, self._sizes
        self._changed = {p for p, size in sizes.items() if old.get(p) != size} if same and old else set()
        self._folder, self._sizes = folder.path, sizes
        self._glide.stop()
        self._flash.stop()
        if not self.animate or not self.isVisible():
            return
        opened = before.get(folder.path)             # going into a folder: its contents grow out of its box
        self._from = {}
        for rect, node in self._boxes:
            if node.path in before and same:
                self._from[node.path] = before[node.path]
            elif opened is not None:
                sx, sy = opened.width() / max(self.width(), 1), opened.height() / max(self.height(), 1)
                self._from[node.path] = QRectF(opened.x() + rect.x() * sx, opened.y() + rect.y() * sy,
                                               rect.width() * sx, rect.height() * sy)
            else:
                self._from[node.path] = rect.adjusted(rect.width() * 0.06, rect.height() * 0.06,
                                                      -rect.width() * 0.06, -rect.height() * 0.06)
        self._glide.start()
        if self._changed:
            self._flash.start()

    def _moving(self, rect: QRectF, path: str) -> QRectF:
        """``rect`` part of the way from where its box was, while the glide runs."""
        start = self._from.get(path)
        if start is None or self._glide.state() != QVariantAnimation.State.Running:
            return rect
        t = 1 - (1 - float(self._glide.currentValue())) ** 3          # ease out
        return QRectF(start.x() + (rect.x() - start.x()) * t, start.y() + (rect.y() - start.y()) * t,
                      start.width() + (rect.width() - start.width()) * t,
                      start.height() + (rect.height() - start.height()) * t)

    def set_drop_hint(self, on: bool, pos: QPointF | None = None) -> None:
        under_pointer = self._at(pos) if on and pos is not None else -1
        if under_pointer >= 0 and self._boxes[under_pointer][1].kind != "dir":
            under_pointer = -1
        if (on, under_pointer) != (self._drop_hint, self._drop_on):
            self._drop_hint, self._drop_on = on, under_pointer
            self.update()

    def folder_at(self, pos: QPointF) -> str:
        """The folder a file dropped at ``pos`` goes into: the box under it, else the folder shown."""
        index = self._at(pos)
        return self._boxes[index][1].path if index >= 0 and self._boxes[index][1].kind == "dir" else self._folder

    def show_folder(self, folder: Node) -> None:
        before = {node.path: rect for rect, node in self._boxes}
        self._nodes = folder.children[:MAX_BOXES]
        self.hidden_count = len(folder.children) - len(self._nodes)
        self._current = -1
        self._scroll = 0
        self._drop_drag()
        self._layout()
        self._set_motion(folder, before)
        self.update()

    @property
    def overlay(self) -> str:
        return self._overlay

    def set_overlay(self, name: str, git: dict[str, str] | None = None) -> None:
        self._overlay, self._git = name, git or {}
        self.update()

    def guard(self, node: Node) -> str:
        """"protected", "inside protected" or "": what the padlock on a box means."""
        if node.path in self.protected:
            return "protected"
        return "inside protected" if any(node.path.startswith(p + os.sep) for p in self.protected) else ""

    def set_protected(self, paths) -> None:
        self.protected = set(paths)
        self.update()

    def _paint_lock(self, p: QPainter, rect: QRectF, own: bool) -> None:
        """A padlock at the right of ``rect``'s top line: solid when this item itself is protected."""
        colour = self._theme.qcolor("accent_gold")
        x, y = rect.right() - 17, rect.top() + 6
        p.setPen(QPen(colour, 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(x + 2, y, 7, 10), 0, 180 * 16)
        p.setBrush(colour if own else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(x, y + 5, 11, 8), 2, 2)

    def mark(self, node: Node) -> str:
        """The words the current overlay puts on a box; empty when it has nothing to say."""
        if self._overlay == "age":
            stale = node.mtime and age_days(node.mtime) >= STALE_DAYS
            return f"untouched {age_days(node.mtime)} days" if stale else ""
        return self._git.get(node.path, "") if self._overlay else ""

    def boxes(self) -> list[tuple[QRectF, Node]]:
        return self._boxes

    def _layout(self) -> None:
        """Boxes by size for as many as stay readable; the rest as named rows that scroll."""
        nodes = self._nodes
        # Empty and unscanned entries still need a box to click, so each gets a small share.
        floor = max(sum(n.size for n in nodes) * 0.004, 1)
        rects: list = []
        width = self.width()
        for count in range(len(nodes), -1, -1):
            width = self.width() - (0 if count == len(nodes) else min(LIST_W, self.width() // 2))
            rects = squarify([max(n.size, floor) for n in nodes[:count]], (0, 0, width, self.height()))
            if all(w >= MIN_W and h >= MIN_H for _x, _y, w, h in rects):
                break
        self._big = len(rects)
        self._list = QRectF(width, 0, self.width() - width, self.height())
        rows = len(nodes) - self._big
        self._scroll = max(0, min(self._scroll, rows * ROW_H - self.height()))
        self._boxes = [(QRectF(*r), n) for r, n in zip(rects, nodes, strict=False)]
        self._boxes += [(QRectF(width, i * ROW_H - self._scroll, self._list.width(), ROW_H), n)
                        for i, n in enumerate(nodes[self._big:])]

    def wheelEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        if self._big < len(self._boxes) and self._list.contains(event.position()):
            self._scroll -= event.angleDelta().y() // 2
            self._layout()
            self.update()
        else:
            super().wheelEvent(event)

    def _reveal(self, index: int) -> None:
        """Scroll the list so a row chosen with the keyboard is in view."""
        if index < self._big:
            return
        top = (index - self._big) * ROW_H
        self._scroll = max(min(self._scroll, top), top + ROW_H - self.height())
        self._layout()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._layout()
        super().resizeEvent(event)

    def _fill(self, node: Node) -> str:
        if node.note == "broken link":
            return "accent_crimson"
        if node.note == "secret" or self.mark(node):
            return "accent_amber"
        if self._overlay:
            return "fg_muted"                 # everything unmarked steps back
        return {"dir": "accent_cyan", "link": "accent_lime"}.get(node.kind, "fg_secondary")

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's spelling
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(self._theme.font())
        radius = GEOMETRY["radius_button"]
        for index, (final, node) in enumerate(self._boxes):
            rect = self._moving(final, node.path)
            inner = rect.adjusted(1.5, 1.5, -1.5, -1.5)
            if inner.width() <= 0 or inner.height() <= 0:
                continue
            colour = self._theme.qcolor(self._fill(node))
            ground = self._theme.qcolor(self._fill(node))
            ground.setAlphaF(0.16)
            p.setBrush(ground)
            chosen = index == self._current
            pen = QPen(self._theme.qcolor("accent_gold") if chosen else colour, 3 if chosen else 1)
            if node.note in ("not scanned", "no access", "partial", "broken link"):
                pen.setStyle(Qt.PenStyle.DashLine)   # state is carried by shape as well as colour
            p.setPen(pen)
            p.drawRoundedRect(inner, radius, radius)
            if index >= self._big:                       # a list row: name on the left, size on the right
                metrics = p.fontMetrics()
                guard = self.guard(node)
                if guard:
                    self._paint_lock(p, inner.adjusted(0, (inner.height() - 26) / 2, 0, 0), guard == "protected")
                text = inner.adjusted(8, 0, -26 if guard else -8, 0)
                detail = self.mark(node) or node.note or human(node.size)
                room = min(metrics.horizontalAdvance(detail), int(text.width() * 0.45))
                p.setPen(self._theme.qcolor("fg_secondary"))
                p.drawText(text, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                           metrics.elidedText(detail, Qt.TextElideMode.ElideRight, room + 1))
                p.setPen(self._theme.qcolor("fg_primary"))
                title = node.name + ("/" if node.kind == "dir" else " →" if node.kind == "link" else "")
                p.drawText(text, Qt.AlignmentFlag.AlignVCenter,
                           metrics.elidedText(title, Qt.TextElideMode.ElideMiddle, int(text.width() - room - 8)))
                continue
            guard = self.guard(node)
            if guard:
                self._paint_lock(p, inner, guard == "protected")
            if inner.width() < 40 or inner.height() < 18:
                continue
            text = inner.adjusted(6, 3, -22 if guard else -6, -3)
            metrics = p.fontMetrics()
            p.setPen(self._theme.qcolor("fg_primary"))
            title = node.name + ("/" if node.kind == "dir" else " →" if node.kind == "link" else "")
            p.drawText(QPointF(text.left(), text.top() + metrics.ascent()),
                       metrics.elidedText(title, Qt.TextElideMode.ElideMiddle, int(text.width())))
            if text.height() >= metrics.height() * 2:
                p.setPen(self._theme.qcolor("fg_secondary"))
                detail = self.mark(node) or node.note or human(node.size)
                if guard and text.height() >= metrics.height() * 3:
                    p.drawText(QPointF(text.left(), text.top() + metrics.height() * 2 + metrics.ascent()),
                               metrics.elidedText(guard, Qt.TextElideMode.ElideRight, int(text.width())))
                p.drawText(QPointF(text.left(), text.top() + metrics.height() + metrics.ascent()),
                           metrics.elidedText(detail, Qt.TextElideMode.ElideRight, int(text.width())))
        self._paint_flash(p)
        self._paint_drag(p)
        if self._drop_hint:
            wash = self._theme.qcolor("accent_gold")
            wash.setAlphaF(0.14)
            p.setBrush(wash)
            p.setPen(QPen(self._theme.qcolor("accent_gold"), 3, Qt.PenStyle.DashLine))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(3, 3, -3, -3), radius, radius)
            p.setPen(self._theme.qcolor("fg_primary"))
            into = QRectF(self.rect())
            name = os.path.basename(self._folder)
            if 0 <= self._drop_on < len(self._boxes):
                into, node = self._boxes[self._drop_on]
                name = node.name
                p.setPen(QPen(self._theme.qcolor("accent_gold"), 3))
                p.drawRoundedRect(into.adjusted(2, 2, -2, -2), radius, radius)
                p.setPen(self._theme.qcolor("fg_primary"))
            p.drawText(into, Qt.AlignmentFlag.AlignCenter,
                       p.fontMetrics().elidedText(f"Drop into {name}/", Qt.TextElideMode.ElideMiddle,
                                                  int(into.width())))
        p.end()

    def _paint_flash(self, p: QPainter) -> None:
        """A fading gold frame round whatever an action added or resized."""
        if self._flash.state() != QVariantAnimation.State.Running:
            return
        fade = 1 - float(self._flash.currentValue())
        frame, wash = self._theme.qcolor("accent_gold"), self._theme.qcolor("accent_gold")
        frame.setAlphaF(fade)
        wash.setAlphaF(0.3 * fade)
        p.setPen(QPen(frame, 3))
        p.setBrush(wash)
        for rect, node in self._boxes:
            if node.path in self._changed:
                p.drawRoundedRect(self._moving(rect, node.path).adjusted(2, 2, -2, -2),
                                  GEOMETRY["radius_button"], GEOMETRY["radius_button"])

    def select_index(self, index: int) -> None:
        if 0 <= index < len(self._boxes):
            self._current = index
            self._reveal(index)
            self.update()
            self.selected.emit(self._boxes[index][1])

    def _at(self, pos: QPointF) -> int:
        return next((i for i, (r, _n) in enumerate(self._boxes) if r.contains(pos)), -1)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._drop_drag()
        if event.button() != Qt.MouseButton.LeftButton:
            self.select_index(self._at(event.position()))
            return
        self._pressed, self._press_at = self._at(event.position()), event.position()
        self.select_index(self._pressed)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        start, end, dragging = self._pressed, self._at(event.position()), self._drag_to is not None
        self._drop_drag()
        if dragging and self._takes(start, end):
            self.dragged.emit(self._boxes[start][1], self._boxes[end][1])

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        if self._pressed < 0 or not event.buttons() & Qt.MouseButton.LeftButton:
            return
        far = (event.position() - self._press_at).manhattanLength() >= QApplication.startDragDistance()
        if self._drag_to is None and not far:
            return                                  # a click with a shaky hand is not a drag
        self._drag_to = event.position()
        over = self._takes(self._pressed, self._at(self._drag_to))
        self.setCursor(Qt.CursorShape.DragMoveCursor if over else Qt.CursorShape.ClosedHandCursor)
        self.update()

    def _takes(self, start: int, end: int) -> bool:
        """Whether box ``end`` is somewhere box ``start`` can be dropped."""
        return 0 <= start < len(self._boxes) and 0 <= end < len(self._boxes) and start != end \
            and self._boxes[end][1].kind == "dir"

    def _drop_drag(self) -> None:
        self._pressed, self._drag_to = -1, None
        self.unsetCursor()
        self.update()

    def _paint_drag(self, p: QPainter) -> None:
        """The held item as a tag beside the pointer, and the folder that would take it."""
        if self._drag_to is None or not 0 <= self._pressed < len(self._boxes):
            return
        radius = GEOMETRY["radius_button"]
        rect, node = self._boxes[self._pressed]
        dim = self._theme.qcolor("bg_primary")
        dim.setAlphaF(0.55)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(dim)
        p.drawRoundedRect(rect.adjusted(1.5, 1.5, -1.5, -1.5), radius, radius)      # lifted out of its place
        end = self._at(self._drag_to)
        onto = ""
        if self._takes(self._pressed, end):
            glow = self._theme.qcolor("accent_gold")
            glow.setAlphaF(0.3)
            p.setBrush(glow)
            p.setPen(QPen(self._theme.qcolor("accent_gold"), 3))
            p.drawRoundedRect(self._boxes[end][0].adjusted(2, 2, -2, -2), radius, radius)
            onto = f"  → {self._boxes[end][1].name}/"
        metrics = p.fontMetrics()
        text = metrics.elidedText(node.name + onto, Qt.TextElideMode.ElideMiddle, max(self.width() - 40, 60))
        tag = QRectF(self._drag_to.x() + 14, self._drag_to.y() + 14, metrics.horizontalAdvance(text) + 18,
                     metrics.height() + 10)
        tag.moveLeft(max(0, min(tag.left(), self.width() - tag.width())))       # stays inside the map
        tag.moveTop(max(0, min(tag.top(), self.height() - tag.height())))
        p.setBrush(self._theme.qcolor("bg_tertiary"))
        p.setPen(QPen(self._theme.qcolor("accent_gold"), 2))
        p.drawRoundedRect(tag, radius, radius)
        p.setPen(self._theme.qcolor("fg_primary"))
        p.drawText(tag, Qt.AlignmentFlag.AlignCenter, text)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        index = self._at(event.position())
        if index >= 0 and self._boxes[index][1].kind == "dir":
            self.opened.emit(self._boxes[index][1])

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.ToolTip:
            index = self._at(QPointF(event.pos()))
            if index >= 0:
                node = self._boxes[index][1]
                tip = f"{node.name}\n{node.note or human(node.size)}"
                QToolTip.showText(event.globalPos(), f"{tip}\n{self.guard(node)}".rstrip(), self)
            return True
        return super().event(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        key = event.key()
        if key == Qt.Key.Key_Escape and self._drag_to is not None:
            self._drop_drag()                        # let go without moving anything
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Up) and self._boxes:
            step = 1 if key in (Qt.Key.Key_Right, Qt.Key.Key_Down) else -1
            self.select_index((max(self._current, 0 if step > 0 else 1) + (step if self._current >= 0 else 0))
                              % len(self._boxes))
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if 0 <= self._current < len(self._boxes) and self._boxes[self._current][1].kind == "dir":
                self.opened.emit(self._boxes[self._current][1])
        elif key == Qt.Key.Key_Backspace:
            self.up.emit()
        elif key == Qt.Key.Key_Z and event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            self.action.emit("undo")
        elif key in self.KEYS and not event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            self.action.emit(self.KEYS[key])
        else:
            super().keyPressEvent(event)


class _Signals(QObject):
    scanned = Signal(object, int)
    found = Signal(object, int)
    walked = Signal(object, int)
    sorted = Signal(object, int)
    agents = Signal(object)
    job = Signal(str, object, int)     # kind, result, serial
    progress = Signal(str)             # the name being copied to a phone


class _Job(QRunnable):
    """One slow read off the window's thread; its result or error comes back on ``_Signals.job``."""

    def __init__(self, kind: str, work, serial: int, signals: _Signals) -> None:
        super().__init__()
        self.kind, self.work, self.serial, self.signals = kind, work, serial, signals

    def run(self) -> None:
        try:
            result: object = self.work()
        except Exception as exc:  # noqa: BLE001 - shown to the user, not raised on a pool thread
            result = exc
        with contextlib.suppress(RuntimeError):      # the view closed while we worked
            self.signals.job.emit(self.kind, result, self.serial)


class _ScanTask(QRunnable):
    def __init__(self, root: str, serial: int, cancel: threading.Event, signals: _Signals) -> None:
        super().__init__()
        self._root, self._serial, self._cancel, self._signals = root, serial, cancel, signals

    def run(self) -> None:
        try:
            result: object = scan(self._root, cancelled=self._cancel.is_set)
        except Exception as exc:  # noqa: BLE001 - shown to the user, not swallowed
            result = exc
        self._signals.scanned.emit(result, self._serial)


class _RefsTask(QRunnable):
    def __init__(self, path: str | None, folder: str | None, db: str, serial: int,
                 signals: _Signals) -> None:
        super().__init__()
        self._path, self._folder = path, folder      # None: that lookup was not asked for
        self._db, self._serial, self._signals = db, serial, signals

    def run(self) -> None:
        try:
            result: object = (associated(self._folder, self._db) if self._folder else None,
                              where_used(self._path, self._db) if self._path else None)
        except Exception as exc:  # noqa: BLE001 - shown to the user, not swallowed
            result = exc
        self._signals.found.emit(result, self._serial)


class _WalkTask(QRunnable):
    def __init__(self, path: str, depth: int, db: str, serial: int, signals: _Signals) -> None:
        super().__init__()
        self._path, self._depth, self._db = path, depth, db
        self._serial, self._signals = serial, signals

    def run(self) -> None:
        try:
            result: object = walk(self._path, self._depth, self._db)
        except Exception as exc:  # noqa: BLE001 - shown to the user, not swallowed
            result = exc
        self._signals.walked.emit(result, self._serial)


class _SortTask(QRunnable):
    def __init__(self, path: str, serial: int, signals: _Signals) -> None:
        super().__init__()
        self.path, self.serial, self.signals = path, serial, signals

    def run(self) -> None:
        try:
            result: object = suggest(self.path)
        except Exception as exc:  # noqa: BLE001 - shown in the inspector, not raised on a pool thread
            result = exc
        with contextlib.suppress(RuntimeError):      # the view closed while we worked
            self.signals.sorted.emit(result, self.serial)


class _AgentsTask(QRunnable):
    def __init__(self, signals: _Signals) -> None:
        super().__init__()
        self.signals = signals

    def run(self) -> None:
        try:
            result: object = collect_agent_files()
        except Exception as exc:  # noqa: BLE001 - shown in the status line, not raised on a pool thread
            result = exc
        with contextlib.suppress(RuntimeError):      # the view closed while we worked
            self.signals.agents.emit(result)


class MapView(QWidget):
    def __init__(self, settings: SettingsStore, theme: Theme, bus: SignalBus,
                 root: str | None = None, refs_db: str | Path = DEFAULT_DB) -> None:
        super().__init__()
        self._settings, self._theme, self._bus = settings, theme, bus
        self._fixed_root = root
        self._refs_db = str(refs_db)
        self._refs_pool = QThreadPool(self)  # its own, so a lookup never waits behind a scan
        self._refs_pool.setMaxThreadCount(1)
        self._shown: Node | None = None
        self._shown_html = ""
        self._refs_serial = 0
        self._walk_serial = 0
        self._trail: list[Node] = []        # root ... current folder
        self._terminal: TerminalWidget | None = None
        self._serial = 0
        self._started = False
        self._closed = False
        self._cancel = threading.Event()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._signals = _Signals(self)     # owned by the view, so Qt frees it in order
        self._signals.scanned.connect(self._on_scanned)
        self._signals.found.connect(self._on_found)
        self._signals.walked.connect(self._on_walked)
        self._signals.sorted.connect(self._on_sorted)
        self._signals.agents.connect(self._on_agents)
        self._signals.job.connect(self._on_job)
        self._signals.progress.connect(lambda name: self._status.setText(f"Copying {name}…"))
        self._job_serials = dict.fromkeys(("marks", "paths", "review", "observed", "plan", "apply", "leftovers",
                                           "autoempty", "phones", "phone-mount", "snapshot",
                                           "compare"), 0)
        self._phone_pool = QThreadPool(self)     # a copy to a phone can take minutes; nothing waits behind it
        self._phone_pool.setMaxThreadCount(1)
        self._phones: dict[str, str] = {}        # paired and reachable: id -> name
        self._copy_cancel = threading.Event()
        self._offers: list[tuple] = []          # what the "do it" links in the inspector stand for
        self.trash_dialog: TrashDialog | None = None
        self.busy_paths = lambda: []          # files open elsewhere in the window; set by the main window
        self.plan_dialog: PlanDialog | None = None
        self._applying = False
        self._after_scan = ""              # how the last change went, shown again once the rescan is drawn
        self.setAcceptDrops(True)          # drop a file: where should it go?

        self._crumbs = QHBoxLayout()
        self._crumbs.setSpacing(4)
        self._status = QLabel("")
        self._status.setAccessibleName("Map status")
        self._status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)   # never widens the pane
        self._status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._overlay = QComboBox()
        self._overlay.setAccessibleName("Overlay")
        for label, key in (("No overlay", ""), ("Git changes", "git"), ("Age", "age"),
                           ("Duplicates", "dups"), ("Reference loops", "cycles"), ("Layout rules", "layout")):
            self._overlay.addItem(label, key)
        self._overlay.currentIndexChanged.connect(self._apply_overlay)
        rescan = QPushButton("Rescan")
        rescan.clicked.connect(self.rescan)
        rescan.clicked.connect(lambda: self._load_agents() if self._agents_on.isChecked() else None)
        self._follow = QCheckBox("Terminal follows")
        self._follow.setChecked(True)

        self._where = QCheckBox("Where used")     # off by default
        self._where.toggled.connect(self._on_where_toggled)

        self._assoc = QCheckBox("Associated folders")     # off by default
        self._assoc.toggled.connect(self._on_where_toggled)

        self._as_diagram = QCheckBox("Diagram")
        self._as_diagram.toggled.connect(self._on_diagram_toggled)
        self._depth = QSpinBox()
        self._depth.setAccessibleName("Diagram depth")
        self._depth.setRange(1, MAX_DEPTH)
        self._depth.setValue(2)
        self._depth.setPrefix("depth ")
        self._depth.setEnabled(False)
        self._depth.valueChanged.connect(self._draw_diagram)
        self._diagram_of = ""
        self._chain_on = QCheckBox("Chain")        # how the master instruction files flow
        self._chain_on.toggled.connect(self._on_chain_toggled)
        self._chain: Chain | None = None
        self._agents_on = QCheckBox("Agent files")   # only what the agents use, and who uses it
        self._agents_on.toggled.connect(self._on_agents_toggled)
        self._agents_loaded = self._agents_loading = False
        self._paths_on = QCheckBox("Paths")        # the route each agent takes to a file
        self._paths_on.toggled.connect(self._on_paths_toggled)
        self._review_on = QCheckBox("Review")      # one document, walked through
        self._review_on.toggled.connect(self._on_review_toggled)

        # Two rows: one is where you are, one is how you look at it. A single row was wider than the pane.
        bar = QHBoxLayout()
        bar.addLayout(self._crumbs)
        bar.addWidget(self._status, 1)
        bar.addWidget(rescan)
        self._toggles = QHBoxLayout()
        for widget in (self._follow, self._where, self._assoc, self._overlay):
            self._toggles.addWidget(widget)
        self._toggles.addStretch(1)
        self._pages = QHBoxLayout()               # what is drawn in place of the boxes
        for widget in (self._as_diagram, self._depth, self._chain_on, self._agents_on, self._paths_on,
                       self._review_on):
            self._pages.addWidget(widget)
        self._pages.addStretch(1)

        self._map = TreemapWidget(theme)
        self._map.animate = bool(settings.get("appearance", "action_animations"))
        self._map.selected.connect(self._on_selected)
        self._map.opened.connect(self.open_folder)
        self._map.up.connect(self.go_up)
        self._map.action.connect(self.act)
        self._map.dragged.connect(self._on_dragged)

        self._actions = QHBoxLayout()             # everything here shows a plan first
        self.action_buttons: dict[str, QPushButton] = {}
        for name, label in (("rename", "Rename"), ("move", "Move to…"), ("mkdir", "New folder"),
                            ("trash", "Trash"), ("undo", "Undo"), ("protect", "Protect"),
                            ("organise", "Organise"), ("leftovers", "Leftovers"), ("cleanup", "Clean up Trash…"),
                            ("phone", "Copy to phone…")):
            button = QPushButton(label)
            button.clicked.connect(lambda _checked=False, n=name: self.act(n))
            self.action_buttons[name] = button
            self._actions.addWidget(button)
        self.snapshot_button = QPushButton("Snapshot")
        shots = QMenu(self.snapshot_button)
        shots.addAction("Take a snapshot of this folder", self.take_snapshot)
        shots.addAction("Compare with the latest snapshot", self.compare_latest)
        shots.addAction("Compare with an older one…", self.choose_snapshot)
        self.snapshot_button.setMenu(shots)
        self.snapshot_button.setToolTip("Record names and sizes before reorganising, and see what changed after")
        self._toggles.insertWidget(self._toggles.count() - 1, self.snapshot_button)   # the action row is full
        self._recover = QPushButton("Interrupted…")
        menu = QMenu(self._recover)
        for name, label in (("finish", "Finish the steps that did not run"), ("rollback", "Undo the steps that ran"),
                            ("dismiss", "I sorted it out by hand")):
            menu.addAction(label, lambda n=name: self.recover(n))
        self._recover.setMenu(menu)
        self._recover.hide()
        self._actions.addWidget(self._recover)
        self.action_buttons["phone"].hide()          # until KDE Connect reports a reachable phone
        self._stop_copy = QPushButton("Cancel copy")
        self._stop_copy.clicked.connect(lambda: self._copy_cancel.set())
        self._stop_copy.hide()
        self._actions.addWidget(self._stop_copy)
        self._actions.addStretch(1)
        self.action_buttons["protect"].setToolTip("Ask before the selected file or folder is moved, or anything "
                                                  "moves into it")
        self.action_buttons["organise"].setToolTip("Link each repo's duplicate CLAUDE.md and GEMINI.md to AGENTS.md")

        self._diagram = DiagramWidget(theme)
        self._diagram.selected.connect(self._on_diagram_selected)
        self._chart_stack = QStackedWidget()
        self._chart_stack.addWidget(self._map)
        self._chart_stack.addWidget(self._diagram)
        self._agents = AgentFilesWidget()
        self._agents.selected.connect(self._on_diagram_selected)
        self._agents.changed.connect(self._summarise_agents)
        self._agents.sessions_wanted.connect(self._load_observed)
        self._chart_stack.addWidget(self._agents)
        self._paths = AgentPathsWidget(theme)
        self._paths.selected.connect(self._on_route_selected)
        self._paths.changed.connect(self._summarise_paths)
        self._chart_stack.addWidget(self._paths)
        self._review = ReviewWidget(theme, Motion(settings, self))
        self._review.selected.connect(self._on_diagram_selected)
        self._chart_stack.addWidget(self._review)

        chart = QWidget()
        column = QVBoxLayout(chart)
        column.setContentsMargins(10, 8, 10, 10)
        column.addLayout(bar)
        column.addLayout(self._toggles)
        column.addLayout(self._pages)
        column.addLayout(self._actions)
        column.addWidget(self._chart_stack, 1)

        self._inspector = QTextBrowser()
        self._inspector.setObjectName("mapInspector")
        self._inspector.setAccessibleName("Inspector")
        self._inspector.setOpenLinks(False)               # links are actions, never pages
        self._inspector.anchorClicked.connect(self._on_link)

        self._term_holder = QWidget()
        holder = QVBoxLayout(self._term_holder)
        holder.setContentsMargins(0, 0, 0, 0)

        top = QSplitter(Qt.Orientation.Horizontal)
        top.addWidget(PaneFrame("Map", chart, theme))
        top.addWidget(PaneFrame("Inspector", self._inspector, theme))
        top.setStretchFactor(0, 1)
        top.setSizes([820, 340])
        top.setChildrenCollapsible(False)

        body = QSplitter(Qt.Orientation.Vertical)
        body.addWidget(top)
        body.addWidget(PaneFrame("Terminal", self._term_holder, theme))
        body.setStretchFactor(0, 3)
        body.setStretchFactor(1, 1)
        body.setSizes([520, 200])
        body.setChildrenCollapsible(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(body)
        self._settings.changed.connect(self._on_setting_changed)

    # --- lifecycle ---------------------------------------------------------------------------
    def root_folder(self) -> str:
        chosen = self._fixed_root or str(self._settings.get("general", "workspace_root"))
        return os.path.abspath(os.path.expanduser(chosen))

    def showEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        """The scan and the shell start the first time the Map is looked at, not at launch."""
        super().showEvent(event)
        if not self._closed:       # asks only this computer's daemon; the phone is not touched
            self._start_job("phones", kdeconnect.phones, self._refs_pool)
        if not self._started and not self._closed:
            self._started = True
            self._terminal = TerminalWidget(self._theme, self._bus, self._term_holder)
            self._term_holder.layout().addWidget(self._terminal)
            self.rescan()
            self._check_interrupted()
            self._start_job("autoempty", upkeep.auto_empty, self._pool)     # does nothing unless switched on

    def rescan(self) -> None:
        if self._closed:
            return
        self._cancel.set()
        self._cancel = threading.Event()
        self._serial += 1
        self._status.setText("Scanning…")
        self._pool.start(_ScanTask(self.root_folder(), self._serial, self._cancel, self._signals))

    def wait(self) -> bool:
        return all(p.waitForDone(WAIT_MS) for p in (self._pool, self._refs_pool, self._phone_pool))

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._closed = True
        for dialog in (self.plan_dialog, self.trash_dialog):
            if dialog is not None:
                dialog.close()
        self._review.close_walk()
        self._cancel.set()
        self._copy_cancel.set()          # a half-made copy is taken back before the thread ends
        self._pool.clear()
        self._refs_pool.clear()
        self._phone_pool.clear()
        self.wait()
        if self._terminal is not None:
            self._terminal.worker.stop()
        super().closeEvent(event)

    def _on_setting_changed(self, category: str, key: str, _value: object) -> None:
        if (category, key) == ("appearance", "action_animations"):
            self._map.animate = bool(_value)
        if category == "general" and key == "workspace_root":
            self.set_root("")            # follow the setting again
        elif category == "appearance":
            self._map.update()

    # --- navigation --------------------------------------------------------------------------
    def _on_scanned(self, result: object, serial: int) -> None:
        if self._closed or serial != self._serial:
            return                              # an older scan finishing late
        if isinstance(result, Exception):
            self._status.setText(f"Scan failed: {result}")
            return
        assert isinstance(result, Node)
        was_at = self._trail[-1].path if self._trail else ""
        trail = [result]
        while was_at.startswith(trail[-1].path + os.sep):   # stay where you were after a rescan
            nxt = next((c for c in trail[-1].children if c.kind == "dir"
                        and (was_at == c.path or was_at.startswith(c.path + os.sep))), None)
            if nxt is None:
                break
            trail.append(nxt)
        self._trail = trail
        self._render()
        if self._after_scan:
            self._status.setText(self._after_scan)
            self._after_scan = ""

    def _apply_overlay(self, *_args) -> None:
        name = self._overlay.currentData()
        folder = self._trail[-1].path if self._trail else ""
        # ponytail: git runs on the window's thread; move it to the pool if a huge repo stalls it
        git = git_changes(folder) if name == "git" and folder else {}
        self._map.set_overlay(name, git)
        if name in ("dups", "cycles", "layout") and folder:     # slow enough to run off-thread
            db, cancel, tree = self._refs_db, self._cancel, self._trail[-1]
            work = (lambda: duplicates(folder, cancel.is_set)) if name == "dups" else (lambda: cycles(folder, db))
            if name == "layout":
                def work(tree=tree):
                    rules = layout.load()
                    return layout.marks(tree, rules), rules.error
            self._status.setText("Comparing…")
            self._start_job("marks", work, self._pool)

    def choose_folder(self) -> None:
        """Point the Map at another folder, until the workspace setting changes."""
        picked = pick_folder(self, "Map which folder?", self.root_folder())
        if picked:
            self.set_root(picked)

    def set_root(self, folder: str) -> None:
        self._fixed_root = folder
        self._trail = []
        if self._started:
            self.rescan()

    def show_where_used(self) -> None:
        self._where.setChecked(True)

    # --- changing things: always a plan first -------------------------------------------------
    def act(self, name: str) -> None:
        folder = self._trail[-1].path if self._trail else ""
        chosen = self._shown.path if self._shown and self._shown.path != folder else ""
        if self._closed or not folder:
            return
        if name == "undo":
            self.plan_undo()
            return
        if name == "cleanup":
            self.trash_dialog = TrashDialog(self)
            self.trash_dialog.open()
            return
        if name == "leftovers":
            self._status.setText("Looking for leftovers…")
            self._start_job("leftovers", lambda: find_leftovers(load_tools()), self._refs_pool)
            return
        if name == "organise":
            self._plan(lambda: moves.plan_organise(folder, busy=list(self.busy_paths())))
            return
        if name == "protect":
            self.toggle_protected(chosen or folder)
            return
        if name == "mkdir":
            text, ok = QInputDialog.getText(self, "New folder", f"Name of the new folder in {_short(folder)}")
            if ok and text:
                self._plan(lambda: moves.plan_mkdir(folder, text))
            return
        if not chosen:
            self._status.setText("Select something first")
        elif name == "phone":
            self.copy_to_phone([chosen])
        elif name == "rename":
            text, ok = QInputDialog.getText(self, "Rename", "New name", text=os.path.basename(chosen))
            if ok and text and text != os.path.basename(chosen):
                self.plan_change("rename", chosen, text)
        elif name == "move":
            dest = pick_folder(self, "Move to which folder?", folder)
            if dest:
                self.plan_change("move", chosen, dest)
        else:
            self.plan_change("trash", chosen)

    # --- snapshots ---------------------------------------------------------------------------
    def take_snapshot(self) -> None:
        if self._trail:
            folder, cancel = self._trail[-1].path, self._cancel
            self._status.setText("Recording…")
            self._start_job("snapshot", lambda: (snapshot.take(folder, cancelled=cancel.is_set), folder)[1],
                            self._refs_pool)

    def compare_latest(self) -> None:
        if not self._trail:
            return
        found = snapshot.saved(self._trail[-1].path)
        if found:
            self.compare_with(found[0])
        else:
            self._status.setText("No snapshot of this folder yet")

    def choose_snapshot(self) -> None:
        picked, _ = QFileDialog.getOpenFileName(self, "Compare with which snapshot?", str(snapshot.default_root()),
                                                "Snapshots (*.json.gz)")
        if picked:
            self.compare_with(Path(picked))

    def compare_with(self, path: Path) -> None:
        cancel = self._cancel
        self._status.setText("Comparing…")
        self._start_job("compare", lambda: snapshot.against(path, cancel.is_set), self._refs_pool)

    def _diff_html(self, old, diff) -> str:
        out = [f"<h3>Since {html.escape(old.taken.replace('T', ' '))}</h3>",
               f"<p>{html.escape(_short(old.folder))}</p>"]
        if diff.partial:
            out.append("<p><b>A folder was too large to read in full, so this may be incomplete.</b></p>")
        if diff.empty:
            out.append("<p>Nothing changed in names, sizes or links.</p>")
        for title, rows in snapshot.lines(diff):
            out.append(f"<h4>{html.escape(title)}</h4><ul>"
                       + "".join(f"<li>{html.escape(r)}</li>" for r in rows) + "</ul>")
        return "".join(out)

    # --- the phone ---------------------------------------------------------------------------
    def copy_to_phone(self, files: list[str]) -> None:
        """Mount the chosen phone, then ask where on it, then show the plan."""
        if self._applying:
            self._status.setText("Still applying the last plan")
            return
        if not self._phones:
            self._status.setText("No paired phone is reachable")
            return
        device = next(iter(self._phones))
        if len(self._phones) > 1:
            names = [f"{name} ({key[:6]})" for key, name in self._phones.items()]
            picked, ok = QInputDialog.getItem(self, "Which phone?", "Copy to", names, 0, False)
            if not ok:
                return
            device = list(self._phones)[names.index(picked)]
        self._status.setText("Mounting the phone…")
        self._start_job("phone-mount", lambda: (files, kdeconnect.storage(device)), self._phone_pool)

    def _phone_mounted(self, files: list[str], storage: str) -> None:
        start = os.path.join(storage, "Download")
        dest = pick_folder(self, "Copy to which folder on the phone?",
                           start if os.path.isdir(start) else storage)
        if not dest:
            self._status.setText("Nothing was copied")
            return
        db, busy = self._refs_db, list(self.busy_paths())

        def work():
            index = RefIndex(db) if os.path.isfile(db) else None     # sqlite stays on this thread
            return moves.plan_phone_copy(files, dest, index=index, busy=busy)

        self._plan(work)

    def toggle_protected(self, path: str) -> None:
        on = path not in prefs.load()["protected"]
        prefs.protect(path, on)
        self._show_protected()
        if self._shown is not None:
            self._inspect(self._shown)
        self._status.setText(f"{_short(path)} is " + ("now protected" if on else "no longer protected"))

    def _show_protected(self) -> None:
        """Padlocks on the boxes, and the button saying what it will do to the selection."""
        self._map.set_protected(prefs.load()["protected"])
        on = self._shown is not None and self._shown.path in self._map.protected
        self.action_buttons["protect"].setText("Unprotect" if on else "Protect")

    def _offer(self, label: str, *action) -> str:
        """A link in the inspector that runs ``action`` when clicked."""
        self._offers.append(action)
        return f"<a href='do:{len(self._offers) - 1}'>{html.escape(label)}</a>"

    def _on_link(self, url) -> None:
        number = url.path()
        if url.scheme() != "do" or not number.isdigit() or int(number) >= len(self._offers):
            return
        kind, *args = self._offers[int(number)]
        if kind == "mkdir":
            self._plan(lambda: moves.plan_mkdir(*args))
        else:
            self.plan_change(kind, *args)

    def _leftovers_html(self, found: dict) -> str:
        out = ["<h3>Leftovers of tools that are not installed</h3><p>Candidates only: a tool run from a "
               "container or AppImage looks uninstalled.</p>"]
        for lo in found["leftovers"]:
            flag = " · <b>holds credentials</b>" if lo.holds_credentials else ""
            out.append(f"<p><b>{html.escape(lo.tool)}</b> {html.escape(_short(str(lo.path)))}<br>"
                       f"{human(lo.size_bytes)}{flag}<br>{self._offer('Put in the Trash', 'trash', str(lo.path))}</p>")
        if not found["leftovers"]:
            out.append("<p>None found.</p>")
        return "".join(out)

    def _on_dragged(self, node: Node, onto: Node) -> None:
        if not [p for p in subfolders(onto.path) if p != node.path]:
            self.plan_change("move", node.path, onto.path)          # nothing inside to choose between
            return
        QTimer.singleShot(0, self, lambda: self._ask_drop([node.path], onto.path, outside=False))

    def _ask_drop(self, files: list[str], folder: str, outside: bool = True) -> None:
        """Something was dropped on a folder: which folder is meant, the one or one inside it?"""
        if self._closed:
            return
        menu = self.drop_menu = QMenu(self)
        what = os.path.basename(files[0]) if len(files) == 1 else f"{len(files)} items"
        menu.addSection(f"Move {what} into…".replace("&", "&&"))
        self._fill_drop(menu, files, folder)
        menu.addSeparator()
        menu.addAction("Another folder…").triggered.connect(lambda: self._pick_drop(files, folder))
        if self._phones:
            menu.addAction("Copy to phone…").triggered.connect(lambda: self.copy_to_phone(files))
        if outside:
            menu.addAction("Suggest where it goes").triggered.connect(lambda: self.sort_file(files[0]))
        menu.addAction("Cancel")
        menu.popup(QCursor.pos())

    def _fill_drop(self, menu: QMenu, files: list[str], folder: str) -> None:
        """``folder`` itself, then what is inside it; a folder with folders of its own opens a flyout."""
        def label(path: str) -> str:
            return f"{os.path.basename(path) or path}/".replace("&", "&&")

        def target(on: QMenu, text: str, path: str) -> None:
            on.addAction(text).triggered.connect(lambda _checked=False: self.plan_move_into(files, path))

        target(menu, f"{label(folder)} (here)", folder)
        inside = [p for p in subfolders(folder) if p not in files]        # never into itself
        for path in inside[:MENU_ROWS]:
            if subfolders(path):
                flyout = menu.addMenu(label(path))
                flyout.aboutToShow.connect(
                    lambda m=flyout, p=path: None if m.actions() else self._fill_drop(m, files, p))
            else:
                target(menu, label(path), path)
        if len(inside) > MENU_ROWS:
            menu.addAction(f"{len(inside) - MENU_ROWS} more: use Another folder…").setEnabled(False)

    def _pick_drop(self, files: list[str], folder: str) -> None:
        picked = pick_folder(self, "Move to which folder?", folder)
        if picked:
            self.plan_move_into(files, picked)

    def plan_move_into(self, files: list[str], folder: str) -> None:
        db, busy = self._refs_db, list(self.busy_paths())

        def work():
            index = RefIndex(db) if os.path.isfile(db) else None     # sqlite stays on this thread
            return moves.plan_move(files, folder, index=index, busy=busy)

        self._plan(work)

    def plan_change(self, kind: str, path: str, to: str = "") -> None:
        db, busy = self._refs_db, list(self.busy_paths())

        def work():
            index = RefIndex(db) if os.path.isfile(db) else None     # sqlite stays on this thread
            if kind == "rename":
                return moves.plan_rename(path, to, index=index, busy=busy)
            if kind == "move":
                return moves.plan_move([path], to, index=index, busy=busy)
            return moves.plan_trash([path], index=index, busy=busy)

        self._plan(work)

    def plan_undo(self) -> None:
        def work():
            if moves.pending_recovery():
                raise RuntimeError("a batch was interrupted: use Interrupted… first")
            batch = moves.last_undoable()
            if batch is None:
                raise RuntimeError("nothing to undo")
            return moves.plan_undo(batch)

        self._plan(work)

    def recover(self, action: str) -> None:
        found = moves.pending_recovery()
        if not found:
            self._recover.hide()
        elif action == "dismiss":
            moves.dismiss(found[0].batch_id)
            self._check_interrupted()
        else:
            self._plan(lambda: moves.plan_recover(found[0].batch_id, action))

    def _check_interrupted(self) -> None:
        found = moves.pending_recovery()
        self._recover.setVisible(bool(found))
        if found:
            self._status.setText(f"An earlier change was interrupted: {len(found[0].done)} step(s) done, "
                                 f"{len(found[0].not_done)} not done")

    def _plan(self, work) -> None:
        if self._applying:
            self._status.setText("Still applying the last plan")
            return
        self._status.setText("Planning…")
        self._start_job("plan", work, self._refs_pool)

    def _show_plan(self, plan) -> None:
        if self.plan_dialog is not None:
            self.plan_dialog.close()
        dialog = self.plan_dialog = PlanDialog(plan, self, self.busy_paths())
        dialog.accepted.connect(lambda: self._apply(dialog))
        self._status.setText("Nothing has changed yet")
        dialog.open()

    def _apply(self, dialog: PlanDialog) -> None:
        plan, acks, busy = dialog.plan, dialog.acks(), list(self.busy_paths())
        self._applying = True
        self._status.setText("Applying…")                  # a copy to another drive can take a while
        pool, extra = self._pool, {}
        if any(isinstance(op, PhoneCopyOp) for op in plan.ops):
            cancel = self._copy_cancel = threading.Event()
            signals = self._signals

            def progress(name: str) -> None:
                with contextlib.suppress(RuntimeError):      # the view closed while copying
                    signals.progress.emit(name)

            pool, extra = self._phone_pool, {"cancel": cancel.is_set, "on_progress": progress}
            self._stop_copy.show()
        self._start_job("apply", lambda: moves.apply(plan, confirm=plan.plan_id, acks=acks, busy=busy, **extra),
                        pool)

    def _applied(self, result: object) -> None:
        self._applying = False
        self._stop_copy.hide()
        if isinstance(result, Exception):
            said = f"Nothing was changed: {result}"
        else:
            failed = next((s.error for s in result.steps if s.status == "failed"), "")
            said = f"Stopped: {failed}" if failed else f"Done: {len(result.steps)} step(s). Ctrl+Z to undo"
            if not failed and all(isinstance(s.op, PhoneCopyOp) for s in result.steps):
                said = "Copied to the phone and checked"           # nothing on this computer to undo
        self._shown = None
        self._check_interrupted()
        self.rescan()
        self._after_scan = said
        self._status.setText(said)

    # --- where should this go? ---------------------------------------------------------------
    def choose_file_to_sort(self) -> None:
        picked, _ = QFileDialog.getOpenFileName(self, "Where should which file go?", self.root_folder())
        if picked:
            self.sort_file(picked)

    def sort_file(self, path: str) -> None:
        """Rank folders for ``path`` in the inspector. Nothing is moved."""
        if self._closed:
            return
        self._refs_serial += 1
        self._inspector.setHtml(f"<h3>{html.escape(os.path.basename(path))}</h3><p>Reading…</p>")
        self._refs_pool.start(_SortTask(path, self._refs_serial, self._signals))

    def _on_sorted(self, result: object, serial: int) -> None:
        if self._closed or serial != self._refs_serial:
            return
        if isinstance(result, Exception):
            self._inspector.setHtml(f"<p>Could not sort: {html.escape(str(result))}</p>")
            return
        self._shown = None                  # ticking a box must not swap this for the old selection
        self._offers = []
        self._inspector.setHtml(self._placement_html(*result))

    def _placement_html(self, c, subject, placement) -> str:
        dim = self._theme.hex("fg_secondary")
        e = html.escape
        out = [f"<h3>{e(os.path.basename(c.path))}</h3>",
               f"<p style='color:{dim}'>{e(_short(c.path))}</p>", f"<p>{e(c.kind)} · {e(c.detail)}</p>"]
        if subject.terms:
            out.append("<p>About: " + e(", ".join(t.word for t in subject.terms[:8])) + "</p>")
        out.append("<h4>Where it could go</h4>")
        for i, s in enumerate(placement.suggestions, 1):
            out.append(f"<p><b>{i}. {e(_short(s.folder))}</b> <span style='color:{dim}'>{s.confidence} "
                       "confidence</span></p><ul>")
            out += [f"<li>{e(why)}</li>" for why in s.reasons]
            if s.neighbours:
                out.append(f"<li>next to: {e(', '.join(s.neighbours))}</li>")
            out += [f"<li><b>already there?</b> {e(d)}</li>" for d in s.duplicates]
            out.append("</ul>")
            if os.path.dirname(c.path) != s.folder:
                out.append(f"<p>{self._offer('Move it here', 'move', str(c.path), s.folder)}</p>")
        if placement.new_folder:
            parent, name = os.path.split(placement.new_folder)
            out.append(f"<p>New folder: {e(_short(placement.new_folder))} "
                       f"{self._offer('Make it', 'mkdir', parent, name)}</p>")
        out += [f"<p style='color:{dim}'>{e(n)}</p>" for n in (*subject.notes, *placement.notes)]
        out.append(f"<p style='color:{dim}'>Nothing has been moved.</p>")
        return "".join(out)

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._over_drag(event)

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._over_drag(event)     # without this the desktop sees a refusal and cancels the drop

    def dragLeaveEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._map.set_drop_hint(False)
        super().dragLeaveEvent(event)

    def _over_drag(self, event) -> None:
        if not any(u.isLocalFile() for u in event.mimeData().urls()):
            return
        event.setDropAction(Qt.DropAction.CopyAction)     # the source must never think it was moved
        event.accept()
        self._map.set_drop_hint(True, self._on_map(event))

    def _on_map(self, event) -> QPointF | None:
        """Where a drag is in the treemap's own coordinates, or None when it is elsewhere in the view."""
        pos = QPointF(self._map.mapFrom(self, event.position().toPoint()))
        return pos if self._map.isVisible() and QRectF(self._map.rect()).contains(pos) else None

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._map.set_drop_hint(False)
        files = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if files:
            event.setDropAction(Qt.DropAction.CopyAction)     # never a move: the source must stay put
            event.accept()
            pos = self._on_map(event)
            # the file manager is waiting for this call to return, so the question comes after it
            if pos is None:
                QTimer.singleShot(0, self, lambda: self.sort_file(files[0]))
            else:
                folder = self._map.folder_at(pos)
                QTimer.singleShot(0, self, lambda: self._ask_drop(files, folder))

    # --- pages drawn in place of the boxes ---------------------------------------------------
    def _page_boxes(self) -> dict[QCheckBox, QWidget]:
        return {self._as_diagram: self._diagram, self._chain_on: self._diagram, self._agents_on: self._agents,
                self._paths_on: self._paths, self._review_on: self._review}

    def _show_page(self, box: QCheckBox, on: bool) -> bool:
        """Only one page at a time; with none ticked the boxes come back. True when ``box`` is now up."""
        pages = self._page_boxes()
        if on:
            for other in pages:
                if other is not box:
                    other.setChecked(False)
            self._chart_stack.setCurrentWidget(pages[box])
        elif not any(other.isChecked() for other in pages):
            self._chart_stack.setCurrentWidget(self._map)
            if self._trail:
                self._render()
        return on

    def _on_diagram_toggled(self, on: bool) -> None:
        self._depth.setEnabled(on)
        if self._show_page(self._as_diagram, on):
            self._diagram_of = self._shown.path if self._shown else self.root_folder()
            self._draw_diagram()

    def _on_chain_toggled(self, on: bool) -> None:
        if not on:
            self._chain = None
        if not self._show_page(self._chain_on, on):
            return
        self._walk_serial += 1          # a diagram still being walked must not replace this
        # ponytail: reads a dozen small files, so it runs on the window's thread
        self._chain = build_chain()
        self._diagram.show_graph(self._chain.graph)
        self._status.setText(self._chain.graph.reason or
                             (f"{len(self._chain.graph.bad)} need attention" if self._chain.graph.bad
                              else "everything matches"))
        self._refs_serial += 1
        self._inspector.setHtml("<h3>Instruction chain</h3><ul>" + "".join(
            f"<li>{html.escape(line)}</li>" for line in self._chain.summary) + "</ul>")

    # --- agent files -------------------------------------------------------------------------
    def _on_agents_toggled(self, on: bool) -> None:
        if not self._show_page(self._agents_on, on):
            return
        if self._agents_loaded:
            self._summarise_agents()
        else:
            self._load_agents()

    def _load_agents(self) -> None:
        if self._agents_loading or self._closed:
            return
        self._agents_loading = True
        self._status.setText("Finding agent files… (the home folder, about half a minute)")
        self._pool.start(_AgentsTask(self._signals))

    def _on_agents(self, result: object) -> None:
        self._agents_loading = False
        if self._closed:
            return
        if isinstance(result, Exception):
            self._status.setText(f"Could not list agent files: {result}")
            return
        self._agents_loaded = True
        self._agents.show_rows(result)

    def _summarise_agents(self) -> None:
        if not self._agents_on.isChecked():
            return
        shown = self._agents.shown
        self._status.setText(f"{len(shown)} agent file(s)")
        self._refs_serial += 1
        self._shown = None
        self._inspector.setHtml("<h3>Folders holding them</h3><p><b>Predicted</b> comes from each tool's "
                                "loading rules, <b>Seen</b> from recorded sessions.</p><ul>" + "".join(
                                    f"<li>{html.escape(_short(folder))} <b>{n}</b></li>"
                                    for folder, n in folders(shown)[:40]) + "</ul>")

    def _load_observed(self) -> None:
        self._status.setText("Reading session records…")
        self._start_job("observed", observed_files, self._pool)

    # --- agent paths -------------------------------------------------------------------------
    def _on_paths_toggled(self, on: bool) -> None:
        if not self._show_page(self._paths_on, on):
            return
        start = self._trail[-1].path if self._trail else self.root_folder()
        chosen = self._shown if self._shown and self._shown.kind in ("file", "link") else None
        target = chosen.path if chosen else None
        self._status.setText("Following the routes…")
        self._start_job("paths", lambda: build_routes(start, target, list(self._paths.agent_boxes), observed=True),
                        self._refs_pool)

    def _summarise_paths(self) -> None:
        if not self._paths_on.isChecked() or self._paths.route is None:
            return
        route, seen = self._paths.route, self._paths.observed.isChecked()
        self._status.setText(f"{len(self._paths.canvas.rows)} stops · " + ("observed" if seen else "predicted"))
        out = [f"<h3>Routes from {html.escape(_short(route.start))}</h3>"]
        if route.target:
            out.append(f"<p>then reading {html.escape(_short(route.target))}</p>")
        out.append("<ul>")
        for tool in self._paths.ticked():
            agent = route.agents.get(tool)
            if agent is None:
                continue
            if not seen:
                what = f"{sum(leg.loaded for leg in agent.predicted)} file(s) predicted"
            elif agent.observed:
                what = f"session of {agent.observed.started[:16]}: {len(agent.observed.paths)} file(s)"
            else:
                what = agent.observed_note
            out.append(f"<li><b>{tool}</b> {html.escape(what)}</li>")
        out.append("</ul><p>Filled dot: it loads this. Hollow: it only looks or passes through. Dashed "
                   "box: the rule is not verified.</p>")
        self._refs_serial += 1
        self._shown = None
        self._inspector.setHtml("".join(out))

    def _on_route_selected(self, path: str) -> None:
        row = next((r for r in self._paths.canvas.rows if r.path == path), None)
        self._on_diagram_selected(path)
        if row is None or self._shown is None or self._shown.path != path:
            return
        lines = "".join(f"<li><b>{tool}</b> {html.escape(m.why or ('looks here' if m.walked else 'link target'))}</li>"
                        for tool, m in row.marks.items())
        shared = f"<p>Shared by {len(row.marks)} agents.</p>" if len(row.marks) > 1 else ""
        self._shown_html = f"{shared}<ul>{lines}</ul>" + self._shown_html
        self._inspector.setHtml(self._shown_html)

    # --- reviewer ----------------------------------------------------------------------------
    def _on_review_toggled(self, on: bool) -> None:
        if not on:
            self._review.close_walk()
        if not self._show_page(self._review_on, on):
            return
        chosen = self._shown if self._shown and self._shown.kind in ("file", "link") else None
        if chosen is None:
            self._review.clear()
            self._status.setText("Select a file first")
            return
        self.review_file(chosen.path)

    def review_file(self, path: str) -> None:
        if self._closed:
            return
        if not self._review_on.isChecked():
            self._review_on.blockSignals(True)
            self._review_on.setChecked(True)
            self._review_on.blockSignals(False)
            self._show_page(self._review_on, True)
        self._review.waiting(path)
        self._on_diagram_selected(path)                 # the inspector shows the file being reviewed
        self._status.setText("Reviewing…")
        db = self._refs_db
        self._start_job("review", lambda: review(path, refs_db=db), self._refs_pool)

    def choose_file_to_review(self) -> None:
        picked, _ = QFileDialog.getOpenFileName(self, "Review which document?", self.root_folder())
        if picked:
            self.review_file(picked)

    def _start_job(self, kind: str, work, pool: QThreadPool) -> None:
        self._job_serials[kind] += 1
        pool.start(_Job(kind, work, self._job_serials[kind], self._signals))

    def _on_job(self, kind: str, result: object, serial: int) -> None:
        if self._closed or serial != self._job_serials[kind]:
            return
        if kind == "apply":
            self._applied(result)
            return
        if kind == "phones":
            self._phones = result if isinstance(result, dict) else {}
            self.action_buttons["phone"].setVisible(bool(self._phones))
            return
        if kind == "autoempty":
            if isinstance(result, list) and result:
                self._status.setText(f"Emptied {len(result)} old item(s) from the Trash")
            return
        if isinstance(result, Exception):
            self._status.setText(f"Could not finish: {result}")
            return
        if kind == "plan":
            self._show_plan(result)
        elif kind == "snapshot":
            self._status.setText(f"Snapshot of {_short(result)} saved")
        elif kind == "compare":
            self._refs_serial += 1
            self._shown, self._offers = None, []
            self._status.setText("Compared")
            self._inspector.setHtml(self._diff_html(*result))
        elif kind == "phone-mount":
            self._phone_mounted(*result)
        elif kind == "leftovers":
            self._refs_serial += 1
            self._shown, self._offers = None, []
            self._status.setText(f"{len(result['leftovers'])} leftover(s)")
            self._inspector.setHtml(self._leftovers_html(result))
        elif kind == "marks":
            marks, reason = result
            if self._overlay.currentData() in ("dups", "cycles", "layout"):
                self._map.set_overlay(self._overlay.currentData(), marks)
                files = sum(not words.startswith("holds ") for words in marks.values())     # not the parents
                if not any(box.isChecked() for box in self._page_boxes()):      # a page owns the status line
                    self._status.setText(reason or f"{files} file(s) marked")
        elif kind == "observed":
            self._agents.show_observed(result)
        elif kind == "paths" and self._paths_on.isChecked():
            self._paths.show_route(result)
        elif kind == "review" and self._review_on.isChecked():
            self._review.show_review(result)
            self._status.setText(result.walk.refused or "Reviewed")

    def _draw_diagram(self, *_args) -> None:
        if self._closed or not self._as_diagram.isChecked():
            return
        self._walk_serial += 1
        self._status.setText("Drawing…")
        self._refs_pool.start(_WalkTask(self._diagram_of, self._depth.value(), self._refs_db,
                                        self._walk_serial, self._signals))

    def _on_walked(self, result: object, serial: int) -> None:
        if self._closed or serial != self._walk_serial:
            return
        if isinstance(result, Exception):
            self._status.setText(f"Diagram failed: {result}")
            return
        self._diagram.show_graph(result)
        if len(result.levels) > 1:
            self._refs_serial += 1
            self._shown = None
            self._inspector.setHtml(self._ranked_html(result))
        self._status.setText(result.reason or f"{sum(map(len, result.levels)) - 1} referrer(s)"
                             + (f" · {result.hidden} more not drawn" if result.hidden else ""))

    def _ranked_html(self, graph) -> str:
        """The referrers as a list beside the diagram: nearest first, then those with most arrows."""
        out = ["<h3>What points here</h3>"]
        for distance, level in enumerate(graph.levels[1:], 1):
            counts = {p: sum(src == p for src, _dst, _kind in graph.edges) for p in level}
            out.append(f"<h4>{distance} step{'s' if distance > 1 else ''} away</h4><ol>" + "".join(
                f"<li>{html.escape(_short(p))}" + (f" ({counts[p]} links)" if counts[p] > 1 else "") + "</li>"
                for p in sorted(level, key=lambda p: (-counts[p], p))) + "</ol>")
        return "".join(out)

    def _on_diagram_selected(self, path: str) -> None:
        kind = "link" if os.path.islink(path) else "dir" if os.path.isdir(path) else "file"
        try:
            info = os.lstat(path)
        except OSError:
            return
        self._inspect(Node(path, os.path.basename(path), kind, info.st_size if kind == "file" else 0,
                           target=os.readlink(path) if kind == "link" else ""))
        if self._chain and path in self._chain.facts:      # who, what and whether, above the preview
            self._shown_html = "<ul>" + "".join(f"<li>{html.escape(f)}</li>"
                                                for f in self._chain.facts[path]) + "</ul>" + self._shown_html
            self._inspector.setHtml(self._shown_html)
        self.follow(path if kind == "dir" else os.path.dirname(path))

    def current(self) -> Node | None:
        return self._trail[-1] if self._trail else None

    def open_folder(self, node: Node) -> None:
        if node.kind == "dir" and node.note not in ("not scanned", "no access"):
            self._trail.append(node)
            self._render()
            self.follow(node.path)

    def go_up(self) -> None:
        if len(self._trail) > 1:
            self._trail.pop()
            self._render()
            self.follow(self._trail[-1].path)

    def _go_to(self, depth: int) -> None:
        del self._trail[depth + 1:]
        self._render()
        self.follow(self._trail[-1].path)

    def _render(self) -> None:
        folder = self._trail[-1]
        while self._crumbs.count():
            widget = self._crumbs.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        for depth, node in enumerate(self._trail):
            button = QPushButton(_short(node.path) if depth == 0 else node.name)
            button.clicked.connect(lambda _checked=False, d=depth: self._go_to(d))
            self._crumbs.addWidget(button)
        self._map.show_folder(folder)
        self._show_protected()
        self._apply_overlay()
        if any(box.isChecked() for box in self._page_boxes() if box is not self._as_diagram):
            return                      # a scan finishing must not replace that page's status and summary
        status = f"{len(folder.children)} entries · {human(folder.size)}"
        if self._map.hidden_count:
            status += f" · {self._map.hidden_count} smallest not drawn"
        if folder.note == "partial":
            status += " · partial: too large to scan in full"
        self._status.setText(status)
        self._inspect(folder)

    # --- inspector ---------------------------------------------------------------------------
    def _on_selected(self, node: Node) -> None:
        self._inspect(node)
        self.follow(node.path if node.kind == "dir" else os.path.dirname(node.path))

    def _inspect(self, node: Node) -> None:
        dim = self._theme.hex("fg_secondary")
        kind = {"dir": "folder", "file": "file", "link": "link"}.get(node.kind, "other")
        out = [f"<h3>{html.escape(node.name)}</h3>",
               f"<p style='color:{dim}'>{html.escape(_short(node.path))}</p>",
               f"<p>{kind} · {human(node.size)}" + (f" · <b>{node.note}</b>" if node.note else "") + "</p>"]
        self._shown = node
        self._show_protected()
        if guard := self._map.guard(node):
            words = "Protected: moves ask first." if guard == "protected" else "Inside a protected folder."
            out.append(f"<p><b>🔒 {words}</b></p>")
        if self._map.overlay == "layout" and (why := self._map.mark(node)):
            out.append(f"<p><b>{html.escape(why[0].upper() + why[1:])}</b></p>")
        if node.kind == "link":
            out.append(f"<p>Points to {html.escape(_short(node.target))}</p>")
        if node.kind == "dir" and node.children:
            out.append("<p>Largest inside:</p><ul>" + "".join(
                f"<li>{html.escape(c.name)} <span style='color:{dim}'>{human(c.size)}</span></li>"
                for c in node.children[:8]) + "</ul>")
        if node.kind in ("file", "link") and node.note != "broken link":
            text, reason = preview(node.path)
            out.append(f"<p style='color:{dim}'>{html.escape(reason)}</p>" if reason
                       else f"<pre>{html.escape(text)}</pre>")
        self._shown, self._shown_html = node, "".join(out)
        self._refs_serial += 1          # any lookup still running is now for something else
        path = node.path if self._where.isChecked() else None
        folder = self._trail[-1].path if self._assoc.isChecked() and self._trail else None
        if (path or folder) and not self._closed:
            self._inspector.setHtml(self._shown_html + "<p>Looking up…</p>")
            self._refs_pool.start(_RefsTask(path, folder, self._refs_db, self._refs_serial, self._signals))
        else:
            self._inspector.setHtml(self._shown_html)

    def _on_where_toggled(self, _on: bool) -> None:
        if self._shown is not None:
            self._inspect(self._shown)

    def _on_found(self, result: object, serial: int) -> None:
        if self._closed or serial != self._refs_serial:
            return
        if isinstance(result, Exception):
            self._inspector.setHtml(self._shown_html + f"<p>Lookup failed: {html.escape(str(result))}</p>")
            return
        assoc, used = result
        self._inspector.setHtml(self._shown_html + (self._assoc_html(*assoc) if assoc else "")
                                + (self._used_html(*used) if used else ""))

    def _assoc_html(self, rows: list, reason: str) -> str:
        dim = self._theme.hex("fg_secondary")
        if reason:
            return f"<h4>Associated folders</h4><p style='color:{dim}'>{html.escape(reason)}</p>"
        items = "".join(
            f"<li>{html.escape(_short(project))} <span style='color:{dim}'>"
            f"{into} in · {out} out · {', '.join(kinds)}</span></li>"
            for project, into, out, kinds in rows[:40])
        more = f"<p style='color:{dim}'>and {len(rows) - 40} more</p>" if len(rows) > 40 else ""
        return f"<h4>Associated folders</h4><ul>{items}</ul>{more}"

    def _used_html(self, groups: dict, reason: str) -> str:
        dim = self._theme.hex("fg_secondary")
        count = sum(len(hits) for hits in groups.values())
        more = "+" if count >= LIMIT else ""
        out = ["<h4>Where used</h4>",
               f"<p style='color:{dim}'>{html.escape(reason)}</p>" if reason
               else f"<p>{count}{more} reference(s) in {len(groups)} folder(s)</p>"]
        for folder, hits in groups.items():
            out.append(f"<p><b>{html.escape(_short(folder))}</b></p><ul>")
            for hit in hits:
                where = os.path.basename(hit.src) + (f":{hit.line}" if hit.line else "")
                extra = " · ".join(x for x in (hit.kind, "probable" if hit.confidence != "exact" else "",
                                               hit.note) if x)
                out.append(f"<li>{html.escape(where)} <span style='color:{dim}'>{html.escape(extra)}</span></li>")
            out.append("</ul>")
        return "".join(out)

    # --- terminal ----------------------------------------------------------------------------
    def follow(self, folder: str) -> bool:
        """``cd`` the terminal to ``folder`` if that cannot disturb anything. True when sent."""
        term = self._terminal
        if term is None or not self._follow.isChecked() or not folder.isprintable():
            return False                        # a newline in a folder name would run what follows it
        if not term.idle():
            self._status.setText("Terminal busy or mid-line: not moved")
            return False
        term.worker.write(f" cd {shlex.quote(folder)}\n")
        return True
