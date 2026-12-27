"""Workspace view — Aether's own tree, editor and terminal as three glass panes."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox, QSplitter, QVBoxLayout, QWidget

from aether.config.settings import SettingsStore
from aether.core.bus import SignalBus
from aether.theme.tokens import Theme
from aether.ui.chrome import PillTabWidget
from aether.ui.glass import PaneFrame
from aether.ui.motion import Motion
from aether.ui.workspace.editor import CodeEditor
from aether.ui.workspace.terminal import TerminalWidget
from aether.ui.workspace.tree import WorkspaceTree


class WorkspaceView(QWidget):
    """Explorer on the left; the editor over the terminal on the right. Each is a glass pane,
    and the splitter handle is the gap between them."""

    def __init__(self, settings: SettingsStore, theme: Theme, bus: SignalBus,
                 motion: Motion | None = None) -> None:
        super().__init__()
        self._settings = settings
        self._theme = theme
        self._bus = bus
        self._motion = motion or Motion(settings, self)
        self._open: dict[str, CodeEditor] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        root = self._settings.get("general", "workspace_root")
        self._tree = WorkspaceTree(str(root), self._theme, self._bus, self)
        self._tree.open_file_requested.connect(self.open_file)

        self._tabs = PillTabWidget(self._theme, self._motion)
        self._tabs.setTabsClosable(True)
        self._tabs.tabCloseRequested.connect(self.close_editor)

        self._terminal = TerminalWidget(self._theme, self._bus, self)

        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(PaneFrame("Editor", self._tabs, theme))
        right.addWidget(PaneFrame("Terminal", self._terminal, theme))
        right.setStretchFactor(0, 3)
        right.setStretchFactor(1, 2)
        right.setChildrenCollapsible(False)

        body = QSplitter(Qt.Orientation.Horizontal)
        body.addWidget(PaneFrame("Explorer", self._tree, theme))
        body.addWidget(right)
        body.setStretchFactor(0, 0)
        body.setStretchFactor(1, 1)
        body.setSizes([300, 900])
        body.setChildrenCollapsible(False)
        layout.addWidget(body, 1)

        self._settings.changed.connect(self._on_setting_changed)
        self._bus.open_file_in_editor.connect(self.open_file)
        self._bus.send_to_terminal.connect(self.send_to_terminal)

    def _on_setting_changed(self, category: str, key: str, value: object) -> None:
        if category == "general" and key == "workspace_root":
            self._tree.set_root(str(value))

    def open_paths(self) -> list[str]:
        """Files open in editor tabs, so nothing moves them from under the buffer."""
        return [e.file_path for e in self._open.values() if isinstance(e, CodeEditor) and e.file_path]

    def goto_line(self, path: str, line: int) -> None:
        editor = self._open.get(os.path.abspath(path))
        if isinstance(editor, CodeEditor) and line:
            editor.goto_line(line)

    def open_file(self, path: str) -> None:
        path = os.path.abspath(str(path))
        if path in self._open:
            self._tabs.setCurrentWidget(self._open[path])
            return
        editor = CodeEditor(self._theme, self._bus, self)
        if not editor.open_file(path):
            self._bus.show_toast.emit(f"Could not open {path}", "error")
            return
        self._open[path] = editor
        self._tabs.addTab(editor, path.split("/")[-1])
        self._tabs.setCurrentWidget(editor)
        editor.dirty_changed.connect(lambda dirty, p=path: self._tree.set_file_dirty(p, dirty))

    def _ask_save_changes(self, path: str | None) -> QMessageBox.StandardButton:
        """Ask what to do with an unsaved buffer. Closing the dialog counts as Cancel."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Unsaved changes")
        box.setText(f"Save changes to {os.path.basename(path or 'untitled')}?")
        box.setInformativeText("Your changes will be lost if you discard them.")
        box.setStandardButtons(QMessageBox.StandardButton.Save
                               | QMessageBox.StandardButton.Discard
                               | QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Save)
        box.setEscapeButton(QMessageBox.StandardButton.Cancel)
        return QMessageBox.StandardButton(box.exec())

    def _resolve_dirty(
        self,
        editor: CodeEditor,
        *,
        defer_discard: list[CodeEditor] | None = None,
    ) -> bool:
        """True if the buffer is clean or the user chose Save/Discard. Never writes without consent."""
        if not editor.is_dirty:
            return True
        choice = self._ask_save_changes(editor.file_path)
        if choice == QMessageBox.StandardButton.Save:
            if editor.save():
                return True
            self._bus.show_toast.emit(f"Could not save {editor.file_path}", "error")
            return False
        if choice == QMessageBox.StandardButton.Discard:
            if defer_discard is not None:
                defer_discard.append(editor)
            else:
                editor.discard()
            return True
        return False

    def close_editor(self, index: int) -> None:
        editor = self._tabs.widget(index)
        if isinstance(editor, CodeEditor):
            if not self._resolve_dirty(editor):
                return
            path = editor.file_path
            if path:
                self._open.pop(path, None)
                self._tree.set_file_dirty(path, False)
        self._tabs.removeTab(index)

    def confirm_close(self) -> bool:
        """Ask about every dirty buffer before the window closes. Returns False to cancel."""
        editors = [self._tabs.widget(i) for i in range(self._tabs.count())]
        to_discard: list[CodeEditor] = []
        for editor in editors:
            if isinstance(editor, CodeEditor) and not self._resolve_dirty(editor, defer_discard=to_discard):
                return False
        for editor in to_discard:
            editor.discard()
        return True

    def send_to_terminal(self, text: str) -> None:
        self._terminal.worker.write(text)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._terminal.worker.stop()
        super().closeEvent(event)
