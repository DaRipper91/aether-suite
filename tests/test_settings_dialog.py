"""Settings dialog tests: schema-driven form, apply writes through the store, persisted."""
from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QDialogButtonBox, QSpinBox, QWidget

from aether.ui.main_window import AetherMainWindow
from aether.ui.settings_dialog import SettingsDialog


def _open_dialog(settings) -> SettingsDialog:
    return SettingsDialog(settings)


def test_dialog_has_one_field_per_user_setting(qapp, settings) -> None:
    dialog = _open_dialog(settings)
    keys = set(dialog._fields)
    assert keys == {
        ("general", "workspace_root"),
        ("general", "inbox_folder"),
        ("general", "watch_agent_files"),
        ("appearance", "current_theme"),
        ("appearance", "font_sans"),
        ("appearance", "font_mono"),
        ("appearance", "font_size_mono"),
        ("appearance", "glass"),
        ("appearance", "animations"),
        ("appearance", "action_animations"),
    }


def test_last_view_is_app_state_not_a_field(qapp, settings) -> None:
    dialog = _open_dialog(settings)
    assert ("general", "last_view") not in dialog._fields


def test_theme_combobox_lists_every_palette(qapp, settings) -> None:
    from aether.config.palettes import flat_palettes

    dialog = _open_dialog(settings)
    combo = dialog._fields[("appearance", "current_theme")]
    assert isinstance(combo, QComboBox)
    listed = {combo.itemText(i) for i in range(combo.count())}
    assert listed == set(flat_palettes())


def test_ok_applies_theme_and_persists(settings, qapp) -> None:
    settings.set("appearance", "current_theme", "Cyber Pulse")
    dialog = _open_dialog(settings)
    seen: list[tuple[str, str, object]] = []
    settings.changed.connect(lambda c, k, v: seen.append((c, k, v)))

    combo = dialog._fields[("appearance", "current_theme")]
    combo.setCurrentText("Boreal Night")
    ok = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
    ok.click()

    assert settings.get("appearance", "current_theme") == "Boreal Night"
    assert ("appearance", "current_theme", "Boreal Night") in seen


def test_font_size_spinbox_applies(settings, qapp) -> None:
    dialog = _open_dialog(settings)
    spin = dialog._fields[("appearance", "font_size_mono")]
    assert isinstance(spin, QSpinBox)
    spin.setValue(16)

    ok = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
    ok.click()

    assert settings.get("appearance", "font_size_mono") == 16


def test_new_dialog_round_trips_saved_values(settings, qapp) -> None:
    settings.set("general", "workspace_root", "/tmp/beta")
    settings.set("appearance", "font_mono", "Fira Code")

    first = _open_dialog(settings)
    assert first._fields[("appearance", "font_mono")].text() == "Fira Code"
    second = _open_dialog(settings)
    assert second._fields[("general", "workspace_root")].text() == "/tmp/beta"


def test_combo_previews_without_committing(qapp, settings) -> None:
    settings.set("appearance", "current_theme", "Aether Core")
    dialog = _open_dialog(settings)
    assert dialog._preview.palette_name() == "Aether Core"

    combo = dialog._fields[("appearance", "current_theme")]
    combo.setCurrentText("Cyber Pulse")

    assert dialog._preview.palette_name() == "Cyber Pulse"
    assert settings.get("appearance", "current_theme") == "Aether Core"  # not committed yet

    ok = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
    ok.click()
    assert settings.get("appearance", "current_theme") == "Cyber Pulse"


def test_cancel_leaves_settings_untouched(qapp, settings) -> None:
    settings.set("appearance", "current_theme", "Urban Commute")
    dialog = _open_dialog(settings)

    combo = dialog._fields[("appearance", "current_theme")]
    combo.setCurrentText("Solar Ember")
    assert dialog._preview.palette_name() == "Solar Ember"

    cancel = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Cancel)
    cancel.click()

    assert settings.get("appearance", "current_theme") == "Urban Commute"
    assert settings.changed is not None


def test_main_window_has_settings_button(qapp, tmp_path, settings) -> None:
    theme = __import__("aether.theme.tokens", fromlist=["Theme"]).Theme(settings)
    from aether.core.bus import SignalBus

    window = AetherMainWindow(settings, theme, SignalBus())
    try:
        buttons = window.findChildren(QWidget, "settingsButton")
        assert len(buttons) == 1
        assert buttons[0].text() == "Settings"
    finally:
        window.shutdown()