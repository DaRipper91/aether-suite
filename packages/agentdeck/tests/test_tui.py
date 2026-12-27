from textual.widgets import DataTable, Input, Markdown, OptionList, TextArea

from agentdeck import deck, plan, sync
from agentdeck.tui.app import (
    AgentDeckApp,
    ConfirmPlan,
    ConflictScreen,
    DoctorScreen,
    EditScreen,
    ScopePicker,
    TagPrompt,
)


async def started(pilot):
    await pilot.app.workers.wait_for_complete()
    await pilot.pause()
    return pilot.app.query_one("#table", DataTable)


def names(app):
    return [i.name for i in app.shown]


async def test_loads_and_searches(home):
    app = AgentDeckApp()
    async with app.run_test(size=(160, 50)) as pilot:
        table = await started(pilot)
        assert table.row_count == len(deck.load())
        await pilot.press("slash", *"azure", "enter")
        assert set(names(app)) == {"azure-pricing", "azure-deploy", "azure-cost"}
        assert app.focused is table
        await pilot.press("escape")
        assert app.query_one("#search", Input).value == ""


async def test_sidebar_filters(home):
    app = AgentDeckApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await started(pilot)
        nav = app.query_one("#nav", OptionList)
        mcp = next(i for i in range(nav.option_count) if nav.get_option_at_index(i).id == "kind:mcp")
        nav.highlighted = mcp
        await pilot.pause()
        assert app.shown and all(str(i.kind) == "mcp" for i in app.shown)


async def test_preview_shows_body(home):
    app = AgentDeckApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await started(pilot)
        await pilot.press("slash", *"installer", "enter")
        await pilot.pause()
        md = app.query_one("#body", Markdown)
        assert "curl" in md.source


async def test_bulk_disable_confirm_and_undo(home):
    app = AgentDeckApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await started(pilot)
        await pilot.press("slash", *"tag:azure", "enter", "a")
        assert len(app.selected) == 3
        await pilot.press("d")
        assert isinstance(app.screen, ConfirmPlan)
        await pilot.press("n")  # cancel: nothing moves
        assert (home / ".claude/skills/azure-cost").exists()
        await pilot.press("d", "y")
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert not (home / ".claude/skills/azure-cost").exists()
        assert not app.selected
        await pilot.press("u", "y")
        await app.workers.wait_for_complete()
        assert (home / ".claude/skills/azure-cost").exists()
        assert plan.history() == []


async def test_tag_and_favorite(home):
    app = AgentDeckApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await started(pilot)
        await pilot.press("slash", *"reviewer kind:agent", "enter", "t")
        assert isinstance(app.screen, TagPrompt)
        await pilot.press(*"daily", "enter", "y")
        await pilot.press("f", "y")
        await app.workers.wait_for_complete()
        item = deck.resolve(deck.load(), ["reviewer"])[0]
        assert "daily" in item.extra["tags"] and item.extra["favorite"]


async def test_doctor_jumps_to_item(home):
    app = AgentDeckApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await started(pilot)
        await pilot.press("D")
        assert isinstance(app.screen, DoctorScreen)
        await app.workers.wait_for_complete()
        await pilot.pause()
        findings = app.screen.findings
        # The findings table rows are the non-info findings, in order; some rows (the
        # config.toml environment check) carry no item and jump() dismisses None for them,
        # so walk to the first jumpable row and press Enter there.
        display = [n for n, f in enumerate(findings) if f.level != "info"]
        target = next(n for n in display if findings[n].item is not None)
        row = display.index(target)
        await pilot.press(*(["down"] * row))
        await pilot.press("enter")
        await pilot.pause()
        assert not isinstance(app.screen, DoctorScreen)
        assert app._current().id == findings[target].item.id


async def test_theme_is_remembered(home):
    app = AgentDeckApp()
    async with app.run_test() as pilot:
        await started(pilot)
        await pilot.press("f7")
        assert app.theme == "deep-space"
    assert deck.prefs()["theme"] == "deep-space"
    app = AgentDeckApp()
    async with app.run_test() as pilot:
        await started(pilot)
        assert app.theme == "deep-space"


async def test_main_shortcuts_are_off_under_other_screens(home):
    app = AgentDeckApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await started(pilot)
        await pilot.press("slash", *"reviewer kind:agent", "enter", "D")
        await app.workers.wait_for_complete()
        await pilot.press("d", "x")  # would disable/delete in the main view
        assert isinstance(app.screen, DoctorScreen)
        await pilot.press("escape", "d")
        assert isinstance(app.screen, ConfirmPlan)
        await pilot.press("d")  # no stacked second dialog
        assert len(app.screen_stack) == 2
        await pilot.press("n")
    assert (home / ".claude/agents/reviewer.md").exists()


async def test_copy_sync_and_resolve_conflict(home):
    app_dir = home / "Projects/app"
    src = home / ".claude/skills/azure-pricing/SKILL.md"
    dst = app_dir / ".claude/skills/azure-pricing/SKILL.md"
    app = AgentDeckApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await started(pilot)
        await pilot.press("slash", *"azure-pricing scope:global", "enter", "c")
        assert isinstance(app.screen, ScopePicker)
        await pilot.press("tab", *str(app_dir), "enter")  # type the path
        assert isinstance(app.screen, ConfirmPlan)
        await pilot.press("y")
        await app.workers.wait_for_complete()
        assert dst.read_text() == src.read_text()

        src.write_text(src.read_text() + "v2\n")  # source changes → plain push
        await pilot.press("escape", "escape", "r")
        await app.workers.wait_for_complete()
        await pilot.press("slash", *"sync:attention", "enter")
        assert names(app) == ["azure-pricing"]
        await pilot.press("s", "y")
        await app.workers.wait_for_complete()
        assert "v2" in dst.read_text()

        src.write_text("mine\n")  # both change → conflict screen
        dst.write_text("theirs\n")
        await pilot.press("r")
        await app.workers.wait_for_complete()
        await pilot.press("s")
        assert isinstance(app.screen, ConflictScreen)
        await pilot.press("l", "y")  # pull the copy back over the source
        await app.workers.wait_for_complete()
        assert src.read_text() == "theirs\n"
        assert [s for _, _, s in sync.status(deck.load())] == ["ok"]


async def test_sync_on_untracked_item_warns(home):
    app = AgentDeckApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await started(pilot)
        await pilot.press("slash", *"reviewer", "enter", "s")
        assert len(app.screen_stack) == 1


async def test_help_screen_lists_keys_and_symbols(home):
    from agentdeck.tui.app import HelpScreen

    app = AgentDeckApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await started(pilot)
        await pilot.press("question_mark")
        assert isinstance(app.screen, HelpScreen)
        text = str(app.screen.query_one("Static").render())
        assert "Getting started" in text and "kind:skill" in text and "Copy creates a tracked copy" in text
        assert "Doctor finds" in text and "Rescan" in text and "Theme" in text and "tracked copy: in sync" in text
        await pilot.press("escape")
        assert not isinstance(app.screen, HelpScreen)


async def test_edit_opens_an_undoable_in_app_editor(home):
    app = AgentDeckApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await started(pilot)
        await pilot.press("slash", *"reviewer kind:agent", "enter", "o")
        assert isinstance(app.screen, EditScreen)
        editor = app.screen.query_one("#editor", TextArea)
        editor.text += "\nA saved edit.\n"
        await pilot.press("ctrl+s")
        assert isinstance(app.screen, ConfirmPlan)
        await pilot.press("n")


async def test_tag_and_favorite_show_a_review_plan(home):
    app = AgentDeckApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await started(pilot)
        await pilot.press("slash", *"reviewer kind:agent", "enter", "t", *"daily", "enter")
        assert isinstance(app.screen, ConfirmPlan)
        await pilot.press("n")
        await pilot.press("f")
        assert isinstance(app.screen, ConfirmPlan)
        await pilot.press("n")
