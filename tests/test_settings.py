from __future__ import annotations

import pytest

from aether.config.settings import SETTINGS_SCHEMA, SettingsStore


def test_get_returns_schema_default() -> None:
    s = SettingsStore()
    assert s.get("general", "workspace_root") == "~/Projects"
    assert s.get("general", "last_view") == "dashboard"
    assert s.get("appearance", "current_theme") == "Aether Core"


def test_set_and_get_roundtrip() -> None:
    s = SettingsStore()
    s.set("general", "workspace_root", "~/src")
    assert s.get("general", "workspace_root") == "~/src"
    s.set("appearance", "font_size_mono", 16)
    assert s.get("appearance", "font_size_mono") == 16


def test_set_validates_type() -> None:
    s = SettingsStore()
    with pytest.raises(TypeError):
        s.set("appearance", "font_size_mono", "fourteen")
    with pytest.raises(TypeError):
        s.set("general", "workspace_root", 123)


def test_set_rejects_unknown_key() -> None:
    s = SettingsStore()
    with pytest.raises(KeyError):
        s.set("general", "nope", "x")
    with pytest.raises(KeyError):
        s.get("general", "nope")


def test_changed_signal_emits_category_key_value(qapp) -> None:
    s = SettingsStore()
    seen: list[tuple[str, str, object]] = []
    s.changed.connect(lambda c, k, v: seen.append((c, k, v)))
    s.set("appearance", "current_theme", "Boreal Night")
    assert seen == [("appearance", "current_theme", "Boreal Night")]


def test_instances_do_not_share_state() -> None:
    a = SettingsStore()
    b = SettingsStore()
    a.set("general", "workspace_root", "~/a")
    assert b.get("general", "workspace_root") == "~/Projects"


def test_only_host_owned_keys_exist() -> None:
    keys = {d.key for defs in SETTINGS_SCHEMA.values() for d in defs}
    assert keys == {"workspace_root", "last_view", "tour_seen", "current_theme", "font_sans", "font_mono",
                    "font_size_mono", "glass", "animations", "action_animations",
                    "inbox_folder", "watch_agent_files"}
    # legacy-only categories are gone
    assert set(SETTINGS_SCHEMA) == {"general", "appearance"}


def test_category_returns_copy() -> None:
    s = SettingsStore()
    cat = s.category("general")
    cat["workspace_root"] = "mutated"
    assert s.get("general", "workspace_root") == "~/Projects"
