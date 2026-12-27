"""Acceptance tests for docs/mobile-tui.md: 40x20, 60x30 and 120x40 layouts, taps, single keys, scrolling, resizing."""

from pathlib import Path

import pytest
from textual import events
from textual.containers import ScrollableContainer
from textual.widgets import DataTable, Footer, Input, OptionList, Tabs

from agentdeck import deck
from agentdeck.tui.app import (
    AgentDeckApp,
    ConfirmPlan,
    DoctorScreen,
    EditScreen,
    HelpScreen,
    HistoryScreen,
    MoreActionsModal,
    ScopePicker,
    TagPrompt,
)

SIZES = [(40, 20), (60, 30), (120, 40)]
VIEWS = ("items", "nav", "preview")


async def started(pilot):
    await pilot.app.workers.wait_for_complete()
    await pilot.pause()
    return pilot.app.query_one("#table", DataTable)


async def settle(pilot):
    # column fitting runs after the refresh that follows a resize
    await pilot.pause()
    await pilot.pause()


def assert_fits(app, width: int, height: int) -> None:
    """Nothing visible sticks out of the screen or scrolls sideways (Textual's Footer scrolls by design)."""
    for w in app.screen.walk_children(with_self=True):
        if not w.display or not w.region.width or any(isinstance(a, Footer) for a in w.ancestors_with_self):
            continue
        assert w.region.right <= width, f"{w} is off screen: {w.region}"
        if not any(isinstance(a, ScrollableContainer) for a in w.ancestors):  # scrolled content may sit below the fold
            assert w.region.bottom <= height, f"{w} is off screen: {w.region}"
        if isinstance(w, ScrollableContainer) and (width < 80 or w.id != "table"):  # desktop table always scrolled
            assert w.max_scroll_x == 0, f"{w} scrolls sideways by {w.max_scroll_x}"


async def tap_option(pilot, options: OptionList, option_id: str) -> None:
    """Tap the line an option is drawn on, scrolling it into view first like a finger would."""
    index = options.get_option_index(option_id)
    line = options._index_to_line[index]
    options.scroll_to(y=line, animate=False)
    await pilot.pause()
    top = options.content_region.y - options.region.y  # border
    await pilot.click(options, offset=(2, top + line - round(options.scroll_y)))
    await pilot.pause()


def visible_columns(table: DataTable) -> list[str]:
    return [str(c.label) for c in table.ordered_columns if c.width]


def view(app) -> str:
    return next(v for v in VIEWS if app.has_class(f"view-{v}"))


# ---------- layout matrix ----------
@pytest.mark.parametrize("size", SIZES)
async def test_layout_matrix(home, size):
    width, height = size
    narrow = width < 80
    app = AgentDeckApp()
    async with app.run_test(size=size) as pilot:
        table = await started(pilot)
        await settle(pilot)
        nav, pane = app.query_one("#nav"), app.query_one("#content-pane")
        assert app.has_class("narrow") is narrow
        assert app.query_one("#mobile-tabs").display is narrow and app.query_one("#mobile-actions").display is narrow
        header = app.query_one("Header")
        for w in (app.query_one("#mobile-tabs"), app.query_one("#mobile-actions")) if narrow else ():
            assert w.region.y >= header.region.bottom  # tab and action bars sit under the header, not over it
        if narrow:
            assert not nav.display and pane.display and not app.query_one("#preview").display
            assert table.region.width == width  # single column, full width
            expected = (["name"] if width < 45 else ["kind", "name"] if width < 55
                        else ["kind", "name", "scope", "description"])
            assert visible_columns(table) == [" ", " ", *expected]
        else:  # desktop: 30-col sidebar left of table + 40% preview, all 6 columns
            assert nav.display and nav.region.width == 30 and pane.region.x == 30
            assert app.query_one("#preview").display
            assert visible_columns(table) == [" ", " ", "kind", "name", "scope", "description"]
            assert [c.width for c in table.ordered_columns[:5]] == [1, 1, 7, 34, 28]
        for v in VIEWS if narrow else ("items",):
            app.action_switch_view(v)
            await settle(pilot)
            assert_fits(app, width, height)


async def test_60x30_views_and_placeholder(home):
    app = AgentDeckApp()
    async with app.run_test(size=(60, 30)) as pilot:
        await started(pilot)
        search = app.query_one("#search", Input)
        assert len(search.placeholder) < search.content_region.width
        await pilot.press("3")
        assert app.query_one("#preview").display and app.query_one("#preview").region.width == 60
        assert "path" in str(app.query_one("#meta").render())


@pytest.mark.parametrize("size", [(40, 20), (48, 15)])
@pytest.mark.parametrize("modal", ["tag", "scope", "confirm", "help", "edit", "more"])
async def test_dialogs_fit_on_a_phone(home, modal, size):
    width, height = size
    for n in range(12):  # enough projects that the scope list has to scroll
        (home / f"Projects/p{n:02}/.claude/agents/a.md").parent.mkdir(parents=True)
        (home / f"Projects/p{n:02}/.claude/agents/a.md").write_text("---\nname: a\ndescription: x\n---\n")
    app = AgentDeckApp()
    async with app.run_test(size=size) as pilot:
        await started(pilot)
        if modal == "confirm":
            await pilot.press("a")  # a plan touching every item: longer than the screen
        else:
            await pilot.press("slash", *"reviewer", "enter")
        screens = {
            "tag": (lambda: app.action_tag(), TagPrompt),
            "scope": (lambda: app.action_copy("copy"), ScopePicker),
            "confirm": (lambda: app.action_act("disable"), ConfirmPlan),
            "help": (app.action_help, HelpScreen),
            "edit": (app.action_open, EditScreen),
            "more": (app.action_show_more_actions, MoreActionsModal),
        }
        open_it, cls = screens[modal]
        open_it()
        await settle(pilot)
        assert isinstance(app.screen, cls)
        box = app.screen.children[0]
        assert box.region.right <= width and box.region.bottom <= height
        for w in box.walk_children():  # every part of the dialog, e.g. EditScreen's Save/Cancel, is on screen
            if w.display and not any(isinstance(a, ScrollableContainer) for a in w.ancestors):
                assert w.region.right <= width and w.region.bottom <= box.region.bottom, f"{w} clipped: {w.region}"


# ---------- touch / mouse ----------
async def test_tabs_switch_views_by_tap(home):
    app = AgentDeckApp()
    async with app.run_test(size=(40, 20)) as pilot:
        await started(pilot)
        tabs = app.query_one("#mobile-tabs", Tabs)
        await pilot.click("#tab-nav")
        await pilot.pause()
        assert view(app) == "nav" and app.focused is app.query_one("#nav") and tabs.active == "tab-nav"
        await pilot.click("#tab-preview")
        await pilot.pause()
        assert view(app) == "preview" and app.query_one("#preview").display
        await pilot.click("#tab-items")
        await pilot.pause()
        assert view(app) == "items" and app.focused is app.query_one("#table")


async def test_tapping_a_filter_applies_it_and_returns_to_items(home):
    app = AgentDeckApp()
    async with app.run_test(size=(60, 30)) as pilot:
        await started(pilot)
        await pilot.click("#tab-nav")
        await pilot.pause()
        await tap_option(pilot, app.query_one("#nav", OptionList), "kind:mcp")
        assert view(app) == "items" and app.shown and all(str(i.kind) == "mcp" for i in app.shown)


async def test_action_bar_buttons_are_tappable(home):
    app = AgentDeckApp()
    copied = []
    app.copy_to_clipboard = copied.append
    async with app.run_test(size=(40, 20)) as pilot:
        await started(pilot)
        await pilot.press("slash", *"reviewer", "enter")
        item = app._current()
        for button, screen in [("#action-tag", TagPrompt), ("#action-fav", ConfirmPlan), ("#action-edit", EditScreen),
                               ("#action-doc", DoctorScreen), ("#action-more", MoreActionsModal)]:
            await pilot.click(button)
            await pilot.pause()
            assert isinstance(app.screen, screen), button
            await pilot.press("escape")
            await pilot.pause()
            assert len(app.screen_stack) == 1
        await pilot.click("#action-copy")
        await app.workers.wait_for_complete()
        assert copied == [str(item.path)]
        await pilot.click("#action-sync")  # not a tracked copy: warns instead of opening anything
        assert len(app.screen_stack) == 1
        await pilot.click("#action-sel")
        assert item.id in app.selected


async def test_edit_dialog_buttons_work_without_ctrl_s(home):
    app = AgentDeckApp()
    async with app.run_test(size=(40, 20)) as pilot:
        await started(pilot)
        await pilot.press("slash", *"reviewer", "enter")
        path = Path(app._current().path)
        await pilot.click("#action-edit")
        await pilot.pause()
        app.screen.query_one("#editor").insert("extra line\n")
        await pilot.click("#btn-save")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmPlan)
        await pilot.press("y")
        await app.workers.wait_for_complete()
        assert "extra line" in path.read_text()
        await pilot.click("#action-edit")
        await pilot.pause()
        await pilot.click("#btn-cancel")
        await pilot.pause()
        assert len(app.screen_stack) == 1


@pytest.mark.parametrize("choice,expect", [("disable", ConfirmPlan), ("enable", None), ("delete", ConfirmPlan),
                                           ("copy", ScopePicker), ("move", ScopePicker), ("undo", None),
                                           ("doctor", DoctorScreen), ("history", HistoryScreen), ("reload", None),
                                           ("select_all", None), ("cycle_theme", None), ("help", HelpScreen),
                                           ("quit", "quit")])
async def test_every_more_menu_entry_is_tappable(home, choice, expect):
    app = AgentDeckApp()
    async with app.run_test(size=(40, 20)) as pilot:
        await started(pilot)
        theme = app.theme
        await pilot.click("#action-more")
        await pilot.pause()
        await tap_option(pilot, app.screen.query_one(OptionList), choice)
        if expect == "quit":
            assert not app.is_running
            return
        assert not isinstance(app.screen, MoreActionsModal)
        if expect:
            assert isinstance(app.screen, expect)
        elif choice == "select_all":
            assert app.selected == {i.id for i in app.shown}
        elif choice == "cycle_theme":
            assert app.theme != theme


# ---------- single keys ----------
def test_mobile_keys_are_single_keys():
    keys = {b.key: b.action for b in AgentDeckApp.BINDINGS}
    for key in ("v", "b", "1", "2", "3", "y", "T", "escape", "question_mark", "q", "slash", "space"):
        assert key in keys and "+" not in key


async def test_every_view_and_mobile_action_by_single_key(home):
    app = AgentDeckApp()
    copied = []
    app.copy_to_clipboard = copied.append
    async with app.run_test(size=(40, 20)) as pilot:
        await started(pilot)
        for key, expected in [("2", "nav"), ("3", "preview"), ("1", "items"), ("v", "nav"), ("v", "preview"),
                              ("v", "items"), ("b", "nav"), ("b", "items"), ("2", "nav"), ("escape", "items")]:
            await pilot.press(key)
            assert view(app) == expected, key
        await pilot.press("3", "slash")  # search from another view jumps back to Items
        assert view(app) == "items" and app.focused is app.query_one("#search")
        await pilot.press(*"reviewer", "enter")
        await pilot.press("y")
        await app.workers.wait_for_complete()
        assert copied == [str(app._current().path)]
        theme = app.theme
        await pilot.press("T")
        assert app.theme != theme
        for key, screen in [("t", TagPrompt), ("c", ScopePicker), ("m", ScopePicker), ("d", ConfirmPlan),
                            ("x", ConfirmPlan), ("o", EditScreen), ("question_mark", HelpScreen),
                            ("D", DoctorScreen), ("H", HistoryScreen)]:
            await pilot.press(key)
            await pilot.pause()
            assert isinstance(app.screen, screen), key
            await pilot.press("escape")
            await pilot.pause()
        await pilot.press("space")
        assert app.selected
        await pilot.press("escape", "q")
    assert not app.is_running


async def test_desktop_keys_unchanged(home):
    app = AgentDeckApp()
    async with app.run_test(size=(120, 40)) as pilot:
        await started(pilot)
        theme = app.theme
        await pilot.press("f7")
        assert app.theme != theme
        await pilot.press("slash", *"azure", "enter", "a")
        assert len(app.selected) == 3
        await pilot.press("d")
        assert isinstance(app.screen, ConfirmPlan)
        await pilot.press("n")
        await pilot.press("1")  # view keys don't disturb the desktop layout
        assert app.query_one("#nav").display and app.query_one("#preview").display
        await pilot.press("q")
    assert not app.is_running


# ---------- scrolling ----------
async def wheel(pilot, widget, down: bool, times: int = 3) -> None:
    cls = events.MouseScrollDown if down else events.MouseScrollUp
    for _ in range(times):
        widget.post_message(cls(widget, 1, 1, 0, 1 if down else -1, 0, False, False, False))
    await pilot.pause()


@pytest.mark.parametrize("size", [(40, 20), (120, 40)])
async def test_scroll_events(home, size):
    for n in range(40):  # enough rows to scroll on any screen
        (home / f".claude/agents/filler-{n:02}.md").write_text(f"---\nname: filler-{n:02}\ndescription: x\n---\n")
    app = AgentDeckApp()
    async with app.run_test(size=size) as pilot:
        table = await started(pilot)
        assert table.max_scroll_y > 0
        await wheel(pilot, table, down=True)
        assert table.scroll_y > 0
        await wheel(pilot, table, down=False, times=20)
        assert table.scroll_y == 0
        await pilot.press("slash", *"installer", "enter")
        app.query_one("#body").update("\n\n".join(f"line {n}" for n in range(100)))
        await pilot.press("3")  # detail view on a phone; always visible on desktop
        await pilot.pause()
        preview = app.query_one("#preview")
        assert preview.max_scroll_y > 0
        await wheel(pilot, preview, down=True)
        assert preview.scroll_y > 0
        if size[0] < 80:
            await pilot.press("2")
            nav = app.query_one("#nav", OptionList)
            await pilot.pause()
            if nav.max_scroll_y:
                await wheel(pilot, nav, down=True)
                assert nav.scroll_y > 0


# ---------- resizing while running ----------
async def test_resize_while_running(home):
    app = AgentDeckApp()
    async with app.run_test(size=(120, 40)) as pilot:
        table = await started(pilot)
        await pilot.press("slash", *"azure", "enter", "a")
        rows, selected = table.row_count, set(app.selected)
        await pilot.press("2")  # remember a view chosen while wide
        for size in [(40, 20), (60, 30), (120, 40), (40, 20), (79, 30), (80, 30), (54, 15), (44, 20), (60, 30)]:
            await pilot.resize_terminal(*size)
            await settle(pilot)
            width, height = size
            narrow = width < 80
            assert app.has_class("narrow") is narrow and app.has_class("short") is (height < 18)
            assert table.row_count == rows and app.selected == selected
            app.action_switch_view("items")
            await settle(pilot)
            room = table.scrollable_content_region.width  # columns follow the table's width, not the terminal's
            assert len(visible_columns(table)) == (6 if room >= 55 else 4 if room >= 45 else 3)
            for v in VIEWS if narrow else ("items",):
                app.action_switch_view(v)
                await settle(pilot)
                assert_fits(app, width, height)
        assert app.is_running and deck.load()
