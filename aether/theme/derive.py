"""Palette-derived colours: the semantic accents, syntax and markdown colours, and the ANSI set.

No Qt. ``aether/theme/tokens.py`` uses this for the desktop theme, and the Android app's token generator
reads the same file, so a palette gives the same colours on both. Each seed hue is harmonized with the palette
and its lightness clamped so it reaches its contrast ratio against ``bg_primary``.
"""
from __future__ import annotations

import colorsys

from aether.theme.contrast import contrast, hex_to_rgb, luminance

# Seed hues for semantic accents, syntax highlighting, and markdown — each is harmonized with
# the active palette and contrast-clamped against bg_primary in ``derive_palette_tokens``.
SEMANTIC_SEEDS = {
    "accent_crimson": ("#d92525", 4.5),
    "accent_purple": ("#c44dff", 4.5),
    "accent_amber": ("#ff8800", 4.5),
    "accent_cyan": ("#7ec8e3", 4.5),
    "accent_lime": ("#c8ff80", 4.5),
    "syntax_keyword": ("#ff5555", 4.5),
    "syntax_string": ("#50fa7b", 4.5),
    "syntax_function": ("#8be9fd", 4.5),
    "syntax_class": ("#bd93f9", 4.5),
    "syntax_number": ("#ffb86c", 4.5),
    "md_header": ("#ffd700", 4.5),
    "md_bold": ("#ff79c6", 4.5),
}


def rgb_to_hex(r: float, g: float, b: float) -> str:
    return f"#{round(r * 255):02x}{round(g * 255):02x}{round(b * 255):02x}"


def derive_color(seed_hex: str, fg_hex: str, bg_hex: str, min_contrast: float) -> str:
    """Harmonize ``seed_hex`` with ``fg_hex`` and clamp lightness so contrast vs ``bg_hex`` >= ``min_contrast``."""
    sr, sg, sb = (v / 255.0 for v in hex_to_rgb(seed_hex))
    fr, fg, fb = (v / 255.0 for v in hex_to_rgb(fg_hex))
    sh, sl, ss = colorsys.rgb_to_hls(sr, sg, sb)
    _, fl, fs = colorsys.rgb_to_hls(fr, fg, fb)

    sat = max(0.2, min(1.0, 0.85 * ss + 0.15 * fs))
    light = 0.65 * sl + 0.35 * fl
    candidate = rgb_to_hex(*colorsys.hls_to_rgb(sh, light, sat))
    if contrast(candidate, bg_hex) >= min_contrast:
        return candidate

    dark_bg = luminance(bg_hex) < 0.5
    lo, hi = (light, 1.0) if dark_bg else (0.0, light)
    for _ in range(14):
        mid = (lo + hi) / 2.0
        probe = rgb_to_hex(*colorsys.hls_to_rgb(sh, mid, sat))
        if contrast(probe, bg_hex) >= min_contrast:
            candidate = probe
            if dark_bg:
                hi = mid
            else:
                lo = mid
        elif dark_bg:
            lo = mid
        else:
            hi = mid
    if contrast(candidate, bg_hex) < min_contrast:
        return fg_hex
    return candidate


def derive_palette_tokens(c: list[str]) -> dict[str, str]:
    """Derive semantic accents, syntax, and markdown tokens from a 7-slot palette."""
    fg_hex, bg_hex = c[0], c[6]
    derived = {
        key: derive_color(seed, fg_hex, bg_hex, min_ratio)
        for key, (seed, min_ratio) in SEMANTIC_SEEDS.items()
    }
    derived["syntax_comment"] = (
        c[2] if contrast(c[2], bg_hex) >= 3.0 else derive_color(c[2], fg_hex, bg_hex, 3.0)
    )
    return derived

# Terminal ANSI colours, matched to the syntax set (both tuned for dark grounds). All but the two
# blacks read at 3:1 or better on every palette's bg_primary (tests/test_design_coverage.py);
# bright black is the dim "hint" grey and, like syntax_comment, dim on purpose.
ANSI = {
    "ansi_black": "#21222c",
    "ansi_red": "#ff5555",
    "ansi_green": "#50fa7b",
    "ansi_yellow": "#f1fa8c",
    "ansi_blue": "#bd93f9",
    "ansi_magenta": "#ff79c6",
    "ansi_cyan": "#8be9fd",
    "ansi_white": "#f8f8f2",
    "ansi_bright_black": "#6272a4",
    "ansi_bright_red": "#ff6e6e",
    "ansi_bright_green": "#69ff94",
    "ansi_bright_yellow": "#ffffa5",
    "ansi_bright_blue": "#d6acff",
    "ansi_bright_magenta": "#ff92df",
    "ansi_bright_cyan": "#a4ffff",
    "ansi_bright_white": "#ffffff",
}
