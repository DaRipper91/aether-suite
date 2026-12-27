"""Workspace file tree — a QFileSystemModel browser rooted at the workspace.

Ported from Aether-legacy ``aether/ui/project_tree.py`` per ``docs/PLAN.md`` keeper 3.
Fixes: the root is passed in explicitly (not read from a global projects setting), hidden
files and VCS/build directories are filtered out, and a missing root is handled instead of
crashing.
"""
from __future__ import annotations

import os

from PySide6.QtCore import QDir, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFileSystemModel, QStyledItemDelegate, QTreeView

from aether.core.bus import SignalBus
from aether.theme.tokens import Theme

IGNORED_DIRS = frozenset({
    ".git", ".hg", ".svn", "__pycache__", "node_modules", ".venv", "venv",
    "dist", "build", ".idea", ".vscode", ".mypy_cache", ".pytest_cache", ".ruff_cache",
})


class _IgnoreProxy(QSortFilterProxyModel):
    def filterAcceptsRow(self, source_row, source_parent) -> bool:  # noqa: N802 (Qt override)
        index = self.sourceModel().index(source_row, 0, source_parent)
        name = self.sourceModel().fileName(index)
        if name in IGNORED_DIRS:
            return False
        return super().filterAcceptsRow(source_row, source_parent)


DIRTY_MARK = "●"


class _TreeDelegate(QStyledItemDelegate):
    def __init__(self, theme: Theme, parent=None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._dirty: set[str] = set()
        self._cache: dict[str, QColor] = {}

    def set_file_dirty(self, path: str, is_dirty: bool) -> None:
        if is_dirty:
            self._dirty.add(path)
        else:
            self._dirty.discard(path)

    def paint(self, painter: QPainter, option, index) -> None:  # noqa: N802 (Qt override)
        # The view's model is the filter proxy, which exposes no fileInfo(); map back to the
        # source index first so the QFileSystemModel can resolve it.
        model = index.model()
        if isinstance(model, QSortFilterProxyModel):
            index = model.mapToSource(index)
        info = index.model().fileInfo(index)  # type: ignore[attr-defined]
        path = info.absoluteFilePath()
        if path in self._dirty:
            key = "accent_amber"
        elif info.isDir():
            key = "accent_gold"
        elif info.suffix() == "py":
            key = "accent_lime"
        else:
            key = "fg_secondary"
        color = self._cache.get(key)
        if color is None:
            color = self._theme.qcolor(key)
            self._cache[key] = color
        option.palette.setColor(option.palette.ColorRole.Text, color)
        option.palette.setColor(option.palette.ColorRole.WindowText, color)
        super().paint(painter, option, index)

    def initStyleOption(self, option, index) -> None:  # noqa: N802 (Qt override)
        super().initStyleOption(option, index)
        # Unsaved files are amber *and* carry a dot, so the state never rests on colour alone.
        model = index.model()
        source = model.mapToSource(index) if isinstance(model, QSortFilterProxyModel) else index
        info = source.model().fileInfo(source)  # type: ignore[attr-defined]
        if info.absoluteFilePath() in self._dirty:
            option.text = f"{option.text}  {DIRTY_MARK}"


class WorkspaceTree(QTreeView):
    open_file_requested = Signal(str)

    def __init__(self, root: str, theme: Theme, bus: SignalBus, parent=None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._bus = bus
        root = os.path.expanduser(root)  # the setting's default is "~/Projects"; isdir("~") is False
        self._root_path = root
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QTreeView.DragDropMode.DragOnly)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.setObjectName("projectTree")

        # Parented, so the model (and the file-info thread it runs) dies with the tree; unparented
        # it outlived every window and left one more live thread behind each time.
        self._model = QFileSystemModel(self)
        # NoDotAndDotDot drops "." / ".."; omitting Hidden keeps dotfiles out.
        self._model.setFilter(QDir.Filter.AllEntries | QDir.Filter.NoDotAndDotDot)
        self._model.setRootPath(root)

        self._proxy = _IgnoreProxy(self)
        self._proxy.setSourceModel(self._model)
        self.setModel(self._proxy)

        if not os.path.isdir(root):
            self._bus.show_toast.emit(f"Workspace root not found: {root}", "error")
        else:
            self.setRootIndex(self._proxy.mapFromSource(self._model.index(root)))
            self._model.directoryLoaded.connect(self._on_directory_loaded)

        self.setAnimated(True)
        self.setIndentation(20)
        self.setSortingEnabled(True)
        for col in (1, 2, 3):
            self.setColumnHidden(col, True)
        self.setHeaderHidden(True)

        self._delegate = _TreeDelegate(theme, self)
        self.setItemDelegate(self._delegate)
        self.doubleClicked.connect(self._on_double_clicked)

    def set_root(self, root: str) -> None:
        """Point the Explorer at a new folder, as the Settings dialog does when the root changes."""
        root = os.path.expanduser(root)
        if os.path.abspath(root) == os.path.abspath(self._root_path):
            return
        self._root_path = root
        if not os.path.isdir(root):
            self._bus.show_toast.emit(f"Workspace root not found: {root}", "error")
            return
        self._model.setRootPath(root)
        self.setRootIndex(self._proxy.mapFromSource(self._model.index(root)))

    def _on_directory_loaded(self, path: str) -> None:
        if os.path.abspath(path) == os.path.abspath(self._root_path):
            self.setRootIndex(self._proxy.mapFromSource(self._model.index(self._root_path)))

    def set_file_dirty(self, path: str, is_dirty: bool) -> None:
        self._delegate.set_file_dirty(path, is_dirty)
        self.viewport().update()

    def _on_double_clicked(self, index) -> None:
        source = self._proxy.mapToSource(index)
        if not self._model.isDir(source):
            self.open_file_requested.emit(self._model.filePath(source))
