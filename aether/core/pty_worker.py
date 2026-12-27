"""PTY worker — runs a command on a pseudo-terminal and streams its output.

Ported from Aether-legacy ``aether/core/pty_worker.py`` per ``docs/PLAN.md`` keeper 4.
Fixes: no hardcoded ``/usr/bin/fish`` and no mutable default argument (use ``$SHELL``),
configurable cwd/env, and the PTY fd is closed and the child reaped via the Popen handle.

Why ``subprocess.Popen`` instead of ``pty.fork()``: the worker runs on a Qt thread, so the
process is multi-threaded, and Python 3.12 deprecates ``os.forkpty()`` in that situation —
the forked child inherits the locked state of every thread and can deadlock on the GIL.
``Popen`` launches the command with its stdio on the raw pty slave (via ``posix_spawn`` when
the platform supports it, so the threaded parent is never forked). The child is a new session
leader; modern shells take their controlling terminal and foreground group from the pty.
"""
from __future__ import annotations

import contextlib
import fcntl
import os
import select
import signal
import struct
import subprocess
import termios
from collections.abc import Sequence

from PySide6.QtCore import QThread, Signal

_FALLBACK_SHELL = "/bin/sh"


class PTYWorker(QThread):
    data_ready = Signal(str)
    # Not ``finished``: a Signal of that name *is* QThread.finished, so emitting it from run() told
    # every listener the thread was over while it was still running (and Qt then sent it again).
    exited = Signal()

    def __init__(
        self,
        command: Sequence[str] | None = None,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._command = list(command) if command is not None else [os.environ.get("SHELL") or _FALLBACK_SHELL]
        self._cwd = cwd or os.path.expanduser("~")
        self._env = env
        self._fd: int | None = None
        self._pid: int | None = None
        self._process: subprocess.Popen[bytes] | None = None
        self._running = True

    def run(self) -> None:
        if not self._running:
            self.exited.emit()
            return
        try:
            self._spawn()
        except OSError:
            self.exited.emit()
            return
        self._pump()
        self._reap()
        self.exited.emit()

    def _spawn(self) -> None:
        """Open a pty and launch the command with its stdio on the slave side."""
        master, slave = os.openpty()
        self._fd = master
        env = os.environ.copy()
        if self._env is not None:
            env.clear()
            env.update(self._env)
        env.setdefault("TERM", "xterm-256color")
        try:
            process = subprocess.Popen(
                self._command,
                stdin=slave,
                stdout=slave,
                stderr=slave,
                cwd=self._cwd,
                env=env,
                start_new_session=True,
                close_fds=True,
                restore_signals=True,
            )
        except BaseException:
            os.close(master)
            raise
        finally:
            with contextlib.suppress(OSError):
                os.close(slave)
        self._process = process
        self._pid = process.pid

    def _pump(self) -> None:
        while self._fd is not None and self._running:
            try:
                ready, _, _ = select.select([self._fd], [], [], 0.1)
            except OSError:
                break
            if self._fd not in ready:
                continue
            try:
                data = os.read(self._fd, 4096)
            except OSError:
                break
            if not data:
                break
            self.data_ready.emit(data.decode(errors="replace"))

    def _reap(self) -> None:
        if self._fd is not None:
            with contextlib.suppress(OSError):
                os.close(self._fd)
            self._fd = None
        if self._process is not None:
            self._process.wait()
            self._process = None
        self._pid = None

    @property
    def pid(self) -> int | None:
        """The shell's process id while it runs."""
        return self._pid

    def write(self, data: str) -> None:
        if self._fd is not None:
            with contextlib.suppress(OSError):
                os.write(self._fd, data.encode())

    def resize(self, rows: int, cols: int) -> None:
        if self._fd is not None:
            with contextlib.suppress(OSError):
                fcntl.ioctl(self._fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def _signal_child(self, sig: signal.Signals) -> None:
        if self._pid is not None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self._pid, sig)

    def stop(self) -> None:
        self._running = False
        self._signal_child(signal.SIGTERM)
        self.wait(2000)
        self._signal_child(signal.SIGKILL)
        self.wait(2000)