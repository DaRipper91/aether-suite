"""Canonical palette data for Aether.

Ported from Aether-legacy ``aether/config/themes.py``. The legacy file documented the slot
order backwards (it claimed slot 0 = background); the real order, as consumed by the legacy
``d_anna.py`` and by ``aether/theme/contrast.py``, is light -> dark:

    slot 0  FG_PRIMARY / ACCENT_PRIMARY   lightest — primary text and accents
    slot 1  FG_SECONDARY / ACCENT_SECONDARY
    slot 2  FG_MUTED
    slot 3  BORDER_COLOR / BORDER_DEFAULT / BORDER_ACTIVE
    slot 4  BG_TERTIARY                   hover surfaces
    slot 5  BG_SECONDARY                 panels, nav
    slot 6  BG_PRIMARY                    darkest — window background

Never add a palette without checking it with ``python -m aether.theme.contrast``.
"""
from __future__ import annotations

PALETTE_SLOTS = 7

AETHER_PALETTES: dict[str, dict[str, list[str]]] = {
    "Cyber & Synth": {
        "Aether Core":    ["#c9a84c", "#e0d0ff", "#7a6890", "#3d1f7a", "#321860", "#261245", "#1a0b2e"],
        "Aether V2":      ["#D4AF37", "#e0d0ff", "#7a6890", "#3d1f7a", "#321860", "#261245", "#2D1B4E"],
        "Cyber Pulse":    ["#bfcbbb", "#4bb0cf", "#7a81a7", "#277cbd", "#6d4f8b", "#2052a7", "#123586"],
        "Astral Flare":   ["#ffecb3", "#00e5ff", "#e066ff", "#7b1fa2", "#303f9f", "#1a237e", "#0a0a1a"],
        "Chromatic Grid": ["#00ffff", "#76ff03", "#ff00ff", "#ff6d00", "#2962ff", "#6200ea", "#0d0d0d"],
        "Neon Drifter":   ["#00e5ff", "#ff1744", "#f5f5f5", "#006064", "#455a64", "#102027", "#060b0d"],
    },
    "Tactical & Stealth": {
        "Midnight Steel":  ["#a6b2c6", "#6d7aa0", "#5e536d", "#164d81", "#1d2b49", "#032448", "#02040d"],
        "Gunmetal Void":   ["#524d49", "#32393c", "#2e3032", "#1e2d32", "#262426", "#1a2429", "#172226"],
        "Boreal Night":    ["#e0f7fa", "#69f0ae", "#b388ff", "#00bfa5", "#004d40", "#311b92", "#090a10"],
        "Stellar Nursery": ["#e3f2fd", "#d84315", "#78909c", "#00838f", "#311b92", "#0d47a1", "#050510"],
    },
    "Industrial & Earth": {
        "Industrial Taupe":     ["#9d8e7c", "#635345", "#513f33", "#3f3830", "#372d26", "#30251f", "#221f1c"],
        "Moss & Rust":          ["#d4b594", "#a38665", "#a76544", "#5a5e49", "#84362b", "#4d2f24", "#1e2a23"],
        "Deep Teal":            ["#5cb2b2", "#478c9c", "#3f6f81", "#256a82", "#294d61", "#1b4662", "#152d49"],
        "Bioluminescent Grove": ["#a7ffeb", "#2ecc71", "#1976d2", "#795548", "#1b5e20", "#0d47a1", "#040f25"],
        "Autumn Canopy":        ["#cfd8dc", "#fbc02d", "#d32f2f", "#689f38", "#78909c", "#37474f", "#263238"],
    },
    "Aggressive & Wildcard": {
        "Crimson Night":  ["#a7acb4", "#4a363f", "#53161c", "#1f151b", "#720408", "#390305", "#0a0203"],
        "Solar Ember":    ["#e9ab54", "#9f6c4d", "#96312b", "#222f49", "#211625", "#0f1428", "#0b1226"],
        "Lavender Mist":  ["#dfe4ee", "#b2a8de", "#af7696", "#666ab9", "#60466c", "#452836", "#191626"],
        "Cosmic Ember":   ["#ffff00", "#ff9100", "#ff3d00", "#00b4d8", "#1565c0", "#002244", "#050505"],
        "Mythic Shade":   ["#ffebee", "#f48fb1", "#4fc3f7", "#0288d1", "#512da8", "#311b92", "#0b001a"],
        "Urban Commute":  ["#eceff1", "#fbc02d", "#d32f2f", "#388e3c", "#0288d1", "#37474f", "#1a1a1a"],
    },
}

DEFAULT_PALETTE = "Aether Core"


def flat_palettes() -> dict[str, list[str]]:
    """Return ``{name: colors}`` flattened across all categories."""
    return {name: colors for group in AETHER_PALETTES.values() for name, colors in group.items()}


def get_palette(name: str) -> list[str]:
    """Return the 7-slot palette for ``name``, falling back to the default."""
    palettes = flat_palettes()
    return palettes.get(name, palettes[DEFAULT_PALETTE])


def validate() -> None:
    """Raise ``ValueError`` if any palette is malformed."""
    total = sum(len(group) for group in AETHER_PALETTES.values())
    if not total:
        raise ValueError("no palettes defined")
    for category, themes in AETHER_PALETTES.items():
        for name, colors in themes.items():
            if len(colors) != PALETTE_SLOTS:
                raise ValueError(f"{category} / {name}: expected {PALETTE_SLOTS} slots, got {len(colors)}")


validate()
