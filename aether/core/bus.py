"""Signal bus wiring Aether's own views together.

Ported from Aether-legacy ``aether/core/ipc_bus.py`` per ``docs/PLAN.md`` keeper 6: keep only
the signals the Room / Deck / Workspace views use, drop graph and legacy-editor events, and
add the host events (view changed, theme changed, dock requests).

One-way rule: Aether owns this bus. Embedded widgets (agentdeck, hexmind) never touch it.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal


class SignalBus(QObject):
    # host -> views: which view is showing, and theme hot-reload
    view_changed = Signal(str)  # view id: "room" | "deck" | "workspace"
    theme_changed = Signal(str)  # palette name

    # host -> views: dock a view, and toast notifications
    dock_requested = Signal(str)  # dock name
    show_toast = Signal(str, str)  # message, level (info|success|error)

    # workspace tree -> editor
    open_file_in_editor = Signal(str)  # absolute path
    file_status_changed = Signal(str, bool)  # absolute path, is_dirty

    # workspace editor -> terminal
    checkpoints_requested = Signal()  # open the checkpoints window
    folder_requested = Signal(str)  # show this folder in the Map
    device_requested = Signal(str)  # show this host in the Deck's device list
    send_to_terminal = Signal(str)  # text to write to the active terminal
