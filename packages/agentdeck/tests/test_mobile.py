"""Mobile compatibility and responsiveness tests for agentdeck."""

import os
from unittest.mock import patch

from textual.widgets import DataTable, Input, Tabs

from agentdeck import platform
from agentdeck.tui.app import (
    AgentDeckApp,
    ConfirmPlan,
    EditScreen,
    HelpScreen,
    MoreActionsModal,
    ScopePicker,
    TagPrompt,
)


def test_platform_detection():
    """Verify platform, mobile, and breakpoint helpers."""
    assert isinstance(platform.is_termux(), bool)
    assert isinstance(platform.is_android(), bool)
    assert isinstance(platform.is_pixel_terminal(), bool)

    with patch.dict(os.environ, {"AGENTDECK_MOBILE": "1"}):
        assert platform.is_mobile() is True

    with patch.dict(os.environ, {"AGENTDECK_MOBILE": "0"}):
        assert platform.is_mobile() is False

    # Breakpoints
    assert platform.is_narrow(79) is True
    assert platform.is_narrow(80) is False
    assert platform.is_compact(54) is True
    assert platform.is_compact(55) is False
    assert platform.is_tiny(44) is True
    assert platform.is_tiny(45) is False
    assert platform.is_short(17) is True
    assert platform.is_short(18) is False


def test_ascii_and_color_fallbacks():
    """Verify ASCII symbols and color mode overrides."""
    with patch.dict(os.environ, {"AGENTDECK_ASCII": "1"}):
        assert platform.is_ascii_mode() is True
        assert platform.get_symbol("disabled") == "x"
        assert platform.get_symbol("favorite") == "*"
        assert platform.get_symbol("warning") == "!"
        assert platform.get_symbol("sync_ok") == "ok"

    with patch.dict(os.environ, {"AGENTDECK_ASCII": "0"}):
        assert platform.is_ascii_mode() is False
        assert platform.get_symbol("disabled") == "✗"
        assert platform.get_symbol("favorite") == "★"
        assert platform.get_symbol("warning") == "⚠"
        assert platform.get_symbol("sync_ok") == "✓"

    with patch.dict(os.environ, {"AGENTDECK_COLOR_MODE": "mono"}):
        assert platform.get_color_mode() == "mono"

    with patch.dict(os.environ, {"NO_COLOR": "1"}, clear=False):
        # NO_COLOR forces mono if no AGENTDECK_COLOR_MODE override
        if "AGENTDECK_COLOR_MODE" in os.environ:
            del os.environ["AGENTDECK_COLOR_MODE"]
        assert platform.get_color_mode() == "mono"


def test_clipboard_and_url_helpers():
    """Verify safe execution of clipboard and url helpers."""
    # Universal clipboard
    copied = platform.copy_to_clipboard("test-clipboard-content")
    assert isinstance(copied, bool)

    clip = platform.get_clipboard()
    assert isinstance(clip, str)

    # Universal URL opener returns bool without crashing
    opened = platform.open_url("https://example.com")
    assert isinstance(opened, bool)

    # Prefix and temp dir
    assert platform.get_prefix().exists()
    assert platform.get_tmp_dir().exists()


async def test_app_at_mobile_portrait_40x20(home):
    """Test app launching in 40x20 mobile portrait mode."""
    app = AgentDeckApp()
    async with app.run_test(size=(40, 20)) as pilot:
        await pilot.app.workers.wait_for_complete()
        await pilot.pause()

        # Check responsive classes
        assert app.has_class("narrow")
        assert app.has_class("compact")
        assert app.has_class("view-items")

        # Mobile tabs bar is mounted
        tabs = app.query_one("#mobile-tabs", Tabs)
        assert tabs is not None

        # Table exists and is populated
        table = app.query_one("#table", DataTable)
        assert table.row_count > 0

        # Compact column fitting: kind (0 or 5), name has primary width
        cols = table.ordered_columns
        assert cols[3].width >= 15

        # Switch to filters view via keybinding '2'
        await pilot.press("2")
        assert app.has_class("view-nav")
        assert tabs.active == "tab-nav"

        # Switch to detail view via keybinding '3'
        await pilot.press("3")
        assert app.has_class("view-preview")
        assert tabs.active == "tab-preview"

        # Cycle view with 'v' back to items
        await pilot.press("v")
        assert app.has_class("view-items")
        assert tabs.active == "tab-items"

        # Toggle nav with 'b'
        await pilot.press("b")
        assert app.has_class("view-nav")
        await pilot.press("b")
        assert app.has_class("view-items")


async def test_app_at_keyboard_active_48x15(home):
    """Test app portrait with soft keyboard open (48x15)."""
    app = AgentDeckApp()
    async with app.run_test(size=(48, 15)) as pilot:
        await pilot.app.workers.wait_for_complete()
        await pilot.pause()

        assert app.has_class("narrow")
        assert app.has_class("short")
        assert app.has_class("compact")


async def test_dynamic_resize_transition(home):
    """Test dynamic transition from desktop (160x50) to mobile (45x20) and back."""
    app = AgentDeckApp()
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.app.workers.wait_for_complete()
        await pilot.pause()

        # Starts in desktop mode
        assert not app.has_class("narrow")
        assert not app.has_class("short")

        # Resize to mobile portrait
        await pilot.resize_terminal(45, 20)
        await pilot.pause()
        assert app.has_class("narrow")
        assert app.has_class("compact")

        # Resize back to desktop
        await pilot.resize_terminal(160, 50)
        await pilot.pause()
        assert not app.has_class("narrow")


async def test_mobile_theme_keybinding_and_copy(home):
    """Test T keybinding for theme cycle and y keybinding for copying item info."""
    app = AgentDeckApp()
    async with app.run_test(size=(50, 25)) as pilot:
        await pilot.app.workers.wait_for_complete()
        await pilot.pause()

        # 'T' (Shift+T) cycles theme as a mobile-friendly alternative to F7
        theme_before = app.theme
        await pilot.press("T")
        assert app.theme != theme_before

        # 'y' triggers copy_item action
        await pilot.press("y")
        # Should notify user without throwing
        await pilot.pause()


async def test_dialogs_fit_within_40_columns():
    """Ensure modal dialog classes and constraints accommodate 40 columns."""
    assert "width: 95%" in TagPrompt.DEFAULT_CSS or "width: 98%" in TagPrompt.DEFAULT_CSS
    assert "width: 95%" in HelpScreen.DEFAULT_CSS or "width: 98%" in HelpScreen.DEFAULT_CSS
    assert "width: 95%" in ScopePicker.DEFAULT_CSS or "width: 98%" in ScopePicker.DEFAULT_CSS
    assert "width: 90%" in ConfirmPlan.DEFAULT_CSS or "width: 98%" in ConfirmPlan.DEFAULT_CSS
    assert "width: 95%" in EditScreen.DEFAULT_CSS or "width: 98%" in EditScreen.DEFAULT_CSS


async def test_touch_action_bar_and_more_modal(home):
    """Test mobile touch action bar buttons and more modal."""
    app = AgentDeckApp()
    async with app.run_test(size=(48, 30)) as pilot:
        await pilot.app.workers.wait_for_complete()
        await pilot.pause()

        # Mobile actions bar is mounted
        assert app.query_one("#mobile-actions") is not None

        # Tap 'Sel' button
        assert len(app.selected) == 0
        await pilot.click("#action-sel")
        await pilot.pause()
        assert len(app.selected) == 1

        # Second tap selects next row as cursor advances. Textual ignores clicks while the
        # button's 0.2s pressed effect is still active, so wait it out like a real finger would.
        await pilot.pause(0.3)
        await pilot.click("#action-sel")
        await pilot.pause()
        assert len(app.selected) == 2

        # Tap 'More▾' button
        await pilot.click("#action-more")
        await pilot.pause()
        assert isinstance(app.screen, MoreActionsModal)
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, MoreActionsModal)


async def test_search_placeholder_responsive(home):
    """Test search placeholder adapting dynamically to screen size."""
    app = AgentDeckApp()
    async with app.run_test(size=(40, 20)) as pilot:
        await pilot.app.workers.wait_for_complete()
        await pilot.pause()

        search = app.query_one("#search", Input)
        assert search.placeholder == "/ search"

        await pilot.resize_terminal(120, 40)
        await pilot.pause()
        assert "filters:" in search.placeholder

        await pilot.resize_terminal(40, 15)
        await pilot.pause()
        assert search.placeholder == "/ search"

