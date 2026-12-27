from __future__ import annotations

import time

from aether.core.bus import SignalBus
from aether.ui.workspace.tree import IGNORED_DIRS, WorkspaceTree


def test_explicit_root_is_used(qapp, tmp_path, theme) -> None:
    bus = SignalBus()
    (tmp_path / "a.py").write_text("x = 1")
    tree = WorkspaceTree(str(tmp_path), theme, bus)
    assert tree._model.rootPath() == str(tmp_path)


def test_missing_root_does_not_crash_and_toasts(qapp, tmp_path, theme) -> None:
    bus = SignalBus()
    toasts: list[tuple[str, str]] = []
    bus.show_toast.connect(lambda m, level: toasts.append((m, level)))
    missing = str(tmp_path / "does-not-exist")
    WorkspaceTree(missing, theme, bus)
    assert any("not found" in m and level == "error" for m, level in toasts)


def test_ignored_dirs_policy_is_defined() -> None:
    assert ".git" in IGNORED_DIRS
    assert "__pycache__" in IGNORED_DIRS
    assert "node_modules" in IGNORED_DIRS
    assert ".venv" in IGNORED_DIRS


def test_proxy_filters_ignored_and_hidden(qapp, tmp_path, theme) -> None:
    from PySide6.QtWidgets import QApplication
    bus = SignalBus()
    (tmp_path / "visible.py").write_text("x")
    (tmp_path / ".hidden").write_text("x")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "x.pyc").write_text("x")
    tree = WorkspaceTree(str(tmp_path), theme, bus)
    model = tree.model()
    names: list = []
    deadline = time.time() + 5  # QFileSystemModel loads on a worker thread; wait in real time
    while time.time() < deadline:
        QApplication.processEvents()
        root = tree.rootIndex()
        names = [model.data(model.index(i, 0, root)) for i in range(model.rowCount(root))]
        if "visible.py" in names:
            break
        time.sleep(0.01)
    assert "visible.py" in names
    assert ".hidden" not in names
    assert "__pycache__" not in names


def test_delegate_paints_through_proxy_model(qapp, tmp_path, theme) -> None:
    """Regression: paint() must resolve file info via the source model, not the proxy.

    The view's model is _IgnoreProxy (a QSortFilterProxyModel), which has no fileInfo().
    A direct call surfaces the AttributeError that Qt would otherwise swallow and print.
    """
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QPainter, QPixmap
    from PySide6.QtWidgets import QApplication, QStyleOptionViewItem

    bus = SignalBus()
    (tmp_path / "a.py").write_text("x = 1")
    tree = WorkspaceTree(str(tmp_path), theme, bus)
    deadline = time.time() + 5  # the model loads on a worker thread: wait in real time
    while time.time() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
        root = tree.rootIndex()
        if tree.model().rowCount(root) > 0 and tree.model().data(tree.model().index(0, 0, root)) == "a.py":
            break

    root = tree.rootIndex()
    index = tree.model().index(0, 0, root)
    assert index.isValid()

    option = QStyleOptionViewItem()
    option.rect = QRect(0, 0, 200, 20)
    pixmap = QPixmap(200, 20)
    painter = QPainter(pixmap)
    try:
        tree._delegate.paint(painter, option, index)
    finally:
        painter.end()


def test_double_click_opens_file(qapp, tmp_path, theme) -> None:
    """Regression: filePath/isDir live on the source model, not the proxy."""
    from PySide6.QtWidgets import QApplication

    bus = SignalBus()
    target = tmp_path / "open_me.py"
    target.write_text("x = 1")
    (tmp_path / "subdir").mkdir()

    tree = WorkspaceTree(str(tmp_path), theme, bus)
    opened: list[str] = []
    tree.open_file_requested.connect(opened.append)

    deadline = time.time() + 5  # the model loads on a worker thread: wait in real time
    while time.time() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
        root = tree.rootIndex()
        rows = {
            tree.model().data(tree.model().index(i, 0, root)): i
            for i in range(tree.model().rowCount(root))
        }
        if "open_me.py" in rows and "subdir" in rows:
            break

    root = tree.rootIndex()
    rows = {
        tree.model().data(tree.model().index(i, 0, root)): i
        for i in range(tree.model().rowCount(root))
    }
    tree._on_double_clicked(tree.model().index(rows["open_me.py"], 0, root))
    assert opened == [str(target)]

    tree._on_double_clicked(tree.model().index(rows["subdir"], 0, root))
    assert opened == [str(target)]


def test_tilde_root_is_expanded(qapp, theme, tmp_path, monkeypatch) -> None:
    """The setting's default is '~/Projects'. isdir('~/Projects') is False, so the Explorer used to
    show an empty tree and an error toast on a fresh install."""
    from aether.core.bus import SignalBus
    from aether.ui.workspace.tree import WorkspaceTree

    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "Projects").mkdir()
    bus = SignalBus()
    toasts: list[str] = []
    bus.show_toast.connect(lambda m, _l: toasts.append(m))
    tree = WorkspaceTree("~/Projects", theme, bus)
    assert toasts == []
    assert tree._root_path == str(tmp_path / "Projects")


def test_set_root_repoints_the_explorer_and_reports_a_missing_folder(qapp, theme, tmp_path) -> None:
    from aether.core.bus import SignalBus
    from aether.ui.workspace.tree import WorkspaceTree

    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    bus = SignalBus()
    toasts: list[tuple[str, str]] = []
    bus.show_toast.connect(lambda m, lvl: toasts.append((m, lvl)))
    tree = WorkspaceTree(str(a), theme, bus)
    tree.set_root(str(b))
    assert tree._root_path == str(b)
    tree.set_root(str(tmp_path / "missing"))
    assert toasts and toasts[-1][1] == "error" and "not found" in toasts[-1][0]
