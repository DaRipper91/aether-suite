from __future__ import annotations

import pytest

from aether.core.bus import SignalBus
from aether.ui.workspace.terminal import TerminalWidget


@pytest.fixture
def terminal(qapp, theme):
    widgets: list[TerminalWidget] = []

    def make() -> TerminalWidget:
        w = TerminalWidget(theme, SignalBus())
        widgets.append(w)
        return w

    yield make
    for w in widgets:
        w.worker.stop()
        w.worker.wait(3000)


def test_terminal_renders_output(terminal) -> None:
    t = terminal()
    t._stream.feed("hello world")
    assert "hello world" in t._screen.display[0]


def test_terminal_tracks_cursor(terminal) -> None:
    t = terminal()
    t._stream.feed("abc")
    assert t._screen.cursor.x == 3


def test_terminal_resize_updates_screen(terminal) -> None:
    t = terminal()
    t._screen.resize(12, 40)
    assert t._screen.columns == 40
    assert t._screen.lines == 12
    assert len(t._screen.display) == 12


def test_terminal_colours_ansi(terminal) -> None:
    t = terminal()
    t._stream.feed("\x1b[31mred\x1b[0m")
    cell = t._screen.buffer[0][0]
    assert cell.data == "r"
    assert cell.fg == "red"


def test_terminal_default_dimensions(terminal) -> None:
    t = terminal()
    assert t._cols == 80
    assert t._rows == 24


def _key(terminal_widget, key, mods=None):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    mods = mods if mods is not None else Qt.KeyboardModifier.NoModifier
    terminal_widget.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, mods, ""))


@pytest.mark.parametrize("key,expected", [
    ("Key_C", "\x03"), ("Key_D", "\x04"), ("Key_L", "\x0c"), ("Key_R", "\x12"), ("Key_A", "\x01"),
    ("Key_Z", "\x1a"),
])
def test_ctrl_letters_send_control_characters(terminal, key, expected) -> None:
    from PySide6.QtCore import Qt
    t = terminal()
    sent: list[str] = []
    t.worker.write = sent.append  # type: ignore[method-assign]
    _key(t, getattr(Qt.Key, key), Qt.KeyboardModifier.ControlModifier)
    assert sent == [expected]


def test_ctrl_shift_letter_is_left_alone_for_copy_and_paste(terminal) -> None:
    from PySide6.QtCore import Qt
    t = terminal()
    sent: list[str] = []
    t.worker.write = sent.append  # type: ignore[method-assign]
    _key(t, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert sent == []


@pytest.mark.parametrize("key,expected", [
    ("Key_Home", "\x1b[H"), ("Key_End", "\x1b[F"), ("Key_Delete", "\x1b[3~"),
    ("Key_PageUp", "\x1b[5~"), ("Key_PageDown", "\x1b[6~"), ("Key_Backtab", "\x1b[Z"),
])
def test_editing_keys_send_terminal_sequences(terminal, key, expected) -> None:
    from PySide6.QtCore import Qt
    t = terminal()
    sent: list[str] = []
    t.worker.write = sent.append  # type: ignore[method-assign]
    _key(t, getattr(Qt.Key, key))
    assert sent == [expected]
