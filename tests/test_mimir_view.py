from __future__ import annotations

from aether.core.bus import SignalBus
from aether.ui.views.mimir import MimirView, _get_mimir_url


def test_mimir_url_resolution() -> None:
    url = _get_mimir_url()
    assert "http://127.0.0.1:" in url


def test_mimir_view_instantiation(qapp, theme) -> None:
    bus = SignalBus()
    view = MimirView(theme, bus)
    assert view is not None
    if hasattr(view, "_web") and view._web is not None:
        assert view._web.url().isValid()
