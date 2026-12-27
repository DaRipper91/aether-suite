from __future__ import annotations

from aether.config.settings import SettingsStore
from aether.theme import tokens as tok
from aether.theme.tokens import Theme


def _theme() -> Theme:
    return Theme(SettingsStore())


def test_refresh_maps_slots_to_tokens() -> None:
    t = _theme()
    core = tok.get_palette("Aether Core")
    assert t.hex("fg_primary") == core[0]
    assert t.hex("fg_secondary") == core[1]
    assert t.hex("fg_muted") == core[2]
    assert t.hex("border_color") == core[3]
    assert t.hex("bg_tertiary") == core[4]
    assert t.hex("bg_secondary") == core[5]
    assert t.hex("bg_primary") == core[6]


def test_refresh_follows_settings(qapp) -> None:
    s = SettingsStore()
    s.set("appearance", "current_theme", "Boreal Night")
    t = Theme(s)
    assert t.hex("bg_primary") == tok.get_palette("Boreal Night")[6]


def test_fixed_tokens_are_present() -> None:
    t = _theme()
    for key in ("accent_crimson", "accent_gold", "syntax_keyword", "syntax_string", "md_header"):
        assert t.hex(key).startswith("#")


def test_qcolor_returns_qcolor() -> None:
    from PySide6.QtGui import QColor
    t = _theme()
    assert isinstance(t.qcolor("bg_primary"), QColor)


def test_stylesheet_uses_active_palette(qapp) -> None:
    s = SettingsStore()
    t = Theme(s)
    s.set("appearance", "current_theme", "Aether Core")
    t.refresh()
    a = t.generate_stylesheet()
    s.set("appearance", "current_theme", "Boreal Night")
    t.refresh()
    b = t.generate_stylesheet()
    assert tok.get_palette("Aether Core")[6] in a
    assert tok.get_palette("Boreal Night")[6] in b
    assert a != b


def test_stylesheet_has_no_dangling_placeholders(qapp) -> None:
    t = _theme()
    css = t.generate_stylesheet()
    assert "$" not in css
    assert "{" in css and "}" in css


def test_font_stack_includes_nerd_font(qapp) -> None:
    t = _theme()
    assert "Nerd Font" in t.font_stack(mono=False)
    assert "monospace" in t.font_stack(mono=True)


def test_unknown_token_falls_back_to_fg_primary() -> None:
    t = _theme()
    assert t.hex("nonexistent_token_key") == t.hex("fg_primary")


def test_semantic_and_syntax_tokens_are_palette_derived_and_meet_contrast() -> None:
    from aether.config.palettes import flat_palettes
    from aether.theme.contrast import contrast

    core = Theme.tokens_for("Aether Core")
    boreal = Theme.tokens_for("Boreal Night")
    assert core["accent_crimson"] != boreal["accent_crimson"]
    assert core["syntax_keyword"] != boreal["syntax_keyword"]

    aa_keys = (
        "accent_crimson", "accent_purple", "accent_amber", "accent_cyan", "accent_lime",
        "syntax_keyword", "syntax_string", "syntax_function", "syntax_class", "syntax_number",
        "md_header", "md_bold",
    )
    for name, slots in flat_palettes().items():
        tokens = Theme.tokens_for(name)
        bg = slots[6]
        for key in aa_keys:
            assert contrast(tokens[key], bg) >= 4.5, f"{key} on {name}"
        assert contrast(tokens["syntax_comment"], bg) >= 3.0, f"syntax_comment on {name}"
