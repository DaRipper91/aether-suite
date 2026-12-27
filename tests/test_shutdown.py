"""Closing the window must stop every QThread and reap every PTY child (invariant 3)."""
from __future__ import annotations

import os

from PySide6.QtCore import QThread

from aether.core.bus import SignalBus
from aether.theme.tokens import Theme
from aether.ui.main_window import VIEWS, AetherMainWindow


def _pid_is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def test_closing_the_window_leaves_no_live_thread_or_pty_child(qapp, tmp_path, settings) -> None:
    settings.set("general", "workspace_root", str(tmp_path))
    window = AetherMainWindow(settings, Theme(settings), SignalBus())
    workspace = window._stack.widget(VIEWS.index("workspace"))
    worker = workspace._terminal.worker
    try:
        for _ in range(100):
            if worker._pid is not None and worker.isRunning():
                break
            QThread.msleep(20)
        assert worker.isRunning() and worker._pid is not None, "precondition: the terminal spawned a child"
        pid = worker._pid

        assert window.close()

        assert not worker.isRunning(), "the PTY thread outlived the closed window"
        assert worker._pid is None and worker._fd is None, "the PTY child or master fd was not cleaned up"
        assert not _pid_is_alive(pid), f"PTY child {pid} survived window close"
        live = [t for t in window.findChildren(QThread) if t.isRunning()]
        assert live == [], f"window close left live QThreads: {live}"
    finally:
        window.shutdown()
