"""The Map view: sizes, layout, safe previews, and a terminal that never types over your work."""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest

from aether.core.bus import SignalBus
from aether.mapview.preview import preview
from aether.mapview.scan import scan
from aether.mapview.treemap import squarify
from aether.ui.views.map import MapView


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "src" / "big.py").write_text("x = 1\n" * 500)
    (root / "node_modules").mkdir()
    (root / "node_modules" / "dep.js").write_text("y" * 1000)
    (root / "notes.md").write_text("hello\n")
    (root / ".env").write_text("A=1\n")
    (root / "gone").symlink_to(root / "nothing")
    (root / "loop").symlink_to(root)
    return root


def by_name(node):
    return {c.name: c for c in node.children}


def test_scan_sums_sizes_marks_states_and_follows_no_links(tree) -> None:
    top = scan(str(tree))
    kids = by_name(top)
    assert kids["src"].size == 3000 and top.size == 3000 + 6 + 4
    assert kids["node_modules"].note == "not scanned" and not kids["node_modules"].children
    assert kids["gone"].note == "broken link"
    assert kids["loop"].kind == "link" and not kids["loop"].children
    assert kids[".env"].note == "secret"
    assert [c.name for c in top.children][0] == "src"


def test_scan_stops_at_its_budget_and_says_so(tree) -> None:
    assert scan(str(tree), max_entries=2).note == "partial"
    assert scan(str(tree), cancelled=lambda: True).note == "partial"


def test_squarify_fills_the_rectangle_in_proportion() -> None:
    rects = squarify([6, 6, 4, 3, 2, 2, 1], (0, 0, 600, 400))
    areas = [w * h for _x, _y, w, h in rects]
    assert sum(areas) == pytest.approx(240_000)
    assert areas[0] == pytest.approx(240_000 * 6 / 24)
    for x, y, w, h in rects:
        assert x >= -1e-6 and y >= -1e-6 and x + w <= 600 + 1e-6 and y + h <= 400 + 1e-6
    assert squarify([], (0, 0, 10, 10)) == []


def test_preview_never_shows_secrets(tree, tmp_path) -> None:
    assert preview(str(tree / "notes.md")) == ("hello", "")
    assert preview(str(tree / ".env"))[0] == ""
    (tree / "innocent.txt").symlink_to(tree / ".env")
    assert preview(str(tree / "innocent.txt"))[0] == ""
    (tree / "cfg.txt").write_text("token = " + "a" * 30 + "\n")
    assert preview(str(tree / "cfg.txt"))[0] == ""
    os.mkfifo(tree / "pipe")
    assert preview(str(tree / "pipe"))[0] == ""


def _dispose(qapp, widget) -> None:
    """Close and delete now; a view left to interpreter exit is torn down in no particular order."""
    widget.close()
    widget.deleteLater()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture
def view(qapp, qtbot, settings, theme, tree, monkeypatch):
    monkeypatch.setenv("SHELL", "/bin/sh")   # a user's shell start-up runs programs, so it is not idle at once
    v = MapView(settings, theme, SignalBus(), root=str(tree))
    v.resize(1100, 700)
    v.show()
    qtbot.waitUntil(lambda: v.current() is not None, timeout=5000)
    yield v
    _dispose(qapp, v)


def test_zoom_in_and_out_and_inspect(view, tree) -> None:
    src = by_name(view.current())["src"]
    view.open_folder(src)
    assert view.current().path == str(tree / "src")
    view.go_up()
    assert view.current().path == str(tree)
    view._map.setFocus()
    QTest.keyClick(view._map, Qt.Key.Key_Right)
    QTest.keyClick(view._map, Qt.Key.Key_Return)
    assert view.current().path == str(tree / "src")
    QTest.keyClick(view._map, Qt.Key.Key_Backspace)
    assert view.current().path == str(tree)
    view._inspect(by_name(view.current())["notes.md"])
    assert "hello" in view._inspector.toPlainText()


def test_terminal_follows_only_when_idle_with_an_empty_line(view, qtbot, tree, monkeypatch) -> None:
    term = view._terminal
    sent: list[str] = []
    qtbot.waitUntil(lambda: term.worker.pid is not None, timeout=5000)
    qtbot.waitUntil(term.idle, timeout=10000)
    monkeypatch.setattr(term.worker, "write", sent.append)
    assert view.follow(str(tree / "src"))
    assert sent == [f" cd {tree / 'src'}\n"]
    QTest.keyClick(term, Qt.Key.Key_L)
    assert not term.idle() and not view.follow(str(tree))
    QTest.keyClick(term, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert term.idle()
    QTest.keyClick(term, Qt.Key.Key_Return)
    assert not term.idle()                    # just entered: the program may not be running yet
    qtbot.waitUntil(term.idle, timeout=5000)
    assert not view.follow(str(tree) + "\nrm -rf x")
    view._follow.setChecked(False)
    assert not view.follow(str(tree))


def test_terminal_busy_with_a_program_is_left_alone(view, qtbot, tree) -> None:
    term = view._terminal
    qtbot.waitUntil(term.idle, timeout=10000)
    term.worker.write("sleep 30\n")
    children = Path(f"/proc/{term.worker.pid}/task/{term.worker.pid}/children")
    qtbot.waitUntil(lambda: any(Path(f"/proc/{c}/comm").read_text() == "sleep\n"
                                for c in children.read_text().split()), timeout=10000)
    assert not view.follow(str(tree))


def test_nothing_starts_until_the_map_is_shown(qapp, settings, theme) -> None:
    v = MapView(settings, theme, SignalBus())
    assert v._terminal is None and v.current() is None
    _dispose(qapp, v)


def test_where_used_lists_references_and_is_off_by_default(qapp, qtbot, settings, theme, tree, tmp_path) -> None:
    from aether.refs.index import RefIndex

    (tree / "readme.txt").write_text("see ~/notes.md\n")   # the index reads ~ as its own root
    (tree / "shortcut").symlink_to(tree / "notes.md")
    db = tmp_path / "refs.sqlite3"
    v = MapView(settings, theme, SignalBus(), root=str(tree), refs_db=db)
    v.show()
    qtbot.waitUntil(lambda: v.current() is not None, timeout=5000)
    notes = by_name(v.current())["notes.md"]
    assert not v._where.isChecked()
    v._where.setChecked(True)
    v._inspect(notes)
    qtbot.waitUntil(lambda: "No reference index" in v._inspector.toPlainText(), timeout=5000)
    assert not db.exists()                      # looking something up must not create one
    index = RefIndex(db, tree)
    index.build(use_rg=False)
    index.close()
    v._inspect(notes)
    qtbot.waitUntil(lambda: "readme.txt:1" in v._inspector.toPlainText(), timeout=5000)
    assert "shortcut" in v._inspector.toPlainText()
    v._where.setChecked(False)
    assert "Where used" not in v._inspector.toPlainText()
    _dispose(qapp, v)


def test_associated_folders_counts_both_directions(tmp_path) -> None:
    from aether.mapview.whereused import associated
    from aether.refs.index import RefIndex

    here, other = tmp_path / "here", tmp_path / "other"
    for folder in (here, other):
        (folder / ".git").mkdir(parents=True)
    (here / "a.txt").write_text("see ~/other/b.txt and ~/here/a.txt\n")
    (other / "b.txt").write_text("b\n")
    (other / "link").symlink_to(here / "a.txt")
    db = tmp_path / "refs.sqlite3"
    assert associated(str(here), db)[1].startswith("No reference index")
    index = RefIndex(db, tmp_path)
    index.build(use_rg=False)
    index.close()
    rows, reason = associated(str(here), db)
    assert rows == [(str(other), 1, 1, ["path", "symlink"])] and reason == ""


def test_git_overlay_marks_changes_without_touching_the_repo(tmp_path) -> None:
    import subprocess

    from aether.mapview.overlay import git_changes

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                       check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("1\n")
    (tmp_path / "keep.txt").write_text("k\n")
    git("add", "-A")
    git("commit", "-qm", "x")
    (tmp_path / "src" / "a.py").write_text("2\n")
    (tmp_path / "fresh.txt").write_text("f\n")
    before = (tmp_path / ".git" / "index").read_bytes()
    found = git_changes(str(tmp_path))
    assert found[str(tmp_path / "src")] == "changed" == found[str(tmp_path / "src" / "a.py")]
    assert found[str(tmp_path / "fresh.txt")] == "new"
    assert str(tmp_path / "keep.txt") not in found
    assert (tmp_path / ".git" / "index").read_bytes() == before
    assert git_changes("/proc") == {}


def test_age_overlay_and_choosing_another_folder(view, qtbot, tree) -> None:
    os.utime(tree / "notes.md", (0, 1_000_000))
    view.rescan()
    qtbot.waitUntil(lambda: by_name(view.current())["notes.md"].mtime == 1_000_000, timeout=5000)
    view._overlay.setCurrentIndex(2)
    assert view._map.mark(by_name(view.current())["notes.md"]).startswith("untouched")
    assert view._map.mark(by_name(view.current())["src"]) == ""
    view.set_root(str(tree / "src"))
    qtbot.waitUntil(lambda: view.current() is not None and view.current().path == str(tree / "src"), timeout=5000)


def test_diagram_walks_out_to_the_depth_and_survives_loops(qapp, qtbot, settings, theme, tmp_path) -> None:
    from aether.mapview.graph import walk
    from aether.refs.index import RefIndex

    root = tmp_path / "r"
    root.mkdir()
    (root / "master.md").write_text("m, see ~/two.md\n")
    (root / "one.md").symlink_to(root / "master.md")
    (root / "two.md").write_text("read ~/one.md\n")        # two -> one -> master -> two: a loop
    db = tmp_path / "refs.sqlite3"
    index = RefIndex(db, root)
    index.build(use_rg=False)
    index.close()
    master = str(root / "master.md")
    assert [len(x) for x in walk(master, 1, db).levels] == [1, 1]
    deep = walk(master, 4, db)
    assert deep.levels == [[master], [str(root / "one.md")], [str(root / "two.md")]]
    assert (master, str(root / "two.md"), "path") in deep.edges

    v = MapView(settings, theme, SignalBus(), root=str(root), refs_db=db)
    v.resize(1100, 700)
    v.show()
    qtbot.waitUntil(lambda: v.current() is not None, timeout=5000)
    v._inspect(by_name(v.current())["master.md"])
    v._as_diagram.setChecked(True)
    qtbot.waitUntil(lambda: len(v._diagram.boxes()) == 3, timeout=5000)
    v._diagram.select(str(root / "two.md"))
    assert "read" in v._inspector.toPlainText()
    v._depth.setValue(1)
    qtbot.waitUntil(lambda: len(v._diagram.boxes()) == 2, timeout=5000)
    _dispose(qapp, v)


def test_the_toolbar_fits_a_modest_window(view) -> None:
    assert view.minimumSizeHint().width() <= 960      # a 1280 window less the navigation rail


def test_chain_reads_the_files_and_flags_drift(tmp_path) -> None:
    from aether.mapview.chain import build

    ai = tmp_path / ".config" / "ai"
    for folder in ("src/devices", "bin", "state"):
        (ai / folder).mkdir(parents=True)
    (ai / ".device").write_text("box\n")
    (ai / "devices.toml").write_text('[device.box]\noverlay = "src/devices/box.md"\n')
    (ai / "src/core.md").write_text("core\n")
    (ai / "src/claude.md").write_text("claude\n")
    (ai / "src/devices/box.md").write_text("verified: today\nbox\n")
    (ai / "bin/ai-rules").write_text("#!/bin/sh\n")
    body = b"core\n\n---\n\nclaude\n\n---\n\nbox\n"
    (ai / "master.md").write_bytes(b"<!-- stamp -->\n" + body)
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/CLAUDE.md").symlink_to(ai / "master.md")
    project = tmp_path / "Projects" / "p"
    project.mkdir(parents=True)
    (project / "AGENTS.md").write_text("a\n")
    (project / "CLAUDE.md").symlink_to("AGENTS.md")

    chain = build(tmp_path)
    master, link = str(ai / "master.md"), str(tmp_path / ".claude/CLAUDE.md")
    assert not chain.graph.bad
    assert (master, link, "symlink") in chain.graph.edges
    assert chain.graph.levels[0] == [link] and len(chain.graph.levels) == 4
    assert any("one file (1): p" in line for line in chain.summary)

    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex/AGENTS.md").symlink_to(ai / "master.md")          # Codex should read agents.md
    assert build(tmp_path).graph.bad == {str(tmp_path / ".codex/AGENTS.md")}
    (tmp_path / ".codex/AGENTS.md").unlink()

    (ai / "src/core.md").write_text("core, changed\n")
    assert build(tmp_path).graph.bad == {master}
    (ai / "state/installed.json").write_text('{"outputs": {"master.md": {"sha256": "0"}}}')
    assert "edited after it was installed" in build(tmp_path).facts[master]


def test_chain_toggle_swaps_with_the_diagram(view, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))       # an empty machine
    view._chain_on.setChecked(True)
    assert view._chart_stack.currentWidget() is view._diagram
    assert "No instruction files" in view._status.text()
    view._render()                                  # a scan finishing late
    assert "Instruction chain" in view._inspector.toPlainText()
    view._as_diagram.setChecked(True)
    assert not view._chain_on.isChecked()
    view._as_diagram.setChecked(False)
    assert view._chart_stack.currentWidget() is view._map


def test_dropping_a_file_ranks_folders_and_moves_nothing(view, qtbot, tmp_path, monkeypatch) -> None:
    from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
    from PySide6.QtGui import QDropEvent

    from aether.sorter.classify import Classification
    from aether.sorter.place import Placement, Suggestion
    from aether.sorter.subject import Subject
    from aether.ui.views import map as map_view

    dropped = tmp_path / "loose.md"
    dropped.write_text("x\n")
    placed = Placement([Suggestion("/srv/<docs>", 0.7, "high", ["it mentions docs"])])
    monkeypatch.setattr(map_view, "suggest", lambda p: (Classification(str(p), "document"), Subject(), placed))
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(dropped))])
    event = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, mime,
                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    view.dropEvent(event)
    assert event.dropAction() == Qt.DropAction.CopyAction
    qtbot.waitUntil(lambda: "/srv/<docs>" in view._inspector.toPlainText(), timeout=5000)
    assert "Nothing has been moved" in view._inspector.toPlainText() and dropped.exists()


def test_agent_files_are_one_row_each_with_the_agents_that_use_them(tmp_path) -> None:
    from aether.mapview.agentfiles import collect, folders, select

    master = tmp_path / ".config/ai/master.md"
    master.parent.mkdir(parents=True)
    master.write_text("m\n")
    for link in (".claude/CLAUDE.md", ".codex/AGENTS.md"):
        (tmp_path / link).parent.mkdir(parents=True)
        (tmp_path / link).symlink_to(master)
    project = tmp_path / "Projects/p"
    project.mkdir(parents=True)
    (project / "GEMINI.md").write_text("g\n")

    cached = tmp_path / ".codex/.tmp/pack/skills/s"
    cached.mkdir(parents=True)
    (cached / "SKILL.md").write_text("s\n")

    loose = tmp_path / "loose"                       # its skills folder is the home folder itself
    loose.mkdir()
    (loose / "SKILL.md").write_text("s\n")

    rows = {r.path: r for r in collect(tmp_path)}
    assert rows[str(cached.parent)].scope == "bundled"
    shared = rows[str(master)]
    assert shared.users == {"claude-code", "codex"} and len(shared.via) == 2
    assert rows[str(project / "GEMINI.md")].users == {"gemini-cli", "antigravity"}
    everything = list(rows.values())
    assert [r.path for r in select(everything, {"claude-code", "codex"}, shared_only=True)] == [str(master)]
    assert select(everything, {"opencode"}) == []
    assert (str(project), 1) in folders(everything)


def test_agent_files_page_filters_and_takes_turns_with_the_other_views(view, qtbot, monkeypatch) -> None:
    from aether.mapview.agentfiles import Row
    from aether.ui.views import map as map_view

    rows = [Row("/srv/a/AGENTS.md", "instructions", "project", {"codex", "opencode"}),
            Row("/srv/b/CLAUDE.md", "instructions", "project", {"claude-code"})]
    monkeypatch.setattr(map_view, "collect_agent_files", lambda: rows)
    view._agents_on.setChecked(True)
    qtbot.waitUntil(lambda: view._agents.tree.topLevelItemCount() == 2, timeout=5000)
    view._agents.agent_boxes["claude-code"].setChecked(False)
    assert view._agents.tree.topLevelItemCount() == 1 and "/srv/a" in view._inspector.toPlainText()
    view._render()                                  # a folder scan finishing late
    assert view._status.text() == "1 agent file(s)"
    view._as_diagram.setChecked(True)
    assert not view._agents_on.isChecked()


def test_duplicate_and_loop_marks_reach_the_parent_folders(tmp_path) -> None:
    from aether.mapview.marks import _components, duplicates

    (tmp_path / "a/deep").mkdir(parents=True)
    (tmp_path / "a/deep/one.txt").write_text("same\n")
    (tmp_path / "two.txt").write_text("same\n")
    (tmp_path / "other.txt").write_text("diff\n")
    (tmp_path / ".env").write_text("same\n")                    # secret-named: never opened
    marks, reason = duplicates(str(tmp_path))
    assert reason == "" and marks[str(tmp_path / "two.txt")] == "same as a/deep/one.txt"
    assert marks[str(tmp_path / "a")] == "holds duplicates" and str(tmp_path / "other.txt") not in marks
    assert str(tmp_path / ".env") not in marks
    assert _components({"a": {"b"}, "b": {"c"}, "c": {"a"}, "d": {"a"}}) == [["a", "b", "c"]]


def test_duplicates_overlay_marks_the_boxes(view, qtbot, tree) -> None:
    (tree / "copy-a").write_text("twin\n")
    (tree / "copy-b").write_text("twin\n")
    view._overlay.setCurrentIndex(view._overlay.findData("dups"))
    qtbot.waitUntil(lambda: str(tree / "copy-a") in view._map._git, timeout=5000)
    assert "marked" in view._status.text()


def _route_map():
    from aether.agentcfg.routes import AgentRoute, Leg, Observed, RouteMap

    def leg(path, real=None, status="tested", loaded=True):
        return Leg(1, path, real or path, [], "", "launch", "global file", status, loaded)

    cc = AgentRoute("claude-code", ["/srv", "/srv/p"], [leg("/srv/p/CLAUDE.md", "/srv/p/AGENTS.md")])
    cx = AgentRoute("codex", ["/srv/p"], [leg("/srv/p/AGENTS.md", status="unverified")],
                    observed=Observed("s", "2026-12-19T01:00", ["/srv/p/seen.md"]))
    return RouteMap("/srv/p", "", {"claude-code": cc, "codex": cx})


def test_route_rows_share_nodes_and_never_mix_predicted_with_observed() -> None:
    from aether.mapview.routeview import rows

    predicted = {r.path: r for r in rows(_route_map(), ["claude-code", "codex"])}
    assert set(predicted["/srv/p/AGENTS.md"].marks) == {"claude-code", "codex"}
    assert predicted["/srv/p/AGENTS.md"].marks["claude-code"].hop
    assert predicted["/srv/p/AGENTS.md"].marks["codex"].dashed
    assert predicted["/srv/p/CLAUDE.md"].marks["claude-code"].step == 1 and predicted["/srv/p/CLAUDE.md"].depth == 2
    assert "/srv/p/seen.md" not in predicted
    assert [r.path for r in rows(_route_map(), ["claude-code", "codex"], observed=True)] == ["/srv/p/seen.md"]


def test_paths_page_draws_the_route_and_gives_way_to_other_pages(view, qtbot, monkeypatch) -> None:
    from aether.ui.views import map as map_view

    monkeypatch.setattr(map_view, "build_routes", lambda *a, **k: _route_map())
    view._paths_on.setChecked(True)
    qtbot.waitUntil(lambda: len(view._paths.canvas.rows) == 4, timeout=5000)
    view._paths.canvas.grab()                                       # paints without error
    assert "claude-code" in view._inspector.toPlainText()
    view._paths.observed.setChecked(True)
    assert "observed" in view._status.text() and len(view._paths.canvas.rows) == 1
    view._agents_on.blockSignals(True)
    view._review_on.setChecked(True)
    assert not view._paths_on.isChecked() and view._chart_stack.currentWidget() is view._review
    view._review_on.setChecked(False)
    assert view._chart_stack.currentWidget() is view._map


def test_review_page_answers_and_walks_through_the_document(view, qtbot, tmp_path, monkeypatch) -> None:
    from aether.mapview import reviewdata
    from aether.ui.views import map as map_view

    doc = tmp_path / "AGENTS.md"
    doc.write_text("# Rules\n\nNever push to main.\n\n## Docs\n\nRead `missing/file.md` first.\n")
    none = tmp_path / "no2.db"
    monkeypatch.setattr(map_view, "review",
                        lambda p, refs_db: reviewdata.review(p, refs_db=tmp_path / "no.db", docs_db=none))
    view.review_file(str(doc))
    qtbot.waitUntil(lambda: view._review.walk_button.isEnabled(), timeout=20000)
    assert view._review.elsewhere.topLevelItem(0).text(0) == reviewdata.NO_DOCS
    assert not (tmp_path / "no2.db").exists()                       # looking never builds an index
    view._review.start_walk()
    assert view._review.tour is not None and "Never push" in view._review.tour.step.body
    view._review.tour.next_step()
    assert "missing/file.md" in view._review.tour.step.body
    view._review.close_walk()
    assert view._review.tour is None


def test_seen_column_is_blank_until_sessions_are_checked(view, qtbot, monkeypatch) -> None:
    from aether.mapview.agentfiles import Row
    from aether.ui.views import map as map_view

    monkeypatch.setattr(map_view, "collect_agent_files",
                        lambda: [Row("/srv/a/AGENTS.md", "instructions", "project", {"codex"})])
    monkeypatch.setattr(map_view, "observed_files", lambda: {"/srv/a/AGENTS.md": {"opencode"}})
    view._agents_on.setChecked(True)
    qtbot.waitUntil(lambda: view._agents.tree.topLevelItemCount() == 1, timeout=5000)
    assert view._agents.tree.topLevelItem(0).text(2) == ""
    view._agents.check.setChecked(True)
    qtbot.waitUntil(lambda: view._agents.tree.topLevelItem(0).text(2) == "OC", timeout=5000)
    assert view._agents.tree.topLevelItem(0).text(1) == "CX"
