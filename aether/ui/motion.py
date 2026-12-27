"""One shared animation clock for every ambient effect.

The aurora drift, the focused pane's breathing glow and the active pill's shimmer all read this
clock, so they stay in step and one setting (``appearance/animations``) stops them together.
The timer only runs while animations are on; ``stop()`` is called on shutdown so no timer
outlives the window.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QElapsedTimer, QObject, QTimer, Signal

from aether.config.settings import SettingsStore

# Durations from the design system's motion tokens, in seconds.
BREATHE = 3.2
SHIMMER = 2.8
AMBIENT = 26.0
FRAME_MS = 50  # 20 fps: enough for slow drifts, light enough on a software renderer


class Motion(QObject):
    tick = Signal()

    def __init__(self, settings: SettingsStore, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._settings = settings
        self._clock = QElapsedTimer()
        self._clock.start()
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self.tick)
        settings.changed.connect(self._on_changed)
        self._apply()

    @property
    def enabled(self) -> bool:
        return bool(self._settings.get("appearance", "animations"))

    def _on_changed(self, category: str, key: str, _value: object) -> None:
        if (category, key) == ("appearance", "animations"):
            self._apply()
            self.tick.emit()  # repaint once so a stopped scene settles in its rest pose

    def _apply(self) -> None:
        if self.enabled:
            self._timer.start()
        else:
            self._timer.stop()

    def stop(self) -> None:
        self._timer.stop()

    def seconds(self) -> float:
        """Time on the clock; frozen at 0 with animations off, so every effect rests."""
        return self._clock.elapsed() / 1000.0 if self.enabled else 0.0

    def breathe(self) -> float:
        """0..1, the focused glow's strength. Held at full when animations are off."""
        if not self.enabled:
            return 1.0
        return 0.5 - 0.5 * math.cos(2 * math.pi * self.seconds() / BREATHE)

    def shimmer(self) -> float:
        """0..1 sweep position for the active pill; -1 when animations are off (no sweep)."""
        if not self.enabled:
            return -1.0
        return (self.seconds() % SHIMMER) / SHIMMER

    def drift(self) -> float:
        """-1..1, the aurora's slow back-and-forth."""
        return math.sin(2 * math.pi * self.seconds() / AMBIENT)
