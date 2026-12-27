"""``aether-termux``: the dashboard as an Android screen, through the Termux:GUI plugin. Read only; no Qt.

It is the same seven sections as the window and ``aether dashboard``, drawn with the ``termuxgui`` bindings:
a scrolling column of cards, pull down (or press Refresh) to reload, and an automatic reload every minute.
The text of every card comes from :func:`aether.textdash.section_lines`, so a hostile commit message cannot
reach the screen as anything but printable text. Colours come from the palette table, not literals.

Nothing is imported from ``termuxgui`` until the command runs, so this module imports anywhere and the tests
can hand it a stand-in."""
from __future__ import annotations

import argparse
import contextlib
import sys
import threading
import time
from typing import Any

from aether import textdash
from aether.config.palettes import DEFAULT_PALETTE, get_palette

REFRESH_SECONDS = 60
TITLE_SP = 18
BODY_SP = 14
GAP_DP = 8
MATCH = "MATCH_PARENT"
WRAP = "WRAP_CONTENT"


def argb(hex_colour: str) -> int:
    """An Android colour: opaque ARGB as a signed 32-bit integer, which is what Termux:GUI expects."""
    value = 0xFF000000 | int(hex_colour.lstrip("#")[:6], 16)
    return value - (1 << 32) if value >= 1 << 31 else value


def colours(palette: str = DEFAULT_PALETTE) -> dict[str, int]:
    """Slot 6 is the window, slot 5 the panels, slot 0 titles, slot 1 text. Slot 2 is too faint to read on these."""
    slots = get_palette(palette)
    return {"window": argb(slots[6]), "panel": argb(slots[5]), "title": argb(slots[0]), "text": argb(slots[1])}


class Screen:
    """The activity and everything on it. ``tg`` is the ``termuxgui`` module (or a stand-in)."""

    def __init__(self, tg: Any, conn: Any, names: list[str], palette: str = DEFAULT_PALETTE) -> None:
        self.tg, self.conn, self.names = tg, conn, names
        self._busy = threading.Event()
        self._stop = threading.Event()
        paint = colours(palette)
        self.activity = tg.Activity(conn)
        self.activity.settheme(paint["window"], paint["panel"], paint["window"], paint["text"], paint["title"])

        self.pull = tg.SwipeRefreshLayout(self.activity)
        scroll = tg.NestedScrollView(self.activity, self.pull)
        column = tg.LinearLayout(self.activity, scroll)
        for view in (self.pull, scroll, column):
            view.setwidth(MATCH)
        column.setmargin(GAP_DP * 2)

        self.status = tg.TextView(self.activity, "Loading…", column)
        self.status.settextcolor(paint["text"])
        self.button = tg.Button(self.activity, "Refresh", column)
        self.cards: dict[str, Any] = {}
        table = textdash.sources()
        for name in names:
            title = tg.TextView(self.activity, table[name][0], column)
            title.settextsize(TITLE_SP)
            title.settextcolor(paint["title"])
            title.setmargin(GAP_DP * 2, "top")
            body = tg.TextView(self.activity, "…", column, selectabletext=True)
            body.settextsize(BODY_SP)
            body.settextcolor(paint["text"])
            body.setwidth(MATCH)
            self.cards[name] = body

    # reloading -------------------------------------------------------------------------------------------------

    def refresh(self) -> bool:
        """Start a reload in the background. False when one is already running, so taps cannot pile up."""
        if self._busy.is_set():
            return False
        self._busy.set()
        threading.Thread(target=self._load, name="aether-termux-refresh", daemon=True).start()
        return True

    def _load(self) -> None:
        try:
            for name, result in textdash.fetch(self.names).items():
                self.cards[name].settext("\n".join(textdash.section_lines(name, result)))
            self.status.settext(f"Updated {time.strftime('%H:%M:%S')}. Pull down to refresh.")
        except OSError:
            self._stop.set()  # the plugin went away mid-update; there is nothing left to draw on
        except Exception as exc:  # a failed reload is shown, not allowed to kill the screen
            with contextlib.suppress(OSError):
                self.status.settext(f"Refresh failed: {textdash.clean(exc)}")
        finally:
            with contextlib.suppress(OSError):
                self.pull.setrefreshing(False)
            self._busy.clear()

    def _tick(self) -> None:
        while not self._stop.wait(REFRESH_SECONDS):
            self.refresh()

    # events ------------------------------------------------------------------------------------------------------

    def handle(self, event: Any) -> bool:
        """One event. False once the screen is closing."""
        kind, Event = event.type, self.tg.Event
        sender = getattr(event, "id", None)
        if (kind == Event.refresh and sender == self.pull.id) or (kind == Event.click and sender == self.button.id):
            self.refresh()
        elif kind == Event.destroy and isinstance(event.value, dict) and event.value.get("finishing", True):
            return False
        return not self._stop.is_set()

    def run(self) -> None:
        self.refresh()
        threading.Thread(target=self._tick, name="aether-termux-tick", daemon=True).start()
        try:
            for event in self.conn.events():
                if not self.handle(event):
                    break
        finally:
            self._stop.set()


def main(argv: list[str]) -> int:
    names = list(textdash.RENDER)
    p = argparse.ArgumentParser(prog="aether-termux",
                                description="The dashboard as an Android screen. Changes nothing.")
    p.add_argument("section", nargs="*", help=f"any of: {', '.join(names)} (default: all)")
    p.add_argument("--palette", default=DEFAULT_PALETTE, help="a palette name from aether/config/palettes.py")
    a = p.parse_args(argv)
    if unknown := [s for s in a.section if s not in names]:
        p.error(f"unknown section: {', '.join(unknown)}")
    try:
        import termuxgui as tg
    except ImportError:
        print("The termuxgui Python package is missing. In Termux:\n  pkg install termux-gui-package\n"
              "  pip install termuxgui", file=sys.stderr)
        return 1
    try:
        conn = tg.Connection()
    except RuntimeError as exc:
        print(f"Could not reach Termux:GUI ({exc}). Install the Termux:GUI app and open it once.", file=sys.stderr)
        return 1
    with conn:
        try:
            Screen(tg, conn, a.section or names, a.palette).run()
        except KeyboardInterrupt:
            return 130
    return 0


def entry() -> None:
    raise SystemExit(main(sys.argv[1:]))
