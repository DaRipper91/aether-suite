"""Host settings store for Aether.

Ported from Aether-legacy ``aether/config/settings.py`` + ``schema.py``. Changes required
by ``docs/PLAN.md`` keeper 2:

* host-owned keys only — ``wizard``, ``particles`` and ``graph`` categories are dropped
  with the legacy features that owned them;
* ``set`` validates the value type against the schema (the legacy ``set`` only checked
  that the key existed);
* not a global singleton — embedded widgets (agentdeck, hexmind) must never share Aether's
  settings, so the store is instantiated by the app and passed to Aether's own views.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QObject, QSettings, Signal

from aether.config.palettes import DEFAULT_PALETTE


@dataclass(frozen=True)
class SettingsDef:
    key: str
    type: type
    default: Any
    label: str


SETTINGS_SCHEMA: dict[str, list[SettingsDef]] = {
    "general": [
        SettingsDef(key="workspace_root", type=str, default="~/Projects", label="Workspace root"),
        SettingsDef(key="inbox_folder", type=str, default="", label="Inbox folder (empty: off)"),
        SettingsDef(key="watch_agent_files", type=bool, default=False, label="Watch for stray agent files"),
        SettingsDef(key="last_view", type=str, default="dashboard", label="Last active view"),
        SettingsDef(key="tour_seen", type=bool, default=False, label="Tour offered"),
    ],
    "appearance": [
        SettingsDef(key="current_theme", type=str, default=DEFAULT_PALETTE, label="Current theme"),
        SettingsDef(key="font_sans", type=str, default="Inter", label="Sans font"),
        SettingsDef(key="font_mono", type=str, default="JetBrains Mono", label="Monospace font"),
        SettingsDef(key="font_size_mono", type=int, default=14, label="Monospace font size"),
        SettingsDef(key="glass", type=bool, default=True, label="Glass panes and aurora wallpaper"),
        SettingsDef(key="animations", type=bool, default=True, label="Ambient animations"),
        SettingsDef(key="action_animations", type=bool, default=True, label="Action animations"),
    ],
}

ORGANIZATION = "AetherProject"
APPLICATION = "Aether"


class SettingsStore(QObject):
    """Schema-validated, QSettings-backed settings. One instance per Aether app."""

    changed = Signal(str, str, object)  # category, key, value

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._qsettings = QSettings(ORGANIZATION, APPLICATION)
        self._cache: dict[str, dict[str, Any]] = {}
        self._load_all()

    def _load_all(self) -> None:
        for category, defs in SETTINGS_SCHEMA.items():
            self._cache[category] = {}
            for d in defs:
                raw = self._qsettings.value(f"{category}/{d.key}")
                self._cache[category][d.key] = self._coerce(d, raw) if raw is not None else d.default

    @staticmethod
    def _coerce(d: SettingsDef, raw: Any) -> Any:
        if d.type is bool:
            return raw.lower() == "true" if isinstance(raw, str) else bool(raw)
        if d.type is int:
            return int(raw)
        if d.type is float:
            return float(raw)
        return raw

    def get(self, category: str, key: str) -> Any:
        try:
            return self._cache[category][key]
        except KeyError:
            for d in SETTINGS_SCHEMA.get(category, []):
                if d.key == key:
                    return d.default
            raise KeyError(f"unknown setting '{category}/{key}'") from None

    def set(self, category: str, key: str, value: Any) -> None:
        d = next((d for d in SETTINGS_SCHEMA.get(category, []) if d.key == key), None)
        if d is None:
            raise KeyError(f"unknown setting '{category}/{key}'")
        if not isinstance(value, d.type):
            raise TypeError(f"'{category}/{key}' expects {d.type.__name__}, got {type(value).__name__}")
        same = self._cache[category].get(key) == value
        self._cache[category][key] = value
        self._qsettings.setValue(f"{category}/{key}", value)
        if not same:                   # OK in Settings writes every field; only changes are announced
            self.changed.emit(category, key, value)

    def category(self, category: str) -> dict[str, Any]:
        return dict(self._cache.get(category, {}))
