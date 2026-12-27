"""Layout rules, snapshots and the repos board."""
from __future__ import annotations

import subprocess

import pytest

from aether.data import repos
from aether.mapview import layout, snapshot
from aether.mapview.scan import scan


@pytest.fixture
def home(tmp_path, monkeypatch):
    base = tmp_path / "home"
    base.mkdir()
    monkeypatch.setenv("HOME", str(base))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(base / ".config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(base / ".local/state"))
    return base


def git(at, *args):
    subprocess.run(["git", "-C", str(at), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                   check=True, capture_output=True)


def repo(path):
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    (path / "f").write_text("f\n")
    git(path, "add", "f")
    git(path, "commit", "-q", "-m", "one")
    return path


def test_default_rules_mark_stray_repos_and_far_worktrees(home) -> None:
    good = repo(home / "Projects/good")
    stray = repo(home / "stray")
    repo(home / ".oh-my-tool")                     # a tool's own clone
    (stray / "vendor/.git").mkdir(parents=True)    # inside a repository: part of it
    git(good, "worktree", "add", "-q", str(home / "Projects/good-side"))
    git(good, "worktree", "add", "-q", str(home / "far/away"), "-b", "far")
    found = layout.check(scan(str(home)), layout.load())
    assert set(found) == {str(stray), str(home / "far/away")}
    assert "outside ~/Projects" in found[str(stray)] and "not beside" in found[str(home / "far/away")]
    assert layout.marks(scan(str(home)), layout.load())[str(home / "far")] == "holds 1 out of place"


def test_own_rules_and_a_broken_file(home) -> None:
    (home / "Downloads").mkdir()
    (home / "Downloads/x.iso").write_bytes(b"0")
    (home / "Images").mkdir()
    (home / "Images/y.iso").write_bytes(b"0")
    path = layout.write_template()
    path.write_text('projects = ""\n[[rule]]\nmatch = "*.iso"\nunder = "~/Images"\n')
    assert set(layout.check(scan(str(home)), layout.load())) == {str(home / "Downloads/x.iso")}
    path.write_text("projects = [")
    assert "not read" in layout.load().error


def test_the_template_parses_to_the_defaults_and_is_never_overwritten(home) -> None:
    path = layout.write_template()
    assert not layout.load().error and layout.load().projects == str(home / "Projects")
    path.write_text("projects = '~/code'\n")
    layout.write_template()
    assert layout.load().projects == str(home / "code")


def test_snapshot_reports_moves_renames_and_broken_links(home) -> None:
    work = home / "work"
    (work / "proj/src").mkdir(parents=True)
    (work / "proj/src/a.py").write_text("a = 1\n")
    (work / "old.txt").write_text("something particular\n")
    (work / "drop.txt").write_text("bye\n")
    (work / "grows.txt").write_text("1\n")
    (work / "link").symlink_to(work / "proj/src/a.py")
    path = snapshot.take(str(work))
    assert snapshot.saved(str(work)) == [path] and not snapshot.saved(str(home / "other"))
    assert snapshot.against(path)[1].empty

    (work / "code").mkdir()
    (work / "proj").rename(work / "code/proj")
    (work / "old.txt").rename(work / "new.txt")
    (work / "drop.txt").unlink()
    (work / "grows.txt").write_text("1\n2\n")
    (work / "fresh").write_text("new file here\n")
    diff = snapshot.against(path)[1]
    assert ("proj", "code/proj") in diff.moved and ("old.txt", "new.txt") in diff.moved
    assert diff.removed == ["drop.txt"] and diff.broke == ["link"] and "grows.txt" in diff.changed
    assert "fresh" in diff.added and not any(p.startswith("code/proj/") for p in diff.added)
    assert snapshot.lines(diff)[0][0].startswith("Links now broken")


def test_old_snapshots_are_dropped(home, monkeypatch) -> None:
    monkeypatch.setattr(snapshot, "KEEP", 2)
    (home / "w").mkdir()
    for _ in range(4):
        snapshot.take(str(home / "w"))
    assert len(snapshot.saved(str(home / "w"))) == 2


def test_repos_board_reads_git_and_asks_github_only_when_told(home, monkeypatch) -> None:
    root = home / "Projects"
    origin = repo(home / "origin")
    subprocess.run(["git", "clone", "-q", str(origin), str(root / "clone")], check=True, capture_output=True)
    git(root / "clone", "commit", "-q", "--allow-empty", "-m", "local")
    (root / "clone/untracked").write_text("x")
    repo(root / "group/quiet")
    asked = []
    monkeypatch.setattr(repos, "ci_state", lambda path, branch: asked.append(branch) or "failed")
    source = repos.ReposSource(root)
    rows = {r["name"]: r for r in source.fetch().data["repos"]}
    assert rows["clone"]["dirty"] == 1 and rows["clone"]["ahead"] == 1 and rows["group/quiet"]["dirty"] == 0
    assert not asked
    source.ask_ci()
    assert {r["name"]: r["ci"] for r in source.fetch().data["repos"]}["clone"] == "failed"
    assert asked == ["main"]                                    # only the branch with an upstream
    source.fetch()
    assert asked == ["main"]                                    # kept, not asked again


def test_repos_card_lists_only_what_needs_attention() -> None:
    from aether.ui.views.dashboard import render_repos

    def row(name, **extra):
        return {"name": name, "branch": "main", "dirty": 0, "ahead": 0, "behind": 0, "error": "", "ci": "", **extra}

    out = render_repos({"repos": [row("quiet"), row("<b>busy</b>", dirty=2, behind=1)], "ci_asked": False})
    assert "quiet" not in out and "&lt;b&gt;busy" in out and "2 uncommitted, 1 behind" in out
    assert "2 repositories · 1 with nothing to do" in out


def test_the_map_overlay_snapshot_and_palette(qapp, home, settings, theme, tmp_path) -> None:
    from aether.core.bus import SignalBus
    from aether.ui.views.map import MapView

    repo(home / "stray")
    view = MapView(settings, theme, SignalBus(), root=str(home), refs_db=tmp_path / "none.db")
    view.follow = lambda _folder: False

    def settle():
        for _ in range(3):
            assert view.wait()
            qapp.processEvents()

    view.rescan()
    settle()
    view._overlay.setCurrentIndex(view._overlay.findData("layout"))
    settle()
    box = next(n for _r, n in view._map.boxes() if n.name == "stray")
    assert "outside" in view._map.mark(box)
    view._on_selected(box)
    assert "Repository outside ~/Projects" in view._inspector.toPlainText()
    view.take_snapshot()
    settle()
    (home / "new-thing").write_text("hello\n")
    view.compare_latest()
    settle()
    assert "new-thing" in view._inspector.toPlainText()
    view.close()
