"""Which skills make up each rip-it-apart set, and where each one is."""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QLabel, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from aether.data.skillsets import tally


class SkillSetsDialog(QDialog):
    def __init__(self, data: dict, parent=None, group: str = "") -> None:
        """``group``: open on that set, the others closed."""
        super().__init__(parent)
        self.setWindowTitle("Skill sets")
        self.resize(900, 520)
        hosts = data["hosts"]
        places = [*data["tools"], *hosts]
        self.table = QTreeWidget()
        self.table.setHeaderLabels(["Set / skill", *data["tools"], *(f"{h} {d}" for h, d in hosts.items())])
        self.table.setAccessibleName("Skill sets")
        for group in data["sets"]:
            top = QTreeWidgetItem([group["name"]])
            for column, place in enumerate(places, 1):
                have, total, _ = tally(group["members"], place)
                top.setText(column, f"{have}/{total}" if total else "")
            for m in group["members"]:
                top.addChild(QTreeWidgetItem([f"{m['name']} ({m['kind']})",
                                              *(m["where"].get(p, "") for p in places)]))
            self.table.addTopLevelItem(top)
        self.table.expandAll()
        for i in range(self.table.topLevelItemCount()):
            item = self.table.topLevelItem(i)
            if group:
                item.setExpanded(item.text(0) == group)
            if item.text(0) == group:
                self.table.setCurrentItem(item)
                self.table.scrollToItem(item, QTreeWidget.ScrollHint.PositionAtTop)
        self.table.resizeColumnToContents(0)
        note = QLabel("The tool columns are this device now; the dated columns are each device's last inventory "
                      "snapshot. “differs” means the file there matches no copy in the repository.")
        note.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addWidget(self.table, 1)
        layout.addWidget(note)
