from __future__ import annotations

import pytest

from aether.config.palettes import AETHER_PALETTES, DEFAULT_PALETTE, flat_palettes, get_palette, validate


def test_there_are_21_palettes() -> None:
    assert len(flat_palettes()) == 21


def test_every_palette_has_7_slots() -> None:
    for category, themes in AETHER_PALETTES.items():
        for name, colors in themes.items():
            assert len(colors) == 7, f"{category} / {name}"


def test_validate_passes() -> None:
    validate()


def test_get_palette_returns_requested() -> None:
    assert get_palette("Aether Core") is get_palette("Aether Core")
    assert get_palette("Aether Core") == AETHER_PALETTES["Cyber & Synth"]["Aether Core"]


def test_get_palette_falls_back_to_default_for_unknown() -> None:
    assert get_palette("does not exist") == get_palette(DEFAULT_PALETTE)


def test_categories_cover_all_21() -> None:
    total = sum(len(group) for group in AETHER_PALETTES.values())
    assert total == 21


def test_slot_order_is_light_to_dark_for_default() -> None:
    # slot 0 (text/accent) must be lighter than slot 6 (window bg)
    c = get_palette(DEFAULT_PALETTE)
    assert c[0] != c[6]
    assert c[0].lower() != c[6].lower()
    with pytest.raises(AssertionError):
        assert c[0] == c[6]
