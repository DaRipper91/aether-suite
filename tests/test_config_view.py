"""The Config tab: it shows the loading order and the problems, and changes nothing without a confirm."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from aether.core.bus import SignalBus
from aether.theme.tokens import Theme
from aether.ui.views.config import ConfigView, effect_text, render_route


def w(path: Path, text: str = "x\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def home(tmp_path, monkeypatch) -> Path:
    h = tmp_path / "home"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    master = w(h / ".config" / "ai" / "master.md", "master")
    for p in (".claude/CLAUDE.md", "AGENTS.md", ".codex/AGENTS.md", ".config/opencode/AGENTS.md"):
        (h / p).parent.mkdir(parents=True, exist_ok=True)
        (h / p).symlink_to(master)
    cfg = {"pluginConfigs": {"cc-plugin-agents-md@builtin": {"options": {"instructionFiles":
                                                                           "claude-md-and-agents-md"}}}}
    w(h / ".claude" / "settings.json", json.dumps(cfg))
    return h


@pytest.fixture
def view(qapp, settings, home):
    bus = SignalBus()
    v = ConfigView(Theme(settings), bus, home)
    v.bus = bus
    v.toasts = []
    bus.show_toast.connect(lambda m, lvl="info": v.toasts.append((lvl, m)))
    yield v
    v.close()


def test_nothing_is_read_until_the_tab_is_opened(view) -> None:
    assert view._route.toPlainText() == "" and view._list.count() == 0
    view.bus.view_changed.emit("config")
    assert "master.md" not in view._route.toPlainText() or "claude-code started" in view._route.toPlainText()
    assert view._list.count() >= 1


def test_the_route_lists_each_file_with_its_status_and_why(view, home) -> None:
    view.refresh()
    text = view._route.toPlainText()
    assert "[doc]" in text and ".claude/CLAUDE.md" in text and "global instructions" in text


def test_a_crossed_out_step_is_shown_with_its_reason(view, home) -> None:
    (home / "CLAUDE.md").symlink_to(home / ".config" / "ai" / "master.md")
    view.refresh()
    text = view._route.toPlainText()
    assert "not loaded" in text and "same file as one already loaded" in text


def test_problems_list_the_double_load_first_with_one_button_per_fix(view) -> None:
    view.refresh()
    assert view._list.item(0).text().startswith("! ") and "master.md" in view._list.item(0).text()
    labels = [b.text() for b in view._fixes.findChildren(type(view._verify_btn))]
    assert any("Move ~/AGENTS.md to the Trash" in t for t in labels)
    assert any("CLAUDE.md files only" in t for t in labels)


def test_cancelling_the_confirmation_changes_nothing(view, home, monkeypatch) -> None:
    view.refresh()
    fix = next(x for x in view._findings[0].fixes if x.kind == "trash")
    monkeypatch.setattr(view, "_confirm", lambda f: False)
    assert view.apply_fix(fix) is False
    assert (home / "AGENTS.md").is_symlink()


def test_confirming_moves_the_link_to_the_trash_and_the_list_updates(view, home, monkeypatch) -> None:
    view.refresh()
    fix = next(x for x in view._findings[0].fixes if x.target == str(home / "AGENTS.md"))
    seen = {}
    monkeypatch.setattr(view, "_confirm", lambda f: seen.setdefault("detail", f.detail) is not None)
    assert view.apply_fix(fix) is True
    assert not (home / "AGENTS.md").exists() and "master file itself is not touched" in seen["detail"]
    assert any("Trash" in m for _lvl, m in view.toasts)
    assert not any(it.text().startswith("! ") and "master.md" in it.text() for it in
                   [view._list.item(i) for i in range(view._list.count())])


def test_a_missing_folder_is_reported_not_raised(view) -> None:
    view._folder.setText("/no/such/folder")
    view.refresh()
    assert "does not exist" in view._route.toPlainText() and view._list.count() == 0


def test_effect_text_states_both_the_gain_and_the_loss() -> None:
    from aether.agentcfg.doctor import Fix

    safe = effect_text(Fix("a", "a", "trash", "/x", "d", reduces=5, checked=7))
    assert "5 repeated" in safe and "No tool stops reading" in safe
    risky = effect_text(Fix("b", "b", "setting", "/y", "d", reduces=2, loses=["claude-code in ~/p"], checked=7))
    assert "stop reading the file at all" in risky and "claude-code in ~/p" in risky


def test_route_html_marks_status_without_hardcoded_colours(settings, home) -> None:
    from aether.agentcfg.resolver import resolve

    theme = Theme(settings)
    html = render_route(resolve("claude-code", home, home=home, env={}), theme.hex)
    assert theme.hex("accent_cyan") in html and "[doc]" in html
