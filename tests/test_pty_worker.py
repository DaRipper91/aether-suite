from __future__ import annotations

import os

from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication

from aether.core.pty_worker import PTYWorker


def test_default_command_is_shell_not_fish(qapp) -> None:
    w = PTYWorker()
    assert w._command[0] != "/usr/bin/fish"
    assert w._command[0] == os.environ.get("SHELL") or "/bin/sh"


def test_no_mutable_default_argument(qapp) -> None:
    a = PTYWorker()
    b = PTYWorker()
    a._command.append("x")
    assert b._command[0] != "x"
    assert a._command is not b._command


def test_custom_command_cwd_env(qapp) -> None:
    w = PTYWorker(command=["/bin/echo", "hi"], cwd="/tmp", env={"FOO": "bar"})
    assert w._command == ["/bin/echo", "hi"]
    assert w._cwd == "/tmp"
    assert w._env == {"FOO": "bar"}


def test_resize_and_write_are_safe_before_start(qapp) -> None:
    w = PTYWorker()
    w.resize(80, 24)
    w.write("echo hi")
    assert w._fd is None


def test_stop_terminates_a_running_worker(qapp) -> None:
    w = PTYWorker(command=["/bin/sleep", "30"])
    w.start()
    QThread.msleep(100)
    assert w.isRunning()
    w.stop()
    assert not w.isRunning()


def test_live_output_and_reap(qapp) -> None:
    out: list[str] = []
    w = PTYWorker(command=["/bin/sh", "-c", "echo hello_from_pty"])
    w.data_ready.connect(out.append)
    w.start()
    for _ in range(200):
        if w.isFinished():
            break
        QApplication.processEvents()
        QThread.msleep(25)
    QApplication.processEvents()
    assert w._pid is None
    assert w._fd is None
    assert any("hello_from_pty" in s for s in out)


def test_spawn_never_warns_about_forkpty(qapp) -> None:
    import warnings

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        w = PTYWorker(command=["/bin/sh", "-c", "echo ok"])
        w.start()
        for _ in range(200):
            if w.isFinished():
                break
            QApplication.processEvents()
            QThread.msleep(25)
        w.wait(3000)
    assert not [c for c in caught if "forkpty" in str(c.message)]
