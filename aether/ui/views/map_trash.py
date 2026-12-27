"""The Trash cleanup dialog: what is old, how big it is, and one button that deletes it for good."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from aether.moves import prefs, upkeep

HOME = str(Path.home())


class TrashDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Clean up the Trash")
        self.resize(640, 460)
        saved = prefs.load()
        self.days = QSpinBox()
        self.days.setRange(1, 3650)
        self.days.setValue(max(saved["trash_days"], 1))
        self.days.setSuffix(" days")
        self.days.setAccessibleName("Delete items older than")
        self.only_ours = QCheckBox("Only what Aether put there")
        self.only_ours.setChecked(True)
        self.auto = QCheckBox("Do this automatically for what Aether put there")
        self.auto.setChecked(saved["auto_empty"])
        self.auto.setToolTip("When the Map opens, delete what Aether trashed longer ago than this")
        self.items: list = []
        self.listing = QListWidget()
        self.listing.setAccessibleName("Items that would be deleted")
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)

        top = QHBoxLayout()
        top.addWidget(QLabel("Older than"))
        top.addWidget(self.days)
        top.addWidget(self.only_ours)
        top.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.Close).setDefault(True)     # Enter must never delete
        self.delete = QPushButton("Delete forever")
        self.delete.setAutoDefault(False)
        self.delete.clicked.connect(self._delete)
        buttons.addButton(self.delete, QDialogButtonBox.ButtonRole.DestructiveRole)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.listing, 1)
        layout.addWidget(self.summary)
        layout.addWidget(self.auto)
        layout.addWidget(buttons)
        self.days.valueChanged.connect(self._keep)
        self.auto.toggled.connect(self._keep)
        self.only_ours.toggled.connect(self.refresh)
        self.refresh()

    def _keep(self, *_args) -> None:
        prefs.save(trash_days=self.days.value(), auto_empty=self.auto.isChecked())
        self.refresh()

    def refresh(self, *_args) -> None:
        # ponytail: sizes are summed on the window's thread; move to the pool if a huge Trash stalls it
        self.items = upkeep.older_than(self.days.value(), only_ours=self.only_ours.isChecked())
        self.listing.clear()
        for item in self.items:
            shown = "~" + item.original[len(HOME):] if item.original.startswith(HOME + "/") else item.original
            self.listing.addItem(f"{shown}   ({item.size:,} bytes)")
        self.summary.setText(f"{len(self.items)} item(s), {sum(i.size for i in self.items):,} bytes. "
                             "Deleting from the Trash cannot be undone.")
        self.delete.setText(f"Delete {len(self.items)} forever")
        self.delete.setEnabled(bool(self.items))

    def _delete(self) -> None:
        done, left = upkeep.purge(self.items, confirm=upkeep.plan_id(self.items))
        self.refresh()
        self.summary.setText(f"Deleted {len(done)} item(s) for good." + ("\n" + "\n".join(left[:5]) if left else ""))
