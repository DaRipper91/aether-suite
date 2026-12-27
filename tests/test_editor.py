from __future__ import annotations

from aether.core.bus import SignalBus
from aether.ui.workspace.editor import CodeEditor


def test_open_and_save_roundtrip(qapp, tmp_path, theme) -> None:
    f = tmp_path / "test.py"
    f.write_text("x = 1")
    ed = CodeEditor(theme, SignalBus())
    assert ed.open_file(str(f))
    assert ed.toPlainText() == "x = 1"
    assert ed.file_path == str(f)
    assert ed.save()
    assert not ed._dirty
    assert f.read_text() == "x = 1"


def test_open_missing_file_returns_false(qapp, tmp_path, theme) -> None:
    ed = CodeEditor(theme, SignalBus())
    assert not ed.open_file(str(tmp_path / "nope.py"))
    assert ed.file_path is None


def test_save_refuses_relative_path(qapp, theme) -> None:
    ed = CodeEditor(theme, SignalBus())
    ed._file_path = "relative.py"
    ed.setPlainText("x = 1")
    assert not ed.save()


def test_save_refuses_missing_path(qapp, theme) -> None:
    ed = CodeEditor(theme, SignalBus())
    ed.setPlainText("x = 1")
    assert not ed.save()


def test_no_ctrl_enter_run_binding(qapp, theme) -> None:
    ed = CodeEditor(theme, SignalBus())
    assert not hasattr(ed, "run_requested")


def test_dirty_tracking_emits(qapp, tmp_path, theme) -> None:
    bus = SignalBus()
    seen: list[tuple[str, bool]] = []
    bus.file_status_changed.connect(lambda p, d: seen.append((p, d)))
    f = tmp_path / "dirty.py"
    f.write_text("x = 1")
    ed = CodeEditor(theme, bus)
    ed.open_file(str(f))
    ed.setPlainText("x = 2")
    assert ed._dirty
    assert seen and seen[-1] == (str(f), True)


def test_open_file_becomes_absolute(qapp, tmp_path, theme) -> None:
    f = tmp_path / "abs.py"
    f.write_text("y = 2")
    ed = CodeEditor(theme, SignalBus())
    ed.open_file(str(f))
    import os
    assert os.path.isabs(ed.file_path)


def test_ctrl_s_saves_the_focused_editor_and_toasts(qapp, theme, tmp_path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QShortcut

    from aether.core.bus import SignalBus
    from aether.ui.workspace.editor import CodeEditor

    path = tmp_path / "note.txt"
    path.write_text("one", encoding="utf-8")
    bus = SignalBus()
    toasts: list[tuple[str, str]] = []
    bus.show_toast.connect(lambda m, lvl: toasts.append((m, lvl)))
    editor = CodeEditor(theme, bus)
    assert editor.open_file(str(path))
    editor.setPlainText("two")
    assert editor.is_dirty
    shortcut = editor.findChild(QShortcut)
    assert shortcut.key().toString() == "Ctrl+S"
    assert shortcut.context() == Qt.ShortcutContext.WidgetShortcut  # never fires from the terminal
    shortcut.activated.emit()
    assert path.read_text(encoding="utf-8") == "two" and not editor.is_dirty
    assert toasts[-1] == ("Saved note.txt", "success")


def test_saving_a_clean_or_pathless_buffer_says_so_and_writes_nothing(qapp, theme, tmp_path) -> None:
    from aether.core.bus import SignalBus
    from aether.ui.workspace.editor import CodeEditor

    bus = SignalBus()
    toasts: list[tuple[str, str]] = []
    bus.show_toast.connect(lambda m, lvl: toasts.append((m, lvl)))
    editor = CodeEditor(theme, bus)
    assert editor.save_with_feedback() is False
    assert toasts[-1][1] == "error"
    path = tmp_path / "a.txt"
    path.write_text("x", encoding="utf-8")
    editor.open_file(str(path))
    assert editor.save_with_feedback() is True
    assert "no unsaved changes" in toasts[-1][0]
