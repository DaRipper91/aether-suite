"""Rich dialog implementations for the Qt GUI."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .. import deck, health, sync
from .. import plan as planmod
from ..model import Item, state_file
from ..scaffold import SUPPORTED_TARGETS, TemplateTarget, resolve_destination, validate_name
from . import themes
from .settings import get_settings
from .themes import apply_theme, get_theme_names

ID_ROLE = Qt.ItemDataRole.UserRole


def _mark(item: Item) -> str:
    if not item.enabled:
        return "✗"
    if state := item.extra.get("sync"):
        return sync.STATES[state][0]
    return "★" if item.extra.get("favorite") else "⚠" if item.warnings else ""


class ConfirmPlanDialog(QDialog):
    """Show a plan and ask for confirmation before applying."""

    def __init__(self, plan: planmod.Plan, title: str | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title or f"Plan: {plan.summary}")
        self.setMinimumWidth(600)
        self.setMinimumHeight(400)
        self.plan = plan

        layout = QVBoxLayout(self)

        # Summary
        summary = QLabel(f"<b>Plan: {plan.summary}</b>")
        summary.setWordWrap(True)
        layout.addWidget(summary)

        # Actions
        if plan.skipped:
            skipped_label = QLabel("<b>Skipped:</b>")
            layout.addWidget(skipped_label)
            for s in plan.skipped:
                item = QLabel(f"  ⏭  {s}")
                item.setWordWrap(True)
                layout.addWidget(item)

        visible_actions = [a for a in plan.actions if a.get("file") != str(state_file())] or plan.actions
        if visible_actions:
            actions_label = QLabel("<b>Actions:</b>")
            layout.addWidget(actions_label)
            for a in visible_actions:
                item = QLabel(f"  ▸  {planmod.describe(a)}")
                item.setWordWrap(True)
                layout.addWidget(item)

        # Buttons
        buttons = QDialogButtonBox()
        apply_btn = buttons.addButton("Apply", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        apply_btn.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class TagPromptDialog(QDialog):
    """Dialog for adding/removing tags."""

    def __init__(self, targets: list[Item], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tags")
        self.setMinimumWidth(500)
        self.targets = targets

        layout = QVBoxLayout(self)

        current_tags = sorted({t for i in targets for t in i.extra.get("tags", [])})
        label_text = f"Tags for {len(targets)} item(s). Current: {', '.join(current_tags) or '—'}"
        layout.addWidget(QLabel(label_text))

        self.input = QLineEdit()
        self.input.setPlaceholderText("audit daily -old   (prefix with - to remove)")
        layout.addWidget(self.input)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def get_tags(self) -> tuple[list[str], list[str]]:
        """Return (add_tags, remove_tags)."""
        words = self.input.text().split()
        add = [w.lstrip("+") for w in words if not w.startswith("-")]
        remove = [w[1:] for w in words if w.startswith("-")]
        return add, remove


class ScopePickerDialog(QDialog):
    """Dialog for picking a destination scope."""

    def __init__(self, verb: str, count: int, scopes: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{verb.capitalize()} {count} item(s) to…")
        self.setMinimumWidth(500)
        self.setMinimumHeight(400)
        self.scopes = scopes

        layout = QVBoxLayout(self)

        layout.addWidget(QLabel(f"{verb.capitalize()} {count} item(s) to…"))

        self.list = QListWidget()
        for sc in scopes:
            display = Path(sc).name if sc.startswith("project:") else sc
            item = QListWidgetItem(display)
            item.setData(ID_ROLE, sc)
            self.list.addItem(item)
        self.list.setCurrentRow(0)
        layout.addWidget(self.list)

        self.custom_input = QLineEdit()
        self.custom_input.setPlaceholderText("…or type a project path, e.g. ~/Projects/repohub")
        layout.addWidget(self.custom_input)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._selected_scope: str | None = None

    def _on_accept(self) -> None:
        if self.custom_input.text().strip():
            try:
                self._selected_scope = sync.parse_scope(self.custom_input.text().strip())
                self.accept()
            except ValueError as e:
                QMessageBox.warning(self, "agentdeck", str(e))
        elif cur := self.list.currentItem():
            self._selected_scope = cur.data(ID_ROLE)
            self.accept()

    def get_scope(self) -> str | None:
        return self._selected_scope


class ConflictDialog(QDialog):
    """Dialog for resolving sync conflicts with diff view."""

    def __init__(self, items: list[Item], target: Item, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Sync {target.name}")
        self.resize(800, 500)
        self.items = items
        self.target = target

        layout = QVBoxLayout(self)

        state = target.extra.get("sync", "missing")
        sym, meaning = sync.STATES[state]
        layout.addWidget(QLabel(f"{sym} {target.name} ({deck.scope_label(target)}): {meaning}\n"
                                f"a/ = source {target.extra.get('sync_source', '?')}   b/ = this copy"))

        self.diff = QPlainTextEdit(sync.diff(items, target))
        self.diff.setReadOnly(True)
        self.diff.setFont(QFont("Monospace", 10))
        layout.addWidget(self.diff)

        buttons = QDialogButtonBox()
        self._choice: str | None = None

        for label, direction in [
            ("Push source → copy", "push"),
            ("Pull copy → source", "pull"),
            ("Detach", "detach"),
        ]:
            btn = buttons.addButton(label, QDialogButtonBox.ButtonRole.AcceptRole)
            btn.clicked.connect(lambda _, d=direction: self._choose(d))

        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _choose(self, direction: str) -> None:
        self._choice = direction
        self.accept()

    def get_choice(self) -> str | None:
        return self._choice


class DoctorDialog(QDialog):
    """Dialog for doctor findings with async probe support."""

    def __init__(self, items: list[Item], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Doctor")
        self.resize(900, 500)
        self.items = items
        self.show_info = False
        self._findings: list[health.Finding] = []

        layout = QVBoxLayout(self)

        self.summary = QLabel("Running checks…")
        layout.addWidget(self.summary)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["level", "kind", "name", "problem"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.activated.connect(self._jump)
        layout.addWidget(self.table)

        btn_layout = QVBoxLayout()
        probe_btn = QPushButton("Probe MCP servers")
        probe_btn.clicked.connect(self._probe)
        btn_layout.addWidget(probe_btn)

        toggle_btn = QPushButton("Show/hide info")
        toggle_btn.clicked.connect(self._toggle_info)
        btn_layout.addWidget(toggle_btn)

        layout.addLayout(btn_layout)

        self._run_checks(False)

    def _run_checks(self, probe: bool) -> None:
        from .worker import DoctorWorker
        self.summary.setText("Probing MCP servers…" if probe else "Running checks…")
        self.worker = DoctorWorker(self.items, probe, self)
        self.worker.signals.finished.connect(lambda f: self._show(f, probe))
        self.worker.signals.error.connect(lambda e: self.summary.setText(f"Error: {e}"))
        self.worker.start()

    def _show(self, findings: list[health.Finding], probe: bool) -> None:
        self._findings = findings
        self.table.setRowCount(0)
        t = themes.active()
        colors = {"error": t.role("error"), "warn": t.role("warning"), "info": t.role("secondary")}
        for _n, f in enumerate(findings):
            if f.level == "info" and not self.show_info:
                continue
            row = self.table.rowCount()
            self.table.insertRow(row)
            for c, text in enumerate([
                f.level,
                str(f.item.kind) if f.item else "",
                f.item.name if f.item else "",
                f.message
            ]):
                item = QTableWidgetItem(text)
                if c == 0 and text in colors:
                    item.setForeground(colors[text])
                self.table.setItem(row, c, item)
        self.table.resizeColumnsToContents()

        counts = {lvl: sum(f.level == lvl for f in findings) for lvl in colors}
        probed = "  (MCP servers probed)" if probe else "  (click Probe to probe MCP servers)"
        self.summary.setText(f"{counts['error']} errors · {counts['warn']} warnings · {counts['info']} info{probed}")

    def _probe(self) -> None:
        self._run_checks(True)

    def _toggle_info(self) -> None:
        self.show_info = not self.show_info
        self._show(self._findings, False)

    def _jump(self, index) -> None:
        row = index.row()
        if 0 <= row < len(self._findings):
            f = self._findings[row]
            if f.item:
                self.done(1)  # Custom return code for jump
                self._jump_item_id = f.item.id
                self.close()

    def get_jump_item_id(self) -> str | None:
        return getattr(self, '_jump_item_id', None)


class HistoryDialog(QDialog):
    """Dialog showing change history."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Change History")
        self.resize(800, 500)

        layout = QVBoxLayout(self)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["when", "change", "actions"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)

        entries = planmod.history()
        if entries:
            for e in reversed(entries):
                at = e["at"]
                when = f"{at[:4]}-{at[4:6]}-{at[6:8]} {at[9:11]}:{at[11:13]}:{at[13:15]}"
                visible = [a for a in e["actions"] if a.get("file") != str(state_file())] or e["actions"]
                row = self.table.rowCount()
                self.table.insertRow(row)
                self.table.setItem(row, 0, QTableWidgetItem(when))
                self.table.setItem(row, 1, QTableWidgetItem(e["summary"]))
                self.table.setItem(row, 2, QTableWidgetItem(str(len(visible))))
        else:
            layout.addWidget(QLabel("No changes yet."))

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class HelpDialog(QDialog):
    """Help dialog with task-oriented guide and key bindings."""

    def __init__(self, key_bindings: list[tuple[str, str]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Help")
        self.resize(700, 600)

        layout = QVBoxLayout(self)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        content_layout = QVBoxLayout(content)

        # Build help text
        text = QTextBrowser()
        text.setOpenLinks(False)
        text.setHtml(self._build_help_html(key_bindings))
        content_layout.addWidget(text)

        scroll.setWidget(content)
        layout.addWidget(scroll)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _build_help_html(self, key_bindings: list[tuple[str, str]]) -> str:
        html = """
        <h2>Getting started</h2>
        <p>Browse with the sidebar or type a name in Search. Search accepts words plus filters:</p>
        <pre style="color: cyan;">kind:skill  provider:codex  tag:review  enabled:no  warn:yes  fav:yes
sync:attention  used:no</pre>

        <h2>Work with items</h2>
        <p>Select one or more rows, then disable, enable, delete, favorite, tag, copy, move, or sync.</p>
        <p>Copy creates a tracked copy. When a tracked copy changes, Sync shows its diff and lets you
        push the source, pull the copy, or detach it without deleting either file.</p>

        <h2>Stay safe</h2>
        <p>Every file-changing action shows a plan first; Apply applies it and Cancel cancels it. Doctor finds
        configuration problems. Undo reverses the newest completed change.</p>

        <h2>Keys</h2>
        <table>
        """
        for key, desc in key_bindings:
            html += f"<tr><td style='color: cyan; padding-right: 1em;'>{key}</td><td>{desc}</td></tr>"
        html += """
        </table>

        <h2>Symbols</h2>
        <table>
        <tr><td style='color: red;'>✗</td><td>disabled</td></tr>
        <tr><td style='color: yellow;'>★</td><td>favorite</td></tr>
        <tr><td style='color: yellow;'>⚠</td><td>has warnings</td></tr>
        <tr><td style='color: cyan;'>●</td><td>selected</td></tr>
        """
        for _state, (sym, meaning) in sync.STATES.items():
            html += f"<tr><td>{sym}</td><td>tracked copy: {meaning}</td></tr>"
        html += """
        </table>
        <p>Press Esc to close this guide.</p>
        """
        return html


class EditDialog(QDialog):
    """In-app editor for item files."""

    def __init__(self, item: Item, content: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Edit {item.name}")
        self.resize(900, 700)
        self.item = item
        self.original = content

        layout = QVBoxLayout(self)

        layout.addWidget(QLabel(f"Edit {item.name} · Ctrl+S saves · Esc cancels"))

        self.editor = QTextEdit()
        self.editor.setPlainText(content)
        self.editor.setFont(QFont("Monospace", 11))
        self.editor.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        layout.addWidget(self.editor)

        hint = QLabel("Raw file editor. Saving checks the file has not changed, then records an undoable edit.")
        hint.setStyleSheet("color: gray;")
        layout.addWidget(hint)

        buttons = QDialogButtonBox()
        save_btn = buttons.addButton("Save", QDialogButtonBox.ButtonRole.AcceptRole)
        save_btn.setShortcut(QKeySequence("Ctrl+S"))
        buttons.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._saved_content: str | None = None

    def _on_save(self) -> None:
        self._saved_content = self.editor.toPlainText()
        self.accept()

    def get_content(self) -> str | None:
        return self._saved_content


class MoreActionsDialog(QDialog):
    """Touch-friendly modal menu for secondary item actions."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Actions")
        self.setMinimumWidth(300)

        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("<b>Actions</b>"))

        self.list = QListWidget()
        actions = [
            ("Disable item(s)", "disable"),
            ("Enable item(s)", "enable"),
            ("Delete item(s)", "delete"),
            ("Copy to scope…", "copy"),
            ("Move to scope…", "move"),
            ("Undo last change", "undo"),
            ("Doctor checks", "doctor"),
            ("Change history", "history"),
            ("Rescan deck", "reload"),
            ("Select / unselect all", "select_all"),
            ("Next theme", "cycle_theme"),
            ("Help", "help"),
            ("Quit", "quit"),
        ]
        for label, action_id in actions:
            item = QListWidgetItem(label)
            item.setData(ID_ROLE, action_id)
            self.list.addItem(item)
        self.list.activated.connect(self._on_activated)
        layout.addWidget(self.list)

        layout.addWidget(QLabel("Tap an action · Esc to close"))

        self._chosen_action: str | None = None

    def _on_activated(self, index) -> None:
        item = self.list.item(index.row())
        self._chosen_action = item.data(ID_ROLE)
        self.accept()

    def get_action(self) -> str | None:
        return self._chosen_action


class PreferencesDialog(QDialog):
    """Preferences/settings dialog."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Preferences")
        self.setMinimumWidth(500)
        self.settings = get_settings()

        layout = QVBoxLayout(self)

        # Theme
        layout.addWidget(QLabel("<b>Theme</b>"))
        self.theme_combo = QListWidget()
        for theme_key in get_theme_names():
            item = QListWidgetItem(theme_key)
            item.setData(ID_ROLE, theme_key)
            self.theme_combo.addItem(item)
        current = self.settings.get_theme()
        for i in range(self.theme_combo.count()):
            if self.theme_combo.item(i).data(ID_ROLE) == current:
                self.theme_combo.setCurrentRow(i)
                break
        layout.addWidget(self.theme_combo)

        # Checkboxes
        self.start_minimized = QCheckBox("Start minimized to system tray")
        self.start_minimized.setChecked(self.settings.get_start_minimized())
        layout.addWidget(self.start_minimized)

        self.confirm_deletes = QCheckBox("Confirm deletions")
        self.confirm_deletes.setChecked(self.settings.get_confirm_deletes())
        layout.addWidget(self.confirm_deletes)

        self.auto_reload = QCheckBox("Auto-reload on startup")
        self.auto_reload.setChecked(self.settings.get_auto_reload())
        layout.addWidget(self.auto_reload)

        # Buttons
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_accept(self) -> None:
        self.settings.set_theme(self.theme_combo.currentItem().data(ID_ROLE))
        self.settings.set_start_minimized(self.start_minimized.isChecked())
        self.settings.set_confirm_deletes(self.confirm_deletes.isChecked())
        self.settings.set_auto_reload(self.auto_reload.isChecked())
        apply_theme(QApplication.instance(), self.settings.get_theme())
        self.accept()


class SplashScreen(QWidget):
    """Splash screen shown during startup."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint)
        self.setFixedSize(400, 250)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)

        t = themes.active()
        # Card-like container
        card = QWidget()
        card.setStyleSheet(f"""
            background-color: {t.role('surface')};
            border: 2px solid {t.role('border')};
            border-radius: 8px;
        """)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(30, 30, 30, 30)

        title = QLabel("agentdeck")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet(f"color: {t.role('primary')}; font-size: 28px; font-weight: bold;")
        card_layout.addWidget(title)

        subtitle = QLabel("AI Toolkit Manager")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setStyleSheet(f"color: {t.role('foreground')}; font-size: 14px;")
        card_layout.addWidget(subtitle)

        self.status = QLabel("Loading…")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setStyleSheet(f"color: {t.role('secondary')}; font-size: 12px; margin-top: 20px;")
        card_layout.addWidget(self.status)

        layout.addWidget(card)

    def set_status(self, text: str) -> None:
        self.status.setText(text)
        QApplication.processEvents()


class NewItemDialog(QDialog):
    """Dialog for creating a new agent, skill, command, or chain from templates."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("New Item…")
        self.setModal(True)
        self.resize(540, 300)
        self.setAccessibleName("New Item Dialog")

        layout = QVBoxLayout(self)

        form = QFormLayout()
        self.target_combo = QComboBox()
        self.target_combo.setAccessibleName("Target Item Type")
        for t in SUPPORTED_TARGETS:
            self.target_combo.addItem(f"{t.label} ({t.provider})", t)
        self.target_combo.currentIndexChanged.connect(self._validate_and_preview)
        form.addRow("Type:", self.target_combo)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("e.g. repo-scout (letters, numbers, hyphens)")
        self.name_edit.setAccessibleName("Item Name")
        self.name_edit.textChanged.connect(self._validate_and_preview)
        form.addRow("Name:", self.name_edit)

        self.desc_edit = QLineEdit()
        self.desc_edit.setPlaceholderText("Short description of purpose")
        self.desc_edit.setAccessibleName("Item Description")
        form.addRow("Description:", self.desc_edit)

        t = themes.active()
        self.path_label = QLabel()
        self.path_label.setStyleSheet(f"color: {t.role('placeholder')}; font-family: monospace; font-size: 11px;")
        self.path_label.setWordWrap(True)
        form.addRow("Target path:", self.path_label)

        self.warn_label = QLabel()
        self.warn_label.setStyleSheet(f"color: {t.role('error')}; font-size: 11px;")
        self.warn_label.setWordWrap(True)
        self.warn_label.hide()
        form.addRow("", self.warn_label)

        layout.addLayout(form)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.btn_ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.btn_ok.setText("Create Item")
        self.btn_ok.setEnabled(False)
        layout.addWidget(self.buttons)

        self._validate_and_preview()

    def _validate_and_preview(self) -> None:
        target: TemplateTarget = self.target_combo.currentData()
        name = self.name_edit.text().strip()
        if not name:
            self.path_label.setText("Enter an item name")
            self.warn_label.hide()
            self.btn_ok.setEnabled(False)
            return

        try:
            valid_name = validate_name(name)
            dst, _ = resolve_destination(target.kind, target.provider, valid_name)
            self.path_label.setText(str(dst).replace(str(Path.home()), "~"))
            if dst.exists():
                self.warn_label.setText("File already exists at destination!")
                self.warn_label.show()
                self.btn_ok.setEnabled(False)
            else:
                self.warn_label.hide()
                self.btn_ok.setEnabled(True)
        except Exception as e:
            self.path_label.setText("-")
            self.warn_label.setText(str(e))
            self.warn_label.show()
            self.btn_ok.setEnabled(False)

    def result_data(self) -> tuple[TemplateTarget, str, str]:
        return self.target_combo.currentData(), self.name_edit.text().strip(), self.desc_edit.text().strip()

