"""``aether.theme.derive``: the palette-derived colours, shared by the desktop theme and the Android generator."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from aether.config.palettes import flat_palettes
from aether.theme.contrast import contrast
from aether.theme.derive import SEMANTIC_SEEDS, derive_palette_tokens
from aether.theme.tokens import Theme

ROOT = Path(__file__).resolve().parents[1]


def test_imports_without_qt() -> None:
    code = ("import sys; sys.modules['PySide6'] = None; "
            "from aether.theme.derive import derive_palette_tokens; "
            "from aether.config.palettes import get_palette; "
            "print(derive_palette_tokens(get_palette('Aether Core'))['accent_cyan'])")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                          env={**os.environ, "PYTHONPATH": str(ROOT)})
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().startswith("#")


def test_every_palette_reaches_each_seeds_contrast_and_the_theme_uses_the_same_values() -> None:
    for name, colours in flat_palettes().items():
        derived = derive_palette_tokens(colours)
        for key, (_, ratio) in SEMANTIC_SEEDS.items():
            assert contrast(derived[key], colours[6]) >= ratio - 0.01 or derived[key] == colours[0], (name, key)
        themed = Theme.tokens_for(name)
        assert all(themed[k] == v for k, v in derived.items()), name
