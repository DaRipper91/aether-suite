"""The Map's agent files page: a list of the files the agents use, filtered by agent. Read-only."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from aether.mapview.agentfiles import AGENTS, Row, select
from aether.refs.common import HOME


def _short(path: str) -> str:
    return "~" + path[len(str(HOME)):] if path == str(HOME) or path.startswith(str(HOME) + os.sep) else path


class AgentFilesWidget(QWidget):
    selected = Signal(str)       # path
    changed = Signal()           # the filtered list was rebuilt
    sessions_wanted = Signal()   # read the session records to fill the last column

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.rows: list[Row] = []
        self.shown: list[Row] = []
        self.observed: dict[str, set[str]] | None = None      # real path -> agents; None until asked
        self.agent_boxes: dict[str, QCheckBox] = {}
        bar = QHBoxLayout()
        for tool, badge in AGENTS.items():
            box = QCheckBox(badge)
            box.setChecked(True)
            box.setToolTip(tool)
            box.setAccessibleName(f"Show files {tool} uses")
            box.toggled.connect(self._fill)
            self.agent_boxes[tool] = box
            bar.addWidget(box)
        self.shared = QCheckBox("Shared only")
        self.shared.setToolTip("Only files every ticked agent uses")
        self.shared.toggled.connect(self._fill)
        self.bundled = QCheckBox("Plugins")
        self.bundled.setToolTip("Include files that ship inside plugins and caches")
        self.bundled.toggled.connect(self._fill)
        bar.addWidget(self.shared)
        bar.addWidget(self.bundled)
        self.check = QCheckBox("Check sessions")
        self.check.setToolTip("Fill the Seen column from recorded sessions (Claude Code, OpenCode, Antigravity)")
        self.check.toggled.connect(self._on_check)
        bar.addWidget(self.check)
        bar.addStretch(1)
        self.tree = QTreeWidget()
        self.tree.setAccessibleName("Agent files")
        self.tree.setHeaderLabels(["File", "Predicted", "Seen", "Role", "Folder"])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.currentItemChanged.connect(
            lambda item, _old: item and self.selected.emit(item.data(0, Qt.ItemDataRole.UserRole)))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(bar)
        layout.addWidget(self.tree, 1)

    def show_rows(self, rows: list[Row]) -> None:
        self.rows = rows
        self._fill()

    def _on_check(self, on: bool) -> None:
        if on and self.observed is None:
            self.sessions_wanted.emit()
        self._fill()

    def show_observed(self, observed: dict[str, set[str]]) -> None:
        self.observed = observed
        self._fill()

    def _seen(self, row: Row) -> str:
        """Kept apart from the prediction: blank until asked, a dash when no record shows the file."""
        if not self.check.isChecked() or self.observed is None:
            return ""
        users: set[str] = set()
        for path, tools in self.observed.items():
            if path == row.path or (row.role == "skills folder" and path.startswith(row.path + os.sep)):
                users |= tools
        return " ".join(b for t, b in AGENTS.items() if t in users) or "—"

    def _fill(self, *_args) -> None:
        ticked = {tool for tool, box in self.agent_boxes.items() if box.isChecked()}
        self.shown = select(self.rows, ticked, self.shared.isChecked(), self.bundled.isChecked())
        self.tree.blockSignals(True)
        self.tree.clear()
        items = []
        for row in self.shown:
            name = os.path.basename(row.path) + (f" ({row.count} skills)" if row.role == "skills folder" else "")
            item = QTreeWidgetItem([name, " ".join(b for t, b in AGENTS.items() if t in row.users),
                                    self._seen(row), row.role,
                                    _short(os.path.dirname(row.path))])
            item.setData(0, Qt.ItemDataRole.UserRole, row.path)
            item.setToolTip(0, "\n".join([_short(row.path), *(f"also {_short(p)}" for p in sorted(row.via))]))
            items.append(item)
        self.tree.addTopLevelItems(items)
        self.tree.resizeColumnToContents(0)
        self.tree.blockSignals(False)
        self.changed.emit()
