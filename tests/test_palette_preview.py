"""Palette preview tests: every palette renders, pixel-sampled against its own tokens."""
from __future__ import annotations

from PySide6.QtGui import QColor, QImage

from aether.config.palettes import DEFAULT_PALETTE, flat_palettes
from aether.theme.tokens import Theme
from aether.ui.palette_preview import PalettePreview

_SIZE = 360, 140

_TOKEN_POINTS = {
    "bg": "bg_primary",
    "nav": "bg_secondary",
    "active_pill": "accent_gold",
    "nav_idle": "fg_muted",
    "pane_border": "border_color",
    "pane": "bg_primary",
    "files_line": "accent_gold",
    "focus_border": "accent_gold",
    "tab_active": "accent_gold",
    "editor_line1": "fg_primary",
    "editor_line2": "fg_secondary",
    "terminal_prompt": "fg_secondary",
    "bar": "bg_secondary",
    "bar_view": "accent_gold",
    "bar_theme": "accent_cyan",
    "bar_host": "accent_lime",
}


def _render(preview: PalettePreview) -> QImage:
    preview.resize(*_SIZE)
    image = QImage(*_SIZE, QImage.Format.Format_RGB32)
    image.fill(0)
    preview.render(image)
    return image


def _colour_at(image: QImage, x: int, y: int) -> QColor:
    return image.pixelColor(x, y)


def test_default_palette_name(qapp) -> None:
    preview = PalettePreview()
    assert preview.palette_name() == DEFAULT_PALETTE


def test_set_palette_updates_name(qapp) -> None:
    preview = PalettePreview()
    preview.set_palette("Boreal Night")
    assert preview.palette_name() == "Boreal Night"


def test_every_palette_renders_semantic_tokens(qapp) -> None:
    for name in flat_palettes():
        preview = PalettePreview()
        preview.set_palette(name)
        preview.resize(*_SIZE)
        image = _render(preview)
        tokens = Theme.tokens_for(name)
        for region, token in _TOKEN_POINTS.items():
            centre = preview.regions()[region].center()
            actual = _colour_at(image, centre.x(), centre.y())
            assert actual == QColor(tokens[token]), f"{name}/{region}: {actual.name()} != {tokens[token]}"


def test_swatch_row_shows_palette_slots(qapp) -> None:
    from aether.config.palettes import get_palette

    name = "Chromatic Grid"
    preview = PalettePreview()
    preview.set_palette(name)
    image = _render(preview)
    slots = get_palette(name)
    for i in range(7):
        centre = preview.regions()[f"swatch{i}"].center()
        assert _colour_at(image, centre.x(), centre.y()) == QColor(slots[i])


def test_render_is_deterministic(qapp) -> None:
    images = [_render(PalettePreview()) for _ in range(2)]
    assert images[0] == images[1]