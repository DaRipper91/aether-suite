"""Aether application entry point (``aether.app:main``).

Ported from Aether-legacy ``aether/app.py``. Dropped per ``docs/PLAN.md``: the control socket
(server D4), the first-run wizard, bundled-font loading, and the forced Wayland platform —
the host must run wherever Qt is happy, not only on Wayland.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from aether.config.settings import SettingsStore
from aether.core.bus import SignalBus
from aether.theme.tokens import Theme
from aether.ui.main_window import AetherMainWindow

ICON_PATH = Path(__file__).resolve().parent / "assets" / "aether.png"
DESKTOP_FILE_NAME = "io.github.daripper91.aether"  # must match the .desktop file so Wayland shows the icon


def apply_identity(app: QApplication) -> None:
    """Name, organisation, desktop-file name and window icon: what the desktop shows for Aether."""
    app.setApplicationName("Aether")
    app.setOrganizationName("AetherProject")
    app.setDesktopFileName(DESKTOP_FILE_NAME)
    app.setWindowIcon(QIcon(str(ICON_PATH)))


class AetherApp(QApplication):
    def __init__(self, argv: list[str]) -> None:
        super().__init__(argv)
        apply_identity(self)

        self.settings = SettingsStore(self)
        self.theme = Theme(self.settings)
        self.bus = SignalBus(self)

        self.setPalette(self.theme.qpalette())
        self.setStyleSheet(self.theme.generate_stylesheet())
        self.settings.changed.connect(self._on_settings_changed)

        self.window = AetherMainWindow(self.settings, self.theme, self.bus)
        self.window.refresh_theme()

    def _on_settings_changed(self, category: str, key: str, value: object) -> None:
        if category == "appearance" and key in {"current_theme", "font_sans", "font_mono", "font_size_mono"}:
            self.theme.refresh()
            self.setPalette(self.theme.qpalette())
            self.setStyleSheet(self.theme.generate_stylesheet())
            self.bus.theme_changed.emit(str(value))

    def run(self) -> int:
        self.window.showMaximized()
        result = self.exec()
        self.window.shutdown()
        return result


def main() -> None:
    app = AetherApp(sys.argv)
    raise SystemExit(app.run())


if __name__ == "__main__":
    main()
