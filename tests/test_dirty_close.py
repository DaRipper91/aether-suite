"""Dirty-buffer guard: Save/Discard/Cancel on tab close and on window close.

A dirty buffer must never be written to disk without the user choosing Save, and closing a tab or
the window must be cancellable.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QMessageBox

from aether.core.bus import SignalBus
from aether.theme.tokens import Theme
from aether.ui.main_window import VIEWS, AetherMainWindow
from aether.ui.views.workspace import WorkspaceView
from aether.ui.workspace.editor import CodeEditor

Button = QMessageBox.StandardButton


def _workspace(tmp_path, settings) -> tuple[WorkspaceView, SignalBus]:
    settings.set("general", "workspace_root", str(tmp_path))
    bus = SignalBus()
    return WorkspaceView(settings, Theme(settings), bus), bus


def _cleanup(view: WorkspaceView) -> None:
    """Stop the shell and delete the view now. It has no parent and a lambda in open_file keeps
    it in a reference cycle, so left alone it (and its tree's file-info thread) lived on for the
    rest of the session."""
    view._terminal.worker.stop()
    view._terminal.worker.wait(3000)
    view.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _open_dirty(workspace: WorkspaceView, tmp_path: Path, name: str = "main.py") -> tuple[Path, CodeEditor]:
    f = tmp_path / name
    f.write_text("x = 1\n")
    workspace.open_file(str(f))
    editor = workspace._tabs.widget(0)
    editor.setPlainText("x = 2\n")
    assert editor.is_dirty
    return f, editor


def test_dirty_tab_cancel_keeps_tab_and_file(qapp, tmp_path, settings) -> None:
    workspace, _ = _workspace(tmp_path, settings)
    try:
        f, editor = _open_dirty(workspace, tmp_path)
        workspace._ask_save_changes = lambda path: Button.Cancel
        workspace.close_editor(0)
        assert workspace._tabs.count() == 1
        assert workspace._tabs.widget(0) is editor
        assert editor.is_dirty
        assert f.read_text() == "x = 1\n"
        assert str(f) in workspace._open
    finally:
        _cleanup(workspace)


def test_dirty_tab_save_writes_then_closes(qapp, tmp_path, settings) -> None:
    workspace, _ = _workspace(tmp_path, settings)
    try:
        f, _editor = _open_dirty(workspace, tmp_path)
        workspace._ask_save_changes = lambda path: Button.Save
        workspace.close_editor(0)
        assert workspace._tabs.count() == 0
        assert f.read_text() == "x = 2\n"
        assert str(f) not in workspace._open
        assert str(f) not in workspace._tree._delegate._dirty
    finally:
        _cleanup(workspace)


def test_dirty_tab_discard_closes_without_writing(qapp, tmp_path, settings) -> None:
    workspace, _ = _workspace(tmp_path, settings)
    try:
        f, editor = _open_dirty(workspace, tmp_path)
        workspace._ask_save_changes = lambda path: Button.Discard
        workspace.close_editor(0)
        assert workspace._tabs.count() == 0
        assert f.read_text() == "x = 1\n"
        assert not editor.is_dirty
        assert str(f) not in workspace._open
        assert str(f) not in workspace._tree._delegate._dirty
    finally:
        _cleanup(workspace)


def test_clean_tab_closes_without_prompt(qapp, tmp_path, settings) -> None:
    workspace, _ = _workspace(tmp_path, settings)
    try:
        f = tmp_path / "clean.py"
        f.write_text("x = 1\n")
        workspace.open_file(str(f))

        def fail(path):
            raise AssertionError("prompted for a clean buffer")

        workspace._ask_save_changes = fail
        workspace.close_editor(0)
        assert workspace._tabs.count() == 0
        assert str(f) not in workspace._open
    finally:
        _cleanup(workspace)


def test_save_failure_keeps_tab_open(qapp, tmp_path, settings) -> None:
    workspace, bus = _workspace(tmp_path, settings)
    toasts: list[tuple[str, str]] = []
    bus.show_toast.connect(lambda message, level: toasts.append((message, level)))
    try:
        f, _editor = _open_dirty(workspace, tmp_path)
        workspace._tabs.widget(0).save = lambda: False
        workspace._ask_save_changes = lambda path: Button.Save
        workspace.close_editor(0)
        assert workspace._tabs.count() == 1
        assert f.read_text() == "x = 1\n"
        assert toasts and toasts[-1][1] == "error"
    finally:
        _cleanup(workspace)


def test_discard_marks_editor_clean(qapp, tmp_path, settings) -> None:
    workspace, _ = _workspace(tmp_path, settings)
    try:
        _f, editor = _open_dirty(workspace, tmp_path)
        seen: list[bool] = []
        editor.dirty_changed.connect(seen.append)
        editor.discard()
        assert not editor.is_dirty
        assert seen == [False]
    finally:
        _cleanup(workspace)


def _window(tmp_path, settings) -> tuple[AetherMainWindow, WorkspaceView, SignalBus]:
    settings.set("general", "workspace_root", str(tmp_path))
    theme = Theme(settings)
    bus = SignalBus()
    window = AetherMainWindow(settings, theme, bus)
    workspace = window._stack.widget(VIEWS.index("workspace"))
    return window, workspace, bus


def test_window_close_cancel_stays_open(qapp, tmp_path, settings) -> None:
    window, workspace, bus = _window(tmp_path, settings)
    try:
        f = tmp_path / "main.py"
        f.write_text("x = 1\n")
        bus.open_file_in_editor.emit(str(f))
        workspace._tabs.widget(0).setPlainText("x = 2\n")
        workspace._ask_save_changes = lambda path: Button.Cancel

        assert window.close() is False
        assert workspace._tabs.count() == 1
        assert f.read_text() == "x = 1\n"
    finally:
        window.shutdown()


def test_window_close_discard_does_not_write(qapp, tmp_path, settings) -> None:
    window, workspace, bus = _window(tmp_path, settings)
    try:
        f = tmp_path / "main.py"
        f.write_text("x = 1\n")
        bus.open_file_in_editor.emit(str(f))
        workspace._tabs.widget(0).setPlainText("x = 2\n")
        workspace._ask_save_changes = lambda path: Button.Discard

        assert window.close() is True
        assert f.read_text() == "x = 1\n"
    finally:
        window.shutdown()


def test_window_close_save_writes_after_consent(qapp, tmp_path, settings) -> None:
    window, workspace, bus = _window(tmp_path, settings)
    try:
        f = tmp_path / "main.py"
        f.write_text("x = 1\n")
        bus.open_file_in_editor.emit(str(f))
        workspace._tabs.widget(0).setPlainText("x = 2\n")
        workspace._ask_save_changes = lambda path: Button.Save

        assert window.close() is True
        assert f.read_text() == "x = 2\n"
    finally:
        window.shutdown()


def test_window_close_discard_then_cancel_preserves_first_tab_dirty_state(qapp, tmp_path, settings) -> None:
    window, workspace, bus = _window(tmp_path, settings)
    try:
        f1 = tmp_path / "one.py"
        f2 = tmp_path / "two.py"
        f1.write_text("a = 1\n")
        f2.write_text("b = 1\n")
        bus.open_file_in_editor.emit(str(f1))
        bus.open_file_in_editor.emit(str(f2))
        ed1 = workspace._tabs.widget(0)
        ed2 = workspace._tabs.widget(1)
        ed1.setPlainText("a = 2\n")
        ed2.setPlainText("b = 2\n")
        answers = iter([Button.Discard, Button.Cancel])
        workspace._ask_save_changes = lambda path: next(answers)

        assert window.close() is False
        assert ed1.is_dirty, "discarding tab 1 then cancelling tab 2 must not mark tab 1 clean"
        assert ed2.is_dirty
        assert str(f1) in workspace._tree._delegate._dirty
        assert f1.read_text() == "a = 1\n"
        assert f2.read_text() == "b = 1\n"
    finally:
        window.shutdown()


def test_window_close_discard_then_save_failure_preserves_first_tab_dirty_state(qapp, tmp_path, settings) -> None:
    window, workspace, bus = _window(tmp_path, settings)
    try:
        f1 = tmp_path / "one.py"
        f2 = tmp_path / "two.py"
        f1.write_text("a = 1\n")
        f2.write_text("b = 1\n")
        bus.open_file_in_editor.emit(str(f1))
        bus.open_file_in_editor.emit(str(f2))
        ed1 = workspace._tabs.widget(0)
        ed2 = workspace._tabs.widget(1)
        ed1.setPlainText("a = 2\n")
        ed2.setPlainText("b = 2\n")
        ed2.save = lambda: False
        answers = iter([Button.Discard, Button.Save])
        workspace._ask_save_changes = lambda path: next(answers)

        assert window.close() is False
        assert ed1.is_dirty
        assert ed2.is_dirty
    finally:
        window.shutdown()
