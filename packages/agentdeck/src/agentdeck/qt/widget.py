"""agentdeck as a Qt widget: a standalone window (`agentdeck qt`), also embeddable in any Qt app.

    from agentdeck.qt.widget import DeckWidget
    deck = DeckWidget()
    deck.openRequested.connect(my_editor.open)   # double-click → file path
    stack.addWidget(deck)

Same core as the CLI/TUI/web: every change is a plan shown in a confirm dialog first.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QByteArray, QEventLoop, QRectF, QSignalBlocker, QSize, Qt, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QDesktopServices,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPainter,
    QPixmap,
    QShortcut,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTabBar,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QTextEdit,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import chain as chainmod
from .. import deck, sync
from .. import plan as planmod
from ..chain import Chain, ChainStage
from ..model import Item, Kind, config_file, data_dir, short, state_file
from ..providers.peer import PeerMatrixRow, PeerProvider, peer_provider
from ..scaffold import plan_create_item
from . import themes
from .dialogs import DoctorDialog, HistoryDialog, NewItemDialog
from .editor import CodeEditor
from .graph import ChainGraphCanvas
from .worker import LoadDeckWorker

ID_ROLE = Qt.ItemDataRole.UserRole
ADVANCED = ("Copy to…", "Move to…", "Sync", "Tag…", "Doctor", "Refresh")  # toolbar buttons Basic mode drops

# Map state color keys to theme roles. Resolved at render time via state_color()
# so badges and spans follow the active theme (including live retheme).
_STATE_ROLE: dict[str, str] = {
    "disabled": "error",
    "favorite": "primary",
    "has warnings": "warning",
    "sync ok": "success",
    "sync changed": "secondary",
    "sync edited": "warning",
    "sync conflict": "error",
    "sync orphaned": "placeholder",
    "sync missing": "error",
}


def state_color(key: str) -> str:
    """Resolve a state color key to its theme role hex for the active theme."""
    return themes.active().role(_STATE_ROLE.get(key, "placeholder"))


def _mark(item: Item) -> str:
    if not item.enabled:
        return "✗"
    if state := item.extra.get("sync"):
        return sync.STATES[state][0]
    return "★" if item.extra.get("favorite") else "⚠" if item.warnings else ""


def _color_span(word: str, key: str) -> str:
    """Wrap `word` in a colored HTML span using the active theme's role color."""
    hex_color = state_color(key)
    if hex_color:
        return f'<span style="color: {hex_color}; font-weight: 600;">{word}</span>'
    return word


class ElidedLabel(QLabel):
    """A one-line label that ends in … instead of widening its parent (long descriptions)."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full = text
        self.setToolTip(text)
        self.setMinimumWidth(40)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self.setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, self.width()))

    def minimumSizeHint(self) -> QSize:
        return QSize(40, super().minimumSizeHint().height())


def status_mark(item: Item, roles: dict[str, str]) -> tuple[str, str, str]:
    """(symbol, word, colour) for an item's state: a symbol plus a word, never colour alone."""
    if not item.enabled:
        return "○", "Off", roles["placeholder"]
    if state := item.extra.get("sync"):
        sym = sync.STATES[state][0]
        return (sym, "In step", roles["secondary"]) if state == "ok" else \
            (sym, "Out of step", roles["error"] if state in ("conflict", "missing") else roles["warning"])
    if item.extra.get("favorite"):
        return "★", "Favorite", roles["warning"]
    if item.warnings:
        return "⚠", "Needs attention", roles["warning"]
    return "✓", "On", roles["success"]


CARD_MINIMUM = 40


class ItemCardWidget(QWidget):
    """One deck item as a card: name and state, a one-line description, then tool · kind · scope.

    The layout of the design system's ItemCard: the state is a symbol plus a word on the
    right, the owning tool is a pill in its identity hue, and selection is shown by the
    card's own fill and edge (the `selected` property), since the card covers the row.
    """

    def __init__(self, item: Item, roles: dict[str, str] | None = None, light: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.item = item
        roles = roles or themes.roles(themes.DEFAULT_THEME)
        self.setObjectName("item-card")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        # Elevation shadow on hover.
        self._shadow = QGraphicsDropShadowEffect(self)
        self._shadow.setBlurRadius(12)
        self._shadow.setXOffset(0)
        self._shadow.setYOffset(2)
        self._shadow.setColor(QColor("#00000000"))
        self.setGraphicsEffect(self._shadow)

        v = QVBoxLayout(self)
        v.setContentsMargins(12, 9, 12, 9)
        v.setSpacing(3)

        top = QHBoxLayout()
        top.setSpacing(6)
        self.name = QLabel(item.name, objectName="card-name")
        self.name.setProperty("off", not item.enabled)
        top.addWidget(self.name, 1)
        sym, word, colour = status_mark(item, roles)
        self.symbol = QLabel(sym)
        self.symbol.setStyleSheet(f"color: {colour}; font-weight: 700;")
        self.badge = QLabel(word)  # the state's word: what screen readers and tests read
        self.badge.setStyleSheet(f"color: {colour}; font-weight: 600; font-size: 12px;")
        self.badge.setToolTip(deck.state_text(item) or "enabled")
        top.addWidget(self.symbol)
        top.addWidget(self.badge)
        v.addLayout(top)

        if item.description:
            desc = ElidedLabel(item.description.splitlines()[0], self)
            desc.setObjectName("card-desc")
            v.addWidget(desc)

        meta = QHBoxLayout()
        meta.setSpacing(6)
        stroke, fill, ink = themes.tool_hue(item.provider, light)
        self.pill = QLabel(f"● {item.provider}")
        self.pill.setStyleSheet(
            f"background-color: {fill}; color: {ink}; border: 1px solid {stroke}; border-radius: 9px; "
            "padding: 0px 7px; font-family: 'JetBrains Mono', monospace; font-size: 11px; font-weight: 600;")
        meta.addWidget(self.pill)
        meta.addWidget(QLabel(str(item.kind), objectName="kind-chip"))
        meta.addWidget(QLabel(deck.scope_label(item), objectName="card-scope"))
        meta.addStretch(1)
        v.addLayout(meta)
        self.setAccessibleName(f"{item.name}, {word}, {item.provider} {item.kind}")

    def set_selected(self, on: bool) -> None:
        if self.property("selected") != on:
            self.setProperty("selected", on)
            self.style().unpolish(self)
            self.style().polish(self)

    def retheme(self) -> None:
        """Refresh card colors for the current active theme (live retheme)."""
        self.roles = themes.roles(themes.DEFAULT_THEME)
        sym, word, colour = status_mark(self.item, self.roles)
        self.symbol.setText(sym)
        self.symbol.setStyleSheet(f"color: {colour}; font-weight: 700;")
        self.badge.setText(word)
        self.badge.setStyleSheet(f"color: {colour}; font-weight: 600; font-size: 12px;")
        stroke, fill, ink = themes.tool_hue(self.item.provider, self.light)
        self.pill.setStyleSheet(
            f"background-color: {fill}; color: {ink}; border: 1px solid {stroke}; border-radius: 9px; "
            "padding: 0px 7px; font-family: 'JetBrains Mono', monospace; font-size: 11px; font-weight: 600;")

    def sizeHint(self) -> QSize:
        return self.size_for(self.item)

    @staticmethod
    def size_for(item: Item) -> QSize:
        return QSize(320, 84 if item.description else 64)

    def enterEvent(self, event) -> None:  # noqa: N802
        self._shadow.setColor(QColor(themes.active().role("success")))
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._shadow.setColor(QColor("#00000000"))
        super().leaveEvent(event)


class EmptyStateWidget(QWidget):
    """Welcome / empty state shown when no items match the filter or none is selected."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("empty-state")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(16)

        # Illustration: banner SVG rendered small, centered.
        self.illustration = QLabel()
        self.illustration.setFixedSize(260, 70)
        self.illustration.setAlignment(Qt.AlignmentFlag.AlignCenter)
        assets_dir = Path(__file__).resolve().parent / "assets"
        svg_path = assets_dir / "banner.svg"
        renderer = QSvgRenderer()
        if svg_path.is_file():
            renderer.load(QByteArray(svg_path.read_bytes()))
            pix = QPixmap(260, 70)
            pix.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pix)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            svg_size = renderer.defaultSize()
            scaled = svg_size.scaled(pix.size(), Qt.AspectRatioMode.KeepAspectRatio)
            x = (pix.width() - scaled.width()) // 2
            y = (pix.height() - scaled.height()) // 2
            renderer.render(painter, QRectF(x, y, scaled.width(), scaled.height()))
            painter.end()
            self.illustration.setPixmap(pix)
            self.illustration.setAccessibleName("agentdeck banner illustration")
            self.illustration.setAccessibleDescription("agentdeck banner illustration")
        layout.addWidget(self.illustration, alignment=Qt.AlignmentFlag.AlignCenter)

        title = QLabel("Your deck is empty")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 18px; font-weight: 700;")
        layout.addWidget(title, alignment=Qt.AlignmentFlag.AlignCenter)

        subtitle = QLabel(
            "Create your first skill, agent, command, MCP server, or chain "
            "to populate the deck."
        )
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet(f"font-size: 13px; color: {themes.active().role('placeholder')};")
        layout.addWidget(subtitle, alignment=Qt.AlignmentFlag.AlignCenter)

        self.btn_create = QPushButton("Create Item…")
        self.btn_create.setFixedWidth(150)
        self.btn_create.clicked.connect(self._create_item)
        layout.addWidget(self.btn_create, alignment=Qt.AlignmentFlag.AlignCenter)

    def _create_item(self) -> None:
        from .dialogs import NewItemDialog

        dlg = NewItemDialog(self)
        if dlg.exec():
            # Signal the parent deck to reload via a custom event is complex;
            # instead, emit a short-lived request by walking up to DeckWidget.
            deck_widget = self.parentWidget()
            while deck_widget is not None and not isinstance(deck_widget, DeckWidget):
                deck_widget = deck_widget.parentWidget()
            if deck_widget is not None:
                deck_widget.reload()

    def retheme(self) -> None:
        fg = themes.active().role("foreground")
        placeholder = themes.active().role("placeholder")
        self.findChild(QLabel).setStyleSheet(f"font-size: 18px; font-weight: 700; color: {fg};")
        # Find all QLabels and update placeholder-colored ones
        for lbl in self.findChildren(QLabel):
            if lbl.styleSheet().contains(themes.active().role("placeholder")):
                lbl.setStyleSheet(f"font-size: 13px; color: {placeholder};")
    """A nav header for one provider: name, item count, state dot, clickable to filter."""

class ProviderHeaderWidget(QWidget):
    """A nav header for one provider: name, item count, state dot, clickable to filter."""

    clicked = Signal(str)  # emits the provider name

    def __init__(
        self,
        provider: str,
        count: int,
        state_color: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.provider = provider
        self.setObjectName("provider-header")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 2, 10, 2)
        layout.setSpacing(10)

        dot = QLabel()
        dot.setFixedSize(10, 10)
        dot.setStyleSheet(f"background-color: {state_color}; border-radius: 3px;")
        layout.addWidget(dot)

        lbl_name = QLabel(provider)
        lbl_name.setStyleSheet("font-weight: 600; font-size: 13px;")
        layout.addWidget(lbl_name)

        layout.addStretch()

        lbl_count = QLabel(f"{count}")
        lbl_count.setStyleSheet("font-weight: bold; font-size: 12px;")
        layout.addWidget(lbl_count)

    def sizeHint(self) -> QSize:
        return QSize(200, 34)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self.clicked.emit(self.provider)
        super().mousePressEvent(event)


# sync.STATES value -> STATE_COLORS key
_SYNC_COLOR_KEYS = {
    "ok": "sync ok",
    "changed": "sync changed",
    "edited": "sync edited",
    "conflict": "sync conflict",
    "orphaned": "sync orphaned",
    "missing": "sync missing",
}

# Sidebar styles: "deck" (the design system's rail + header + three panes), "classic" (top tab bar),
# "rail" (narrow icon strip), "banner" (gradient header).
SIDEBAR_STYLES = ("deck", "classic", "rail", "banner")
DEFAULT_SIDEBAR_STYLE = "deck"

# (label, icon-theme-name) for the rail buttons; matches views_bar tabs.
_RAIL_PAGES = [
    ("Items", "applications-development"),
    ("Chains", "view-pipeline"),
    ("Devices", "network-workgroup"),
]


class RailButton(QToolButton):
    """Icon-over-label button for the narrow rail sidebar."""

    def __init__(self, label: str, icon_name: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("rail-button")
        self.setCheckable(True)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setFixedWidth(64)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIcon(QIcon.fromTheme(icon_name))
        self.setText(label)
        self.setToolTip(label)


class BannerHeader(QWidget):
    """Banner header rendering docs/assets/banner.svg with app info overlaid.

    Paints the SVG scaled to cover, with a semi-transparent theme surface overlay
    for text legibility. Live retheme updates the overlay color.
    """

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("sidebar-banner")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(110)
        self.setAccessibleName("agentdeck banner")
        self.setAccessibleDescription("agentdeck banner with logo and project name")

        # Load banner SVG from package assets.
        assets_dir = Path(__file__).resolve().parent / "assets"
        svg_path = assets_dir / "banner.svg"
        self._renderer = QSvgRenderer()
        if svg_path.is_file():
            self._renderer.load(QByteArray(svg_path.read_bytes()))
        else:
            self._renderer = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 14, 20, 14)
        layout.setSpacing(12)

        self.icon = QLabel()
        self.icon.setFixedSize(40, 40)
        self.icon.setPixmap(themes.app_icon().pixmap(40, 40))
        self.icon.setAccessibleName("agentdeck icon")
        self.icon.setAccessibleDescription("agentdeck logo")
        layout.addWidget(self.icon)

        text = QVBoxLayout()
        text.setSpacing(2)
        name = QLabel("agentdeck")
        name.setObjectName("banner-name")
        name.setStyleSheet(f"color: {themes.active().role('foreground')}; font-size: 20px; font-weight: 800;")
        self.subtitle = QLabel("AI Coding-Agent Toolkit Manager")
        self.subtitle.setObjectName("banner-subtitle")
        self.subtitle.setStyleSheet(f"color: {themes.active().role('placeholder')}; font-size: 13px;")
        text.addWidget(name)
        text.addWidget(self.subtitle)
        layout.addLayout(text, 1)

        layout.addStretch()

        self.status = QLabel("● 0 items")
        self.status.setObjectName("banner-status")
        self.status.setStyleSheet(f"color: {themes.active().role('success')}; font-size: 12px; font-weight: bold;")
        layout.addWidget(self.status)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._renderer is not None:
            rect = self.rect()
            svg_size = self._renderer.defaultSize()
            scaled = svg_size.scaled(rect.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding)
            x = (rect.width() - scaled.width()) // 2
            y = (rect.height() - scaled.height()) // 2
            self._renderer.render(painter, QRectF(x, y, scaled.width(), scaled.height()))
        # Semi-transparent overlay so text pops over the banner artwork.
        overlay = QColor(themes.active().role("surface"))
        overlay.setAlpha(150)
        painter.fillRect(self.rect(), overlay)
        super().paintEvent(event)

    def retheme(self) -> None:
        """Refresh overlay color for the current active theme."""
        self.update()

    def set_subtitle(self, text: str) -> None:
        self.subtitle.setText(text)

    def set_status(self, text: str) -> None:
        self.status.setText(text)


class DeckHeader(QWidget):
    """The deck layout's top strip: icon, wordmark, tagline, version, and four counts that filter.

    The counts are the deck summary (items, off, need attention, out of step); clicking one
    puts its filter in the search box, so the numbers double as shortcuts.
    """

    filterRequested = Signal(str)
    STATS = (("items", "items", ""), ("off", "off", "enabled:no"),
             ("attention", "need attention", "warn:yes"), ("sync", "out of step", "sync:attention"))

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("deck-header")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 10, 14, 10)
        h.setSpacing(12)
        self.icon = QLabel()
        self.icon.setFixedSize(36, 36)
        self.icon.setPixmap(themes.app_icon().pixmap(36, 36))
        h.addWidget(self.icon)
        words = QVBoxLayout()
        words.setSpacing(0)
        words.addWidget(QLabel("AGENTDECK", objectName="deck-wordmark"))
        words.addWidget(QLabel("Your whole agent toolkit, one deck.", objectName="deck-tagline"))
        h.addLayout(words)
        from importlib.metadata import PackageNotFoundError, version
        try:
            ver = version("agentdeck")
        except PackageNotFoundError:
            ver = "dev"
        h.addWidget(QLabel(f"v{ver}", objectName="deck-version"), 0, Qt.AlignmentFlag.AlignVCenter)
        h.addStretch(1)
        self.stats: dict[str, QToolButton] = {}
        for key, label, flt in self.STATS:
            b = QToolButton(objectName="deck-stat")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            sv = QVBoxLayout(b)  # a number over a word; the labels pass clicks through to the button
            sv.setContentsMargins(8, 2, 8, 2)
            sv.setSpacing(0)
            b.number = QLabel("0")
            b.number.setAlignment(Qt.AlignmentFlag.AlignRight)
            b.word = QLabel(label)
            b.word.setAlignment(Qt.AlignmentFlag.AlignRight)
            b.word.setStyleSheet("font-size: 11px;")
            sv.addWidget(b.number)
            sv.addWidget(b.word)
            b.setToolTip(f"Show {label}" if flt else "Show everything")
            b.clicked.connect(lambda _=False, f=flt: self.filterRequested.emit(f))
            b.setProperty("label", label)
            self.stats[key] = b
            h.addWidget(b)

    def set_counts(self, items: list[Item], roles: dict[str, str]) -> None:
        counts = {"items": len(items), "off": sum(not i.enabled for i in items),
                  "attention": sum(bool(i.warnings) for i in items),
                  "sync": sum(i.extra.get("sync") in sync.ATTENTION for i in items)}
        tone = {"attention": roles["warning"], "sync": roles["secondary"]}
        for key, b in self.stats.items():
            n = counts[key]
            b.number.setText(str(n))
            b.setAccessibleName(f"{n} {b.property('label')}")
            colour = (tone.get(key) if n else None) or roles["foreground"]
            b.number.setStyleSheet(f"color: {colour}; font-family: 'JetBrains Mono', monospace; "
                                   "font-size: 16px; font-weight: 700;")
            b.word.setStyleSheet(f"color: {roles['placeholder']}; font-size: 11px;")
            b.setMinimumSize(b.layout().sizeHint())

    def refresh_icon(self) -> None:
        self.icon.setPixmap(themes.app_icon().pixmap(36, 36))


# 24px line icons for the deck rail (the design system's rail set), stroked in the rail's text colour.
_RAIL_SVG = {
    "catalog": '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/>'
               '<rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    "chains": '<circle cx="5" cy="12" r="2.5"/><circle cx="19" cy="6" r="2.5"/><circle cx="19" cy="18" r="2.5"/>'
              '<path d="M7.3 11l9.4-4M7.3 13l9.4 4"/>',
    "devices": '<rect x="3" y="4" width="13" height="10" rx="1.5"/><path d="M7 18h5M9.5 14v4"/>'
               '<rect x="17" y="8" width="5" height="11" rx="1.2"/>',
    "doctor": '<path d="M3 12h4l2-5 4 10 2-5h6"/>',
    "history": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1'
                'M16.6 16.6l2.1 2.1M5.3 18.7l2.1-2.1M16.6 7.4l2.1-2.1"/>',
}


def rail_icon(name: str, colour: str) -> QIcon:
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{colour}" '
           f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{_RAIL_SVG[name]}</svg>')
    return themes._render_icon(svg, (20, 40))


class DeckWidget(QWidget):
    openRequested = Signal(str)  # a file path on Enter/double-click; the host decides how to open it

    def __init__(self, parent: QWidget | None = None, peer: PeerProvider | None = None) -> None:
        super().__init__(parent)
        self.peer_provider = peer or peer_provider
        self.items: list[Item] = []
        self.by_id: dict[str, Item] = {}
        self.fleet_rows_shown: list[PeerMatrixRow] = []
        self.chains: list[Chain] = []
        self.shown_chains: list[Chain] = []
        self.current_chain: Chain | None = None
        self._loading_chain: bool = False
        self._loading_stage: bool = False
        self._loading: bool = False  # reload_async re-entry guard
        self.current_view = "items"

        self.views_bar = QTabBar()
        self.views_bar.addTab("Items")
        self.views_bar.addTab("Chains")
        self.views_bar.addTab("Devices")
        self.views_bar.setAccessibleName("Views")
        self.views_bar.currentChanged.connect(self._on_view_tab_changed)

        self.toolbar = QToolBar()
        self.actions_by_label: dict[str, QAction] = {}
        for label, key, slot in [
            ("New…", "Ctrl+N", self._new_item_dialog),
            ("Disable", "Ctrl+D", lambda: self._act("disable")), ("Enable", "Ctrl+E", lambda: self._act("enable")),
            ("Delete", "Del", lambda: self._act("delete")), ("Copy to…", "Ctrl+Shift+C", lambda: self._copy(False)),
            ("Move to…", "Ctrl+Shift+M", lambda: self._copy(True)), ("Sync", "Ctrl+Shift+S", self._sync),
            ("Favorite", "Ctrl+B", self._fav), ("Tag…", "Ctrl+T", self._tag), ("Undo", "Ctrl+Z", self._undo),
            ("History", "Ctrl+H", self._history),
            ("Doctor", "Ctrl+Shift+D", self._doctor), ("Refresh", "F5", self.reload_async),
            ("Settings…", "Ctrl+,", self._settings),
        ]:
            # Toolbar buttons never take focus, so every action needs a key (and the table's context menu).
            act = QAction(label, self, shortcut=QKeySequence(key), triggered=slot)
            act.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)  # don't clash with a host app
            act.setToolTip(f"{label} ({QKeySequence(key).toString(QKeySequence.SequenceFormat.NativeText)})")
            self.actions_by_label[label] = act
        find = QAction("Search", self, shortcut=QKeySequence("Ctrl+F"), triggered=lambda: self.search.setFocus())
        find.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.addAction(find)
        self.mode = deck.prefs().get("qt_mode", "basic")
        self.mode_basic = QPushButton("Basic", checkable=True, toolTip="Fewer buttons: the everyday actions")
        self.mode_adv = QPushButton("Advanced", checkable=True, toolTip="Every action on the toolbar")
        self.mode_basic.setAccessibleName("Basic toolbar mode")
        self.mode_adv.setAccessibleName("Advanced toolbar mode")
        self.mode_basic.clicked.connect(lambda: self.set_mode("basic"))
        self.mode_adv.clicked.connect(lambda: self.set_mode("advanced"))

        # Sidebar style determines how views are navigated.
        self.sidebar_style = deck.prefs().get("qt_sidebar", DEFAULT_SIDEBAR_STYLE)
        if self.sidebar_style not in SIDEBAR_STYLES:
            self.sidebar_style = DEFAULT_SIDEBAR_STYLE

        self.banner = BannerHeader()
        self.banner.hide()

        self.rail = QWidget()
        self.rail.setObjectName("rail")
        self.rail.setFixedWidth(64)
        rail_l = QVBoxLayout(self.rail)
        rail_l.setContentsMargins(0, 8, 0, 8)
        rail_l.setSpacing(12)
        self.rail_buttons: dict[str, RailButton] = {}
        for label, icon_name in _RAIL_PAGES:
            btn = RailButton(label, icon_name)
            btn.clicked.connect(lambda _, view_label=label: self._switch_view_by_label(view_label))
            self.rail_buttons[label] = btn
            rail_l.addWidget(btn)
        rail_l.addStretch(1)
        self.rail.hide()

        self.search = QLineEdit(placeholderText="Search · filters: kind: scope: provider: tag: enabled: warn: "
                                                "fav: sync: used:")
        self.search.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.search.textChanged.connect(self._on_search_text_changed)
        self.nav = QListWidget()
        self.nav.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.nav.currentRowChanged.connect(self.refilter)
        self.items_list = QListWidget()
        self.items_list.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.items_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.items_list.itemSelectionChanged.connect(self._preview)
        bar = self.items_list.verticalScrollBar()
        bar.valueChanged.connect(lambda _: self._fill_visible_cards())
        bar.rangeChanged.connect(lambda *_: self._fill_visible_cards())
        self.items_list.itemActivated.connect(self._on_item_activated)  # Enter or double-click
        self.items_list.addActions(list(self.actions_by_label.values()))
        self.items_list.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)  # Menu key / Shift+F10
        self.meta = QLabel(wordWrap=True, focusPolicy=Qt.FocusPolicy.StrongFocus, textInteractionFlags=(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard))
        self.meta.setTextFormat(Qt.TextFormat.RichText)  # colored state words via HTML spans
        self.body = QTextBrowser(openLinks=False)  # never follow links out of a skill file
        self.empty_state = EmptyStateWidget()
        for w, name in [(self.search, "Search items"), (self.nav, "Filters"), (self.items_list, "Items"),
                        (self.meta, "Item details"), (self.body, "Item preview")]:
            w.setAccessibleName(name)

        deck_style = self.sidebar_style == "deck"
        right = QSplitter(Qt.Orientation.Vertical)
        # The list's own column: the deck style also puts the selection basket here, under the cards.
        self.items_center = QWidget()
        self.center_layout = QVBoxLayout(self.items_center)
        self.center_layout.setContentsMargins(0, 0, 0, 0 if not deck_style else 8)
        self.center_layout.setSpacing(8)
        self.center_layout.addWidget(self.items_list, 1)
        if not deck_style:
            right.addWidget(self.items_center)
        pane = QWidget()
        pv = QVBoxLayout(pane)
        pv.setContentsMargins(*((14, 12, 14, 12) if deck_style else (0, 0, 0, 0)))
        pv.setSpacing(4)
        pv.addWidget(self.meta)

        # Tab switcher for Preview vs Code Editor
        self.detail_tabs = QTabBar()
        self.detail_tabs.addTab("Preview")
        self.detail_tabs.addTab("Code Editor")
        self.detail_tabs.setAccessibleName("Item view modes")
        self.detail_tabs.currentChanged.connect(self._on_detail_tab_changed)

        self.detail_stack = QStackedWidget()
        self.detail_stack.addWidget(self.body)  # Index 0: Preview

        # Index 1: In-App Code Editor
        self.editor_pane = QWidget()
        ep_layout = QVBoxLayout(self.editor_pane)
        ep_layout.setContentsMargins(0, 0, 0, 0)
        ep_layout.setSpacing(4)

        editor_bar = QHBoxLayout()
        self.editor_status = QLabel("No file loaded")
        self.editor_status.setStyleSheet(
            f"color: {themes.active().role('placeholder')}; font-family: monospace; font-size: 11px;"
        )
        self.editor_status.setWordWrap(True)
        self.btn_save_edit = QPushButton("Save (Ctrl+S)")
        self.btn_save_edit.setAccessibleName("Save code editor changes")
        self.btn_save_edit.setEnabled(False)
        self.btn_save_edit.clicked.connect(self._save_code_edit)
        self.btn_revert_edit = QPushButton("Revert")
        self.btn_revert_edit.setAccessibleName("Revert uncommitted editor changes")
        self.btn_revert_edit.setEnabled(False)
        self.btn_revert_edit.clicked.connect(self._revert_code_edit)

        editor_bar.addWidget(self.editor_status, 1)
        editor_bar.addWidget(self.btn_save_edit)
        editor_bar.addWidget(self.btn_revert_edit)

        self.editor_warn = QLabel()
        self._retheme_editor_warn()
        self.editor_warn.setWordWrap(True)
        self.editor_warn.hide()

        self.code_editor = CodeEditor(parent=self)
        self.code_editor.dirty_changed.connect(self._on_editor_dirty_changed)

        self.act_save_editor = QAction(
            "Save Code Editor", self, shortcut=QKeySequence("Ctrl+S"), triggered=self._save_code_edit
        )
        self.act_save_editor.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.addAction(self.act_save_editor)

        ep_layout.addLayout(editor_bar)
        ep_layout.addWidget(self.editor_warn)
        ep_layout.addWidget(self.code_editor, 1)

        self.detail_stack.addWidget(self.editor_pane)

        pv.addWidget(self.detail_tabs)
        pv.addWidget(self.detail_stack, 1)
        pv.addWidget(self.empty_state)
        self.empty_state.hide()
        right.addWidget(pane)
        split = QSplitter()
        split.addWidget(self.nav)
        if deck_style:
            # Filters | cards | preview, side by side (the design system's Catalog screen).
            self.nav.setObjectName("deck-filters")
            self.items_list.setObjectName("deck-list")
            self.items_list.setSpacing(3)
            pane.setObjectName("preview-pane")
            pane.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            pane.setMinimumWidth(300)
            split.addWidget(self.items_center)
            split.addWidget(pane)
            split.setStretchFactor(1, 1)
            split.setSizes([240, 700, 380])
        else:
            right.addWidget(pane)
            split.addWidget(right)
            split.setStretchFactor(1, 1)
            split.setSizes([220, 900])

        # Devices fleet view
        self.devices_nav = QListWidget()
        self.devices_nav.currentRowChanged.connect(self.refilter_devices)

        host_cols = self.peer_provider.host_names()
        self.devices_table = QTableWidget(0, len(host_cols) + 3)
        self.devices_table.setHorizontalHeaderLabels(["kind", "name", *host_cols, "library"])
        self.devices_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.devices_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.devices_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.devices_table.verticalHeader().hide()
        self.devices_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.devices_table.horizontalHeader().setStretchLastSection(True)
        self.devices_table.itemSelectionChanged.connect(self._preview_device)
        self.devices_table.activated.connect(lambda ix: self._fetch_device())

        self.act_fetch = QAction(
            "Fetch to this device…", self, shortcut=QKeySequence("Ctrl+Shift+F"), triggered=self._fetch_device
        )
        self.act_fetch.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.devices_table.addAction(self.act_fetch)
        self.devices_table.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)

        self.devices_meta = QLabel(wordWrap=True, focusPolicy=Qt.FocusPolicy.StrongFocus, textInteractionFlags=(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard))
        self.devices_meta.setTextFormat(Qt.TextFormat.PlainText)
        self.devices_body = QTextBrowser(openLinks=False)

        for w, name in [(self.devices_nav, "Fleet filters"), (self.devices_table, "Fleet devices table"),
                        (self.devices_meta, "Fleet item details"), (self.devices_body, "Fleet item preview")]:
            w.setAccessibleName(name)

        devices_actions_bar = QHBoxLayout()
        self.btn_fetch_device = QPushButton("Fetch to this device…")
        self.btn_fetch_device.setAccessibleName("Fetch selected item to this device")
        self.btn_fetch_device.clicked.connect(self._fetch_device)
        self.btn_refresh_fleet = QPushButton("Refresh fleet")
        self.btn_refresh_fleet.setAccessibleName("Refresh fleet inventory")
        self.btn_refresh_fleet.clicked.connect(self.reload_devices)
        devices_actions_bar.addWidget(self.btn_fetch_device)
        devices_actions_bar.addWidget(self.btn_refresh_fleet)
        devices_actions_bar.addStretch(1)

        dev_actions_w = QWidget()
        dev_actions_w.setLayout(devices_actions_bar)

        dev_pane = QWidget()
        dev_pv = QVBoxLayout(dev_pane)
        dev_pv.setContentsMargins(0, 0, 0, 0)
        dev_pv.addWidget(dev_actions_w)
        dev_pv.addWidget(self.devices_meta)
        dev_pv.addWidget(self.devices_body, 1)

        dev_right = QSplitter(Qt.Orientation.Vertical)
        dev_right.addWidget(self.devices_table)
        dev_right.addWidget(dev_pane)

        self.devices_split = QSplitter()
        self.devices_split.addWidget(self.devices_nav)
        self.devices_split.addWidget(dev_right)
        self.devices_split.setStretchFactor(1, 1)
        self.devices_split.setSizes([220, 900])

        # ------------------------------------------------------------ chains view
        self.chains_table = QTableWidget(0, 3)
        self.chains_table.setHorizontalHeaderLabels(["Name", "Stages", "Description"])
        self.chains_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.chains_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.chains_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.chains_table.verticalHeader().hide()
        self.chains_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.chains_table.horizontalHeader().setStretchLastSection(True)
        self.chains_table.itemSelectionChanged.connect(self._on_chain_selected)
        self.chains_table.setAccessibleName("Chains list table")

        chains_btn_bar = QHBoxLayout()
        self.btn_new_chain = QPushButton("+ New Chain…")
        self.btn_new_chain.setAccessibleName("Create new chain")
        self.btn_new_chain.clicked.connect(self._new_chain_dialog)
        self.btn_dup_chain = QPushButton("Duplicate…")
        self.btn_dup_chain.setAccessibleName("Duplicate selected chain")
        self.btn_dup_chain.clicked.connect(self._duplicate_chain_dialog)
        self.btn_del_chain = QPushButton("Delete")
        self.btn_del_chain.setAccessibleName("Delete selected chain")
        self.btn_del_chain.clicked.connect(self._delete_chain_dialog)
        self.btn_refresh_chains = QPushButton("Refresh")
        self.btn_refresh_chains.setAccessibleName("Refresh chains list")
        self.btn_refresh_chains.clicked.connect(self.reload_chains)
        chains_btn_bar.addWidget(self.btn_new_chain)
        chains_btn_bar.addWidget(self.btn_dup_chain)
        chains_btn_bar.addWidget(self.btn_del_chain)
        chains_btn_bar.addWidget(self.btn_refresh_chains)

        chains_left_w = QWidget()
        chains_left_l = QVBoxLayout(chains_left_w)
        chains_left_l.setContentsMargins(0, 0, 0, 0)
        chains_left_l.addWidget(self.chains_table, 1)
        chains_left_l.addLayout(chains_btn_bar)

        # Right pane: chain details + stage editor
        chain_meta_box = QVBoxLayout()
        row_n = QHBoxLayout()
        row_n.addWidget(QLabel("Name:"))
        self.chain_name_edit = QLineEdit()
        self.chain_name_edit.textChanged.connect(self._sync_chain_name)
        row_n.addWidget(self.chain_name_edit, 1)
        self.chain_path_label = QLabel()
        self.chain_path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row_n.addWidget(self.chain_path_label)
        chain_meta_box.addLayout(row_n)

        row_d = QHBoxLayout()
        row_d.addWidget(QLabel("Description:"))
        self.chain_desc_edit = QLineEdit()
        self.chain_desc_edit.textChanged.connect(self._sync_chain_desc)
        row_d.addWidget(self.chain_desc_edit, 1)
        chain_meta_box.addLayout(row_d)

        self.chain_warn_label = QLabel()
        self.chain_warn_label.setWordWrap(True)
        self.chain_warn_label.setStyleSheet(f"color: {themes.active().role('warning')}; font-weight: bold;")
        self.chain_warn_label.hide()
        chain_meta_box.addWidget(self.chain_warn_label)

        # Stages table
        self.stages_table = QTableWidget(0, 6)
        self.stages_table.setHorizontalHeaderLabels(
            ["#", "Stage Name", "From / Agent", "Skills", "Command", "Depends On"]
        )
        self.stages_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.stages_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.stages_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.stages_table.verticalHeader().hide()
        self.stages_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.stages_table.horizontalHeader().setStretchLastSection(True)
        self.stages_table.itemSelectionChanged.connect(self._on_stage_selected)
        self.stages_table.setAccessibleName("Stages table")

        stage_tool_bar = QHBoxLayout()
        self.btn_stage_up = QPushButton("▲ Up")
        self.btn_stage_up.setAccessibleName("Move stage up")
        self.btn_stage_up.clicked.connect(self._move_stage_up)
        self.btn_stage_down = QPushButton("▼ Down")
        self.btn_stage_down.setAccessibleName("Move stage down")
        self.btn_stage_down.clicked.connect(self._move_stage_down)
        self.btn_stage_add = QPushButton("+ Add Stage")
        self.btn_stage_add.setAccessibleName("Add stage")
        self.btn_stage_add.clicked.connect(self._add_stage)
        self.btn_stage_remove = QPushButton("− Remove Stage")
        self.btn_stage_remove.setAccessibleName("Remove stage")
        self.btn_stage_remove.clicked.connect(self._remove_stage)
        stage_tool_bar.addWidget(self.btn_stage_up)
        stage_tool_bar.addWidget(self.btn_stage_down)
        stage_tool_bar.addWidget(self.btn_stage_add)
        stage_tool_bar.addWidget(self.btn_stage_remove)
        stage_tool_bar.addStretch(1)

        stages_top_w = QWidget()
        stages_top_l = QVBoxLayout(stages_top_w)
        stages_top_l.setContentsMargins(0, 0, 0, 0)
        stages_top_l.addLayout(chain_meta_box)
        stages_top_l.addWidget(self.stages_table, 1)
        stages_top_l.addLayout(stage_tool_bar)

        # Bottom pane: Stage Form Editor
        stage_form_w = QWidget()
        stage_form_l = QVBoxLayout(stage_form_w)
        stage_form_l.setContentsMargins(0, 0, 0, 0)

        f_row1 = QHBoxLayout()
        f_row1.addWidget(QLabel("Stage Name:"))
        self.stage_name_edit = QLineEdit()
        self.stage_name_edit.textChanged.connect(self._sync_stage_field)
        f_row1.addWidget(self.stage_name_edit, 1)

        f_row1.addWidget(QLabel("Domain:"))
        self.stage_domain_combo = QComboBox()
        self.stage_domain_combo.setAccessibleName("Stage domain")
        self.stage_domain_combo.addItems(
            ["research", "implementation", "ui", "docs", "review", "planning", "custom"]
        )
        self.stage_domain_combo.currentTextChanged.connect(lambda t: self._sync_stage_field())
        f_row1.addWidget(self.stage_domain_combo)

        self.stage_gate_check = QCheckBox("Gate (pause for human review)")
        self.stage_gate_check.toggled.connect(lambda t: self._sync_stage_field())
        f_row1.addWidget(self.stage_gate_check)
        stage_form_l.addLayout(f_row1)

        f_row2 = QHBoxLayout()
        f_row2.addWidget(QLabel("From Agent:"))
        self.stage_from_edit = QLineEdit()
        self.stage_from_edit.setPlaceholderText("Agent name or ID in catalog (e.g. code-implementer)")
        self.stage_from_edit.textChanged.connect(self._sync_stage_field)
        f_row2.addWidget(self.stage_from_edit, 1)

        f_row2.addWidget(QLabel("Agent / Model:"))
        self.stage_agent_edit = QLineEdit()
        self.stage_agent_edit.setPlaceholderText("Model alias (e.g. opencode, claude)")
        self.stage_agent_edit.textChanged.connect(self._sync_stage_field)
        f_row2.addWidget(self.stage_agent_edit, 1)
        stage_form_l.addLayout(f_row2)

        f_row3 = QHBoxLayout()
        f_row3.addWidget(QLabel("Skills (comma-separated):"))
        self.stage_skills_edit = QLineEdit()
        self.stage_skills_edit.setPlaceholderText("e.g. rapid-tdd-loop, git-commit")
        self.stage_skills_edit.textChanged.connect(self._sync_stage_field)
        f_row3.addWidget(self.stage_skills_edit, 1)

        f_row3.addWidget(QLabel("Command:"))
        self.stage_command_edit = QLineEdit()
        self.stage_command_edit.setPlaceholderText("e.g. /review")
        self.stage_command_edit.textChanged.connect(self._sync_stage_field)
        f_row3.addWidget(self.stage_command_edit, 1)
        stage_form_l.addLayout(f_row3)

        f_row4 = QHBoxLayout()
        f_row4.addWidget(QLabel("Depends On (comma-separated):"))
        self.stage_depends_edit = QLineEdit()
        self.stage_depends_edit.setPlaceholderText("Preceding stage names (e.g. spec, recon)")
        self.stage_depends_edit.textChanged.connect(self._sync_stage_field)
        f_row4.addWidget(self.stage_depends_edit, 1)
        stage_form_l.addLayout(f_row4)

        stage_form_l.addWidget(QLabel("Instructions:"))
        self.stage_instructions_edit = QPlainTextEdit()
        self.stage_instructions_edit.textChanged.connect(self._sync_stage_field)
        stage_form_l.addWidget(self.stage_instructions_edit, 1)

        chain_act_bar = QHBoxLayout()
        self.btn_save_chain = QPushButton("Save Chain")
        self.btn_save_chain.setAccessibleName("Save chain")
        self.btn_save_chain.clicked.connect(self._save_chain)
        self.btn_revert_chain = QPushButton("Revert")
        self.btn_revert_chain.clicked.connect(self._revert_chain)
        self.btn_doctor_chain = QPushButton("Doctor Check")
        self.btn_doctor_chain.clicked.connect(self._check_doctor_chain)
        chain_act_bar.addWidget(self.btn_save_chain)
        chain_act_bar.addWidget(self.btn_revert_chain)
        chain_act_bar.addWidget(self.btn_doctor_chain)
        chain_act_bar.addStretch(1)
        stage_form_l.addLayout(chain_act_bar)

        chains_right_split = QSplitter(Qt.Orientation.Vertical)
        chains_right_split.addWidget(stages_top_w)
        chains_right_split.addWidget(stage_form_w)

        # Tab switcher for Chain views: Stages & Form Editor vs Visual Graph Canvas
        self.chain_view_tabs = QTabBar()
        self.chain_view_tabs.addTab("Stages & Form")
        self.chain_view_tabs.addTab("Chain Graph (2D Canvas)")
        self.chain_view_tabs.setAccessibleName("Chain view mode switcher")
        self.chain_view_tabs.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.chain_view_tabs.currentChanged.connect(self._on_chain_view_tab_changed)
        QShortcut(QKeySequence("Ctrl+Tab"), self).activated.connect(
            lambda: self.chain_view_tabs.setCurrentIndex(
                (self.chain_view_tabs.currentIndex() + 1) % self.chain_view_tabs.count()))
        QShortcut(QKeySequence("Ctrl+Shift+Tab"), self).activated.connect(
            lambda: self.chain_view_tabs.setCurrentIndex(
                (self.chain_view_tabs.currentIndex() - 1) % self.chain_view_tabs.count()))

        self.chain_graph_canvas = ChainGraphCanvas(parent=self)
        self.chain_graph_canvas.chain_modified.connect(self._on_graph_chain_modified)
        self.chain_graph_canvas.save_requested.connect(self._save_chain)
        self.chain_graph_canvas.stage_selected.connect(self._on_graph_stage_selected)

        self.chain_view_stack = QStackedWidget()
        self.chain_view_stack.addWidget(chains_right_split)      # Index 0
        self.chain_view_stack.addWidget(self.chain_graph_canvas)  # Index 1

        chains_detail_container = QWidget()
        cdc_layout = QVBoxLayout(chains_detail_container)
        cdc_layout.setContentsMargins(0, 0, 0, 0)
        cdc_layout.setSpacing(4)
        cdc_layout.addWidget(self.chain_view_tabs)
        cdc_layout.addWidget(self.chain_view_stack, 1)

        self.chains_split = QSplitter()
        self.chains_split.addWidget(chains_left_w)
        self.chains_split.addWidget(chains_detail_container)
        self.chains_split.setStretchFactor(1, 1)
        self.chains_split.setSizes([320, 800])

        self.view_stack = QStackedWidget()
        self.view_stack.addWidget(split)
        self.view_stack.addWidget(self.chains_split)
        self.view_stack.addWidget(self.devices_split)

        self.basket = QWidget(objectName="basket")
        self.basket.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bl = QHBoxLayout(self.basket)
        bl.setContentsMargins(*((14, 6, 6, 6) if deck_style else (0, 0, 0, 0)))
        self.basket_label = QLabel()
        bl.addWidget(self.basket_label, 1)
        for label, slot in [("Turn off", lambda: self._act("disable")), ("Turn on", lambda: self._act("enable")),
                            ("★ Favorite", self._fav), ("Tag…", self._tag), ("Clear", self.items_list.clearSelection)]:
            b = QPushButton(label)
            b.clicked.connect(slot)
            bl.addWidget(b)
        self.items_list.itemSelectionChanged.connect(self._update_basket)
        self.items_list.itemSelectionChanged.connect(self._sync_card_selection)

        # --- Layout: sidebar style determines how views are navigated ---
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        if deck_style:
            # The design system's window: rail | header, search row, then filters · cards · preview.
            root = QWidget(objectName="deck-root")
            rh = QHBoxLayout(root)
            rh.setContentsMargins(0, 0, 0, 0)
            rh.setSpacing(0)
            rh.addWidget(self._build_deck_rail())
            col = QWidget(objectName="deck-column")
            cv = QVBoxLayout(col)
            cv.setContentsMargins(12, 12, 12, 0)
            cv.setSpacing(10)
            self.header = DeckHeader()
            self.header.filterRequested.connect(self._apply_header_filter)
            cv.addWidget(self.header)
            row = QWidget(objectName="deck-searchrow")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.setSpacing(8)
            rl.addWidget(self.search, 1)
            rl.addWidget(self.toolbar)
            toggle = QWidget(objectName="mode-toggle")
            toggle.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            tl = QHBoxLayout(toggle)
            tl.setContentsMargins(2, 2, 2, 2)
            tl.setSpacing(0)
            tl.addWidget(self.mode_basic)
            tl.addWidget(self.mode_adv)
            rl.addWidget(toggle)
            cv.addWidget(row)
            cv.addWidget(self.view_stack, 1)
            self.center_layout.addWidget(self.basket)
            rh.addWidget(col, 1)
            lay.addWidget(root, 1)
            self.views_bar.hide()

        elif self.sidebar_style == "rail":
            # Narrow vertical rail on the left, toolbar at top (no tab bar).
            main_split = QSplitter(Qt.Orientation.Horizontal)
            main_split.addWidget(self.rail)
            rail_content = QWidget()
            rail_lay = QVBoxLayout(rail_content)
            rail_lay.setContentsMargins(0, 0, 0, 0)
            rail_lay.setSpacing(0)
            rail_top = QHBoxLayout()
            rail_top.addWidget(self.toolbar)
            rail_top.addStretch(1)
            rail_lay.addLayout(rail_top)
            rail_lay.addWidget(self.search)
            rail_lay.addWidget(self.view_stack, 1)
            rail_lay.addWidget(self.basket)
            main_split.addWidget(rail_content)
            main_split.setStretchFactor(1, 1)
            main_split.setSizes([64, 1000])
            lay.addWidget(main_split)
            self.rail.show()
            self.views_bar.hide()
            self.mode_basic.hide()
            self.mode_adv.hide()
            self._switch_rail("Items")

        elif self.sidebar_style == "banner":
            # Gradient banner at the top, toolbar below (no tab bar).
            lay.addWidget(self.banner)
            top = QHBoxLayout()
            top.addWidget(self.toolbar, 1)
            top.addWidget(self.mode_basic)
            top.addWidget(self.mode_adv)
            lay.addLayout(top)
            lay.addWidget(self.search)
            lay.addWidget(self.view_stack, 1)
            lay.addWidget(self.basket)
            self.banner.show()
            self.views_bar.hide()
            self._switch_rail("Items")

        else:
            # Classic: top tab bar + toolbar (current behavior).
            top = QHBoxLayout()
            top.addWidget(self.views_bar)
            top.addWidget(self.toolbar, 1)
            top.addWidget(self.mode_basic)
            top.addWidget(self.mode_adv)
            lay.addLayout(top)
            lay.addWidget(self.search)
            lay.addWidget(self.view_stack, 1)
            lay.addWidget(self.basket)
            self.views_bar.show()

        # --- Toast overlay (auto-hides after 2.5 s) ---
        self.toast_widget = QWidget(self)
        self.toast_widget.setObjectName("toast-widget")
        self.toast_widget.hide()

        toast_layout = QHBoxLayout(self.toast_widget)
        toast_layout.setContentsMargins(8, 4, 8, 4)
        toast_layout.setSpacing(8)

        self.toast_label = QLabel(self.toast_widget)
        self.toast_label.setObjectName("toast")
        self.toast_label.setAlignment(Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter)
        toast_layout.addWidget(self.toast_label)

        self.toast_close = QPushButton("×", self.toast_widget)
        self.toast_close.setObjectName("toast-close")
        self.toast_close.setFixedSize(20, 20)
        self.toast_close.clicked.connect(self.toast_widget.hide)
        toast_layout.addWidget(self.toast_close)

        # --- Terminal overlay (live output during scans/probes) ---
        self.terminal_overlay = QFrame(self)
        self.terminal_overlay.setObjectName("terminal-overlay")
        self.terminal_overlay.setFixedHeight(150)
        self.terminal_overlay.hide()
        term_layout = QVBoxLayout(self.terminal_overlay)
        term_layout.setContentsMargins(0, 0, 0, 0)
        term_layout.setSpacing(0)
        term_title = QLabel("Live Output")
        term_title.setObjectName("terminal-title")
        term_layout.addWidget(term_title)
        self.terminal_output = QTextEdit(self)
        self.terminal_output.setReadOnly(True)
        self.terminal_output.setObjectName("terminal-output")
        self.terminal_output.setPlaceholderText("Output from scans, probes, and operations appears here…")
        term_layout.addWidget(self.terminal_output)
        lay.addWidget(self.terminal_overlay)

        self._apply_mode_visibility()
        self.apply_theme(deck.prefs().get("qt_theme", themes.DEFAULT_THEME))
        self.reload()

    def apply_theme(self, key: str) -> None:
        """Theme this widget's own subtree, so a host app's stylesheet can't leave half a colour pair."""
        self.theme = key if key in themes.THEMES else themes.DEFAULT_THEME
        themes.apply_to(self, self.theme)
        if hasattr(self, "code_editor"):
            self.code_editor.set_theme(self.theme)
        roles = themes.roles(self.theme)
        for name, btn in getattr(self, "deck_rail_buttons", {}).items():
            btn.setIcon(rail_icon(name, roles["placeholder"]))
        if self.items:  # cards and counts carry theme colours of their own
            if hasattr(self, "header"):
                self.header.set_counts(self.items, roles)
            self.refilter()
        if hasattr(self, "banner"):
            self.banner.retheme()
        if hasattr(self, "editor_warn"):
            self._retheme_editor_warn()

    def _retheme_editor_warn(self) -> None:
        """Refresh editor warning chip colors for the active theme."""
        panel = themes.active().role("panel")
        warning = themes.active().role("warning")
        self.editor_warn.setStyleSheet(
            f"background-color: {panel}; color: {warning}; padding: 4px; border-radius: 4px;"
        )

    def _build_deck_rail(self) -> QWidget:
        """Catalog · Chains · Devices switch views; Doctor and History open their dialogs; Settings sits apart."""
        rail = QWidget(objectName="rail")
        rail.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        rail.setFixedWidth(76)
        v = QVBoxLayout(rail)
        v.setContentsMargins(6, 10, 6, 10)
        v.setSpacing(4)
        logo = QLabel()
        logo.setPixmap(themes.app_icon().pixmap(40, 40))
        logo.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        v.addWidget(logo)
        v.addSpacing(8)
        self.deck_rail_buttons: dict[str, RailButton] = {}
        self.deck_rail_views = {"catalog": "items", "chains": "chains", "devices": "devices"}
        entries = [("catalog", "Catalog", lambda: self.set_view("items")),
                   ("chains", "Chains", lambda: self.set_view("chains")),
                   ("devices", "Devices", lambda: self.set_view("devices")),
                   ("doctor", "Doctor", self._doctor), ("history", "History", self._history),
                   (None, None, None), ("settings", "Settings", self._settings)]
        for name, label, slot in entries:
            if name is None:
                v.addStretch(1)
                continue
            btn = RailButton(label, "")
            btn.setFixedWidth(64)
            btn.setCheckable(name in self.deck_rail_views)
            btn.setIconSize(QSize(20, 20))
            btn.clicked.connect(slot)
            self.deck_rail_buttons[name] = btn
            v.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
        self.deck_rail_buttons["catalog"].setChecked(True)
        return rail

    def _apply_header_filter(self, flt: str) -> None:
        if self.current_view != "items":
            self.set_view("items")
        self.nav.setCurrentRow(0)
        self.search.setText(flt)
        self.search.setFocus()

    def _fill_visible_cards(self) -> None:
        """Build cards only for rows on screen (and a screenful either side). A card per item made a large
        deck take many seconds to redraw."""
        rows = self.items_list.count()
        if not rows:
            return
        view = self.items_list.viewport().height()
        low, high = 0, rows - 1  # first row that reaches the screenful above the view; rows are in order
        while low < high:
            mid = (low + high) // 2
            if self.items_list.visualItemRect(self.items_list.item(mid)).bottom() < -view:
                low = mid + 1
            else:
                high = mid
        for r in range(low, rows):
            item = self.items_list.item(r)
            # the first few are built even before the list has a size
            if r - low >= CARD_MINIMUM and self.items_list.visualItemRect(item).top() > 2 * view:
                break
            if self.items_list.itemWidget(item) is None:
                card = ItemCardWidget(self.by_id[item.data(ID_ROLE)], *self._card_style)
                card.set_selected(item.isSelected())
                self.items_list.setItemWidget(item, card)

    def _sync_card_selection(self) -> None:
        for r in range(self.items_list.count()):
            item = self.items_list.item(r)
            if isinstance(card := self.items_list.itemWidget(item), ItemCardWidget):
                card.set_selected(item.isSelected())

    # ------------------------------------------------------------ mode

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        deck.set_pref("qt_mode", mode)
        self._apply_mode_visibility()

    def _apply_mode_visibility(self) -> None:
        adv = self.mode == "advanced"
        self.mode_basic.setChecked(not adv)
        self.mode_adv.setChecked(adv)
        # Drop toolbar buttons only: the actions stay on the table (context menu + shortcuts),
        # since a hidden QAction would ignore its shortcut.
        self.toolbar.clear()
        self.toolbar.addActions([a for label, a in self.actions_by_label.items() if adv or label not in ADVANCED])
        self._update_basket()

    def _update_basket(self) -> None:
        n = len(self.selected())
        self.basket_label.setText(f"{n} selected" if n else "")
        self.basket.setVisible(bool(n) and self.mode == "basic")

    # ------------------------------------------------------------ views

    def _on_search_text_changed(self, text: str) -> None:
        if self.current_view == "chains":
            self.refilter_chains()
        elif self.current_view == "devices":
            self.refilter_devices()
        else:
            self.refilter()

    def _on_view_tab_changed(self, index: int) -> None:
        view_map = {0: "items", 1: "chains", 2: "devices"}
        self.set_view(view_map.get(index, "items"))

    def set_view(self, view: str) -> None:
        self.current_view = view
        idx_map = {"items": 0, "chains": 1, "devices": 2}
        idx = idx_map.get(view, 0)
        if self.views_bar.currentIndex() != idx:
            self.views_bar.setCurrentIndex(idx)
        self.view_stack.setCurrentIndex(idx)
        for name, btn in getattr(self, "deck_rail_buttons", {}).items():
            if btn.isCheckable():
                btn.setChecked(self.deck_rail_views[name] == view)
        if view == "devices":
            self.search.setPlaceholderText("Search fleet · kind: status: diff: missing: host: or item name")
            self.basket.setVisible(False)
            self.reload_devices()
        elif view == "chains":
            self.search.setPlaceholderText("Search chains · name or stage")
            self.basket.setVisible(False)
            self.reload_chains()
        else:
            self.search.setPlaceholderText(
                "Search · filters: kind: scope: provider: tag: enabled: warn: fav: sync: used:"
            )
            self._update_basket()
            self.refilter()

    def _switch_view_by_label(self, label: str) -> None:
        """Switch view from a rail button click: 'Items'/'Chains'/'Devices'."""
        view_map = {"Items": "items", "Chains": "chains", "Devices": "devices"}
        self.set_view(view_map.get(label, "items"))
        for lbl, btn in self.rail_buttons.items():
            btn.setChecked(lbl == label)

    def _switch_rail(self, label: str) -> None:
        """Set the rail's checked button without changing the view."""
        for lbl, btn in self.rail_buttons.items():
            btn.setChecked(lbl == label)

    # ------------------------------------------------------------ data

    def reload(self) -> None:
        """Load the deck and rebuild the UI. (deck.load() takes ~0.4 s on the GUI thread.)"""
        self._populate(deck.load())

    def reload_async(self) -> None:
        """reload() with the filesystem scan on a QThread, so the UI stays interactive.

        A local QEventLoop pumps events (repaints, animations) until the worker's signals
        land, so from the caller's side this is still synchronous and deterministic —
        no detached-thread race for tests or for code that reads self.items right after.
        """
        if self._loading:
            return
        self._loading = True
        loop = QEventLoop()
        outcome: list = []  # [result] or [error message]
        worker = LoadDeckWorker(self)
        worker.signals.finished.connect(outcome.append)
        worker.signals.error.connect(outcome.append)
        worker.signals.finished.connect(loop.quit)
        worker.signals.error.connect(loop.quit)
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            worker.start()
            loop.exec()  # pump UI events while the scan runs off-thread
        finally:
            worker.wait()  # a fast cleanup: the loop only exits after a terminal signal
            worker.deleteLater()
            QGuiApplication.restoreOverrideCursor()
            self._loading = False
        got = outcome[0] if outcome else None
        if isinstance(got, str):  # error signal
            self.toast(f"Scan failed: {got}", "error")
            return  # keep the current items; a broken scan must not blank the list
        self._populate(got if got is not None else [])

    def _populate(self, items: list[Item]) -> None:
        self.items = items
        self.by_id = {i.id: i for i in self.items}
        row = max(self.nav.currentRow(), 0)
        with QSignalBlocker(self.nav):
            self.nav.clear()
            # Kind / scope / status filters from NAV (skip provider entries — we add headers below)
            for flt, label in deck.NAV:
                if flt.startswith("provider:"):
                    continue
                n = len(self.items) if not flt else len(deck.search(self.items, flt))
                self._nav_item(f"{label}  ({n})", flt)
            # Provider group headers with state dots and counts
            provider_counts: dict[str, int] = {}
            provider_worst: dict[str, str] = {}
            for i in self.items:
                p = i.provider
                provider_counts[p] = provider_counts.get(p, 0) + 1
                state = deck.state_text(i)
                if state and state != "disabled" and (
                    state in ("has warnings",) or state.startswith("tracked copy:")
                ):
                    # Track worst state: warnings > sync issues > ok
                    provider_worst[p] = state
            for provider in sorted(provider_counts):
                count = provider_counts[provider]
                state = provider_worst.get(provider, "")
                color_key = state
                if state.startswith("tracked copy:"):
                    color_key = "sync " + state.split(":", 1)[1].strip()
                hex_color = state_color(color_key)
                if self.sidebar_style == "deck":  # the dot is the tool's identity hue, not a state
                    hex_color = themes.tool_hue(provider, themes.is_light(self.theme))[0]
                item = QListWidgetItem()
                item.setSizeHint(ProviderHeaderWidget(provider, count, hex_color).sizeHint())
                item.setData(ID_ROLE, f"provider:{provider}")
                self.nav.addItem(item)
                header = ProviderHeaderWidget(provider, count, hex_color)
                header.clicked.connect(lambda p=provider: self._filter_provider(p))
                self.nav.setItemWidget(item, header)
            for t, n in deck.tag_counts(self.items).most_common(30):
                self._nav_item(f"#{t}  ({n})", f"tag:{t}")
            self.nav.setCurrentRow(min(row, self.nav.count() - 1))
        if hasattr(self, "header"):
            self.header.set_counts(self.items, themes.roles(self.theme))
        self.refilter()

    def _filter_provider(self, provider: str) -> None:
        """Filter the items list to a single provider."""
        self.search.setText(f"provider:{provider}")
        self.toast(f"Filtered to {provider} items")

    def toast(self, message: str, level: str = "info") -> None:
        """Show a transient toast message that auto-hides after 2.5 s."""
        label = self.toast_label
        label.setProperty("level", level)
        label.style().unpolish(label)  # reapply QSS for the level
        label.style().polish(label)
        label.setText(message)
        label.adjustSize()
        self.toast_widget.adjustSize()
        self.toast_widget.move(
            (self.width() - self.toast_widget.width()) // 2,
            self.height() - self.toast_widget.height() - 24,
        )
        self.toast_widget.raise_()
        self.toast_widget.show()
        from PySide6.QtCore import QTimer
        QTimer.singleShot(2500, self.toast_widget.hide)

    def append_terminal(self, text: str) -> None:
        """Append a line to the terminal overlay and auto-scroll to bottom."""
        self.terminal_output.append(text)
        self.terminal_output.verticalScrollBar().setValue(
            self.terminal_output.verticalScrollBar().maximum()
        )

    def _nav_item(self, text: str, flt: str) -> None:
        it = QListWidgetItem(text)
        it.setData(ID_ROLE, flt)
        self.nav.addItem(it)

    def refilter(self) -> None:
        cur = self.nav.currentItem()
        query = f"{cur.data(ID_ROLE) if cur else ''} {self.search.text()}".strip()
        shown = deck.search(self.items, query) if query else sorted(self.items, key=lambda i: (i.kind, i.name))
        keep = {i.id for i in self.selected()}
        self.items_list.clear()
        self._card_style = (themes.roles(self.theme), themes.is_light(self.theme))
        for i in shown:
            item = QListWidgetItem()
            item.setData(ID_ROLE, i.id)
            item.setSizeHint(ItemCardWidget.size_for(i))  # the row has its height before its card exists
            self.items_list.addItem(item)
            if i.id in keep:
                item.setSelected(True)
        if self.items_list.count() and not self.items_list.selectedItems():
            self.items_list.setCurrentRow(0)
        self._fill_visible_cards()
        self._preview()  # row contents changed under a selection that may not have: refresh explicitly
        # P5: show empty state when the filter matches nothing
        if self.items_list.count() == 0:
            self.empty_state.show()
            self.meta.hide()
            self.detail_tabs.hide()
            self.detail_stack.hide()
        else:
            self.empty_state.hide()
            self.meta.show()
            self.detail_tabs.show()
            self.detail_stack.show()

    def _friendly_word(self, item: Item, state: str = "") -> str:
        """The state column's word, short enough to fit a cell; the tooltip carries the long meaning."""
        if not item.enabled:
            return "Off"
        if item.extra.get("sync"):
            return "Copy"
        if not state:
            state = deck.state_text(item)
        return {"favorite": "Favorite", "has warnings": "Needs attention"}.get(state, "")

    def selected(self) -> list[Item]:
        ids = [item.data(ID_ROLE) for item in self.items_list.selectedItems() if item.data(ID_ROLE)]
        return [self.by_id[i] for i in ids if i in self.by_id]

    def select_id(self, item_id: str) -> None:
        self.search.clear()
        self.nav.setCurrentRow(0)
        for r in range(self.items_list.count()):
            item = self.items_list.item(r)
            if item.data(ID_ROLE) == item_id:
                self.items_list.clearSelection()
                item.setSelected(True)
                self.items_list.scrollToItem(item)
                return

    def _preview(self) -> None:
        sel = self.selected()
        if len(sel) != 1:
            self.meta.setText(f"{len(sel)} selected" if sel else "")
            self.body.clear()
            # P5: show empty state when nothing is selected
            self.empty_state.show()
            self.meta.hide()
            self.detail_tabs.hide()
            self.detail_stack.hide()
            if hasattr(self, "detail_tabs") and self.detail_tabs.currentIndex() == 1:
                self._load_item_into_editor()
            return
        # P5: hide empty state when an item is selected
        self.empty_state.hide()
        self.meta.show()
        self.detail_tabs.show()
        self.detail_stack.show()
        i = sel[0]
        state_word = "Off" if not i.enabled else "read-only" if i.readonly else "On"
        state_colored = _color_span(state_word, "disabled" if not i.enabled else "")
        warn_span = _color_span("Needs attention", "has warnings")
        warnings_part = f' · {warn_span}' if i.warnings else ""
        lines = [f"{i.name}   {i.id}", f"path: {short(i.path)}", f"scope: {deck.scope_label(i)}",
                 f"provider: {i.provider}", f"state: {state_colored}{warnings_part}",
                 "tags: " + (", ".join(i.extra.get("tags", [])) or "-")]
        if used := deck.usage_text(i):
            lines.append(f"used: {used}")
        if sync_state := i.extra.get("sync"):
            sym, meaning = sync.STATES[sync_state]
            meaning_colored = _color_span(meaning, _SYNC_COLOR_KEYS.get(sync_state, ""))
            lines.append(f"copy of: {i.extra.get('sync_source')}  {sym} {meaning_colored}")
        warnings_warn = _color_span("⚠ Needs attention:", "has warnings")
        lines += [f"{warnings_warn} {w}" for w in i.warnings]
        if i.description:
            lines += ["", i.description]
        self.meta.setText("\n".join(lines))
        self.body.setMarkdown(deck.preview(i))
        if hasattr(self, "detail_tabs") and self.detail_tabs.currentIndex() == 1:
            self._load_item_into_editor()

    # ------------------------------------------------------------ devices / fleet

    def reload_devices(self) -> None:
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            all_rows = self.peer_provider.matrix()
        finally:
            QGuiApplication.restoreOverrideCursor()

        diffs = [r for r in all_rows if r.is_differing]
        missing = [r for r in all_rows if r.missing_on_local]
        in_lib = [r for r in all_rows if r.library in ("same", "differs")]

        row = max(self.devices_nav.currentRow(), 0)
        with QSignalBlocker(self.devices_nav):
            self.devices_nav.clear()
            self._dev_nav_item(f"All fleet items  ({len(all_rows)})", "")
            self._dev_nav_item(f"Missing here ({self.peer_provider.local_host})  ({len(missing)})", "status:missing")
            self._dev_nav_item(f"Differing across fleet  ({len(diffs)})", "status:diff")
            self._dev_nav_item(f"In curated library  ({len(in_lib)})", "library:yes")

            for k in ["skill", "agent", "command", "mcp", "rules", "chain"]:
                count = sum(1 for r in all_rows if r.kind == k)
                if count:
                    self._dev_nav_item(f"{k.capitalize()}s  ({count})", f"kind:{k}")

            for h in self.peer_provider.host_names():
                count = sum(1 for r in all_rows if h in r.hosts_present)
                self._dev_nav_item(f"On {h}  ({count})", f"host:{h}")

            self.devices_nav.setCurrentRow(min(row, self.devices_nav.count() - 1))
        self.refilter_devices()

    def _dev_nav_item(self, text: str, flt: str) -> None:
        it = QListWidgetItem(text)
        it.setData(ID_ROLE, flt)
        self.devices_nav.addItem(it)

    def refilter_devices(self) -> None:
        cur = self.devices_nav.currentItem()
        nav_filter = cur.data(ID_ROLE) if cur else ""
        query = f"{nav_filter} {self.search.text()}".strip()

        shown = self.peer_provider.matrix(query=query)
        self.fleet_rows_shown = shown
        host_cols = self.peer_provider.host_names()

        # Update headers if host list changed
        expected_cols = ["kind", "name", *host_cols, "library"]
        if self.devices_table.columnCount() != len(expected_cols):
            self.devices_table.setColumnCount(len(expected_cols))
            self.devices_table.setHorizontalHeaderLabels(expected_cols)

        # ResizeToContents re-measures every row on each setItem, which is quadratic: a fleet of a
        # couple of thousand rows froze this page for minutes. Fill with Interactive sizing, then
        # let the header measure once.
        header = self.devices_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.devices_table.setUpdatesEnabled(False)
        self.devices_table.setRowCount(len(shown))
        for r, row in enumerate(shown):
            # Col 0: kind
            cell_kind = QTableWidgetItem(row.kind)
            cell_kind.setData(ID_ROLE, row.id)
            self.devices_table.setItem(r, 0, cell_kind)

            # Col 1: name
            cell_name = QTableWidgetItem(row.name)
            cell_name.setData(ID_ROLE, row.id)
            if row.description:
                cell_name.setToolTip(row.description)
            self.devices_table.setItem(r, 1, cell_name)

            # Host columns
            for c_idx, h in enumerate(host_cols, start=2):
                st = row.status_by_host.get(h, "✗")
                mark = st[0]
                mark_labels = {"✓": "OK", "✗": "Missing", "≠": "Changed"}
                mark_label = mark_labels.get(mark, mark)
                cell_host = QTableWidgetItem(f"{mark} {mark_label}")
                cell_host.setData(ID_ROLE, row.id)
                shas = ", ".join(row.shas_by_host.get(h, []))
                tip = f"{h}: {st}" + (f"\nsha: {shas}" if shas else "")
                cell_host.setToolTip(tip)
                cell_host.setData(
                    Qt.ItemDataRole.AccessibleTextRole,
                    f"{h}: {mark_label}" + (f" ({st[1:]})" if len(st) > 1 else ""),
                )
                if mark == "✗":
                    cell_host.setForeground(self.palette().placeholderText())
                self.devices_table.setItem(r, c_idx, cell_host)

            # Library column
            lib_idx = 2 + len(host_cols)
            cell_lib = QTableWidgetItem(row.library)
            cell_lib.setData(ID_ROLE, row.id)
            cell_lib.setToolTip(f"Library status: {row.library}")
            cell_lib.setData(Qt.ItemDataRole.AccessibleTextRole, f"Library: {row.library}")
            if row.library in ("—", "device-only"):
                cell_lib.setForeground(self.palette().placeholderText())
            self.devices_table.setItem(r, lib_idx, cell_lib)

        self.devices_table.setUpdatesEnabled(True)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        if shown and not self.devices_table.selectedIndexes():
            self.devices_table.selectRow(0)
        self._preview_device()

    def selected_device_rows(self) -> list[PeerMatrixRow]:
        rows = sorted({ix.row() for ix in self.devices_table.selectedIndexes()})
        return [self.fleet_rows_shown[r] for r in rows if 0 <= r < len(self.fleet_rows_shown)]

    def _preview_device(self) -> None:
        sel = self.selected_device_rows()
        if len(sel) != 1:
            self.devices_meta.setText(f"{len(sel)} items selected" if sel else "No fleet item selected")
            self.devices_body.clear()
            self.btn_fetch_device.setEnabled(False)
            return

        row = sel[0]
        host_cols = self.peer_provider.host_names()
        lines = [
            f"{row.name}   ({row.kind})",
            f"Fleet presence: {len(row.hosts_present)} of {len(host_cols)} devices",
        ]
        for h in host_cols:
            st = row.status_by_host.get(h, "✗")
            shas = ", ".join(row.shas_by_host.get(h, []))
            sha_info = f" · sha: {shas}" if shas else ""
            lines.append(f"  • {h}: {st}{sha_info}")
        lines.append(f"Library status: {row.library}")
        if row.is_differing:
            lines.append("⚠ Hash parity: Divergent hashes or changes detected across the fleet")
        if row.missing_on_local:
            lines.append(f"ℹ Not currently installed on this device ({self.peer_provider.local_host})")
        if row.description:
            lines.extend(["", row.description])

        self.devices_meta.setText("\n".join(lines))

        # Markdown preview body
        md_lines = [f"# {row.name} ({row.kind})\n"]
        if row.description:
            md_lines.append(f"> {row.description}\n")

        md_lines.append("### Fleet Locations & Tools\n")
        for h in host_cols:
            entries = row.entries_by_host.get(h, [])
            if not entries:
                md_lines.append(f"- **{h}**: *not installed*")
            else:
                for e in entries:
                    tool = e.get("tool", "unknown")
                    p = e.get("path", "")
                    sha = e.get("sha", "")
                    md_lines.append(f"- **{h}** (`{tool}`): `{p}` (sha: `{sha}`)")

        self.devices_body.setMarkdown("\n".join(md_lines))

        if row.kind == "mcp":
            self.btn_fetch_device.setEnabled(False)
            self.btn_fetch_device.setToolTip("MCP servers carry secret tokens/env and cannot be fetched automatically")
            self.btn_fetch_device.setText("Cannot fetch MCP server")
        else:
            self.btn_fetch_device.setEnabled(True)
            self.btn_fetch_device.setToolTip("Fetch this item onto this device via ai-where")
            if row.missing_on_local:
                self.btn_fetch_device.setText(f"Fetch to {self.peer_provider.local_host}…")
            else:
                self.btn_fetch_device.setText(f"Re-fetch / Update on {self.peer_provider.local_host}…")

    def _fetch_device(self) -> None:
        sel = self.selected_device_rows()
        if not sel:
            QMessageBox.information(self, "agentdeck", "Select an item in the fleet matrix to fetch.")
            return
        row = sel[0]
        if row.kind == "mcp":
            QMessageBox.warning(
                self,
                "agentdeck",
                "MCP servers carry environment variables and secret tokens; they cannot be fetched across peers "
                "automatically. Configure them directly with credential placeholders.",
            )
            return

        code, preview = self.peer_provider.plan_fetch(row.name, row.kind)
        if code != 0:
            QMessageBox.warning(self, "agentdeck", f"Could not create fetch plan for '{row.name}':\n\n{preview}")
            return

        needs_force = "destination exists" in preview.lower() and "--force" in preview.lower()

        dlg = QDialog(self, windowTitle=f"Fetch Plan: {row.name}")
        v = QVBoxLayout(dlg)
        v.addWidget(QLabel(f"<b>Fetch {row.kind} '{row.name}' to this device ({self.peer_provider.local_host})</b>"))
        txt = QPlainTextEdit(preview, readOnly=True)
        v.addWidget(txt)

        chk_force = None
        if needs_force:
            chk_force = QCheckBox("Overwrite existing copy (--force: backs up original)")
            v.addWidget(chk_force)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Apply).setText("Fetch")
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        v.addWidget(buttons)
        dlg.resize(700, 420)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        force = chk_force.isChecked() if chk_force else False
        if needs_force and not force:
            QMessageBox.information(
                self, "agentdeck", "Fetch cancelled: destination exists and overwrite was not checked."
            )
            return

        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ret, output = self.peer_provider.execute_fetch(row.name, row.kind, force=force)
        finally:
            QGuiApplication.restoreOverrideCursor()

        if ret == 0:
            QMessageBox.information(self, "agentdeck", f"Successfully fetched '{row.name}' to this device.\n\n{output}")
            self.reload()
            self.reload_devices()
        else:
            QMessageBox.warning(self, "agentdeck", f"Fetch failed:\n\n{output}")

    # ------------------------------------------------------------ chains

    def reload_chains(self) -> None:
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.chains = chainmod.scan_chains(catalog=self.items)
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.refilter_chains()

    def refilter_chains(self) -> None:
        term = self.search.text().lower().strip()
        if term:
            self.shown_chains = [
                c
                for c in self.chains
                if term in c.name.lower()
                or term in c.description.lower()
                or any(term in s.name.lower() or term in s.instructions.lower() for s in c.stages)
            ]
        else:
            self.shown_chains = list(self.chains)

        self.chains_table.setRowCount(len(self.shown_chains))
        for r, c in enumerate(self.shown_chains):
            cell_name = QTableWidgetItem(c.name)
            cell_name.setData(ID_ROLE, c.name)
            if c.warnings:
                cell_name.setToolTip("\n".join(c.warnings))
                cell_name.setForeground(self.palette().placeholderText())
            self.chains_table.setItem(r, 0, cell_name)

            cell_stages = QTableWidgetItem(f"{len(c.stages)} stages")
            cell_stages.setData(ID_ROLE, c.name)
            self.chains_table.setItem(r, 1, cell_stages)

            cell_desc = QTableWidgetItem(c.description)
            cell_desc.setData(ID_ROLE, c.name)
            self.chains_table.setItem(r, 2, cell_desc)

        if self.shown_chains and not self.chains_table.selectedIndexes():
            self.chains_table.selectRow(0)
        elif not self.shown_chains:
            self.current_chain = None
            self._clear_chain_editor()

    def _clear_chain_editor(self) -> None:
        self._loading_chain = True
        self.chain_name_edit.clear()
        self.chain_desc_edit.clear()
        self.chain_path_label.clear()
        self.chain_warn_label.hide()
        self.stages_table.setRowCount(0)
        self._clear_stage_editor()
        self._loading_chain = False

    def _clear_stage_editor(self) -> None:
        self._loading_stage = True
        self.stage_name_edit.clear()
        self.stage_from_edit.clear()
        self.stage_agent_edit.clear()
        self.stage_skills_edit.clear()
        self.stage_command_edit.clear()
        self.stage_depends_edit.clear()
        self.stage_instructions_edit.clear()
        self.stage_gate_check.setChecked(False)
        self.stage_domain_combo.setCurrentIndex(0)
        self._loading_stage = False

    def _on_chain_selected(self) -> None:
        rows = sorted({ix.row() for ix in self.chains_table.selectedIndexes()})
        if not rows or rows[0] >= len(self.shown_chains):
            return
        chain = self.shown_chains[rows[0]]
        self.current_chain = chain

        self._loading_chain = True
        self.chain_name_edit.setText(chain.name)
        self.chain_desc_edit.setText(chain.description)
        self.chain_path_label.setText(short(chain.path))

        warns = chainmod.doctor_check_chain(chain, catalog=self.items)
        if warns:
            self.chain_warn_label.setText("⚠ " + "\n⚠ ".join(warns))
            self.chain_warn_label.show()
        else:
            self.chain_warn_label.hide()

        self._populate_stages_table()
        self._loading_chain = False

        if self.stages_table.rowCount() > 0:
            self.stages_table.selectRow(0)
        else:
            self._clear_stage_editor()

        if hasattr(self, "chain_view_stack") and self.chain_view_stack.currentIndex() == 1:
            self.chain_graph_canvas.load_chain(chain)

    def _populate_stages_table(self) -> None:
        if not self.current_chain:
            self.stages_table.setRowCount(0)
            return

        stages = self.current_chain.stages
        self.stages_table.setRowCount(len(stages))
        for r, s in enumerate(stages):
            c_idx = QTableWidgetItem(str(r + 1))
            c_name = QTableWidgetItem(s.name + (" [gate]" if s.gate else ""))
            target = s.from_agent or s.agent or ""
            c_target = QTableWidgetItem(target)
            c_skills = QTableWidgetItem(", ".join(s.skills))
            c_cmd = QTableWidgetItem(s.command)
            c_deps = QTableWidgetItem(", ".join(s.depends_on))

            for col_i, item in enumerate([c_idx, c_name, c_target, c_skills, c_cmd, c_deps]):
                self.stages_table.setItem(r, col_i, item)

    def _on_stage_selected(self) -> None:
        if not self.current_chain:
            return
        rows = sorted({ix.row() for ix in self.stages_table.selectedIndexes()})
        if not rows or rows[0] >= len(self.current_chain.stages):
            return

        stage = self.current_chain.stages[rows[0]]
        self._loading_stage = True
        self.stage_name_edit.setText(stage.name)
        self.stage_from_edit.setText(stage.from_agent)
        self.stage_agent_edit.setText(stage.agent)
        self.stage_skills_edit.setText(", ".join(stage.skills))
        self.stage_command_edit.setText(stage.command)
        self.stage_depends_edit.setText(", ".join(stage.depends_on))
        self.stage_instructions_edit.setPlainText(stage.instructions)
        self.stage_gate_check.setChecked(stage.gate)

        d_idx = self.stage_domain_combo.findText(stage.domain)
        self.stage_domain_combo.setCurrentIndex(max(d_idx, 0) if stage.domain else 0)
        self._loading_stage = False

    def _sync_chain_name(self, text: str) -> None:
        if not self._loading_chain and self.current_chain:
            self.current_chain.name = text.strip()

    def _sync_chain_desc(self, text: str) -> None:
        if not self._loading_chain and self.current_chain:
            self.current_chain.description = text.strip()

    def _sync_stage_field(self) -> None:
        if self._loading_chain or self._loading_stage or not self.current_chain:
            return
        rows = sorted({ix.row() for ix in self.stages_table.selectedIndexes()})
        if not rows or rows[0] >= len(self.current_chain.stages):
            return
        r = rows[0]
        stage = self.current_chain.stages[r]
        stage.name = self.stage_name_edit.text().strip()
        stage.from_agent = self.stage_from_edit.text().strip()
        stage.agent = self.stage_agent_edit.text().strip()
        stage.skills = [s.strip() for s in self.stage_skills_edit.text().split(",") if s.strip()]
        stage.command = self.stage_command_edit.text().strip()
        stage.depends_on = [d.strip() for d in self.stage_depends_edit.text().split(",") if d.strip()]
        stage.instructions = self.stage_instructions_edit.toPlainText().strip()
        stage.gate = self.stage_gate_check.isChecked()
        stage.domain = self.stage_domain_combo.currentText().strip()

        # Update row cells in table
        c_name = self.stages_table.item(r, 1)
        if c_name:
            c_name.setText(stage.name + (" [gate]" if stage.gate else ""))
        c_target = self.stages_table.item(r, 2)
        if c_target:
            c_target.setText(stage.from_agent or stage.agent or "")
        c_skills = self.stages_table.item(r, 3)
        if c_skills:
            c_skills.setText(", ".join(stage.skills))
        c_cmd = self.stages_table.item(r, 4)
        if c_cmd:
            c_cmd.setText(stage.command)
        c_deps = self.stages_table.item(r, 5)
        if c_deps:
            c_deps.setText(", ".join(stage.depends_on))

    def _move_stage_up(self) -> None:
        if not self.current_chain or len(self.current_chain.stages) < 2:
            return
        rows = sorted({ix.row() for ix in self.stages_table.selectedIndexes()})
        if not rows or rows[0] <= 0:
            return
        r = rows[0]
        stages = self.current_chain.stages
        stages[r - 1], stages[r] = stages[r], stages[r - 1]
        self._populate_stages_table()
        self.stages_table.selectRow(r - 1)

    def _move_stage_down(self) -> None:
        if not self.current_chain or len(self.current_chain.stages) < 2:
            return
        rows = sorted({ix.row() for ix in self.stages_table.selectedIndexes()})
        if not rows or rows[0] >= len(self.current_chain.stages) - 1:
            return
        r = rows[0]
        stages = self.current_chain.stages
        stages[r + 1], stages[r] = stages[r], stages[r + 1]
        self._populate_stages_table()
        self.stages_table.selectRow(r + 1)

    def _add_stage(self) -> None:
        if not self.current_chain:
            return
        new_name = f"step-{len(self.current_chain.stages) + 1}"
        new_stage = ChainStage(name=new_name, agent="opencode", instructions="", domain="research")
        self.current_chain.stages.append(new_stage)
        self._populate_stages_table()
        self.stages_table.selectRow(len(self.current_chain.stages) - 1)

    def _remove_stage(self) -> None:
        if not self.current_chain or not self.current_chain.stages:
            return
        rows = sorted({ix.row() for ix in self.stages_table.selectedIndexes()})
        if not rows:
            return
        r = rows[0]
        self.current_chain.stages.pop(r)
        self._populate_stages_table()
        if self.current_chain.stages:
            self.stages_table.selectRow(min(r, len(self.current_chain.stages) - 1))
        else:
            self._clear_stage_editor()

    def _save_chain(self) -> None:
        if not self.current_chain:
            return
        if hasattr(self, "chain_view_stack") and self.chain_view_stack.currentIndex() == 1:
            self.chain_graph_canvas.sync_to_chain(self.current_chain)
        # Ensure any in-progress stage edit is saved
        self._sync_stage_field()
        self.current_chain.name = self.chain_name_edit.text().strip() or self.current_chain.name
        self.current_chain.description = self.chain_desc_edit.text().strip()

        plan = chainmod.plan_save_chain(self.current_chain)
        if self._confirm(plan, f"Save Chain: {self.current_chain.name}"):
            self.reload_chains()

    def _on_chain_view_tab_changed(self, idx: int) -> None:
        self.chain_view_stack.setCurrentIndex(idx)
        if not self.current_chain:
            return
        if idx == 1:
            self.chain_graph_canvas.load_chain(self.current_chain)
        else:
            self.chain_graph_canvas.sync_to_chain(self.current_chain)
            self._populate_stages_table()
            warns = chainmod.doctor_check_chain(self.current_chain, catalog=self.items)
            if warns:
                self.chain_warn_label.setText("⚠ " + "\n⚠ ".join(warns))
                self.chain_warn_label.show()
            else:
                self.chain_warn_label.hide()

    def _on_graph_chain_modified(self) -> None:
        if not self.current_chain:
            return
        self.chain_graph_canvas.sync_to_chain(self.current_chain)
        self._populate_stages_table()
        warns = chainmod.doctor_check_chain(self.current_chain, catalog=self.items)
        if warns:
            self.chain_warn_label.setText("⚠ " + "\n⚠ ".join(warns))
            self.chain_warn_label.show()
        else:
            self.chain_warn_label.hide()

    def _on_graph_stage_selected(self, stage_name: str) -> None:
        if not self.current_chain:
            return
        for r, s in enumerate(self.current_chain.stages):
            if s.name == stage_name:
                self.stages_table.selectRow(r)
                break

    def _revert_chain(self) -> None:
        if not self.current_chain:
            return
        if self.current_chain.path.exists():
            reloaded = chainmod.load_chain(self.current_chain.path)
            self.current_chain = reloaded
            self._on_chain_selected()
            QMessageBox.information(self, "agentdeck", f"Reverted '{self.current_chain.name}' to file on disk.")

    def _check_doctor_chain(self) -> None:
        if not self.current_chain:
            return
        self._sync_stage_field()
        warns = chainmod.doctor_check_chain(self.current_chain, catalog=self.items)
        if warns:
            self.chain_warn_label.setText("⚠ " + "\n⚠ ".join(warns))
            self.chain_warn_label.show()
            QMessageBox.warning(self, "Chain Doctor", "Found issues:\n\n" + "\n".join(f"• {w}" for w in warns))
        else:
            self.chain_warn_label.hide()
            QMessageBox.information(self, "Chain Doctor", "All checks passed! No issues detected.")

    def _new_chain_dialog(self) -> None:
        name, ok = QInputDialog.getText(self, "New Chain", "Enter chain name (kebab-case):")
        if not ok or not name.strip():
            return
        name = name.strip()
        desc, ok = QInputDialog.getText(self, "New Chain", f"Description for '{name}':")
        if not ok:
            return
        chain, plan = chainmod.plan_create_chain(name, desc.strip())
        if self._confirm(plan, f"Create Chain: {name}"):
            self.reload_chains()
            # Select newly created chain
            for r in range(self.chains_table.rowCount()):
                if self.chains_table.item(r, 0).data(ID_ROLE) == name:
                    self.chains_table.selectRow(r)
                    break

    def _duplicate_chain_dialog(self) -> None:
        if not self.current_chain:
            return
        def_name = f"{self.current_chain.name}-copy"
        new_name, ok = QInputDialog.getText(self, "Duplicate Chain", "New chain name:", text=def_name)
        if not ok or not new_name.strip():
            return
        new_name = new_name.strip()
        import copy

        cloned_stages = copy.deepcopy(self.current_chain.stages)
        chain, plan = chainmod.plan_create_chain(
            new_name, self.current_chain.description, stages=cloned_stages, directory=self.current_chain.path.parent
        )
        if self._confirm(plan, f"Duplicate Chain to '{new_name}'"):
            self.reload_chains()
            for r in range(self.chains_table.rowCount()):
                if self.chains_table.item(r, 0).data(ID_ROLE) == new_name:
                    self.chains_table.selectRow(r)
                    break

    def _delete_chain_dialog(self) -> None:
        if not self.current_chain:
            return
        msg = (
            f"Are you sure you want to delete chain '{self.current_chain.name}'?\n"
            "(File will be moved to trash and can be undone)"
        )
        ans = QMessageBox.question(
            self,
            "Delete Chain",
            msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        plan = chainmod.plan_delete_chain(self.current_chain)
        if self._confirm(plan, f"Delete Chain: {self.current_chain.name}"):
            self.reload_chains()

    # ------------------------------------------------------------ actions

    def _apply_plan(self, p: planmod.Plan, title: str | None = None) -> bool:
        """The one place a plan hits disk: a failure is a warning, never a crashed GUI."""
        ok = True
        try:
            planmod.apply(p)
        except planmod.ApplyError as e:
            QMessageBox.warning(self, "agentdeck", f"Nothing changed: {e}")
            ok = False
        except OSError as e:  # PermissionError & friends: the disk said no, not the plan
            QMessageBox.warning(self, "agentdeck", f"Could not save: {e}")
            ok = False
        self.reload()  # after a failure too: something else changed the world underneath us
        return ok

    def _confirm(self, p: planmod.Plan, title: str | None = None) -> bool:
        """Show the plan; apply it on OK. Returns True if anything changed."""
        if not p.actions:
            QMessageBox.information(self, "agentdeck", "\n".join(p.skipped) or "Nothing to do.")
            return False
        verb = (title or p.summary).lower()
        plain = f"This will {verb}. Nothing touches disk until you Apply, and you can undo it afterward."
        lines = [planmod.describe(a) for a in p.actions if a.get("file") != str(state_file())] or [
            planmod.describe(a) for a in p.actions]
        text = "\n".join([plain, *(f"skip · {s}" for s in p.skipped), *lines])
        box = QMessageBox(QMessageBox.Icon.Question, title or f"Plan: {p.summary}", f"Plan: {p.summary}",
                          QMessageBox.StandardButton.Apply | QMessageBox.StandardButton.Cancel, self)
        box.setInformativeText(text if len(text) < 1500 else text[:1500] + "\n…")
        box.setDetailedText(text)
        return self._apply_plan(p, title) if box.exec() == QMessageBox.StandardButton.Apply else False

    def _act(self, verb: str) -> None:
        if targets := self.selected():
            self._confirm(deck.plan(verb, targets))

    def _copy(self, move: bool) -> None:
        targets = self.selected()
        if not targets:
            return
        scopes = [short(d.removeprefix("project:")) for d in deck.destinations(self.items)]
        verb = "Move" if move else "Copy"
        text, ok = QInputDialog.getItem(self, f"{verb} to", f"{verb} {len(targets)} item(s) to (or type a path):",
                                        scopes, 0, True)
        if not ok or not text:
            return
        try:
            scope = sync.parse_scope(text)
        except ValueError as e:
            QMessageBox.warning(self, "agentdeck", str(e))
            return
        self._confirm(sync.plan_copy(self.items, targets, scope, move=move))

    def _sync(self) -> None:
        targets = [i for i in self.selected() if "sync" in i.extra]
        if not targets:
            QMessageBox.information(self, "agentdeck", "Select a tracked copy (⇄ in the sidebar).")
            return
        needs_choice = [i for i in targets if i.extra["sync"] not in ("ok", "changed")]
        if len(targets) > 1 or not needs_choice:
            self._confirm(sync.plan_sync(self.items, targets, "push"))
            return
        item = needs_choice[0]
        dlg = QDialog(self, windowTitle=f"Sync {item.name}")
        v = QVBoxLayout(dlg)
        v.addWidget(QLabel(f"{sync.STATES[item.extra['sync']][1]}\na/ = source, b/ = this copy"))
        diff = QPlainTextEdit(sync.diff(self.items, item), readOnly=True)
        v.addWidget(diff)
        buttons = QDialogButtonBox()
        choice = {}
        for label, direction in [("Push source → copy", "push"), ("Pull copy → source", "pull"), ("Detach", "detach")]:
            b = buttons.addButton(label, QDialogButtonBox.ButtonRole.AcceptRole)
            b.clicked.connect(lambda _=False, d=direction: choice.setdefault("d", d))
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        v.addWidget(buttons)
        dlg.resize(800, 500)
        if dlg.exec() and "d" in choice:
            self._confirm(sync.plan_sync(self.items, [item], choice["d"], force=True))

    def _fav(self) -> None:
        if targets := self.selected():
            self._confirm(deck.plan_favorite(targets, not all(i.extra.get("favorite") for i in targets)),
                          "Favorite")

    def _tag(self) -> None:
        targets = self.selected()
        if not targets:
            return
        text, ok = QInputDialog.getText(self, "Tags", "Add tags (prefix with - to remove):")
        if ok and text.strip():
            words = text.split()
            # One leading +/- only, and a bare "+" is a no-op, not a tag: `lstrip("+")` ate the word.
            removes = [x[1:] for x in words if x.startswith("-") and len(x) > 1]
            adds = [x[1:] if x.startswith("+") and len(x) > 1 else x for x in words if not x.startswith("-")]
            p = deck.plan_tags(targets, [a for a in adds if a and a != "+"], removes)
            self._confirm(p, "Tags")  # an empty plan says "Nothing to do" rather than failing silently

    def _undo(self) -> None:
        entries = planmod.history()
        if not entries:
            QMessageBox.information(self, "agentdeck", "Nothing to undo.")
            return
        last = entries[-1]
        if QMessageBox.question(self, "Undo", f"Undo: {last['summary']}?") != QMessageBox.StandardButton.Yes:
            return
        try:
            planmod.undo()
        except planmod.ApplyError as e:
            QMessageBox.warning(self, "agentdeck", f"Nothing changed: {e}")
        except OSError as e:
            QMessageBox.warning(self, "agentdeck", f"Could not save: {e}")
        self.reload()

    def _history(self) -> None:
        HistoryDialog(self).exec()

    def _doctor(self) -> None:
        dlg = DoctorDialog(self.items, self)
        if dlg.exec() == QDialog.DialogCode.Accepted and (jid := dlg.get_jump_item_id()):  # jump via done(1)
            self.select_id(jid)

    def _settings(self) -> None:
        """Edit the project folders agentdeck scans. Saved through a plan, so Ctrl+Z undoes it."""
        import tomllib

        # Read the config's own list, not `project_roots()`: its ~/Projects fallback would land in
        # the list as if the user had put it there, and then be written back out as their choice.
        try:
            old = tomllib.loads(config_file().read_text()).get("project_roots")
        except OSError:
            old = None  # no config yet, so the key must be absent when we insert it
        except tomllib.TOMLDecodeError as e:
            QMessageBox.warning(self, "agentdeck", f"{short(config_file())} is not valid TOML: {e}")
            return
        dlg = QDialog(self, windowTitle="Settings")
        v = QVBoxLayout(dlg)
        v.addWidget(QLabel("Project folders — searched for .claude/, .agents/ and .mcp.json"))
        lst = QListWidget()
        for r in old or []:  # expanded, so the "is it a folder?" check below can see the real path
            lst.addItem(str(Path(r).expanduser()))
        v.addWidget(lst)
        row = QHBoxLayout()
        add = QPushButton("Add folder…")
        rm = QPushButton("Remove")
        row.addWidget(add)
        row.addWidget(rm)
        holder = QWidget()
        holder.setLayout(row)
        v.addWidget(holder)
        v.addWidget(QLabel(f"Data: {short(data_dir())}\nSettings file: {short(config_file())}"))
        theme = QComboBox(accessibleName="Theme")
        for key in themes.get_theme_names():
            theme.addItem(themes.get_theme_display_name(key), key)
        theme.setCurrentIndex(max(theme.findData(self.theme), 0))
        v.addWidget(QLabel("Theme"))
        v.addWidget(theme)
        layout_pick = QComboBox(accessibleName="Layout")
        for key, label in [("deck", "Deck (rail, header, three panes)"), ("classic", "Classic (tabs on top)"),
                           ("rail", "Rail (icon strip)"), ("banner", "Banner (gradient header)")]:
            layout_pick.addItem(label, key)
        layout_pick.setCurrentIndex(max(layout_pick.findData(self.sidebar_style), 0))
        v.addWidget(QLabel("Layout (applies next time agentdeck opens)"))
        v.addWidget(layout_pick)

        hist = QHBoxLayout()
        hist.addWidget(QLabel(f"Undo history: {len(planmod.history())} change(s)"))
        btn_hist = QPushButton("View")
        btn_hist.setAccessibleName("View last 5 history summaries")
        btn_hist.clicked.connect(lambda: QMessageBox.information(
            self, "agentdeck",
            "Recent changes:\n\n" + "\n".join(
                f"• {e['summary']}" for e in planmod.history()[-5:]) or "No changes yet."))
        hist.addWidget(btn_hist)
        hist.addStretch(1)
        v.addLayout(hist)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        v.addWidget(buttons)
        add.clicked.connect(lambda: lst.addItem(d) if (d := QFileDialog.getExistingDirectory(
            self, "Add project folder")) else None)
        rm.clicked.connect(lambda: lst.takeItem(lst.currentRow()) if lst.currentRow() >= 0 else None)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        dlg.resize(560, 380)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        if (key := theme.currentData()) != self.theme:
            deck.set_pref("qt_theme", key)  # a UI pref, like qt_mode: no undo entry
            self.apply_theme(key)
        if (style := layout_pick.currentData()) != self.sidebar_style:
            deck.set_pref("qt_sidebar", style)
        roots = [lst.item(n).text() for n in range(lst.count())]
        if missing := [r for r in roots if not Path(r).is_dir()]:
            QMessageBox.warning(self, "agentdeck", f"Not a folder: {missing[0]}. Nothing saved.")
            return
        p = planmod.Plan(summary=f"set {len(roots)} project folder(s)")
        p.json_set(config_file(), ["project_roots"], **({"old": old} if old is not None else {}), new=roots)
        self._confirm(p, "Settings")

    # ------------------------------------------------------------ code editor & creation

    def _on_detail_tab_changed(self, idx: int) -> None:
        self.detail_stack.setCurrentIndex(idx)
        if idx == 1:
            self._load_item_into_editor()

    def _on_editor_dirty_changed(self, dirty: bool) -> None:
        path_str = short(str(self.code_editor.file_path)) if self.code_editor.file_path else "Unsaved"
        mod_mark = " *" if dirty else ""
        ro_mark = " [Read-Only]" if self.code_editor.isReadOnly() else ""
        self.editor_status.setText(f"{path_str}{mod_mark}{ro_mark}")
        can_save = dirty and not self.code_editor.isReadOnly() and self.code_editor.file_path is not None
        self.btn_save_edit.setEnabled(can_save)
        self.btn_revert_edit.setEnabled(dirty)

    def _load_item_into_editor(self) -> None:
        sel = self.selected()
        if len(sel) != 1:
            self.code_editor.setPlainText("")
            self.code_editor.setReadOnly(True)
            self.editor_status.setText("Select a single item to view or edit code")
            self.editor_warn.hide()
            self.btn_save_edit.setEnabled(False)
            self.btn_revert_edit.setEnabled(False)
            return

        item = sel[0]
        ed_path = deck.editable_path(item)
        if ed_path is None:
            # Shared config, MCP, or read-only item
            self.editor_warn.setText(
                "Shared config or read-only item: raw code editor modification is "
                "disabled to protect secrets and system integrity."
            )
            self.editor_warn.show()
            self.code_editor.setReadOnly(True)
            self.btn_save_edit.setEnabled(False)
            self.btn_revert_edit.setEnabled(False)
            raw_path = Path(item.path)
            raw_file = raw_path / "SKILL.md" if raw_path.is_dir() and (raw_path / "SKILL.md").exists() else raw_path
            if raw_file.is_file():
                self.code_editor.load_file(raw_file)
            else:
                self.code_editor.setPlainText(deck.preview(item))
            self.editor_status.setText(f"{short(str(raw_file))} [Read-Only]")
        else:
            self.editor_warn.hide()
            self.code_editor.setReadOnly(False)
            self.code_editor.load_file(ed_path)
            self.editor_status.setText(f"{short(str(ed_path))}")
            self.btn_save_edit.setEnabled(False)
            self.btn_revert_edit.setEnabled(False)

    def _save_code_edit(self) -> None:
        if self.detail_tabs.currentIndex() != 1:
            return
        if self.code_editor.isReadOnly() or not self.code_editor.is_dirty:
            return
        try:
            plan, new_content = self.code_editor.save_plan()
        except ValueError:
            return
        if self._confirm(plan, "Save Changes"):
            self.code_editor.mark_saved(new_content)
            self._preview()

    def _revert_code_edit(self) -> None:
        if self.detail_tabs.currentIndex() != 1:
            return
        self.code_editor.revert()

    def _new_item_dialog(self) -> None:
        dlg = NewItemDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        target, name, desc = dlg.result_data()
        try:
            plan, target_path = plan_create_item(target.kind, target.provider, name, desc)
        except Exception as e:
            QMessageBox.warning(self, "agentdeck", f"Failed to prepare creation plan:\n\n{e}")
            return

        if self._confirm(plan, f"Create {target.label}"):
            if target.kind is Kind.CHAIN:
                self.set_view("chains")
                self.reload_chains()
            else:
                self.reload()
                # Find created item and select it
                for r in range(self.items_list.count()):
                    item = self.items_list.item(r)
                    item_id = item.data(ID_ROLE)
                    it = self.by_id.get(item_id)
                    if it and Path(it.path).resolve() == target_path.resolve():
                        self.items_list.clearSelection()
                        item.setSelected(True)
                        self.items_list.scrollToItem(item)
                        self.detail_tabs.setCurrentIndex(1)  # switch to code editor
                        break

    def _on_item_activated(self, item: QListWidgetItem) -> None:
        """Enter or double-click on a card: open the item in the host editor."""
        item_id = item.data(ID_ROLE)
        if item_id:
            self._open_by_id(item_id)

    def _open_by_id(self, item_id: str) -> None:
        item = self.by_id.get(item_id)
        if not item:
            return
        p = Path(item.path)
        p = p / "SKILL.md" if p.is_dir() and (p / "SKILL.md").exists() else p
        self.openRequested.emit(str(p))

    def closeEvent(self, event) -> None:  # noqa: N802
        if hasattr(self, "chain_graph_canvas"):
            self.chain_graph_canvas.stop()
        super().closeEvent(event)


def run() -> None:
    app = QApplication.instance() or QApplication([])
    w = DeckWidget()
    w.openRequested.connect(lambda path: QDesktopServices.openUrl(QUrl.fromLocalFile(path)))
    w.setWindowTitle("agentdeck")
    w.resize(1300, 850)
    w.show()
    app.exec()

