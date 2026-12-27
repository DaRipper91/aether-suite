"""Mímir view — embeds Mímir's sovereign firewall & control deck.

The embed seam is one-way: Aether embeds Mímir via PySide6.QtWebEngineWidgets;
Mímir never imports Aether. When Mímir is not running or QWebEngineWidgets is unavailable,
the view displays an actionable fallback card with the command to start the service.
"""
from __future__ import annotations

import os
import socket

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QVBoxLayout, QWidget

from aether.core.bus import SignalBus
from aether.data.defaults import mimir_token
from aether.theme.tokens import Theme
from aether.ui.views.placeholder import PlaceholderCard

try:
    from PySide6.QtNetwork import QNetworkCookie
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
    from PySide6.QtWebEngineWidgets import QWebEngineView

    _HAS_WEBENGINE = True
except ImportError:
    _HAS_WEBENGINE = False


def _mimir_port() -> int:
    try:
        return int(os.environ.get("MIMIR_PORT", 8766))
    except ValueError:
        return 8766


def mimir_reachable(timeout: float = 0.3) -> bool:
    """True when something accepts connections on Mímir's loopback port."""
    try:
        socket.create_connection(("127.0.0.1", _mimir_port()), timeout).close()
    except OSError:
        return False
    return True


def _get_mimir_url() -> str:
    """The plain control-deck URL. The token is never part of it: see ``_authenticate``."""
    return f"http://127.0.0.1:{_mimir_port()}"


class MimirView(QWidget):
    """The web view is created only once Mímir answers, so a stopped service shows the card
    (not a browser error page) and a missing or failing WebEngine never takes the app down at
    startup. The card re-probes on Retry and whenever this tab is shown."""

    def __init__(self, theme: Theme, bus: SignalBus) -> None:
        super().__init__()
        self._theme = theme
        self._bus = bus
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._web: QWebEngineView | None = None
        self._profile = None

        self._card = PlaceholderCard("ᛗ", "", "", action="Retry", parent=self)
        self._card.action_triggered.connect(self.reload)
        self._message = self._card.body
        self._retry = self._card.action
        self._layout.addWidget(self._card)

        bus.view_changed.connect(lambda v: self.reload() if v == "mimir" and self._web is None else None)
        self.reload()

    def card_visible(self) -> bool:
        return self._card.isVisibleTo(self)

    def _show_card(self, title: str, body: str, command: str) -> None:
        self._card.set_text(title, body, command)
        self._card.show()
        if self._web is not None:
            self._web.hide()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        """Delete the page before its profile; Qt warns (and can misbehave) in the other order.

        Both go through deleteLater, which runs in queue order, so the page is gone first."""
        if self._web is not None and self._profile is not None:
            page = self._web.page()
            if page is not None:
                page.deleteLater()
            self._profile.deleteLater()
            self._profile = None
            self._web.hide()
            self._web.deleteLater()
            self._web = None
        super().closeEvent(event)

    def _authenticate(self) -> None:
        """Hand Mímir its token as the cookie its own login redirect would set.

        Mímir reads ``mimir_token`` from a cookie, so the token never has to appear in a URL
        (history, logs, window titles)."""
        token = mimir_token()
        if not token or self._web is None:
            return
        cookie = QNetworkCookie(b"mimir_token", token.encode())
        cookie.setDomain("127.0.0.1")
        cookie.setPath("/")
        cookie.setHttpOnly(True)
        self._profile.cookieStore().setCookie(cookie, QUrl(_get_mimir_url()))

    def reload(self) -> None:
        """Probe Mímir; show its control deck if it answers, else the fallback card."""
        if not _HAS_WEBENGINE:
            self._show_card(
                "Mímir — QtWebEngine is not available here.",
                f"Open Mímir's firewall and control deck in your browser at http://127.0.0.1:{_mimir_port()}, "
                "or open it with:",
                "python -m mimir open",
            )
            self._retry.hide()
            return
        if not mimir_reachable():
            self._show_not_running()
            return
        if self._web is None:
            # An off-the-record profile: the login cookie lives in memory and is never written
            # to disk. The profile must outlive its page, so the view owns both.
            self._profile = QWebEngineProfile(self)
            self._web = QWebEngineView(self)
            self._web.setPage(QWebEnginePage(self._profile, self._web))
            # Dark until the first paint, so a load never flashes white inside a glass pane.
            self._web.page().setBackgroundColor(self._theme.qcolor("bg_primary"))
            # The probe can pass and the load still fail (Mímir stopping mid-load): show the card
            # then too, never Chromium's error page.
            self._web.loadFinished.connect(self._on_load_finished)
            self._layout.addWidget(self._web)
        self._authenticate()
        self._web.setUrl(QUrl(_get_mimir_url()))
        self._card.hide()
        self._web.show()

    def _show_not_running(self) -> None:
        self._show_card(
            "Mímir isn't running.",
            f"Mímir is not running on 127.0.0.1:{_mimir_port()}, so its firewall and control deck "
            "can't show here. Start it, then press Retry.",
            "cd packages/mimir && uv run --no-sync python -m mimir serve",
        )

    def _on_load_finished(self, ok: bool) -> None:
        if not ok:
            self._show_not_running()
