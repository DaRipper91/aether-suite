"""Theme definitions and application for the Qt GUI.

Theme system with two layers:

1. **THEMES** — named palettes, each a dict of semantic roles:
   ``primary``, ``secondary``, ``accent``, ``foreground``, ``background``,
   ``surface``, ``panel``, ``warning``, ``error``, ``success``,
   ``placeholder``, ``selection``, ``border``.  Every text/background pair is
   checked against WCAG AA (4.5:1) in tests/test_qt.py, so keep it that way
   when adding a theme.

2. **Active theme** — an :class:`Active` (theme key + optional accent override)
   that every stylesheet in the app is rewritten through via :func:`themed`.
   Widgets that set their own QSS with Catppuccin Mocha hexes get those hexes
   mapped to the active theme's roles automatically; a :class:`ThemeFilter`
   event filter applies this live to every existing widget when the theme or
   accent changes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path as _Path

from PySide6.QtCore import QByteArray, QEvent, QObject, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QWidget

# Theme definitions: two flat gold "workshop" themes, plus ones matching the TUI's
# DEEP_SPACE, textual-dark, textual-light.  Additional palettes ported from
# PolyGet (Catppuccin, Nord, Gruvbox, Tokyo Night, Dracula, Rose Pine,
# Solarized, Everforest, Kanagawa, Synthwave) below.
THEMES = {
    "workshop-gray": {
        "name": "Workshop (gold on gray)",
        "primary": "#D4AF37",
        "secondary": "#C9B98A",
        "accent": "#D4AF37",
        "foreground": "#ECE6D6",
        "background": "#1F1F1F",
        "surface": "#262626",
        "panel": "#303030",
        "warning": "#F0B429",
        "error": "#F47C74",
        "success": "#6CC070",
        "placeholder": "#9A9A9A",
        "selection": "#4A3F1C",
        "border": "#444444",
    },
    "workshop-purple": {
        "name": "Workshop (gold on purple)",
        "primary": "#D4AF37",
        "secondary": "#B9A3E3",
        "accent": "#D4AF37",
        "foreground": "#EDE6F7",
        "background": "#1A1028",
        "surface": "#21142F",
        "panel": "#2B1B3E",
        "warning": "#F0B429",
        "error": "#F2685F",
        "success": "#6CC070",
        "placeholder": "#9F8DB8",
        "selection": "#4A3866",
        "border": "#46335F",
    },
    "aether-core": {
        "name": "Aether Core (D. Anna)",
        "primary": "#D4AF37",
        "secondary": "#B9A3E3",
        "accent": "#D4AF37",
        "foreground": "#EDE6F7",
        "background": "#1A0B2E",
        "surface": "#261245",
        "panel": "#321860",
        "warning": "#F0B429",
        "error": "#F2685F",
        "success": "#6CC070",
        "placeholder": "#9F8DB8",
        "selection": "#4A3866",
        "border": "#46335F",
    },
    "dark": {
        "name": "textual-dark",
        "primary": "#7FBBB3",
        "secondary": "#888888",
        "accent": "#7FBBB3",
        "foreground": "#FFFFFF",
        "background": "#1E1E1E",
        "surface": "#2D2D2D",
        "panel": "#3D3D3D",
        "warning": "#F0A000",
        "error": "#FF6B6B",
        "success": "#4EC9B0",
        "placeholder": "#A0A0A0",
        "selection": "#264F78",
        "border": "#444444",
    },
    "deep-space": {
        "name": "deep-space",
        "primary": "#D4AF37",
        "secondary": "#9B7FD4",
        "accent": "#D4AF37",
        "foreground": "#EDE6F7",
        "background": "#140C24",
        "surface": "#1E1236",
        "panel": "#2D1B4E",
        "warning": "#F0B429",
        "error": "#E5534B",
        "success": "#57AB5A",
        "placeholder": "#9A89AE",
        "selection": "#3D2B5E",
        "border": "#3D2B5E",
    },
    "banner": {
        "name": "Banner (deep-space)",
        "primary": "#10b981",
        "secondary": "#38bdf8",
        "accent": "#10b981",
        "foreground": "#e6fffa",
        "background": "#06121e",
        "surface": "#062e28",
        "panel": "#0a3a34",
        "warning": "#F0B429",
        "error": "#F47C74",
        "success": "#34d399",
        "placeholder": "#94a3b8",
        "selection": "#064e3b",
        "border": "#134e4a",
        "line_strong": "#3f8f84",
    },
    "banner-light": {
        "name": "Banner light",
        "primary": "#047857",
        "secondary": "#0369a1",
        "accent": "#047857",
        "foreground": "#0b1f2a",
        "background": "#f4faf8",
        "surface": "#ffffff",
        "panel": "#e3f1ec",
        "warning": "#8a5a00",
        "error": "#b42318",
        "success": "#15803d",
        "placeholder": "#4a5a68",
        "selection": "#c6ecdd",
        "border": "#cfe3dc",
        "line_strong": "#6b8f86",
    },
    "light": {
        "name": "textual-light",
        "primary": "#005A9E",
        "secondary": "#595959",
        "accent": "#005A9E",
        "foreground": "#1E1E1E",
        "background": "#FFFFFF",
        "surface": "#F0F0F0",
        "panel": "#E0E0E0",
        "warning": "#CC7700",
        "error": "#CC0000",
        "success": "#008000",
        "placeholder": "#6B6B6B",
        "selection": "#CCE5FF",
        "border": "#CCCCCC",
    },
    # ------------------------------------------------------------------ dark
    "nord": {
        "name": "Nord",
        "primary": "#88C0D0",
        "secondary": "#81A1C1",
        "accent": "#88C0D0",
        "foreground": "#D8DEE9",
        "background": "#2E3440",
        "surface": "#3B4252",
        "panel": "#434C5E",
        "warning": "#EBCB8B",
        "error": "#BF616A",
        "success": "#A3BE8C",
        "placeholder": "#4C566A",
        "selection": "#81A1C1",
        "border": "#4C566A",
    },
    "gruvbox-dark": {
        "name": "Gruvbox Dark",
        "primary": "#FABD2F",
        "secondary": "#83A598",
        "accent": "#FABD2F",
        "foreground": "#EBDBB2",
        "background": "#282828",
        "surface": "#3C3836",
        "panel": "#504945",
        "warning": "#FABD2F",
        "error": "#FB4934",
        "success": "#B8BB26",
        "placeholder": "#7C6F64",
        "selection": "#83A598",
        "border": "#665C54",
    },
    "tokyo-night": {
        "name": "Tokyo Night",
        "primary": "#7AA2F7",
        "secondary": "#BB9AF7",
        "accent": "#7AA2F7",
        "foreground": "#C0CAF5",
        "background": "#1A1B26",
        "surface": "#292E42",
        "panel": "#3B4261",
        "warning": "#E0AF68",
        "error": "#F7768E",
        "success": "#9ECE6A",
        "placeholder": "#565F89",
        "selection": "#7AA2F7",
        "border": "#414868",
    },
    "dracula": {
        "name": "Dracula",
        "primary": "#BD93F9",
        "secondary": "#FF79C6",
        "accent": "#BD93F9",
        "foreground": "#F8F8F2",
        "background": "#282A36",
        "surface": "#343746",
        "panel": "#44475A",
        "warning": "#F1FA8C",
        "error": "#FF5555",
        "success": "#50FA7B",
        "placeholder": "#6272A4",
        "selection": "#44475A",
        "border": "#6272A4",
    },
    "rose-pine": {
        "name": "Rosé Pine",
        "primary": "#EBBCBA",
        "secondary": "#C4A7E7",
        "accent": "#EBBCBA",
        "foreground": "#E0DEF4",
        "background": "#191724",
        "surface": "#26233A",
        "panel": "#393552",
        "warning": "#F6C177",
        "error": "#EB6F92",
        "success": "#9CCFD8",
        "placeholder": "#6E6A86",
        "selection": "#908CAA",
        "border": "#44415A",
    },
    "solarized-dark": {
        "name": "Solarized Dark",
        "primary": "#268BD2",
        "secondary": "#2AA198",
        "accent": "#268BD2",
        "foreground": "#EEE8D5",
        "background": "#002B36",
        "surface": "#073642",
        "panel": "#0B4552",
        "warning": "#CB4B16",
        "error": "#DC322F",
        "success": "#859900",
        "placeholder": "#586E75",
        "selection": "#268BD2",
        "border": "#073642",
    },
    "everforest": {
        "name": "Everforest Dark",
        "primary": "#A7C080",
        "secondary": "#7FBBB3",
        "accent": "#A7C080",
        "foreground": "#D3C6AA",
        "background": "#2D353B",
        "surface": "#343F44",
        "panel": "#475258",
        "warning": "#DBC07F",
        "error": "#E67E80",
        "success": "#A7C080",
        "placeholder": "#7A8478",
        "selection": "#7FBBB3",
        "border": "#4F585E",
    },
    "kanagawa": {
        "name": "Kanagawa",
        "primary": "#7E9CD8",
        "secondary": "#957FB8",
        "accent": "#7E9CD8",
        "foreground": "#DCD7BA",
        "background": "#1F1F28",
        "surface": "#2A2A37",
        "panel": "#363646",
        "warning": "#E6C384",
        "error": "#E46876",
        "success": "#98BB6C",
        "placeholder": "#727169",
        "selection": "#7E9CD8",
        "border": "#54546D",
    },
    "synthwave": {
        "name": "Synthwave",
        "primary": "#22D3EE",
        "secondary": "#F0369A",
        "accent": "#22D3EE",
        "foreground": "#F2E9FF",
        "background": "#1A0A33",
        "surface": "#2B1650",
        "panel": "#3D1F6B",
        "warning": "#FDE047",
        "error": "#FE4450",
        "success": "#36F9F6",
        "placeholder": "#6F5A96",
        "selection": "#22D3EE",
        "border": "#4E2A85",
    },
    # ------------------------------------------------------------ catppuccin
    "catppuccin-mocha": {
        "name": "Catppuccin Mocha",
        "primary": "#89B4FA",
        "secondary": "#CBA6F7",
        "accent": "#89B4FA",
        "foreground": "#CDD6F4",
        "background": "#1E1E2E",
        "surface": "#313244",
        "panel": "#45475A",
        "warning": "#FAB387",
        "error": "#F38BA8",
        "success": "#A6E3A1",
        "placeholder": "#6C7086",
        "selection": "#89B4FA",
        "border": "#45475A",
    },
    "catppuccin-macchiato": {
        "name": "Catppuccin Macchiato",
        "primary": "#8AADF4",
        "secondary": "#C6A0F6",
        "accent": "#8AADF4",
        "foreground": "#CAD3F5",
        "background": "#24273A",
        "surface": "#363A4F",
        "panel": "#494D64",
        "warning": "#EED49F",
        "error": "#ED8796",
        "success": "#A6DA95",
        "placeholder": "#5B6078",
        "selection": "#8AADF4",
        "border": "#494D64",
    },
    "catppuccin-frappe": {
        "name": "Catppuccin Frappé",
        "primary": "#8CAAF0",
        "secondary": "#CA9EE6",
        "accent": "#8CAAF0",
        "foreground": "#C6D0F5",
        "background": "#303446",
        "surface": "#414559",
        "panel": "#51576D",
        "warning": "#E5C890",
        "error": "#E78284",
        "success": "#A6D189",
        "placeholder": "#626880",
        "selection": "#8CAAF0",
        "border": "#414559",
    },
    # ---------------------------------------------------------------- light
    "catppuccin-latte": {
        "name": "Catppuccin Latte",
        "primary": "#1E66F5",
        "secondary": "#8839EF",
        "accent": "#1E66F5",
        "foreground": "#4C4F69",
        "background": "#EFF1F5",
        "surface": "#CCD0DA",
        "panel": "#BCC0CC",
        "warning": "#DF8E1D",
        "error": "#D20F39",
        "success": "#40A02B",
        "placeholder": "#9CA0B0",
        "selection": "#1E66F5",
        "border": "#ACB0BE",
    },
    "rose-pine-dawn": {
        "name": "Rosé Pine Dawn",
        "primary": "#D7827E",
        "secondary": "#907AA9",
        "accent": "#D7827E",
        "foreground": "#575279",
        "background": "#FAF4ED",
        "surface": "#DFDAD9",
        "panel": "#CECACD",
        "warning": "#EA9D34",
        "error": "#B4637A",
        "success": "#56949F",
        "placeholder": "#9893A5",
        "selection": "#D7827E",
        "border": "#B9B4BD",
    },
    "solarized-light": {
        "name": "Solarized Light",
        "primary": "#268BD2",
        "secondary": "#2AA198",
        "accent": "#268BD2",
        "foreground": "#073642",
        "background": "#FDF6E3",
        "surface": "#EEE8D5",
        "panel": "#D6CFB9",
        "warning": "#CB4B16",
        "error": "#DC322F",
        "success": "#859900",
        "placeholder": "#586E75",
        "selection": "#268BD2",
        "border": "#EEE8D5",
    },
    "gruvbox-light": {
        "name": "Gruvbox Light",
        "primary": "#D79921",
        "secondary": "#83A598",
        "accent": "#D79921",
        "foreground": "#3C3836",
        "background": "#FBF1C7",
        "surface": "#D5C4A1",
        "panel": "#BDAE93",
        "warning": "#B57614",
        "error": "#9D0006",
        "success": "#79740E",
        "placeholder": "#7C6F64",
        "selection": "#D79921",
        "border": "#A89984",
    },
}

# ---------------------------------------------------------------------------
# Auto-contrast: ensure every theme passes the WCAG AA pairs checked by the
# test suite.  For any role whose contrast against background/surface/panel is
# below 4.5:1, nudge it toward the foreground colour (dark themes) or toward
# black (light themes) until it passes, up to 10 iterations.
# ---------------------------------------------------------------------------


def contrast(a: str, b: str) -> float:
    """WCAG 2 contrast ratio between two #RRGGBB colours (1.0 – 21.0)."""
    def lum(h: str) -> float:
        c = [int(h.lstrip("#")[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


_CONTRAST_PAIRS = [
    ("foreground", "background"),
    ("foreground", "surface"),
    ("foreground", "panel"),
    ("primary", "background"),
    ("primary", "surface"),
    ("primary", "panel"),
    ("placeholder", "surface"),
    ("foreground", "selection"),
    ("background", "primary"),
]


def _mix(a: str, b: str, t: float) -> str:
    """Blend hex `a` toward hex `b` by `t` (0 = a, 1 = b)."""
    ca = [int(a.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4)]
    cb = [int(b.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4)]
    r = round(ca[0] + (cb[0] - ca[0]) * t)
    g = round(ca[1] + (cb[1] - ca[1]) * t)
    b = round(ca[2] + (cb[2] - ca[2]) * t)
    return f"#{r:02x}{g:02x}{b:02x}"


_TEXT_ROLES = {"foreground", "primary", "placeholder"}
_BG_ROLES = {"background", "surface", "panel", "selection"}


def _adjust_theme(data: dict[str, str]) -> dict[str, str]:
    data = dict(data)
    is_light = _luminance(data["background"]) > 0.5
    # On dark themes: text should be lighter than its background.  On light
    # themes: darker.  For each failing pair, nudge the text toward the
    # appropriate extreme and the background toward the opposite, always
    # increasing contrast without oscillating.
    toward_text = "#ffffff" if not is_light else "#000000"
    toward_bg = "#000000" if not is_light else "#ffffff"
    for _ in range(80):
        bad = None
        for a, b in _CONTRAST_PAIRS:
            if contrast(data[a], data[b]) < 4.5:
                bad = (a, b)
                break
        if bad is None:
            break
        a, b = bad
        # ("background", "primary") has background as text; text roles on bg roles:
        # ("background", "primary") has background as text; text roles on bg roles:
        # nudge text toward light/dark extreme and background toward the opposite.
        if (a == "background" and b == "primary") or (a in _TEXT_ROLES and b in _BG_ROLES):
            data[a] = _mix(data[a], toward_text, 0.14)
            data[b] = _mix(data[b], toward_bg, 0.14)
        else:
            # Fallback: move apart in luminance.
            if _luminance(data[a]) > _luminance(data[b]):
                data[a] = _mix(data[a], "#ffffff", 0.14)
                data[b] = _mix(data[b], "#000000", 0.14)
            else:
                data[a] = _mix(data[a], "#000000", 0.14)
                data[b] = _mix(data[b], "#ffffff", 0.14)
    return data


def _luminance(hex_: str) -> float:
    c = [int(hex_.lstrip("#")[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


for _key in list(THEMES):
    THEMES[_key] = _adjust_theme(THEMES[_key])


DEFAULT_THEME = "banner"
SYSTEM = "system"
DEFAULT_DARK = "banner"
DEFAULT_LIGHT = "banner-light"

# Tool identity hues from the README banner's ecosystem pills: (stroke, fill, ink) per
# dark/light. A tool hue says *which tool* owns an item, never a state, so no theme
# remaps them. Providers without their own entry use "other".
TOOL_HUES: dict[str, dict[str, tuple[str, str, str]]] = {
    "claude": {"dark": ("#a855f7", "#2e1065", "#e9d5ff"), "light": ("#7e22ce", "#f3e8ff", "#581c87")},
    "codex": {"dark": ("#10b981", "#064e3b", "#a7f3d0"), "light": ("#047857", "#d1fae5", "#065f46")},
    "agy": {"dark": ("#0ea5e9", "#082f49", "#bae6fd"), "light": ("#0369a1", "#e0f2fe", "#075985")},
    "other": {"dark": ("#94a3b8", "#1e293b", "#e2e8f0"), "light": ("#4a5a68", "#eef2f6", "#1f2937")},
}


def tool_hue(provider: str, light: bool) -> tuple[str, str, str]:
    """(stroke, fill, ink) for a provider's pill and dot."""
    return TOOL_HUES.get(provider, TOOL_HUES["other"])["light" if light else "dark"]


def roles(theme_key: str) -> dict[str, str]:
    """Every role for a theme, plus ``line_strong``: an edge that holds 3:1 for controls."""
    r = _resolve_roles(theme_key)
    r.setdefault("line_strong", _mix(r["border"], r["placeholder"], 0.6))
    return r


def is_light(theme_key: str) -> bool:
    return _luminance(roles(theme_key)["background"]) > 0.5

# Roles that change when an accent override is active.  "accent" always maps to
# the accent colour; "primary" follows it too.
ACCENT_ROLES = ("accent", "primary")


@dataclass(frozen=True)
class Theme:
    key: str
    name: str
    light: bool
    roles: dict[str, str] = field(repr=False)


_THEME_OBJS: dict[str, Theme] = {
    key: Theme(key, data["name"], key == "light" or key.endswith("-light"), data)
    for key, data in THEMES.items()
}


@dataclass
class Active:
    """The currently active theme: a key plus an optional accent hex override."""

    theme: Theme
    accent: str | None = None  # a #RRGGBB hex, or None for the theme's own accent

    def role(self, name: str) -> str:
        roles = self.theme.roles
        if self.accent and name in ACCENT_ROLES:
            return self.accent
        return roles[name]

    @property
    def is_identity(self) -> bool:
        return self.accent is None


_active = Active(_THEME_OBJS[DEFAULT_THEME])


def active() -> Active:
    """Return the currently active theme."""
    return _active


def set_active(theme_key: str, accent: str | None = None) -> Active:
    """Set the active theme and optional accent hex override. Returns the new Active."""
    global _active
    theme = _THEME_OBJS.get(theme_key, _THEME_OBJS[DEFAULT_THEME])
    _active = Active(theme, accent)
    return _active


def resolve(choice: str, system_is_dark: bool, dark: str = DEFAULT_DARK, light: str = DEFAULT_LIGHT) -> str:
    """The theme key to use for a Settings choice; ``"system"`` picks dark or light."""
    if choice == SYSTEM:
        return dark if system_is_dark else light
    return choice if choice in _THEME_OBJS else DEFAULT_THEME


# ---------------------------------------------------------------------------
# Source palette for themed() — Catppuccin Mocha, same as PolyGet.
# Widgets can write Mocha hexes into their QSS and themed() rewrites them to
# the active theme's roles, so no widget code hardcodes a fixed colour.
# ---------------------------------------------------------------------------

_MOCHA = {
    "rosewater": "#f5e0dc",
    "flamingo": "#f2cdcd",
    "pink": "#f5c2e7",
    "mauve": "#cba6f7",
    "red": "#f38ba8",
    "maroon": "#eba0ac",
    "peach": "#fab387",
    "yellow": "#f9e2af",
    "green": "#a6e3a1",
    "teal": "#94e2d5",
    "sky": "#89dceb",
    "sapphire": "#74c7ec",
    "blue": "#89b4fa",
    "lavender": "#b4befe",
    "text": "#cdd6f4",
    "subtext0": "#a6adc8",
    "surface0": "#313244",
    "surface1": "#45475a",
    "surface2": "#585b70",
    "base": "#1e1e2e",
    "mantle": "#181825",
    "crust": "#11111b",
}

# Map each Mocha hex -> its role name for themed() lookup.
_SOURCE_ROLE: dict[str, str] = {}
for _role, _hex in _MOCHA.items():
    _SOURCE_ROLE.setdefault(_hex, _role)

_HEX = re.compile(r"#[0-9a-fA-F]{6}\b")
_ON_ACCENT_MARK = "\x00on-accent\x00"
_ON_ACCENT = re.compile(r"(?<![-\w])(color\s*:\s*)#11111b\b", re.IGNORECASE)


def themed(text: str, theme: Active | None = None, force: bool = False) -> str:
    """Rewrite Mocha colours in a stylesheet/HTML snippet into the active theme's.

    ``force`` also rewrites when the theme is already Mocha (needed for the
    TUI's purple palette which Mocha would otherwise leave untouched).
    """
    t = theme or _active
    if not text or (t.is_identity and not force):
        return text
    text = _ON_ACCENT.sub(lambda m: m.group(1) + _ON_ACCENT_MARK, text)

    def swap(m: re.Match) -> str:
        src = m.group(0).lower()
        if src in _SOURCE_ROLE:
            return t.role(_SOURCE_ROLE[src])
        return m.group(0)

    return _HEX.sub(swap, text).replace(_ON_ACCENT_MARK, t.theme.roles.get("foreground", "#ffffff"))


def _resolve_roles(theme_key: str, accent: str | None = None) -> dict[str, str]:
    """Return the effective role dict for a theme key, with accent override applied."""
    theme = _THEME_OBJS.get(theme_key, _THEME_OBJS[DEFAULT_THEME])
    roles = dict(theme.roles)
    if accent:
        roles["accent"] = accent
        roles["primary"] = accent
    return roles


# ---------------------------------------------------------------------------
# Contrast checking (unchanged from before).
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Palette → QPalette / QSS (updated to use the Active system).
# ---------------------------------------------------------------------------


def _build(theme_key_or_active: str | Active) -> tuple[QPalette, str]:
    """Build a QPalette and QSS for a theme key or Active instance."""
    if isinstance(theme_key_or_active, Active):
        active_theme = theme_key_or_active
        roles = {k: active_theme.role(k) for k in (
            "primary", "secondary", "accent", "foreground", "background",
            "surface", "panel", "warning", "error", "success",
            "placeholder", "selection", "border",
        )}
        if strong := active_theme.theme.roles.get("line_strong"):
            roles["line_strong"] = strong
    else:
        roles = _resolve_roles(theme_key_or_active)
    roles.setdefault("line_strong", _mix(roles["border"], roles["placeholder"], 0.6))
    line_strong = roles["line_strong"]

    palette = QPalette()

    bg = QColor(roles["background"])
    fg = QColor(roles["foreground"])
    surface = QColor(roles["surface"])
    panel = QColor(roles["panel"])
    primary = QColor(roles["primary"])
    placeholder = QColor(roles["placeholder"])
    selection = QColor(roles["selection"])
    border = QColor(roles["border"])

    # Window (main background)
    palette.setColor(QPalette.ColorRole.Window, bg)
    palette.setColor(QPalette.ColorRole.WindowText, fg)

    # Base (input backgrounds, text edits)
    palette.setColor(QPalette.ColorRole.Base, surface)
    palette.setColor(QPalette.ColorRole.AlternateBase, panel)

    # Text
    palette.setColor(QPalette.ColorRole.Text, fg)
    palette.setColor(QPalette.ColorRole.PlaceholderText, placeholder)

    # Buttons
    palette.setColor(QPalette.ColorRole.Button, panel)
    palette.setColor(QPalette.ColorRole.ButtonText, fg)

    # Bright text (for pressed buttons)
    palette.setColor(QPalette.ColorRole.BrightText, fg)

    # Highlight (selection)
    palette.setColor(QPalette.ColorRole.Highlight, primary)
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(roles["background"]))

    # Links
    palette.setColor(QPalette.ColorRole.Link, primary)
    palette.setColor(QPalette.ColorRole.LinkVisited, QColor(roles["secondary"]))

    # Tooltip
    palette.setColor(QPalette.ColorRole.ToolTipBase, panel)
    palette.setColor(QPalette.ColorRole.ToolTipText, fg)

    # Disabled states
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, placeholder)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, placeholder)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, placeholder)
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Highlight, border)

    # Backgrounds AND text colours for every view type, so no host stylesheet can leave
    # one half of a pair unset (bug B2). Selected text uses the foreground, not the background.
    stylesheet = f"""
    QWidget {{
        background-color: {bg.name()};
        color: {fg.name()};
    }}
    QLabel, QCheckBox, QRadioButton {{
        background-color: transparent;
        color: {fg.name()};
    }}
    QToolBar {{
        background-color: {bg.name()};
        border: none;
    }}
    QToolTip {{
        background-color: {panel.name()};
        color: {fg.name()};
        border: 1px solid {border.name()};
        padding: 4px;
    }}
    QMenu {{
        background-color: {panel.name()};
        color: {fg.name()};
        border: 1px solid {border.name()};
    }}
    QMenu::item:selected {{
        background-color: {selection.name()};
    }}
    QMenuBar {{
        background-color: {panel.name()};
        color: {fg.name()};
    }}
    QMenuBar::item:selected {{
        background-color: {selection.name()};
    }}
    QStatusBar {{
        background-color: {panel.name()};
        color: {fg.name()};
    }}
    QDockWidget {{
        background-color: {bg.name()};
        color: {fg.name()};
    }}
    QTabWidget::pane {{
        border: 1px solid {border.name()};
        background-color: {surface.name()};
    }}
    QTabBar::tab {{
        background-color: {panel.name()};
        color: {fg.name()};
        padding: 6px 12px;
        border: 1px solid {border.name()};
    }}
    QTabBar::tab:selected {{
        background-color: {surface.name()};
        border-bottom-color: {surface.name()};
    }}
    QTabBar::tab:hover {{
        background-color: {selection.name()};
    }}
    QGroupBox {{
        border: 1px solid {border.name()};
        margin-top: 12px;
        color: {fg.name()};
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        left: 8px;
        padding: 0 4px;
        color: {primary.name()};
    }}
    QSplitter::handle {{
        background-color: {border.name()};
    }}
    QSplitter::handle:horizontal {{
        width: 2px;
    }}
    QSplitter::handle:vertical {{
        height: 2px;
    }}
    QScrollBar:vertical {{
        background-color: {bg.name()};
        width: 12px;
        border: none;
    }}
    QScrollBar::handle:vertical {{
        background-color: {panel.name()};
        min-height: 20px;
        border-radius: 4px;
    }}
    QScrollBar::handle:vertical:hover {{
        background-color: {border.name()};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    QScrollBar:horizontal {{
        background-color: {bg.name()};
        height: 12px;
        border: none;
    }}
    QScrollBar::handle:horizontal {{
        background-color: {panel.name()};
        min-width: 20px;
        border-radius: 4px;
    }}
    QScrollBar::handle:horizontal:hover {{
        background-color: {border.name()};
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
        width: 0px;
    }}
    QTableView, QTreeView, QTableWidget, QTreeWidget {{
        background-color: {surface.name()};
        alternate-background-color: {panel.name()};
        color: {fg.name()};
        gridline-color: {border.name()};
        selection-background-color: {selection.name()};
        selection-color: {fg.name()};
    }}
    QTableCornerButton::section {{
        background-color: {panel.name()};
        border: 1px solid {border.name()};
    }}
    QHeaderView::section {{
        background-color: {panel.name()};
        color: {fg.name()};
        border: 1px solid {border.name()};
        padding: 4px;
    }}
    QListWidget {{
        border: 1px solid {border.name()};
        background-color: {surface.name()};
        selection-background-color: {selection.name()};
        selection-color: {fg.name()};
    }}
    QWidget#item-card {{
        background-color: {surface.name()};
        border: 1px solid {border.name()};
        border-radius: 8px;
        margin: 4px 4px;
    }}
    QWidget#item-card:hover {{
        background-color: {panel.name()};
        border-color: {primary.name()};
    }}
    QWidget#item-card:focus {{
        border: 2px solid {primary.name()};
        outline: none;
    }}
    QWidget#provider-header {{
        background-color: transparent;
        border: none;
        border-radius: 6px;
        margin: 2px 8px;
    }}
    QWidget#provider-header:hover {{
        background-color: {panel.name()};
    }}
    QWidget#rail {{
        background-color: {roles["background"]};
        border-right: 1px solid {roles["border"]};
    }}
    QToolButton#rail-button {{
        background-color: transparent;
        color: {roles["placeholder"]};
        border: none;
        border-radius: 6px;
        padding: 8px 4px;
        font-size: 11px;
        icon-size: 20px 20px;
    }}
    QToolButton#rail-button:hover {{
        background-color: {roles["panel"]};
        color: {roles["foreground"]};
    }}
    QToolButton#rail-button:checked {{
        background-color: {roles["selection"]};
        color: {roles["foreground"]};
        border-left: 3px solid {roles["primary"]};
    }}
    QWidget#sidebar-banner {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {roles["primary"]}, stop:1 {roles["secondary"]});
    }}
    QLabel#banner-name {{
        color: {roles["background"]};
        font-size: 17px;
        font-weight: 800;
    }}
    QLabel#banner-subtitle {{
        color: {roles["background"]};
        font-size: 12px;
        opacity: 0.9;
    }}
    QLabel#banner-status {{
        color: {roles["background"]};
        font-size: 11px;
        font-weight: bold;
    }}
    QLabel#toast {{
        background-color: {panel.name()};
        color: {fg.name()};
        border: 1px solid {border.name()};
        border-radius: 4px;
        padding: 6px 12px;
    }}
    QLabel#toast[level="error"] {{
        border-color: {roles["error"]};
        color: {roles["error"]};
    }}
    QLabel#toast[level="success"] {{
        border-color: {roles["success"]};
        color: {roles["success"]};
    }}
    QPushButton#toast-close {{
        background-color: transparent;
        color: {fg.name()};
        border: 1px solid {border.name()};
        border-radius: 10px;
        font-weight: bold;
        font-size: 14px;
        padding: 0 4px;
    }}
    QPushButton#toast-close:hover {{
        background-color: {selection.name()};
        border-color: {roles["primary"]};
    }}
    QFrame#terminal-overlay {{
        background-color: {roles["surface"]};
        border-top: 1px solid {border.name()};
    }}
    QLabel#terminal-title {{
        color: {roles["placeholder"]};
        font-weight: bold;
        font-size: 11px;
        padding: 4px 10px;
    }}
    QTextEdit#terminal-output {{
        background-color: {roles["surface"]};
        color: {roles["foreground"]};
        border: none;
        font-family: 'Fira Code', 'Courier New', monospace;
        font-size: 12px;
        padding: 6px;
    }}
    QLineEdit, QTextEdit, QPlainTextEdit, QTextBrowser {{
        background-color: {surface.name()};
        color: {fg.name()};
        border: 1px solid {border.name()};
        selection-background-color: {selection.name()};
        selection-color: {fg.name()};
    }}
    QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QTextBrowser:focus {{
        border: 1px solid {primary.name()};
    }}
    QComboBox {{
        background-color: {surface.name()};
        color: {fg.name()};
        border: 1px solid {border.name()};
        padding: 4px 8px;
    }}
    QComboBox::drop-down {{
        border: none;
        width: 20px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {surface.name()};
        color: {fg.name()};
        selection-background-color: {selection.name()};
        selection-color: {fg.name()};
        border: 1px solid {border.name()};
    }}
    QPushButton {{
        background-color: {panel.name()};
        color: {fg.name()};
        border: 1px solid {border.name()};
        padding: 4px 12px;
        border-radius: 3px;
    }}
    QPushButton:hover {{
        background-color: {selection.name()};
        border: 1px solid {primary.name()};
    }}
    QPushButton:pressed {{
        background-color: {primary.name()};
        color: {bg.name()};
    }}
    QPushButton:disabled {{
        background-color: {bg.name()};
        color: {placeholder.name()};
        border: 1px solid {border.name()};
    }}
    QToolButton {{
        background-color: transparent;
        color: {fg.name()};
        border: none;
        padding: 4px 8px;
        border-radius: 3px;
    }}
    QToolButton:hover {{
        background-color: {selection.name()};
    }}
    QToolButton:pressed {{
        background-color: {primary.name()};
        color: {bg.name()};
    }}
    QDialog {{
        background-color: {bg.name()};
        color: {fg.name()};
    }}
    QDialogButtonBox QPushButton {{
        min-width: 80px;
    }}
    QMessageBox {{
        background-color: {bg.name()};
        color: {fg.name()};
    }}
    QProgressBar {{
        border: 1px solid {border.name()};
        background-color: {surface.name()};
        text-align: center;
        color: {fg.name()};
    }}
    QProgressBar::chunk {{
        background-color: {primary.name()};
    }}
    /* ---- deck layout (the agentdeck design system: header, sidebar, cards, preview, basket) ---- */
    QWidget#deck-root, QWidget#deck-column {{
        background-color: {bg.name()};
    }}
    QWidget#deck-header {{
        background-color: {surface.name()};
        border: 1px solid {border.name()};
        border-radius: 16px;
    }}
    QWidget#deck-header QLabel {{
        background-color: transparent;
    }}
    QLabel#deck-wordmark {{
        font-size: 17px;
        font-weight: 800;
        letter-spacing: 1px;
        color: {fg.name()};
    }}
    QLabel#deck-tagline {{
        font-size: 12px;
        color: {placeholder.name()};
    }}
    QLabel#deck-version {{
        font-family: 'JetBrains Mono', monospace;
        font-size: 11px;
        font-weight: 700;
        color: {fg.name()};
        border: 1px solid {primary.name()};
        border-radius: 11px;
        padding: 3px 9px;
    }}
    QToolButton#deck-stat {{
        background-color: transparent;
        color: {placeholder.name()};
        border: 1px solid transparent;
        border-radius: 8px;
        padding: 2px 8px;
        font-size: 11px;
    }}
    QToolButton#deck-stat:hover {{
        background-color: {panel.name()};
        border-color: {line_strong};
    }}
    QListWidget#deck-filters {{
        background-color: {bg.name()};
        border: none;
        border-right: 1px solid {border.name()};
        padding: 6px;
    }}
    QListWidget#deck-filters::item {{
        padding: 5px 8px;
        border-radius: 4px;
    }}
    QListWidget#deck-filters::item:selected {{
        background-color: {selection.name()};
        color: {fg.name()};
    }}
    QListWidget#deck-list {{
        background-color: {bg.name()};
        border: none;
        padding: 4px 8px;
    }}
    QListWidget#deck-list::item, QListWidget#deck-list::item:selected {{
        background-color: transparent;
        border: none;
    }}
    QWidget#item-card[selected="true"] {{
        background-color: {selection.name()};
        border: 1px solid {roles["success"]};
    }}
    QWidget#item-card QLabel {{
        background-color: transparent;
    }}
    QLabel#card-name {{
        font-size: 14px;
        font-weight: 600;
        color: {fg.name()};
    }}
    QLabel#card-name[off="true"] {{
        color: {placeholder.name()};
    }}
    QLabel#card-desc, QLabel#card-scope {{
        color: {placeholder.name()};
    }}
    QLabel#card-desc {{
        font-size: 13px;
    }}
    QLabel#card-scope {{
        font-family: 'JetBrains Mono', monospace;
        font-size: 11px;
    }}
    QLabel#kind-chip {{
        font-family: 'JetBrains Mono', monospace;
        font-size: 11px;
        font-weight: 600;
        color: {placeholder.name()};
        border: 1px solid {border.name()};
        border-radius: 4px;
        padding: 1px 6px;
    }}
    QWidget#preview-pane {{
        background-color: {surface.name()};
        border-left: 1px solid {border.name()};
    }}
    QWidget#preview-pane QLabel {{
        background-color: transparent;
    }}
    QWidget#basket {{
        background-color: {panel.name()};
        border: 1px solid {line_strong};
        border-radius: 8px;
    }}
    QWidget#basket QLabel {{
        background-color: transparent;
        font-weight: 600;
    }}
    QWidget#mode-toggle {{
        background-color: {bg.name()};
        border: 1px solid {line_strong};
        border-radius: 15px;
    }}
    QWidget#mode-toggle QPushButton, QWidget#deck-root QWidget#mode-toggle QPushButton {{
        background-color: transparent;
        color: {placeholder.name()};
        border: none;
        border-radius: 12px;
        padding: 5px 12px;
    }}
    QWidget#mode-toggle QPushButton:checked, QWidget#deck-root QWidget#mode-toggle QPushButton:checked {{
        background-color: {primary.name()};
        color: {bg.name()};
        font-weight: 600;
    }}
    QWidget#deck-searchrow QLineEdit {{
        border: 1px solid {line_strong};
        border-radius: 4px;
        padding: 7px 10px;
        font-size: 14px;
    }}
    QWidget#deck-searchrow QLineEdit:focus {{
        border: 2px solid {primary.name()};
    }}
    QWidget#deck-root QPushButton {{
        border: 1px solid {line_strong};
        border-radius: 4px;
        padding: 5px 12px;
    }}
    /* Focus rings (accessibility): visible keyboard-focus indicator on every interactive control */
    QPushButton:focus, QToolButton:focus, QComboBox:focus, QLineEdit:focus,
    QTextEdit:focus, QPlainTextEdit:focus, QTabBar::tab:focus,
    QListWidget:focus, QTableWidget:focus, QTreeView:focus, QTabWidget:focus {{
        border: 2px solid {primary.name()};
        outline: none;
    }}
    QSplitter::handle:focus {{
        background-color: {primary.name()};
    }}
    """
    return palette, stylesheet


def apply_theme(app: QApplication, theme_key_or_active: str | Active = DEFAULT_THEME) -> None:
    """Apply a theme to the whole QApplication (agentdeck running on its own).

    Accepts either a theme key string or an :class:`Active` (with accent
    override).  When given an :class:`Active`, the accent colour flows into
    the ``primary`` and ``accent`` roles.
    """
    palette, sheet = _build(theme_key_or_active)
    app.setPalette(palette)
    app.setStyleSheet(sheet)


def apply_to(widget: QWidget, theme_key_or_active: str | Active = DEFAULT_THEME) -> None:
    """Theme one widget's subtree only. Used when the deck is hosted inside another app (Aether):
    the host's stylesheet may set a text colour without a background (gold on default white),
    so the deck sets both on every view type it uses, for its own widgets only."""
    palette, sheet = _build(theme_key_or_active)
    widget.setPalette(palette)
    widget.setAutoFillBackground(True)
    widget.setStyleSheet(sheet)


# ---------------------------------------------------------------------------
# Live retheme filter — installs an event filter on QApplication that rewrites
# each widget's stylesheet for the active theme as Qt styles it (Polish /
# StyleChange events), remembering the Mocha source so a later theme switch
# can re-theme widgets that already exist.
# ---------------------------------------------------------------------------


_SRC = "_agentdeck_qss_src"   # the stylesheet as the code set it (Mocha colours)
_OUT = "_agentdeck_qss_out"   # what we last applied, to tell our own writes from new ones


class ThemeFilter(QObject):
    """Rewrites each widget's stylesheet for the active theme as Qt styles it."""

    _EVENTS = (QEvent.Type.Polish, QEvent.Type.StyleChange)

    def eventFilter(self, obj, event):  # noqa: N802 - Qt's name
        if event.type() in self._EVENTS and isinstance(obj, QWidget):
            ss = obj.styleSheet()
            if ss and ss != obj.property(_OUT):
                self._apply(obj, ss)
        return False

    @staticmethod
    def _apply(widget: QWidget, source: str) -> None:
        out = themed(source)
        widget.setProperty(_SRC, source)
        widget.setProperty(_OUT, out)
        if widget.styleSheet() != out:  # also undoes an earlier theme when returning to Mocha
            widget.setStyleSheet(out)

    def retheme_all(self) -> None:
        """After a theme change: re-theme every widget from the source it was given."""
        for widget in QApplication.allWidgets():
            source = widget.property(_SRC)
            if source:
                self._apply(widget, source)


_filter: ThemeFilter | None = None


def install() -> ThemeFilter:
    """Install the filter on the application once; returns it."""
    global _filter
    if _filter is None:
        _filter = ThemeFilter(QApplication.instance())
        QApplication.instance().installEventFilter(_filter)
    return _filter


def retheme_all() -> None:
    """Re-theme every existing widget for the current active theme."""
    if _filter is not None:
        _filter.retheme_all()


# ---------------------------------------------------------------------------
# System dark-mode detection.
# ---------------------------------------------------------------------------


def system_is_dark() -> bool:
    """Whether the desktop asks for a dark colour scheme (Qt 6.5+), else judge by the palette."""
    hints = QGuiApplication.styleHints()
    if hasattr(hints, "colorScheme"):
        scheme = hints.colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return True
        if scheme == Qt.ColorScheme.Light:
            return False
    window = QApplication.palette().color(QPalette.ColorRole.Window)
    return window.lightness() < 128


# ---------------------------------------------------------------------------
# Compatibility helpers (kept for existing callers).
# ---------------------------------------------------------------------------


def get_theme_names() -> list[str]:
    """Return list of available theme keys."""
    return list(THEMES.keys())


def get_theme_display_name(theme_key: str) -> str:
    """Return human-readable theme name."""
    return THEMES.get(theme_key, THEMES[DEFAULT_THEME])["name"]


# ---------------------------------------------------------------------------
# Theme-tinted app icon — renders the SVG in the active theme's brand colour,
# like PolyGet's icons.py. The SVG's brand-mark group is recoloured; the rest
# stays fixed so the icon is recognisable in any theme.
# ---------------------------------------------------------------------------

_ICON_DIR = _Path(__file__).resolve().parent / "assets"
_BRAND_MARK = "#10b981"  # the emerald front card in agentdeck.svg


def _render_icon(svg_text: str, sizes: tuple[int, ...]) -> QIcon:
    """Render an SVG into a QIcon at the given sizes, tinting the brand mark."""


    icon = QIcon()
    renderer = QSvgRenderer(QByteArray(svg_text.encode("utf-8")))
    for size in sizes:
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter, QRectF(0, 0, size, size))
        painter.end()
        icon.addPixmap(pixmap)
    return icon


def app_icon() -> QIcon:
    """Return the agentdeck app icon tinted to the active theme's brand colour."""
    svg_text = (_ICON_DIR / "agentdeck.svg").read_text(encoding="utf-8")
    # Replace the gold brand mark with the active theme's primary colour.
    themed_svg = svg_text.replace(_BRAND_MARK, active().role("primary"))
    return _render_icon(themed_svg, (16, 24, 32, 48, 64, 128, 256))
