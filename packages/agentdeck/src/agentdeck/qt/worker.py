"""QThread-based workers for background operations."""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from PySide6.QtCore import QObject, QThread, Signal

from .. import deck, health, sync
from ..model import Item

T = TypeVar("T")


class WorkerSignals(QObject):
    """Signal container for worker threads."""
    finished = Signal(object)  # result
    error = Signal(str)
    progress = Signal(str)


class ThreadWorker(QThread):
    """Generic thread worker for running a function in background."""

    def __init__(self, func: Callable[[], T], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._func = func
        self.signals = WorkerSignals()

    def run(self) -> None:
        try:
            result = self._func()
            self.signals.finished.emit(result)
        except Exception as e:
            self.signals.error.emit(str(e))


class LoadDeckWorker(ThreadWorker):
    """Worker for loading the deck."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(deck.load, parent)


class DoctorWorker(ThreadWorker):
    """Worker for running health checks."""

    def __init__(self, items: list[Item], probe: bool = False, parent: QObject | None = None) -> None:
        super().__init__(lambda: health.doctor(items, probe), parent)


class SyncPlanWorker(ThreadWorker):
    """Worker for creating sync plans."""

    def __init__(
        self,
        items: list[Item],
        targets: list[Item],
        direction: str,
        force: bool = False,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(
            lambda: sync.plan_sync(items, targets, direction, force=force),
            parent,
        )


def run_in_thread[T](
    func: Callable[[], T],
    on_finished: Callable[[T], None],
    on_error: Callable[[str], None] | None = None,
    on_progress: Callable[[str], None] | None = None,
    parent: QObject | None = None,
) -> ThreadWorker:
    """Run a function in a thread and call callbacks on completion."""
    worker = ThreadWorker(func, parent)
    worker.signals.finished.connect(on_finished)
    if on_error:
        worker.signals.error.connect(on_error)
    if on_progress:
        worker.signals.progress.connect(on_progress)
    worker.start()
    return worker
