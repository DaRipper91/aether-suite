"""MCP view: every MCP server your AI tools know about, with a probe and an on/off switch.

Listing and probing run off the GUI thread. Nothing is written until a plan of the file changes has
been shown and confirmed. The engine is agentdeck's (see ``aether.data.mcp``).
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from aether.core.bus import SignalBus
from aether.data import mcp
from aether.theme.tokens import Theme
from aether.ui.views.placeholder import PlaceholderCard

COLUMNS = ("Server", "Tool", "Scope", "Type", "State", "Probe", "Runs / connects to")
NAME, TOOL, SCOPE, KIND, STATE, PROBE, TARGET = range(len(COLUMNS))
ALL_TOOLS = "All tools"
WAIT_MS = 30_000


class _Signals(QObject):
    listed = Signal(object)          # list[Server] or an Exception
    probed = Signal(str, str)        # server id, result
    probing_done = Signal()


class _ListTask(QRunnable):
    def __init__(self, signals: _Signals) -> None:
        super().__init__()
        self._signals = signals

    def run(self) -> None:
        try:
            result: object = mcp.servers()
        except Exception as exc:  # noqa: BLE001 - shown to the user, not swallowed
            result = exc
        self._signals.listed.emit(result)


class _ProbeTask(QRunnable):
    def __init__(self, ids: list[str], signals: _Signals, stopped) -> None:
        super().__init__()
        self._ids, self._signals, self._stopped = ids, signals, stopped

    def run(self) -> None:
        for server_id in self._ids:
            if self._stopped():
                break
            try:
                result = mcp.probe(server_id)
            except Exception as exc:  # noqa: BLE001 - shown in the row
                result = str(exc)
            self._signals.probed.emit(server_id, result)
        self._signals.probing_done.emit()


class McpView(QWidget):
    def __init__(self, theme: Theme, bus: SignalBus) -> None:
        super().__init__()
        self._theme, self._bus = theme, bus
        self._closed = False
        self._loaded = False
        self._servers: list[mcp.Server] = []
        self._results: dict[str, str] = {}
        self.card: PlaceholderCard | None = None
        self.confirm = self._ask

        layout = QVBoxLayout(self)
        if not mcp.available():
            layout.setContentsMargins(0, 0, 0, 0)
            self.card = PlaceholderCard(
                "ᛉ", "MCP — agentdeck is not installed.",
                "Aether uses agentdeck to find, probe and switch your MCP servers.",
                "uv tool install 'agentdeck[qt]'")
            layout.addWidget(self.card)
            return

        self._pool = QThreadPool()
        self._pool.setMaxThreadCount(2)
        self._signals = _Signals()
        self._signals.listed.connect(self._on_listed)
        self._signals.probed.connect(self._on_probed)
        self._signals.probing_done.connect(self._on_probing_done)

        layout.setContentsMargins(12, 10, 12, 12)
        row = QHBoxLayout()
        self._filter = QComboBox()
        self._filter.setAccessibleName("Show servers for tool")
        self._filter.addItem(ALL_TOOLS)
        self._filter.currentTextChanged.connect(self._fill)
        self._toggle = self._button("Turn off", "Turn the selected server off or on", self.toggle_selected)
        self._probe_one = self._button("Probe", "Start the selected server and see whether it answers",
                                       self.probe_selected)
        self._probe_all = self._button("Probe all enabled", "Starts every enabled server shown, one at a time",
                                       self.probe_all)
        self._refresh = self._button("Refresh", "Read the config files again", self.refresh)
        row.addWidget(self._filter)
        row.addStretch(1)
        for button in (self._toggle, self._probe_one, self._probe_all, self._refresh):
            row.addWidget(button)
        layout.addLayout(row)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setAccessibleName("MCP servers")
        self.table.setHorizontalHeaderLabels(list(COLUMNS))
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        layout.addWidget(self.table, 1)

        self._status = QLabel("")
        self._status.setWordWrap(True)
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self._status)
        self._update_buttons()

    def _button(self, text: str, tip: str, slot) -> QPushButton:
        button = QPushButton(text)
        button.setToolTip(tip)
        button.clicked.connect(lambda _checked=False: slot())
        return button

    # --- listing -------------------------------------------------------------------------------
    def showEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        super().showEvent(event)
        if self.card is None and not self._loaded:   # read the config files only once the tab is opened
            self.refresh()

    def refresh(self) -> None:
        if self._closed:
            return
        self._loaded = True
        self._status.setText("Reading config files…")
        self._pool.start(_ListTask(self._signals))

    def _on_listed(self, result: object) -> None:
        if self._closed:
            return
        if isinstance(result, Exception):
            self._status.setText(f"Could not read the servers: {result}")
            return
        self._servers = result
        chosen = self._filter.currentText()
        self._filter.blockSignals(True)
        self._filter.clear()
        self._filter.addItems([ALL_TOOLS, *sorted({s.tool for s in result})])
        self._filter.setCurrentText(chosen)
        self._filter.blockSignals(False)
        self._fill()
        on = sum(s.enabled for s in result)
        self._status.setText(f"{len(result)} servers, {on} on, {len(result) - on} off.")

    def _shown(self) -> list[mcp.Server]:
        tool = self._filter.currentText()
        return [s for s in self._servers if tool in (ALL_TOOLS, s.tool)]

    def _fill(self, *_args) -> None:
        keep = self._selected()
        shown = self._shown()
        self.table.setRowCount(len(shown))
        for row, s in enumerate(shown):
            values = (s.name, s.tool, s.scope, s.kind, "on" if s.enabled else "off",
                      self._results.get(s.id, ""), s.target)
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.ItemDataRole.UserRole, s.id)
                item.setToolTip(value)
                self.table.setItem(row, column, item)
            if keep is not None and s.id == keep.id:
                self.table.selectRow(row)
        self._update_buttons()

    def _selected(self) -> mcp.Server | None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        server_id = self.table.item(rows[0].row(), NAME).data(Qt.ItemDataRole.UserRole)
        return next((s for s in self._servers if s.id == server_id), None)

    def select(self, name: str) -> None:
        for row in range(self.table.rowCount()):
            if self.table.item(row, NAME).text() == name:
                self.table.selectRow(row)
                return

    def result_for(self, name: str) -> str:
        return next((self._results.get(s.id, "") for s in self._servers if s.name == name), "")

    def _update_buttons(self) -> None:
        server = self._selected()
        self._toggle.setEnabled(server is not None)
        self._toggle.setText("Turn on" if server is not None and not server.enabled else "Turn off")
        self._probe_one.setEnabled(server is not None)

    # --- probing -------------------------------------------------------------------------------
    def probe_selected(self) -> None:
        server = self._selected()
        if server is not None:
            self._probe([server])

    def probe_all(self) -> None:
        self._probe([s for s in self._shown() if s.enabled])

    def _probe(self, servers: list[mcp.Server]) -> None:
        if self._closed or not servers:
            return
        for s in servers:
            self._results[s.id] = "probing…"
        self._fill()
        self._probe_all.setEnabled(False)
        self._pool.start(_ProbeTask([s.id for s in servers], self._signals, lambda: self._closed))

    def _on_probed(self, server_id: str, result: str) -> None:
        if self._closed:
            return
        self._results[server_id] = result
        self._fill()

    def _on_probing_done(self) -> None:
        if not self._closed:
            self._probe_all.setEnabled(True)

    # --- switching -----------------------------------------------------------------------------
    def _ask(self, text: str) -> bool:
        box = QMessageBox(QMessageBox.Icon.Question, "Change config files", text,
                          QMessageBox.StandardButton.Apply | QMessageBox.StandardButton.Cancel, self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        return box.exec() == QMessageBox.StandardButton.Apply

    def toggle_selected(self) -> None:
        server = self._selected()
        if server is None:
            return
        verb = "Turn off" if server.enabled else "Turn on"
        try:
            toggle = mcp.plan_toggle(server.id)
            if not self.confirm(f"{verb} {server.name} ({server.tool}, {server.scope})?\n\n"
                                + "\n".join(toggle.lines)
                                + "\n\nRunning sessions pick this up when they restart."):
                return
            mcp.apply(toggle)
        except Exception as exc:  # noqa: BLE001 - a broken config file must be reported, not crash the view
            self._status.setText(f"Nothing changed: {exc}")
            return
        self._results.pop(server.id, None)
        self._bus.show_toast.emit(f"{server.name} turned {'off' if server.enabled else 'on'}.", "info")
        self.refresh()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._closed = True
        if self.card is None:
            self._pool.clear()
            self._pool.waitForDone(WAIT_MS)
        super().closeEvent(event)
