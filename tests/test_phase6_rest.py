"""Checkpoints, find in files and the two watches."""
from __future__ import annotations

import shutil
import subprocess

import pytest

from aether.data import checkpoints, search
from aether.mapview import layout
from aether.watch import Watcher, stray

needs_rg = pytest.mark.skipif(shutil.which("rg") is None, reason="find in files needs ripgrep")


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


def test_tags_and_bundles_say_whether_they_are_elsewhere(home) -> None:
    origin, repo = home / "origin.git", home / "Projects/repo"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(repo)], check=True, capture_output=True)
    git(repo, "commit", "-q", "--allow-empty", "-m", "one")
    git(repo, "push", "-q", "origin", "HEAD:main")
    git(repo, "tag", "archive/pushed")
    git(repo, "push", "-q", "origin", "archive/pushed")
    (home / "Backups").mkdir()
    git(repo, "bundle", "create", str(home / "Backups/safe.bundle"), "HEAD")
    git(repo, "commit", "-q", "--allow-empty", "-m", "local only")
    git(repo, "tag", "archive/local")
    git(repo, "bundle", "create", str(home / "Backups/risky.bundle"), "HEAD")

    def states(remotes):
        rows = checkpoints.collect(home / "Projects", home, remotes)
        return {r["name"].rsplit("/", 1)[-1]: r["state"] for r in rows}

    assert states(False) == {"pushed": "not checked", "local": "not checked", "safe.bundle": "on a remote",
                             "risky.bundle": "only here"}
    assert states(True)["pushed"] == "on a remote" and states(True)["local"] == "only here"
    assert checkpoints.collect(home / "Projects", home)[0]["name"].endswith("risky.bundle")     # worst first


def test_search_says_when_rg_is_missing(home, monkeypatch) -> None:
    monkeypatch.setattr(search, "_RG", ["aether-no-such-program"])
    assert search.search(str(home), "x") == ([], "Find in files needs rg (ripgrep), which was not found.")


@needs_rg
def test_search_finds_text_and_never_shows_secrets(home) -> None:
    (home / "a b.txt").write_text("one\nNeedle here\n")
    (home / ".env").write_text("needle=shown-nowhere\n")
    (home / "secrets.txt").write_text("needle token = abc\n")
    hits, note = search.search(str(home), "needle")
    rows = {p.rsplit("/", 1)[-1]: (line, text) for p, line, text in hits}
    assert rows["a b.txt"] == (2, "Needle here") and not note
    assert rows["secrets.txt"][0] == 0 and "abc" not in rows["secrets.txt"][1] and ".env" not in rows
    assert search.search(str(home), "a+(") == ([], "")                  # fixed text, not a pattern
    assert "Stopped at 1" in search.search(str(home), "e", limit=1)[1]
    assert search.search(str(home / "none"), "x")[1]


def test_the_watcher_reports_only_new_settled_files(home, tmp_path) -> None:
    box = home / "Downloads"
    box.mkdir()
    (box / "old.pdf").write_text("x")
    watcher = Watcher()
    assert watcher.poll("inbox", str(box)) == []                       # the baseline
    (box / "new.pdf").write_text("x")
    (box / "half.iso.part").write_text("x")
    assert watcher.poll("inbox", str(box)) == []                       # seen, not yet settled
    (box / "new.pdf").write_text("xx")
    assert watcher.poll("inbox", str(box)) == []                       # still growing
    assert watcher.poll("inbox", str(box)) == [str(box / "new.pdf")]
    assert watcher.poll("inbox", str(box)) == []
    (box / "later.txt").write_text("x")
    again = Watcher()                                                  # arrived while Aether was closed
    assert again.poll("inbox", str(box)) == [] and again.poll("inbox", str(box)) == [str(box / "later.txt")]


def test_only_agent_files_out_of_place_are_stray(home) -> None:
    (home / "skill").mkdir()
    (home / "skill/SKILL.md").write_text("x")
    (home / "CLAUDE.md").write_text("x")
    (home / "photo.jpg").write_text("x")
    rules = layout.load()
    assert stray(str(home / "skill"), rules) == ("skill folder", "")
    assert stray(str(home / "CLAUDE.md"), rules)[0] == "instructions file"
    assert stray(str(home / "photo.jpg"), rules) is None
    path = layout.write_template()
    path.write_text('[[rule]]\nmatch = "CLAUDE.md"\nunder = "~"\n')
    assert stray(str(home / "CLAUDE.md"), layout.load()) is None


@needs_rg
def test_the_window_finds_shows_checkpoints_and_new_files(qapp, home, settings, theme) -> None:
    from aether.core.bus import SignalBus
    from aether.ui.main_window import AetherMainWindow

    (home / "Projects").mkdir()
    (home / "Projects/notes.txt").write_text("first\nsecond needle\n")
    (home / "Downloads").mkdir()
    settings.set("general", "workspace_root", str(home / "Projects"))
    window = AetherMainWindow(settings, theme, SignalBus())
    assert window._watcher is None and not window._watch_timer.isActive()      # off until chosen

    labels = [c.label for c in window._commands()]
    assert {"Find in files…", "Checkpoints: archive tags and bundles", "Review new files"} <= set(labels)
    window.show_find()
    window.find_dialog.query.setText("needle")
    window.find_dialog.run()
    assert window.find_dialog.wait()
    qapp.processEvents()
    item = window.find_dialog.results.topLevelItem(0)
    window.find_dialog._open(item)
    qapp.processEvents()
    workspace = window._stack.currentWidget()
    editor = workspace._open[str(home / "Projects/notes.txt")]
    assert editor.textCursor().blockNumber() == 1

    window.show_checkpoints()
    assert window.checkpoints_dialog.wait()
    qapp.processEvents()
    assert "No archive/" in window.checkpoints_dialog.status.text()

    settings.set("general", "inbox_folder", str(home / "Downloads"))
    settings.set("general", "watch_agent_files", True)
    assert window._watch_timer.isActive()
    (home / "Downloads/SKILL.md").write_text("x")
    window.check_new_files()
    window.check_new_files()
    assert list(window.arrivals) == [str(home / "Downloads/SKILL.md")]
    window.show_arrivals()
    window.arrivals_dialog._dismiss()
    assert not window.arrivals
    settings.set("general", "inbox_folder", "")
    settings.set("general", "watch_agent_files", False)
    assert not window._watch_timer.isActive()
    window.shutdown()
