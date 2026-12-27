"""Command palette: matching, file scan, and the Ctrl+P round trip through the real window."""
from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from aether.core.bus import SignalBus
from aether.theme.tokens import Theme
from aether.ui.main_window import VIEW_META, AetherMainWindow
from aether.ui.palette import Command, match, scan_files


def _cmds(*labels):
    return [Command(label, "", lambda: None) for label in labels]


def test_every_word_must_match_in_any_order() -> None:
    cmds = _cmds("Go to Deck", "Go to Dashboard", "Open Settings")
    assert [c.label for c in match(cmds, "go dec")] == ["Go to Deck"]
    assert [c.label for c in match(cmds, "deck go")] == ["Go to Deck"]
    assert match(cmds, "nothing here") == []


def test_prefix_matches_rank_first() -> None:
    cmds = _cmds("Tour: Workspace", "Open Workspace file")
    assert match(cmds, "open")[0].label == "Open Workspace file"
    assert {c.label for c in match(cmds, "workspace")} == {"Tour: Workspace", "Open Workspace file"}


def test_empty_query_lists_the_first_commands() -> None:
    cmds = _cmds(*[f"c{i}" for i in range(30)])
    assert len(match(cmds, "")) == 10


def test_scan_files_skips_noise_hidden_and_bounds_the_count(tmp_path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "junk.js").write_text("x")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("x")
    (tmp_path / ".secret").write_text("x")
    (tmp_path / "top.txt").write_text("x")
    found = scan_files(str(tmp_path))
    assert sorted(found) == ["src/a.py", "top.txt"]
    for i in range(50):
        (tmp_path / f"f{i}.txt").write_text("x")
    assert len(scan_files(str(tmp_path), limit=10)) == 10
    assert scan_files(str(tmp_path / "missing")) == []


@pytest.fixture
def window(qapp, tmp_path, settings):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "guide.md").write_text("hello")
    settings.set("general", "workspace_root", str(tmp_path))
    settings.set("general", "tour_seen", True)
    w = AetherMainWindow(settings, Theme(settings), SignalBus())
    w.resize(1280, 800)
    w.show()
    qapp.processEvents()
    yield w
    w.shutdown()


def test_ctrl_p_opens_and_closes_and_lists_every_view(window, qapp) -> None:
    palette = window._palette
    palette.open_palette()
    assert palette.is_open()
    labels = [c.label for c in window._commands()]
    for _vid, (_rune, name, _tip) in VIEW_META.items():
        assert f"Go to {name}" in labels
    assert "Open Settings" in labels and "Start the guided tour" in labels
    assert any(label.startswith("Tour: ") for label in labels)
    QTest.keyClick(palette._edit, Qt.Key.Key_Escape)
    assert not palette.is_open()


def test_typing_and_enter_switches_view(window, qapp) -> None:
    palette = window._palette
    palette.open_palette()
    QTest.keyClicks(palette._edit, "go deck")
    assert palette.results == ["Go to Deck"]
    QTest.keyClick(palette._edit, Qt.Key.Key_Return)
    qapp.processEvents()
    assert window._stack.currentIndex() == 2
    assert not palette.is_open()


def test_file_names_open_in_the_workspace(window, qapp, tmp_path) -> None:
    opened: list[str] = []
    window._bus.open_file_in_editor.connect(opened.append)
    palette = window._palette
    palette.open_palette()
    QTest.keyClicks(palette._edit, "guide.md")
    assert palette.results[0].startswith("Open file:") and "guide.md" in palette.results[0]
    QTest.keyClick(palette._edit, Qt.Key.Key_Return)
    qapp.processEvents()
    assert opened and opened[-1].endswith("docs/guide.md")
    assert window._stack.currentIndex() == 4  # the Workspace view


def test_files_are_not_offered_for_a_single_letter(window, qapp) -> None:
    palette = window._palette
    palette.open_palette()
    QTest.keyClicks(palette._edit, "g")
    assert not any(r.startswith("Open file:") for r in palette.results)


def test_palette_is_blocked_while_the_tour_is_open(window, qapp) -> None:
    window.start_tour()
    window._toggle_palette()
    assert not window._palette.is_open()
    window._tour.close_tour(False)
