"""The opening animation."""
from __future__ import annotations

from PySide6.QtCore import Qt

from aether.core.bus import SignalBus
from aether.ui.entrance import STAGGER_MS, spring
from aether.ui.main_window import AetherMainWindow


def test_the_spring_overshoots_and_settles() -> None:
    curve = spring()
    assert curve.valueForProgress(0) == 0 and abs(curve.valueForProgress(1) - 1) < 1e-3
    assert max(curve.valueForProgress(i / 50) for i in range(51)) > 1.05


def test_the_window_opens_rail_first_and_bar_last_then_tidies_up(qapp, theme, settings) -> None:
    window = AetherMainWindow(settings, theme, SignalBus())
    try:
        window.resize(1100, 700)
        window.show()
        qapp.processEvents()
        entrance = window.entrance
        assert entrance is not None and not entrance.done
        assert entrance.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        kinds = [k for k, _ in entrance.pieces()]
        delays = [d for _, d in entrance.pieces()]
        assert kinds[0] == "rail" and kinds[-1] == "bar" and "window" in kinds
        assert delays == sorted(delays) and delays[1] == STAGGER_MS
        for ms in (0, 100, 400):
            entrance._step(ms)
            assert not entrance.grab().isNull()
        window.resize(1000, 640)
        qapp.processEvents()
        assert entrance.size() == window.centralWidget().size()
        entrance.finish()
        assert entrance.done and not entrance.isVisible()
        window.hide()
        window.show()
        qapp.processEvents()
        assert window.entrance is entrance          # not replayed
    finally:
        window.shutdown()


def test_no_entrance_with_animations_off(qapp, theme, settings) -> None:
    settings.set("appearance", "animations", False)
    window = AetherMainWindow(settings, theme, SignalBus())
    try:
        window.show()
        qapp.processEvents()
        assert window.entrance is None
    finally:
        settings.set("appearance", "animations", True)
        window.shutdown()
