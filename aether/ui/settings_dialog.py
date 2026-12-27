"""Settings dialog — a schema-driven editor for Aether's own settings.

Built directly from ``SETTINGS_SCHEMA`` so a new key gets a field without touching this file.
Only user-facing keys are shown (``last_view`` is app state Aether sets itself, not a setting).
Writes go through ``SettingsStore.set`` so validation, persistence, and the ``changed`` signal
(theme hot-reload) keep working exactly as they do for the rest of the app.
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from aether.config.palettes import flat_palettes
from aether.config.settings import SETTINGS_SCHEMA, SettingsDef, SettingsStore
from aether.ui.palette_preview import PalettePreview

APP_STATE_KEYS = frozenset({"last_view", "tour_seen"})  # written by the app itself; not user-editable
_APP_STATE_KEYS = APP_STATE_KEYS


class SettingsDialog(QDialog):
    """Modal form whose fields mirror ``SETTINGS_SCHEMA``, applying on OK."""

    def __init__(self, settings: SettingsStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Aether Settings")
        self.setModal(True)
        self.setMinimumWidth(420)
        self._settings = settings
        self._fields: dict[tuple[str, str], QWidget] = {}

        layout = QVBoxLayout(self)
        self._preview = PalettePreview(self)
        for category, defs in SETTINGS_SCHEMA.items():
            editable = [d for d in defs if d.key not in _APP_STATE_KEYS]
            if not editable:
                continue
            box = QGroupBox(category.title(), self)
            form = QFormLayout(box)
            for d in editable:
                widget = self._build_field(category, d)
                if d.key == "current_theme":
                    widget.currentIndexChanged.connect(self._on_theme_selected)
                self._fields[(category, d.key)] = widget
                form.addRow(d.label, widget)
            layout.addWidget(box)

        preview_box = QGroupBox("Theme preview", self)
        preview_layout = QVBoxLayout(preview_box)
        preview_layout.setContentsMargins(8, 8, 8, 8)
        preview_layout.addWidget(self._preview)
        layout.addWidget(preview_box)
        self._on_theme_selected()

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._apply)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _build_field(self, category: str, d: SettingsDef) -> QWidget:
        value = self._settings.get(category, d.key)
        if d.key == "current_theme":
            combo = QComboBox(self)
            combo.addItems(sorted(flat_palettes()))
            combo.setCurrentText(str(value))
            return combo
        if d.type is bool:
            check = QCheckBox(self)
            check.setChecked(bool(value))
            return check
        if d.type is int:
            spin = QSpinBox(self)
            spin.setRange(8, 36)
            spin.setValue(int(value))
            return spin
        edit = QLineEdit(self)
        edit.setText(str(value))
        return edit

    def _on_theme_selected(self) -> None:
        combo = self._fields.get(("appearance", "current_theme"))
        if combo is not None:
            self._preview.set_palette(combo.currentText())

    def _apply(self) -> None:
        for (category, key), widget in self._fields.items():
            value = self._field_value(widget)
            self._settings.set(category, key, value)
        self.accept()

    @staticmethod
    def _field_value(widget: QWidget) -> object:
        if isinstance(widget, QComboBox):
            return widget.currentText()
        if isinstance(widget, QCheckBox):
            return widget.isChecked()
        if isinstance(widget, QSpinBox):
            return widget.value()
        return widget.text()  # QLineEdit