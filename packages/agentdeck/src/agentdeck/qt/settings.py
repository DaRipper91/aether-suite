"""Settings persistence for the Qt GUI using QSettings."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QPoint, QSettings, QSize

from .themes import DEFAULT_THEME, get_theme_names


class Settings:
    """Wrapper around QSettings for agentdeck Qt GUI."""

    ORGANIZATION = "DaRipper91"
    APPLICATION = "agentdeck"

    def __init__(self) -> None:
        self._settings = QSettings(self.ORGANIZATION, self.APPLICATION)

    # Theme
    def get_theme(self) -> str:
        theme = self._settings.value("theme", DEFAULT_THEME)
        if theme not in get_theme_names():
            return DEFAULT_THEME
        return theme

    def set_theme(self, theme: str) -> None:
        if theme in get_theme_names():
            self._settings.setValue("theme", theme)

    # Window geometry
    def get_geometry(self) -> QByteArray | None:
        return self._settings.value("geometry")

    def set_geometry(self, geometry: QByteArray) -> None:
        self._settings.setValue("geometry", geometry)

    # Window state (maximized, fullscreen, etc.)
    def get_window_state(self) -> QByteArray | None:
        return self._settings.value("windowState")

    def set_window_state(self, state: QByteArray) -> None:
        self._settings.setValue("windowState", state)

    # Splitter sizes
    def get_splitter_sizes(self, key: str) -> list[int] | None:
        value = self._settings.value(key)
        if value is None:
            return None
        if isinstance(value, list):
            return [int(v) for v in value]
        return None

    def set_splitter_sizes(self, key: str, sizes: list[int]) -> None:
        self._settings.setValue(key, sizes)

    # Column widths for table
    def get_column_widths(self) -> list[int] | None:
        value = self._settings.value("columnWidths")
        if value is None:
            return None
        if isinstance(value, list):
            return [int(v) for v in value]
        return None

    def set_column_widths(self, widths: list[int]) -> None:
        self._settings.setValue("columnWidths", widths)

    # Sidebar visibility
    def get_sidebar_visible(self) -> bool:
        return self._settings.value("sidebarVisible", True, type=bool)

    def set_sidebar_visible(self, visible: bool) -> None:
        self._settings.setValue("sidebarVisible", visible)

    # Preview pane visibility
    def get_preview_visible(self) -> bool:
        return self._settings.value("previewVisible", True, type=bool)

    def set_preview_visible(self, visible: bool) -> None:
        self._settings.setValue("previewVisible", visible)

    # Start minimized to tray
    def get_start_minimized(self) -> bool:
        return self._settings.value("startMinimized", False, type=bool)

    def set_start_minimized(self, minimized: bool) -> None:
        self._settings.setValue("startMinimized", minimized)

    # Confirm deletions
    def get_confirm_deletes(self) -> bool:
        return self._settings.value("confirmDeletes", True, type=bool)

    def set_confirm_deletes(self, confirm: bool) -> None:
        self._settings.setValue("confirmDeletes", confirm)

    # Auto reload
    def get_auto_reload(self) -> bool:
        return self._settings.value("autoReload", False, type=bool)

    def set_auto_reload(self, auto: bool) -> None:
        self._settings.setValue("autoReload", auto)

    # Current view mode
    def get_view_mode(self) -> str:
        return self._settings.value("viewMode", "items")

    def set_view_mode(self, mode: str) -> None:
        if mode in ("items", "filters", "detail"):
            self._settings.setValue("viewMode", mode)

    # Last selected nav filter
    def get_nav_filter(self) -> str:
        return self._settings.value("navFilter", "")

    def set_nav_filter(self, filter_str: str) -> None:
        self._settings.setValue("navFilter", filter_str)

    # Last search query
    def get_search_query(self) -> str:
        return self._settings.value("searchQuery", "")

    def set_search_query(self, query: str) -> None:
        self._settings.setValue("searchQuery", query)

    # Window position (for non-maximized)
    def get_position(self) -> QPoint | None:
        pos = self._settings.value("position")
        if pos and isinstance(pos, QPoint):
            return pos
        return None

    def set_position(self, pos: QPoint) -> None:
        self._settings.setValue("position", pos)

    # Window size (for non-maximized)
    def get_size(self) -> QSize | None:
        size = self._settings.value("size")
        if size and isinstance(size, QSize):
            return size
        return None

    def set_size(self, size: QSize) -> None:
        self._settings.setValue("size", size)


# Global instance
_settings_instance: Settings | None = None


def get_settings() -> Settings:
    """Get the global settings instance."""
    global _settings_instance
    if _settings_instance is None:
        _settings_instance = Settings()
    return _settings_instance
