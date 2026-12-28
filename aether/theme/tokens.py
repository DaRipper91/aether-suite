"""Theme tokens and stylesheet generation for Aether.

Ported from Aether-legacy ``aether/theme/d_anna.py`` per ``docs/PLAN.md`` keeper 5. The legacy
generator was tied to legacy widgets and repeated ~40 hex literals across views; this rewrite
routes every colour through a single token map so views and QSS share one source of truth.

Slot order (see ``aether/config/palettes.py``): text = 0/1/2, border = 3, bg = 4/5/6.
"""
from __future__ import annotations

from string import Template

from PySide6.QtGui import QColor, QFont, QPalette

from aether.config.palettes import get_palette
from aether.config.settings import SettingsStore
from aether.theme.derive import ANSI, derive_palette_tokens

# Radii (docs/design-system tokens.json "radius"). Qt clamps nothing: a radius over half a
# widget's height draws wrongly, so pills use their control's exact half-height, named here.
GEOMETRY = {
    "radius_sm": 3,       # key caps
    "radius_md": 4,       # scrollbar handles, tree rows, checkboxes, spin-box buttons
    "radius_lg": 6,       # fields, tooltips, menu items, command blocks
    "radius_xl": 8,       # group-title pills
    "radius_window": 10,  # glass panes, group boxes, placeholder cards, toasts, the bar
    "radius_button": 13,  # pill buttons: half their 26px height
    "gap_window": 10,     # space-10: between panes
    "gap_outer": 14,      # space-14: from the window edge
}

# Type scale, named after the design system's type styles (tokens.json "type"). The stylesheet
# uses these as px. Theme.font() takes its size in points (QFont's unit), so painted chrome that
# passes these to Theme.font() renders a third larger than the same number in the QSS — a known
# gap, kept so this change doesn't resize the chrome. The code style is the font_size_mono setting.
TYPE = {
    "nav_brand": 12,
    "nav_item": 13,
    "nav_badge": 14,
    "nav_key": 11,
    "pane_title": 11,
    "group_title": 11,
    "toast": 13,
    "toast_badge": 14,
    "control": 12,
    "button": 12,
    "bar": 11,
    "tab": 13,
    "placeholder_rune": 34,
    "placeholder_title": 15,
    "placeholder_body": 13,
}

_QSS = Template(
    """
    * {
        font-family: $font_sans;
        color: $fg_primary;
    }
    QMainWindow {
        background-color: $bg_primary;
    }
    QToolTip {
        background-color: $bg_secondary;
        color: $fg_primary;
        border: 1px solid $border_color;
        border-radius: ${radius_lg}px;
        padding: 5px 9px;
        font-size: ${type_control}px;
    }
    QSplitter::handle {
        background-color: transparent;
    }
    QSplitter::handle:horizontal {
        width: 10px;
    }
    QSplitter::handle:vertical {
        height: 10px;
    }
    QSplitter::handle:horizontal:hover {
        background-color: $accent_gold;
        border-left: 4px solid transparent;
        border-right: 4px solid transparent;
    }
    QSplitter::handle:vertical:hover {
        background-color: $accent_gold;
        border-top: 4px solid transparent;
        border-bottom: 4px solid transparent;
    }
    #paneTitle {
        color: $accent_gold;
        font-size: ${type_pane_title}px;
        font-weight: bold;
        text-transform: uppercase;
        letter-spacing: 2px;
        padding: 10px 12px;
        background-color: $bg_secondary;
        border-bottom: 1px solid $border_color;
    }
    #projectTree, #codeEditor, #terminalDisplay {
        background: transparent;
        color: $fg_primary;
        font-family: $font_mono;
        font-size: ${font_size_mono}px;
        border: none;
    }
    QTabWidget::pane {
        border: none;
        background: transparent;
    }
    /* Tab bars inside guest widgets (Room, Deck). Aether's own PillTabBar paints itself and
       ignores these rules. */
    QTabBar::tab {
        background-color: $bg_secondary;
        color: $fg_muted;
        padding: 6px 14px;
        border: 1px solid $border_color;
        border-bottom: none;
        border-top-left-radius: ${radius_md}px;
        border-top-right-radius: ${radius_md}px;
        margin-right: 2px;
    }
    QTabBar::tab:hover {
        background-color: $bg_tertiary;
        color: $fg_primary;
    }
    QTabBar::tab:selected {
        background-color: $bg_primary;
        color: $accent_gold;
        border-top: 2px solid $accent_gold;
        font-weight: 600;
    }
    QScrollBar:vertical {
        border: none;
        background: transparent;
        width: 8px;
        margin: 0;
    }
    QScrollBar::handle:vertical {
        background: $bg_tertiary;
        border-radius: ${radius_md}px;
        min-height: 20px;
    }
    QScrollBar::handle:vertical:hover {
        background: $accent_gold;
    }
    QScrollBar:horizontal {
        border: none;
        background: transparent;
        height: 8px;
        margin: 0;
    }
    QScrollBar::handle:horizontal {
        background: $bg_tertiary;
        border-radius: ${radius_md}px;
        min-width: 20px;
    }
    QScrollBar::handle:horizontal:hover {
        background: $accent_gold;
    }
    QTableView {
        background-color: $bg_primary;
        color: $fg_primary;
        gridline-color: $border_color;
        border: 1px solid $border_color;
        selection-background-color: $accent_gold;
        selection-color: $on_accent;
        font-size: ${type_control}px;
    }
    QHeaderView::section, QTableCornerButton::section {
        background-color: $bg_secondary;
        color: $accent_gold;
        border: none;
        border-bottom: 1px solid $border_color;
        padding: 6px 8px;
        font-weight: 600;
    }
    #mapInspector {
        background: transparent;
        color: $fg_primary;
        border: none;
    }
    #projectTree::item:selected {
        background: $bg_tertiary;
        border-left: 2px solid $accent_crimson;
    }
    #projectTree::item:hover {
        background: $bg_secondary;
    }
    #dashCardBody {
        color: $fg_primary;
        font-family: $font_mono;
        font-size: ${font_size_mono}px;
        background: transparent;
    }
    #dashCardRoot QPushButton {
        background-color: $bg_tertiary;
        color: $fg_secondary;
        border: 1px solid $border_color;
        border-radius: ${radius_button}px;
        padding: 5px 16px;
        font-weight: 600;
    }
    #dashCardRoot QPushButton:hover {
        color: $fg_primary;
        border-color: $accent_gold;
    }
    #dashCardStatus[state="error"] {
        color: $accent_crimson;
        font-weight: bold;
    }
    QDialog {
        background-color: $bg_primary;
        color: $fg_primary;
    }
    QGroupBox {
        font-weight: bold;
        border: 1px dashed $border_color;
        border-radius: ${radius_window}px;
        margin-top: 16px;
        padding-top: 14px;
        background-color: $bg_secondary;
    }
    QGroupBox::title {
        subcontrol-origin: margin;
        left: 12px;
        padding: 2px 10px;
        background-color: $accent_gold;
        color: $on_accent;
        border-radius: ${radius_xl}px;
        font-size: ${type_group_title}px;
        font-weight: bold;
        letter-spacing: 1px;
        text-transform: uppercase;
    }
    QComboBox, QLineEdit, QSpinBox {
        background-color: $bg_tertiary;
        border: 1px solid $border_color;
        border-radius: ${radius_lg}px;
        padding: 6px 10px;
        color: $fg_primary;
        font-family: $font_mono;
        font-size: ${type_control}px;
        selection-background-color: $accent_gold;
        selection-color: $on_accent;
    }
    QComboBox:hover, QLineEdit:hover, QSpinBox:hover {
        border-color: $accent_gold;
    }
    QComboBox:focus, QLineEdit:focus, QSpinBox:focus {
        border-color: $accent_gold;
    }
    QComboBox::drop-down {
        border: none;
        width: 20px;
    }
    QDialogButtonBox QPushButton {
        background-color: $bg_tertiary;
        color: $fg_primary;
        border: 1px solid $border_color;
        border-radius: ${radius_button}px;
        padding: 6px 16px;
        font-family: $font_mono;
        font-size: ${type_button}px;
        font-weight: bold;
        letter-spacing: 1px;
        min-width: 65px;
    }
    QDialogButtonBox QPushButton:hover {
        border-color: $accent_gold;
        color: $accent_gold;
    }
    QDialogButtonBox QPushButton:default, QDialogButtonBox QPushButton:default:hover {
        background-color: $accent_gold;
        border-color: $accent_gold;
        color: $on_accent;
    }
    QMenu {
        background-color: $bg_secondary;
        border: 1px solid $border_color;
        padding: 6px;
    }
    QMenu::item {
        background: transparent;
        color: $fg_primary;
        padding: 6px 28px 6px 12px;
        border-radius: ${radius_lg}px;
    }
    QMenu::item:selected {
        background-color: $accent_gold;
        color: $on_accent;
    }
    QMenu::item:disabled {
        color: $fg_muted;
    }
    QMenu::separator {
        height: 1px;
        background: $border_color;
        margin: 4px 8px;
    }
    QCheckBox {
        spacing: 8px;
    }
    QCheckBox::indicator {
        width: 16px;
        height: 16px;
        border: 1px solid $border_color;
        border-radius: ${radius_md}px;
        background-color: $bg_tertiary;
    }
    QCheckBox::indicator:hover {
        border-color: $accent_gold;
    }
    QCheckBox::indicator:checked {
        background-color: $accent_gold;
        border-color: $accent_gold;
        image: url("$icon_check");
    }
    QSpinBox {
        padding-right: 26px;
    }
    QSpinBox::up-button, QSpinBox::down-button {
        subcontrol-origin: border;
        width: 22px;
        border: none;
        background: transparent;
    }
    QSpinBox::up-button {
        subcontrol-position: top right;
    }
    QSpinBox::down-button {
        subcontrol-position: bottom right;
    }
    QSpinBox::up-button:hover, QSpinBox::down-button:hover {
        background-color: $bg_secondary;
        border-radius: ${radius_md}px;
    }
    QSpinBox::up-arrow {
        image: url("$icon_up");
        width: 10px;
        height: 10px;
    }
    QSpinBox::down-arrow {
        image: url("$icon_down");
        width: 10px;
        height: 10px;
    }
    QComboBox::down-arrow {
        image: url("$icon_down");
        width: 10px;
        height: 10px;
    }
    QComboBox QAbstractItemView {
        background-color: $bg_secondary;
        color: $fg_primary;
        border: 1px solid $border_color;
        selection-background-color: $accent_gold;
        selection-color: $on_accent;
        outline: 0;
        padding: 4px;
    }
    #placeholderCard {
        background-color: $bg_secondary;
        border: 1px dashed $border_color;
        border-radius: ${radius_window}px;
    }
    #placeholderRune {
        color: $accent_gold;
        font-size: ${type_placeholder_rune}px;
    }
    #placeholderTitle {
        color: $accent_gold;
        font-size: ${type_placeholder_title}px;
        font-weight: bold;
    }
    #placeholderBody {
        color: $fg_primary;
        font-size: ${type_placeholder_body}px;
    }
    #placeholderCommand {
        font-family: $font_mono;
        font-size: ${type_placeholder_body}px;
        color: $fg_primary;
        background-color: $bg_tertiary;
        border: 1px solid $border_color;
        border-radius: ${radius_lg}px;
        padding: 8px 12px;
    }
    #placeholderAction {
        background-color: $accent_gold;
        color: $on_accent;
        border: 1px solid $accent_gold;
        border-radius: ${radius_button}px;
        padding: 6px 18px;
        font-family: $font_mono;
        font-size: ${type_button}px;
        font-weight: bold;
        letter-spacing: 1px;
    }
    #placeholderAction:hover {
        background-color: $bg_tertiary;
        color: $accent_gold;
    }
    """
)


def _with_alpha(color: str, alpha: int) -> str:
    """``#rrggbb`` + alpha -> ``#aarrggbb``, the order QColor parses."""
    return f"#{alpha:02x}{color.lstrip('#')}"


def _rgba(color: str, alpha: int) -> str:
    """``#rrggbb`` + alpha -> ``rgba(r, g, b, a)``, the only alpha form a Qt stylesheet takes."""
    h = color.lstrip("#")
    return f"rgba({int(h[0:2], 16)}, {int(h[2:4], 16)}, {int(h[4:6], 16)}, {alpha})"


class Theme:
    """Maps a palette to semantic tokens and generates QSS. One instance per Aether app."""

    FIXED_TOKENS = {
        **ANSI,
    }

    # name -> (base token or colour, alpha 0-255). Values from the design system's glass tokens:
    # bg-glass 65% of bg-secondary, bg-window-glass 80% of bg-primary, accent-glow 40% of accent-gold,
    # aurora-a 28% of accent-purple, aurora-b 22% of fg-secondary, glass-highlight 12% white.
    ALPHA_TOKENS = {
        "bg_glass": ("bg_secondary", 0xA6),
        "bg_window_glass": ("bg_primary", 0xCC),
        "accent_glow": ("accent_gold", 0x66),
        "aurora_a": ("accent_purple", 0x47),
        "aurora_b": ("fg_secondary", 0x38),
        "glass_highlight": ("#ffffff", 0x1F),
    }

    def __init__(self, settings: SettingsStore) -> None:
        self._settings = settings
        self._tokens: dict[str, str] = {}
        self.refresh()

    @staticmethod
    def tokens_for(name: str) -> dict[str, str]:
        """Build the semantic token map for a palette by name, without touching settings."""
        c = get_palette(name)
        tokens = {
            "fg_primary": c[0],
            "fg_secondary": c[1],
            "fg_muted": c[2],
            "border_color": c[3],
            "border_default": c[3],
            "border_active": c[0],
            "bg_tertiary": c[4],
            "bg_secondary": c[5],
            "bg_primary": c[6],
            "accent_primary": c[0],
            "accent_secondary": c[1],
            "accent_gold": c[0],
        }
        tokens.update(derive_palette_tokens(c))
        tokens.update(Theme.FIXED_TOKENS)
        tokens["on_accent"] = c[6]
        for key, (base, alpha) in Theme.ALPHA_TOKENS.items():
            tokens[key] = _with_alpha(tokens.get(base, base), alpha)
            tokens[f"{key}_rgba"] = _rgba(tokens.get(base, base), alpha)
        return tokens

    def refresh(self) -> None:
        """Reload the active palette from settings and rebuild the token map."""
        self._tokens = self.tokens_for(self._settings.get("appearance", "current_theme"))

    def hex(self, key: str) -> str:
        return self._tokens.get(key, self._tokens["fg_primary"])

    def qcolor(self, key: str) -> QColor:
        return QColor(self.hex(key))

    def qpalette(self) -> QPalette:
        """A QPalette from the tokens, for what the stylesheet doesn't reach (popups, native
        menus, dialogs). Without it they fall back to Qt's light palette under the QSS's gold text."""
        pal = QPalette()
        role = QPalette.ColorRole
        roles = {
            role.Window: "bg_primary",
            role.WindowText: "fg_primary",
            role.Base: "bg_tertiary",
            role.AlternateBase: "bg_secondary",
            role.Text: "fg_primary",
            role.PlaceholderText: "fg_muted",
            role.Button: "bg_tertiary",
            role.ButtonText: "fg_primary",
            role.BrightText: "on_accent",
            role.Highlight: "accent_gold",
            role.HighlightedText: "on_accent",
            role.ToolTipBase: "bg_secondary",
            role.ToolTipText: "fg_primary",
            role.Link: "accent_cyan",
            role.LinkVisited: "syntax_class",
            role.Light: "border_color",
            role.Midlight: "bg_tertiary",
            role.Mid: "border_color",
            role.Dark: "bg_secondary",
            role.Shadow: "bg_primary",
        }
        for r, key in roles.items():
            pal.setColor(r, self.qcolor(key))
        for r in (role.WindowText, role.Text, role.ButtonText):
            pal.setColor(QPalette.ColorGroup.Disabled, r, self.qcolor("fg_muted"))
        return pal

    def font(self, size: int | None = None, mono: bool = False, bold: bool = False) -> QFont:
        family = self._settings.get("appearance", "font_mono" if mono else "font_sans")
        font = QFont(family, size or self._settings.get("appearance", "font_size_mono"))
        font.setFixedPitch(mono)
        if bold:
            font.setBold(True)
        return font

    def font_stack(self, mono: bool = False) -> str:
        base = self._settings.get("appearance", "font_mono" if mono else "font_sans")
        fallback = "JetBrains Mono" if mono else "Inter"
        kind = "monospace" if mono else "sans-serif"
        return f'"{base} Nerd Font", "{base}", "{fallback}", {kind}'

    def generate_stylesheet(self) -> str:
        tokens = dict(self._tokens)
        tokens["font_sans"] = self.font_stack(mono=False)
        tokens["font_mono"] = self.font_stack(mono=True)
        tokens["font_size_mono"] = self._settings.get("appearance", "font_size_mono")
        tokens.update({k: v for k, v in GEOMETRY.items() if k.startswith("radius_")})
        tokens.update({f"type_{k}": v for k, v in TYPE.items()})
        from aether.theme.icons import icon_path

        tokens["icon_check"] = icon_path("check", self.hex("on_accent"))
        tokens["icon_up"] = icon_path("chevron-up", self.hex("fg_primary"))
        tokens["icon_down"] = icon_path("chevron-down", self.hex("fg_primary"))
        return _QSS.substitute(**tokens)
