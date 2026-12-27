"""Find in files: type, Enter, double-click a match to open it at that line."""
from __future__ import annotations

import contextlib
import os
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from aether.data.search import search


class _Signals(QObject):
    done = Signal(object, int)


class _Task(QRunnable):
    def __init__(self, folder: str, query: str, serial: int, signals: _Signals) -> None:
        super().__init__()
        self.folder, self.query, self.serial, self.signals = folder, query, serial, signals

    def run(self) -> None:
        result = search(self.folder, self.query)
        with contextlib.suppress(RuntimeError):
            self.signals.done.emit(result, self.serial)


class FindDialog(QDialog):
    opened = Signal(str, int)          # path, line (0 when unknown)

    def __init__(self, folder: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Find in files")
        self.resize(760, 480)
        self.folder = folder
        self._serial = 0
        self._pool = QThreadPool()
        self._signals = _Signals()
        self._signals.done.connect(self._on_done)
        self.query = QLineEdit()
        self.query.setPlaceholderText("Text to find, then Enter")
        self.query.setAccessibleName("Text to find")
        self.query.returnPressed.connect(self.run)
        self._where = QPushButton()
        self._where.setAutoDefault(False)
        self._where.clicked.connect(self._choose)
        self.results = QTreeWidget()
        self.results.setHeaderLabels(["File", "Line", "Text"])
        self.results.setRootIsDecorated(False)
        self.results.setAccessibleName("Matches")
        self.results.itemActivated.connect(self._open)
        self.status = QLabel("Hidden and git-ignored files are not searched.")
        top = QHBoxLayout()
        top.addWidget(self.query, 1)
        top.addWidget(self._where)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.results, 1)
        layout.addWidget(self.status)
        self.set_folder(folder)

    def set_folder(self, folder: str) -> None:
        self.folder = os.path.abspath(os.path.expanduser(folder))
        self._where.setText(f"In {self.folder.replace(str(Path.home()), '~', 1)}…")

    def _choose(self) -> None:
        picked = QFileDialog.getExistingDirectory(self, "Search which folder?", self.folder)
        if picked:
            self.set_folder(picked)

    def run(self) -> None:
        self._serial += 1
        self.status.setText("Searching…")
        self._pool.start(_Task(self.folder, self.query.text(), self._serial, self._signals))

    def _on_done(self, result: object, serial: int) -> None:
        if serial != self._serial:
            return
        hits, note = result
        self.results.clear()
        for path, line, text in hits:
            item = QTreeWidgetItem([os.path.relpath(path, self.folder), str(line or ""), text])
            item.setData(0, Qt.ItemDataRole.UserRole, (path, line))
            self.results.addTopLevelItem(item)
        self.results.resizeColumnToContents(0)
        self.status.setText(" ".join(filter(None, [f"{len(hits)} match(es).", note])))

    def _open(self, item: QTreeWidgetItem, _column: int = 0) -> None:
        path, line = item.data(0, Qt.ItemDataRole.UserRole)
        self.opened.emit(path, line)

    def wait(self) -> bool:
        return self._pool.waitForDone(30_000)
