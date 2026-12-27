"""Where a tour step points, and what to do before showing it.

Anchors are short strings (see ``steps.Step.anchor``) resolved against the live window, so the
spotlight follows the real widget wherever the layout puts it. A guest widget is found by its
accessible name or visible label; if it cannot be found the step falls back to the whole view,
never to an error: a guest that renames a control must not break Aether's tour.
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import (
    QAbstractButton,
    QMainWindow,
    QScrollArea,
    QTabBar,
    QTabWidget,
    QToolBar,
    QWidget,
)

from aether.ui.glass import PaneFrame


def _rect_in(window: QWidget, widget: QWidget) -> QRect | None:
    if widget is None or not widget.isVisible() or widget.width() <= 0 or widget.height() <= 0:
        return None
    return QRect(widget.mapTo(window, QPoint(0, 0)), widget.size())


class Anchors:
    """Resolves anchors and runs setup actions for one main window."""

    def __init__(self, window: QMainWindow) -> None:
        self._w = window

    # --- helpers -----------------------------------------------------------------------------
    def _view(self) -> QWidget | None:
        return self._w._stack.currentWidget()

    def _by_name(self, name: str) -> QWidget | None:
        view = self._view()
        if view is None:
            return None
        for child in view.findChildren(QWidget):
            if child.accessibleName() == name and child.isVisible():
                return child
        return None

    def _by_text(self, text: str) -> QWidget | None:
        view = self._view()
        if view is None:
            return None
        for child in view.findChildren(QAbstractButton):
            if child.text() == text and child.isVisible():
                return child
        return None

    def _pane(self, title: str) -> QWidget | None:
        view = self._view()
        if view is None:
            return None
        for child in view.findChildren(PaneFrame):
            if child.title == title:
                self._scroll_to(child)
                return child
        return None

    @staticmethod
    def _scroll_to(widget: QWidget) -> None:
        """A pane below the fold is scrolled into view before the spotlight is put on it."""
        parent = widget.parentWidget()
        while parent is not None:
            if isinstance(parent, QScrollArea):
                parent.ensureWidgetVisible(widget, 0, 0)
                return
            parent = parent.parentWidget()

    # --- public ------------------------------------------------------------------------------
    def resolve(self, anchor: str | None) -> QRect | None:
        """The anchor's rectangle in window coordinates, or None for 'centre the bubble'."""
        if not anchor:
            return None
        w = self._w
        kind, _, arg = anchor.partition(":")
        target: QWidget | None = None
        if kind == "rail":
            rail = w._rail
            if arg == "":
                target = rail
            elif arg == "settings":
                target = rail.settings_button
            elif arg == "help":
                target = rail.help_button
            else:
                target = rail.buttons.get(arg)
        elif kind == "bar":
            if arg == "theme":
                rect = w._bar._theme_rect.toRect()
                return QRect(w._bar.mapTo(w, rect.topLeft()), rect.size()) if rect.width() else _rect_in(w, w._bar)
            target = w._bar
        elif kind == "toast":
            return QRect(max(0, w.width() - 24 - 330), 24 + 8, 330, 56)
        elif kind == "view":
            target = self._view()
        elif kind in ("card", "pane"):
            target = self._pane(arg)
        elif kind == "name":
            target = self._by_name(arg)
        elif kind == "text":
            target = self._by_text(arg)
        elif kind == "deck":
            view = self._view()
            if view is not None:
                if arg == "toolbar":
                    target = view.findChild(QToolBar)
                elif arg == "rail":
                    target = self._by_object("rail")
                elif arg == "header":
                    target = self._by_object("deck-header")
                elif arg == "list":
                    target = self._by_name("Items")
        rect = _rect_in(w, target) if target is not None else None
        if rect is None and kind not in ("view",):
            # A guest control we could not find: point at the whole view instead of failing.
            view = self._view()
            return _rect_in(w, view) if view is not None else None
        return rect

    def setup(self, action: str, arg: str) -> None:
        """Run one setup action. Unknown actions and missing widgets are ignored, never raised."""
        w = self._w
        try:
            if action == "view":
                w._switch_view(arg)
            elif action == "deck_tab":
                embed = getattr(self._view(), "_embed", None)
                page = {"Items": "items", "Chains": "chains", "Devices": "devices"}.get(arg)
                # Only when the page changes: set_view rebuilds the whole item list, which is slow
                # with a real toolkit, and the tour re-asks for "Items" on several steps in a row.
                if embed is not None and page and hasattr(embed, "set_view") \
                        and getattr(embed, "current_view", None) != page:
                    embed.set_view(page)
            elif action == "room_tab":
                tabs = self._by_name_any("Room views")
                if isinstance(tabs, QTabWidget):
                    for i in range(tabs.count()):
                        if tabs.tabText(i) == arg:
                            tabs.setCurrentIndex(i)
                            break
            elif action == "toast":
                w._bus.show_toast.emit(arg, "info")
        except Exception:  # a guest's internals must never break the tour
            pass

    def _by_object(self, object_name: str) -> QWidget | None:
        view = self._view()
        if view is None:
            return None
        for child in view.findChildren(QWidget, object_name):
            if child.isVisible():
                return child
        return None

    def _by_name_any(self, name: str) -> QWidget | None:
        view = self._view()
        if view is None:
            return None
        for child in view.findChildren(QWidget):
            if child.accessibleName() == name:
                return child
        return None

    def _tabbar(self, name: str) -> QTabBar | None:
        found = self._by_name_any(name)
        return found if isinstance(found, QTabBar) else None

    @staticmethod
    def _select_tab(bar: QTabBar | None, text: str) -> None:
        if bar is None:
            return
        for i in range(bar.count()):
            if bar.tabText(i) == text:
                bar.setCurrentIndex(i)
                return
