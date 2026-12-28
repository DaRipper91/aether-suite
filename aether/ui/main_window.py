"""Aether main window — the host shell.

A glass nav rail, a stack of views and a powerline bar, floating over a wallpaper that
``glass.Backdrop`` paints. Aether owns this shell; embedded widgets are placed inside it and
never see its internals.
"""
from __future__ import annotations

import os
import platform
import socket
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QGridLayout, QMainWindow, QStackedWidget

from aether.config.settings import SETTINGS_SCHEMA, SettingsStore
from aether.core.bus import SignalBus
from aether.mapview import layout
from aether.theme.tokens import Theme
from aether.ui.chrome import NavRail, PowerlineBar, ToastCard
from aether.ui.entrance import Entrance
from aether.ui.glass import EDGE, GAP, Backdrop, mark_pane
from aether.ui.motion import Motion
from aether.ui.palette import Command, CommandPalette, scan_files
from aether.ui.settings_dialog import APP_STATE_KEYS, SettingsDialog
from aether.ui.terms_dialog import TermsDialog
from aether.ui.tour import TourOverlay, build_steps
from aether.ui.tour.anchors import Anchors
from aether.ui.tour.steps import CONTEXT_STEP_IDS, Sections
from aether.ui.views.arrivals import ArrivalsDialog
from aether.ui.views.checkpoints import CheckpointsDialog
from aether.ui.views.config import ConfigView
from aether.ui.views.dashboard import DashboardView, default_projects_dir
from aether.ui.views.deck import DeckView
from aether.ui.views.find import FindDialog
from aether.ui.views.map import MapView
from aether.ui.views.mcp import McpView
from aether.ui.views.mimir import MimirView
from aether.ui.views.room import RoomView
from aether.ui.views.workspace import WorkspaceView
from aether.watch import Watcher, stray

WATCH_MS = 10_000

VIEWS = ("dashboard", "room", "deck", "mimir", "workspace", "config", "map", "mcp")

# view id -> (rune, name, tooltip). The shortcut is Alt+<position>, shown on the rail.
VIEW_META: dict[str, tuple[str, str, str]] = {
    "dashboard": ("ᚨ", "Dashboard", "Fleet, Security & Agents at a glance (Alt+1)"),
    "room": ("ᚱ", "Room", "Autonomous Team Room & Task Board (Alt+2)"),
    "deck": ("ᛞ", "Deck", "Agent Toolkit, Skills & Arsenal (Alt+3)"),
    "mimir": ("ᛗ", "Mímir", "Sovereign Safety Firewall & Control Deck (Alt+4)"),
    "workspace": ("ᚹ", "Workspace", "Code Editor & POSIX Terminal (Alt+5)"),
    "config": ("ᚲ", "Config", "Which instruction files each harness loads, and what to fix (Alt+6)"),
    "map": ("ᛚ", "Map", "A folder as a treemap, with inspector and terminal (Alt+7)"),
    "mcp": ("ᛉ", "MCP", "MCP servers across your AI tools: probe, turn off and on (Alt+8)"),
}


def _git_branch(root: Path) -> str:
    """The checked-out branch of ``root``, read from .git/HEAD (no subprocess)."""
    try:
        head = (root / ".git" / "HEAD").read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return head.removeprefix("ref: refs/heads/") if head.startswith("ref: ") else head[:7]


class AetherMainWindow(QMainWindow):
    def __init__(self, settings: SettingsStore, theme: Theme, bus: SignalBus) -> None:
        super().__init__()
        self._settings = settings
        self._theme = theme
        self._bus = bus
        self._shut_down = False
        self.setWindowTitle("Aether")
        self.setObjectName("aetherMainWindow")

        self._motion = Motion(settings, self)
        backdrop = Backdrop(theme, settings, self._motion)
        grid = QGridLayout(backdrop)
        grid.setContentsMargins(EDGE, EDGE, EDGE, EDGE)
        grid.setSpacing(GAP)

        self._rail = NavRail([(v, *VIEW_META[v][:2], VIEW_META[v][2]) for v in VIEWS], theme, self._motion)
        self._rail.viewRequested.connect(self._switch_view)
        self._rail.settingsRequested.connect(self._open_settings)
        self._rail.helpRequested.connect(self.start_tour)
        self._nav_buttons = self._rail.buttons

        self._stack = QStackedWidget()
        self._stack.addWidget(DashboardView(theme, bus))
        for view in (RoomView(theme, bus), DeckView(theme, bus), MimirView(theme, bus)):
            self._stack.addWidget(mark_pane(view))  # a glass pane; the guest inside keeps its own look
        workspace = WorkspaceView(settings, theme, bus, self._motion)
        self._stack.addWidget(workspace)
        self._stack.addWidget(ConfigView(theme, bus))
        map_view = MapView(settings, theme, bus)
        map_view.busy_paths = workspace.open_paths
        self._stack.addWidget(map_view)
        self._stack.addWidget(mark_pane(McpView(theme, bus)))

        self._bar = PowerlineBar(theme)
        self._bar.themeClicked.connect(self._open_settings)
        self._bar.set_state(host=f"{socket.gethostname()} · {platform.machine()}")

        grid.addWidget(self._rail, 0, 0)
        grid.addWidget(self._stack, 0, 1)
        grid.addWidget(self._bar, 1, 0, 1, 2)
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(0, 1)
        self.setCentralWidget(backdrop)
        self.entrance: Entrance | None = None
        self._entered = False

        self._toast = ToastCard(theme, self._motion, backdrop)

        for idx, view_id in enumerate(VIEWS):
            QShortcut(QKeySequence(f"Alt+{idx + 1}"), self, lambda v=view_id: self._switch_view(v))
        QShortcut(QKeySequence("Ctrl+,"), self, self._open_settings)
        QShortcut(QKeySequence("F1"), self, self.start_tour_here)
        QShortcut(QKeySequence("F2"), self, self.show_terms)
        QShortcut(QKeySequence("Ctrl+P"), self, self._toggle_palette)
        self._tour: TourOverlay | None = None
        self._palette = CommandPalette(self, theme, self._commands(), self._workspace_files, self._open_workspace_file)

        self._bus.show_toast.connect(self._on_toast)
        self._bus.checkpoints_requested.connect(self.show_checkpoints)
        self._bus.folder_requested.connect(self.show_in_map)
        self._bus.device_requested.connect(self.show_device)
        self.find_dialog: FindDialog | None = None
        self.checkpoints_dialog: CheckpointsDialog | None = None
        self.arrivals_dialog: ArrivalsDialog | None = None
        self.arrivals: dict[str, str] = {}          # new files waiting for a home: path -> why
        self._watcher: Watcher | None = None
        self._watch_timer = QTimer(self)
        self._watch_timer.setInterval(WATCH_MS)
        self._watch_timer.timeout.connect(self.check_new_files)
        self._set_watching()
        self._bus.dock_requested.connect(self._on_dock_requested)
        self._settings.changed.connect(self._on_setting_changed)

        self._restore_view()
        self.refresh_theme()
        QTimer.singleShot(1500, self, self._offer_tour)

    def _switch_view(self, view_id: str) -> None:
        self._stack.setCurrentIndex(VIEWS.index(view_id))
        self._settings.set("general", "last_view", view_id)
        self._rail.set_current(view_id)
        self._bar.set_state(view=VIEW_META[view_id][1])
        self._bus.view_changed.emit(view_id)

    def _restore_view(self) -> None:
        try:
            last = self._settings.get("general", "last_view")
            self._switch_view(last if last in VIEWS else "dashboard")
        except KeyError:
            self._switch_view("dashboard")

    def _open_settings(self) -> None:
        SettingsDialog(self._settings, self).exec()

    def _workspace_root(self) -> str:
        return str(Path(str(self._settings.get("general", "workspace_root"))).expanduser())

    def _workspace_files(self) -> list[str]:
        return scan_files(self._workspace_root())

    def _open_workspace_file(self, rel: str) -> None:
        self._bus.open_file_in_editor.emit(str(Path(self._workspace_root()) / rel))
        self._switch_view("workspace")

    def _commands(self) -> list[Command]:
        """Everything the palette offers besides files. Built from the same tables as the rail."""
        cmds = [Command(f"Go to {name}", f"Alt+{i}", lambda v=vid: self._switch_view(v))
                for i, (vid, (_rune, name, _tip)) in enumerate(VIEW_META.items(), start=1)]
        cmds.append(Command("Map: open folder…", "", lambda: self._map_view().choose_folder()))
        cmds.append(Command("Map: where is this used", "", lambda: self._map_view().show_where_used()))
        cmds.append(Command("Map: where should this file go?", "", lambda: self._map_view().choose_file_to_sort()))
        cmds.append(Command("Map: review a document…", "", lambda: self._map_view().choose_file_to_review()))
        cmds.append(Command("Map: take a snapshot of this folder", "", lambda: self._map_view().take_snapshot()))
        cmds.append(Command("Map: compare with the latest snapshot", "", lambda: self._map_view().compare_latest()))
        cmds.append(Command("Map: edit layout rules", "", self._edit_layout_rules))
        cmds.append(Command("Find in files…", "", self.show_find))
        cmds.append(Command("Checkpoints: archive tags and bundles", "", self.show_checkpoints))
        cmds.append(Command("Review new files", "", self.show_arrivals))
        cmds.append(Command("Open Settings", "Ctrl+,", self._open_settings))
        cmds.append(Command("Start the guided tour", "F1", self.start_tour))
        cmds.append(Command("Terms: what things are called", "F2", self.show_terms))
        steps = build_steps(VIEW_META, SETTINGS_SCHEMA, APP_STATE_KEYS)
        for section, index in Sections.of(steps).first.items():
            cmds.append(Command(f"Tour: {section}", "", lambda i=index: self.start_tour(i)))
        return cmds

    def _edit_layout_rules(self) -> None:
        self._bus.open_file_in_editor.emit(str(layout.write_template()))
        self._switch_view("workspace")

    # --- find, checkpoints and new files ------------------------------------------------------
    def show_find(self) -> None:
        if self.find_dialog is None:
            self.find_dialog = FindDialog(self._workspace_root(), self)
            self.find_dialog.opened.connect(self._open_match)
        self.find_dialog.show()
        self.find_dialog.raise_()
        self.find_dialog.query.setFocus()

    def _open_match(self, path: str, line: int) -> None:
        self._bus.open_file_in_editor.emit(path)
        self._switch_view("workspace")
        self._stack.widget(VIEWS.index("workspace")).goto_line(path, line)

    def show_checkpoints(self) -> None:
        if self.checkpoints_dialog is not None:
            self.checkpoints_dialog.close()
        self.checkpoints_dialog = CheckpointsDialog(default_projects_dir(), self)
        self.checkpoints_dialog.show()

    def _watched(self) -> list[tuple[str, str]]:
        out = []
        inbox = str(self._settings.get("general", "inbox_folder")).strip()
        if inbox:
            out.append(("inbox", os.path.abspath(os.path.expanduser(inbox))))
        if self._settings.get("general", "watch_agent_files"):
            home = os.path.expanduser("~")
            out += [("agent", p) for p in (home, os.path.join(home, "Desktop"), os.path.join(home, "Downloads"))]
        return out

    def _set_watching(self) -> None:
        """Both watches are off until chosen in Settings."""
        if not self._watched():
            self._watch_timer.stop()
            return
        self._watcher = self._watcher or Watcher()
        self.check_new_files()                      # takes the baseline for a folder not seen before
        self._watch_timer.start()

    def check_new_files(self) -> None:
        if self._watcher is None:
            return
        rules = layout.load()
        found: dict[str, str] = {}
        for kind, folder in self._watched():
            for path in self._watcher.poll(kind, folder):
                if kind == "agent":
                    if hit := stray(path, rules):
                        what, belongs = hit
                        found[path] = f"a new {what}" + (f"; your rules put it in {belongs}" if belongs else "")
                elif not os.path.basename(path).startswith(".") and os.path.isfile(path):
                    found.setdefault(path, "new in your inbox folder")
        if found:
            self.arrivals.update(found)
            first = os.path.basename(next(iter(found)))
            more = f" and {len(found) - 1} more" if len(found) > 1 else ""
            self._bus.show_toast.emit(f"New: {first}{more}. Ctrl+P, “Review new files”.", "info")

    def show_arrivals(self) -> None:
        self.arrivals = {p: why for p, why in self.arrivals.items() if os.path.lexists(p)}
        if not self.arrivals:
            self._bus.show_toast.emit("No new files are waiting", "info")
            return
        dialog = self.arrivals_dialog = ArrivalsDialog(self.arrivals, self)
        dialog.review.connect(lambda path: self._map_view().sort_file(path))
        dialog.dismissed.connect(lambda path: self.arrivals.pop(path, None))
        dialog.show()

    def show_in_map(self, folder: str) -> None:
        if not os.path.isdir(folder):
            self._bus.show_toast.emit("That folder is no longer there", "error")
            return
        self._stack.widget(VIEWS.index("map")).set_root(folder)
        self._switch_view("map")

    def show_device(self, host: str) -> None:
        """The Deck's device list, narrowed to one host. Without agentdeck the Deck says so itself."""
        self._switch_view("deck")
        deck = getattr(self._stack.currentWidget(), "_embed", None)
        if deck is None or not hasattr(deck, "set_view"):
            return
        deck.set_view("devices")
        search = getattr(deck, "search", None)
        if search is not None:
            search.setText(f"host:{host}")

    def _map_view(self) -> MapView:
        self._switch_view("map")
        return self._stack.widget(VIEWS.index("map"))

    def _toggle_palette(self) -> None:
        if self._tour is None and not self._shut_down:
            self._palette.toggle()

    def show_terms(self) -> None:
        """F2: harness, session, model, agent and the other words Aether keeps apart."""
        if self._tour is None and not self._shut_down:
            TermsDialog(self._theme, self).exec()

    def start_tour_here(self) -> None:
        """F1: open the tour at the part of the window you are in (the Help pill starts from the top)."""
        steps = build_steps(VIEW_META, SETTINGS_SCHEMA, APP_STATE_KEYS)
        wanted = CONTEXT_STEP_IDS.get(VIEWS[self._stack.currentIndex()])
        start = next((i for i, s in enumerate(steps) if s.id == wanted), 0)
        self.start_tour(start)

    def start_tour(self, start: int = 0) -> None:
        """Open the guided tour (F1 or the Help pill). A second request while one is open is ignored."""
        if self._tour is not None or self._shut_down:
            return
        steps = build_steps(VIEW_META, SETTINGS_SCHEMA, APP_STATE_KEYS)
        self._tour = TourOverlay(self, self._theme, steps, Anchors(self), self._motion,
                                 start if isinstance(start, int) else 0)
        self._tour.finished.connect(self._on_tour_finished)
        self._settings.set("general", "tour_seen", True)

    def _on_tour_finished(self, _completed: bool) -> None:
        self._tour = None

    def _offer_tour(self) -> None:
        """First launch only: say once that F1 opens a tour. Never opens it uninvited."""
        if self._shut_down or self._settings.get("general", "tour_seen"):
            return
        self._settings.set("general", "tour_seen", True)
        self._bus.show_toast.emit("New here? Press F1 for a guided tour of every part of Aether.", "info")

    def _on_toast(self, message: str, level: str = "info") -> None:
        self._toast.show_message(message, level)

    def _on_dock_requested(self, dock: str) -> None:
        if dock in VIEWS:
            self._switch_view(dock)

    _RESTYLE_KEYS = {"current_theme", "font_sans", "font_mono", "font_size_mono"}

    def _on_setting_changed(self, category: str, key: str, _value: object) -> None:
        """Re-apply the window's own stylesheet when the look changes.

        The window sets a stylesheet of its own, which outranks the application's; refreshing only
        the app's (as AetherApp does) left this one on the old palette until restart."""
        if category == "appearance" and key in self._RESTYLE_KEYS:
            self._theme.refresh()
            self.refresh_theme()
        elif category == "general" and key == "workspace_root":
            self.refresh_theme()
        elif category == "general" and key in ("inbox_folder", "watch_agent_files"):
            self._set_watching()

    def refresh_theme(self) -> None:
        app = QApplication.instance()
        if app is not None:
            # Popups, menus and dialogs the stylesheet doesn't reach take their colours from here.
            app.setPalette(self._theme.qpalette())
        self.setStyleSheet(self._theme.generate_stylesheet())
        root = Path(str(self._settings.get("general", "workspace_root"))).expanduser()
        self._bar.set_state(theme_name=self._settings.get("appearance", "current_theme"),
                            root=str(self._settings.get("general", "workspace_root")),
                            branch=_git_branch(root))
        self.centralWidget().update()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        super().showEvent(event)
        if not self._entered:  # the first time only, not after a minimise
            self._entered = True
            QTimer.singleShot(0, self, self._enter)

    def _enter(self) -> None:
        if self._shut_down or self._tour is not None or not self._motion.enabled:
            return
        self.entrance = Entrance(self.centralWidget(), self._rail, self._bar)
        self.entrance.start()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        """Prompt for dirty buffers, then run shutdown on user-initiated closes."""
        workspace = self._stack.widget(VIEWS.index("workspace"))
        if isinstance(workspace, WorkspaceView) and not workspace.confirm_close():
            event.ignore()
            return
        self.shutdown()
        super().closeEvent(event)

    def shutdown(self) -> None:
        """Stop any background workers and timers before the app exits.

        Three kinds: this window's own terminal PTY threads, whatever an embedded view is running,
        and the animation clock and toast timers. A guest widget that owns a thread — Hexmind's
        room does — aborts the process at exit if nobody closes it, and `QWidget.close()` does
        not reach children, so the views are closed explicitly rather than assumed to tidy up.
        """
        from aether.core.pty_worker import PTYWorker

        if self._shut_down:
            return
        self._shut_down = True
        if self.entrance is not None and not self.entrance.done:
            self.entrance.finish()
        self._motion.stop()
        self._toast.stop()
        self._watch_timer.stop()
        for dialog in (self.find_dialog, self.checkpoints_dialog, self.arrivals_dialog):
            if dialog is not None:
                dialog.close()
        for worker in self.findChildren(PTYWorker):
            worker.stop()
        for index in range(self._stack.count()):
            self._stack.widget(index).close()
