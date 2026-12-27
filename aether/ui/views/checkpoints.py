"""Archive tags and bundles, and whether each is also somewhere else."""
from __future__ import annotations

import contextlib
import os
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from aether.data import checkpoints


class _Signals(QObject):
    done = Signal(object, int)


class _Task(QRunnable):
    def __init__(self, work, serial: int, signals: _Signals) -> None:
        super().__init__()
        self.work, self.serial, self.signals = work, serial, signals

    def run(self) -> None:
        try:
            result: object = self.work()
        except Exception as exc:  # noqa: BLE001 - shown in the window
            result = exc
        with contextlib.suppress(RuntimeError):
            self.signals.done.emit(result, self.serial)


class CheckpointsDialog(QDialog):
    def __init__(self, projects: str | Path, parent=None, home: str | Path | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Checkpoints")
        self.resize(780, 480)
        self._projects, self._home = str(projects), str(home or Path.home())
        self._serial = 0
        self._pool = QThreadPool()
        self._signals = _Signals()
        self._signals.done.connect(self._on_done)
        self.status = QLabel("")
        self.table = QTreeWidget()
        self.table.setHeaderLabels(["State", "Checkpoint", "Repository", "Date"])
        self.table.setRootIsDecorated(False)
        self.table.setAccessibleName("Checkpoints")
        self.check = QPushButton("Check remotes")
        self.check.setToolTip("Asks each repository's remote for its tags")
        self.check.clicked.connect(lambda: self.load(True))
        row = QHBoxLayout()
        row.addWidget(self.status, 1)
        row.addWidget(self.check)
        layout = QVBoxLayout(self)
        layout.addWidget(self.table, 1)
        layout.addLayout(row)
        self.load()

    def load(self, remotes: bool = False) -> None:
        self._serial += 1
        self.status.setText("Asking the remotes…" if remotes else "Looking…")
        projects, home = self._projects, self._home
        self._pool.start(_Task(lambda: checkpoints.collect(projects, home, remotes), self._serial, self._signals))

    def _on_done(self, result: object, serial: int) -> None:
        if serial != self._serial:
            return
        if isinstance(result, Exception):
            self.status.setText(f"Could not finish: {result}")
            return
        self.table.clear()
        for r in result:
            repo = os.path.basename(r["repo"]) if r["repo"] else ""
            name = r["name"].replace(self._home, "~", 1) if r["kind"] == "bundle" else r["name"]
            self.table.addTopLevelItem(QTreeWidgetItem([r["state"], f"{r['kind']}: {name}", repo, r["date"]]))
        for column in range(3):
            self.table.resizeColumnToContents(column)
        here = sum(r["state"] == checkpoints.ONLY_HERE for r in result)
        self.status.setText(f"{len(result)} checkpoint(s), {here} only here" if result
                            else "No archive/ tags or .bundle files found")

    def wait(self) -> bool:
        return self._pool.waitForDone(30_000)
