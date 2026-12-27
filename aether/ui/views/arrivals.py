"""New files the watcher noticed, each waiting for a home."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout


def _short(path: str) -> str:
    return path.replace(str(Path.home()), "~", 1)


class ArrivalsDialog(QDialog):
    review = Signal(str)          # path: rank folders for it
    dismissed = Signal(str)

    def __init__(self, arrivals: dict[str, str], parent=None) -> None:
        """``arrivals``: path -> why it is listed."""
        super().__init__(parent)
        self.setWindowTitle("New files")
        self.resize(640, 360)
        self.table = QTreeWidget()
        self.table.setHeaderLabels(["File", "Why"])
        self.table.setRootIsDecorated(False)
        self.table.setAccessibleName("New files")
        for path, why in arrivals.items():
            item = QTreeWidgetItem([_short(path), why])
            item.setData(0, Qt.ItemDataRole.UserRole, path)
            self.table.addTopLevelItem(item)
        self.table.resizeColumnToContents(0)
        if arrivals:
            self.table.setCurrentItem(self.table.topLevelItem(0))
        where = QPushButton("Where should it go?")
        where.clicked.connect(self._review)
        drop = QPushButton("Dismiss")
        drop.clicked.connect(self._dismiss)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(drop)
        row.addWidget(where)
        layout = QVBoxLayout(self)
        layout.addWidget(self.table, 1)
        layout.addLayout(row)

    def _current(self) -> str:
        item = self.table.currentItem()
        return item.data(0, Qt.ItemDataRole.UserRole) if item else ""

    def _review(self) -> None:
        if path := self._current():
            self.review.emit(path)
            self.accept()

    def _dismiss(self) -> None:
        item = self.table.currentItem()
        if item:
            self.dismissed.emit(os.fspath(item.data(0, Qt.ItemDataRole.UserRole)))
            self.table.takeTopLevelItem(self.table.indexOfTopLevelItem(item))
