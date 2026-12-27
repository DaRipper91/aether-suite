"""Small stylesheet icons (check mark, chevrons) generated in the active theme's colours.

Qt stylesheets can only give a checkbox tick or a spin-box arrow as an image file. Rather than ship
fixed-colour images (which would break on every palette but one), these are written as tiny SVGs
in the token's colour into a cache directory and referenced from the QSS by path. A file is named
after its shape and colour, so switching palettes just points the QSS at different files.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

_SHAPES = {
    "check": '<path d="M3.5 8.5l3 3 6-7" fill="none" stroke="{c}" stroke-width="2.2" '
             'stroke-linecap="round" stroke-linejoin="round"/>',
    "chevron-up": '<path d="M4 10l4-4 4 4" fill="none" stroke="{c}" stroke-width="2" '
                  'stroke-linecap="round" stroke-linejoin="round"/>',
    "chevron-down": '<path d="M4 6l4 4 4-4" fill="none" stroke="{c}" stroke-width="2" '
                    'stroke-linecap="round" stroke-linejoin="round"/>',
}


def icon_dir() -> Path:
    base = None
    try:
        from PySide6.QtCore import QStandardPaths

        loc = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)
        if loc:
            base = Path(loc)
    except Exception:  # noqa: BLE001 - no Qt app yet, or no cache location: fall back below
        base = None
    if base is None:
        base = Path(tempfile.gettempdir()) / "aether"
    path = base / "qss-icons"
    path.mkdir(parents=True, exist_ok=True)
    return path


def icon_path(shape: str, color: str) -> str:
    """Path (forward slashes, for QSS ``url()``) of ``shape`` drawn in ``color`` (``#rrggbb``)."""
    if shape not in _SHAPES:
        raise KeyError(f"unknown icon shape {shape!r}")
    color = color[:7].lower()
    target = icon_dir() / f"{shape}-{color.lstrip('#')}.svg"
    if not target.exists():
        body = _SHAPES[shape].format(c=color)
        target.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">{body}</svg>\n',
                          encoding="utf-8")
    return target.as_posix()
