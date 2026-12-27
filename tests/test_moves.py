"""The move engine (aether/moves). Every test works in a made-up home under tmp_path."""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import unicodedata
from dataclasses import replace
from pathlib import Path

import pytest

from aether import moves
from aether.moves import checks, crossdrive, engine, fsops, journal, prefs, trash, upkeep, walk
from aether.moves.types import EditOp
from aether.moves.zones import default_zones
from aether.refs.index import RefIndex


class Crash(BaseException):
    pass


@pytest.fixture
def home(tmp_path, monkeypatch):
    base = tmp_path / "home"
    base.mkdir()
    monkeypatch.setenv("HOME", str(base))
    for var, rel in (("XDG_DATA_HOME", ".local/share"), ("XDG_STATE_HOME", ".local/state"),
                     ("XDG_CACHE_HOME", ".cache"), ("XDG_CONFIG_HOME", ".config")):
        monkeypatch.setenv(var, str(base / rel))
    real_rename = fsops.rename_noreplace

    def inside_only(src_fd, name, dst_fd, new):
        for fd in (src_fd, dst_fd):
            assert os.readlink(f"/proc/self/fd/{fd}").startswith(str(tmp_path)), "touched a real folder"
        real_rename(src_fd, name, dst_fd, new)

    monkeypatch.setattr(fsops, "rename_noreplace", inside_only)
    (base / "work/dest").mkdir(parents=True)
    (base / "work/a.txt").write_text("a\n")
    return base


def move(home, src="work/a.txt", dest="work/dest", index=None):
    return moves.plan_move([home / src], home / dest, index=index)


def run(plan, **kw):
    return moves.apply(plan, confirm=plan.plan_id, acks=plan.acks_needed, **kw)


def codes(plan) -> set[str]:
    return {i.code for i in plan.issues if i.level == "refuse"}


def stale(plan, code) -> None:
    with pytest.raises(moves.PlanStale) as err:
        run(plan)
    assert code in {i.code for i in err.value.issues}


def crash_at(monkeypatch, stage, n=0) -> None:
    def hook(s, i):
        if (s, i) == (stage, n):
            raise Crash

    monkeypatch.setattr(engine, "_hook", hook)


# --- shape and races ------------------------------------------------------------------------------
def test_move_and_undo_leave_identities_and_contents_alone(home) -> None:
    (home / "work/folder").mkdir()
    (home / "work/folder/in").write_text("in\n")
    before = [fsops.identity(str(home / "work/a.txt")).ino, fsops.identity(str(home / "work/folder")).ino]
    plan = moves.plan_move([home / "work/a.txt", home / "work/folder"], home / "work/dest", index=None)
    assert plan.ok and run(plan).complete
    assert (home / "work/dest/folder/in").read_text() == "in\n" and not (home / "work/a.txt").exists()
    batch = moves.last_undoable()
    assert run(moves.plan_undo(batch)).complete
    assert before == [fsops.identity(str(home / "work/a.txt")).ino, fsops.identity(str(home / "work/folder")).ino]
    assert moves.last_undoable() is None


@pytest.mark.parametrize("kind", ["file", "dir", "link"])
def test_an_existing_destination_is_never_overwritten_or_merged(home, kind) -> None:
    there = home / "work/dest/a.txt"
    {"file": lambda: there.write_text("keep\n"), "dir": there.mkdir,
     "link": lambda: there.symlink_to("/nowhere")}[kind]()
    assert "dest-exists" in codes(move(home))


def test_destination_appearing_after_the_plan_is_refused(home) -> None:
    plan = move(home)
    (home / "work/dest/a.txt").write_text("keep\n")
    stale(plan, "dest-exists")
    assert (home / "work/dest/a.txt").read_text() == "keep\n" and (home / "work/a.txt").exists()


def test_the_kernel_refuses_a_destination_made_between_check_and_rename(home, monkeypatch) -> None:
    plan = move(home)

    def race(stage, n):
        if stage == "before-syscall":
            (home / "work/dest/a.txt").write_text("keep\n")

    monkeypatch.setattr(engine, "_hook", race)
    assert run(plan).steps[0].status == "failed"
    assert (home / "work/dest/a.txt").read_text() == "keep\n" and (home / "work/a.txt").read_text() == "a\n"


def test_without_noreplace_support_nothing_is_renamed(home, monkeypatch) -> None:
    def unsupported(*_a):
        raise fsops.NoReplaceUnsupported(22, "no")

    monkeypatch.setattr(fsops, "rename_noreplace", unsupported)
    monkeypatch.setattr(os, "rename", lambda *a, **k: pytest.fail("fell back to a plain rename"))
    assert not run(move(home)).complete and (home / "work/a.txt").exists()


def test_bad_shapes_are_refused(home) -> None:
    (home / "work/folder/child").mkdir(parents=True)
    assert "into-own-subtree" in codes(move(home, "work/folder", "work/folder/child"))
    assert "same-path" in codes(move(home, "work/a.txt", "work"))
    assert "source-missing" in codes(move(home, "work/none"))
    (home / "work/dest2").mkdir()
    (home / "work/dest2/a.txt").write_text("b\n")
    both = moves.plan_move([home / "work/a.txt", home / "work/dest2/a.txt"], home / "work/dest", index=None)
    assert "batch-overlap" in codes(both)
    nested = moves.plan_move([home / "work/folder", home / "work/folder/child"], home / "work/dest", index=None)
    assert "batch-overlap" in codes(nested)


@pytest.mark.parametrize("name", ["", ".", "..", "x/y", "x\0y", "x\ny", "x\ty", "trail ", " lead", "n" * 256])
def test_bad_names_are_refused(home, name) -> None:
    assert "bad-name" in codes(moves.plan_rename(home / "work/a.txt", name, index=None))


def test_names_that_only_differ_by_accents_or_case(home) -> None:
    assert "name-not-nfc" in codes(moves.plan_rename(home / "work/a.txt", unicodedata.normalize("NFD", "é"),
                                                     index=None))
    (home / "work/README.md").write_text("r\n")
    assert "case-collision" in codes(moves.plan_rename(home / "work/a.txt", "Readme.md", index=None))
    assert moves.plan_rename(home / "work/a.txt", "A.txt", index=None).ok
    assert "untracked-name" in moves.plan_rename(home / "work/a.txt", "a b", index=None).acks_needed


# --- staleness and consent ------------------------------------------------------------------------
def test_a_source_rewritten_or_replaced_after_the_plan_is_refused(home) -> None:
    plan = move(home)
    (home / "work/a.txt").write_text("different\n")
    stale(plan, "source-changed")
    plan = move(home)
    (home / "work/a.txt").unlink()
    (home / "work/a.txt").write_text("different\n")
    stale(plan, "source-changed")


def test_a_destination_folder_swapped_for_a_link_is_refused(home) -> None:
    plan = move(home)
    (home / "work/dest").rename(home / "work/old-dest")
    (home / "work/elsewhere").mkdir()
    (home / "work/dest").symlink_to(home / "work/elsewhere")
    stale(plan, "parent-changed")
    assert not (home / "work/elsewhere/a.txt").exists()


def test_only_the_shown_fresh_acknowledged_plan_is_applied(home) -> None:
    plan = move(home)
    with pytest.raises(moves.PlanStale):
        moves.apply(plan, confirm="something-else", acks=plan.acks_needed)
    with pytest.raises(moves.PlanStale):
        moves.apply(plan, confirm=plan.plan_id)                      # the no-index warning was not accepted
    stale(replace(plan, created_at=plan.created_at - 16 * 60).signed(), "plan-expired")
    tampered = replace(plan, ops=(replace(plan.ops[0], dst=str(home / "work/b")),))
    assert tampered.signed().plan_id != plan.plan_id and plan.signed().plan_id == plan.plan_id
    with pytest.raises(moves.PlanStale):
        moves.apply(tampered, confirm=plan.plan_id, acks=plan.acks_needed)
    assert (home / "work/a.txt").exists()


# --- types, devices, ownership --------------------------------------------------------------------
def test_a_link_moves_as_a_link(home) -> None:
    (home / "work/ln").symlink_to(home / "work/a.txt")
    assert run(move(home, "work/ln")).complete
    assert (home / "work/dest/ln").is_symlink() and (home / "work/a.txt").is_file()


def test_a_path_through_a_linked_folder_is_refused(home) -> None:
    (home / "shortcut").symlink_to(home / "work")
    assert "parent-is-symlink" in codes(move(home, "shortcut/a.txt"))


def test_sockets_and_pipes_are_not_moved(home) -> None:
    os.mkfifo(home / "work/pipe")
    assert "special-file" in codes(move(home, "work/pipe"))
    (home / "work/folder").mkdir()
    s = socket.socket(socket.AF_UNIX)
    os.chdir(home / "work/folder")                                   # a socket path has a short limit
    try:
        s.bind("live")
    finally:
        os.chdir(home.parent)
    assert "contains-special" in codes(move(home, "work/folder"))
    s.close()


def test_other_filesystems_subvolumes_and_mounts_are_refused(home, monkeypatch, tmp_path) -> None:
    real = os.lstat

    def other_dev(path, *a, **k):
        st = real(path, *a, **k)
        if os.fspath(path) == str(home / "work/dest"):
            values = list(st)
            values[2] = st.st_dev + 1
            return os.stat_result(values)
        return st

    monkeypatch.setattr(os, "lstat", other_dev)
    plan = move(home)
    assert "cross-device" in plan.acks_needed                 # an approval, not a refusal
    with pytest.raises(moves.PlanStale):
        moves.apply(plan, confirm=plan.plan_id)
    assert not (home / "work/dest/a.txt").exists()
    monkeypatch.setattr(os, "lstat", real)
    table = tmp_path / "mounts"
    table.write_text(f"1 1 0:1 / {home}/work/folder/a\\040mount rw - x x rw\n")
    (home / "work/folder").mkdir()
    monkeypatch.setattr(checks, "MOUNTINFO", str(table))
    assert "contains-mount" in codes(move(home, "work/folder"))


def test_folders_too_big_unreadable_or_owned_by_others_are_refused(home, monkeypatch) -> None:
    folder = home / "work/folder"
    folder.mkdir()
    for n in range(5):
        (folder / str(n)).write_text("x")
    monkeypatch.setattr(walk, "MAX_ENTRIES", 3)
    assert "too-big-to-check" in codes(move(home, "work/folder"))
    monkeypatch.setattr(walk, "MAX_ENTRIES", 100)
    (folder / "locked").mkdir(mode=0)
    assert "unreadable-subtree" in codes(move(home, "work/folder"))
    (folder / "locked").chmod(0o700)
    monkeypatch.setattr(os, "getuid", lambda: 12345)
    assert {"not-owner", "contains-foreign-owner"} <= move(home, "work/folder").acks_needed


def test_a_read_only_folder_is_refused(home) -> None:
    (home / "work/dest").chmod(0o555)
    try:
        assert "no-permission" in codes(move(home))
    finally:
        (home / "work/dest").chmod(0o755)


# --- repos, the app, processes, zones -------------------------------------------------------------
def test_git_folders_and_worktrees(home) -> None:
    repo = home / "work/repo"
    (repo / ".git/worktrees/w").mkdir(parents=True)
    (repo / "f").write_text("f")
    assert "inside-git-dir" in codes(move(home, "work/a.txt", "work/repo/.git"))
    assert "repo-has-worktrees" in codes(move(home, "work/repo"))
    tree = home / "work/outer/inner"
    tree.mkdir(parents=True)
    (tree / ".git").write_text("gitdir: /x\n")
    assert "git-worktree" in codes(move(home, "work/outer/inner"))
    assert "git-worktree" in codes(move(home, "work/outer"))
    assert "leaves-repo" in move(home, "work/repo/f").acks_needed


def test_the_apps_own_files_and_open_buffers_are_refused(home) -> None:
    zones = default_zones()
    zones.app.add(str(home / "work/dest"))
    assert "app-file" in codes(moves.plan_move([home / "work/a.txt"], home / "work/dest", index=None, zones=zones))
    busy = moves.plan_move([home / "work/a.txt"], home / "work/dest", index=None, busy=[str(home / "work/a.txt")])
    assert "busy-in-app" in codes(busy)
    assert any(p.endswith("Aether") or "aether" in p.lower() for p in default_zones().app)


@pytest.mark.parametrize("use", ["cwd", "open"])
def test_something_a_process_is_using_is_refused(home, use) -> None:
    folder = home / "work/folder"
    folder.mkdir()
    (folder / "f").write_text("f")
    code = "import sys,time\n" + ("" if use == "cwd" else "h=open('f')\n") + "print(1,flush=True)\ntime.sleep(30)"
    child = subprocess.Popen([sys.executable, "-c", code], cwd=folder, stdout=subprocess.PIPE)
    try:
        child.stdout.readline()
        assert "in-use" in codes(move(home, "work/folder"))
    finally:
        child.kill()
        child.wait()


def test_an_unreadable_process_list_is_not_nobody(home, monkeypatch) -> None:
    from aether.moves import procs

    monkeypatch.setattr(procs, "PROC", str(home / "no-proc"))
    assert "cannot-check-processes" in codes(move(home))


@pytest.mark.parametrize("rel", [".claude", ".config/ai", ".local/share/thing", ".bashrc"])
def test_hidden_home_entries_need_approval_both_ways(home, rel) -> None:
    (home / rel).mkdir(parents=True, exist_ok=True)
    for plan in (move(home, rel), move(home, "work/a.txt", rel)):
        assert plan.ok and "hidden-place" in plan.acks_needed
        with pytest.raises(moves.PlanStale):
            moves.apply(plan, confirm=plan.plan_id)

def test_outside_home_pinned_and_tool_files(home) -> None:
    assert "outside-home" in codes(moves.plan_move(["/etc/hostname"], home / "work/dest", index=None))
    assert "outside-home" in codes(moves.plan_move([home / "work/a.txt"], "/tmp", index=None))
    assert "is-home" in codes(moves.plan_move([home], home / "work/dest", index=None))
    (home / "Documents").mkdir()
    assert "pinned-root" in move(home, "Documents").acks_needed
    assert move(home, "work/a.txt", "Documents").ok
    repo = home / "work/repo"
    (repo / ".git").mkdir(parents=True)
    (repo / "AGENTS.md").write_text("x")
    assert "tool-dictated" in move(home, "work/repo/AGENTS.md").acks_needed
    mine = default_zones(extra=[str(home / "work")])
    asked = moves.plan_move([home / "work/a.txt"], home / "Documents", index=None, zones=mine)
    assert asked.ok and "protected-folder" in asked.acks_needed


# --- journal, recovery, undo ----------------------------------------------------------------------
@pytest.mark.parametrize(("stage", "done"), [("begun", False), ("changed", True)])
def test_a_crash_is_read_back_from_the_disk(home, monkeypatch, stage, done) -> None:
    crash_at(monkeypatch, stage)
    with pytest.raises(Crash):
        run(move(home))
    monkeypatch.setattr(engine, "_hook", lambda *a: None)
    [item] = moves.pending_recovery()
    assert (item.done, item.not_done, item.conflict) == (((0,), (), ()) if done else ((), (0,), ()))
    action = "rollback" if done else "finish"
    assert run(moves.plan_recover(item.batch_id, action)).complete
    assert (home / ("work/a.txt" if done else "work/dest/a.txt")).exists()
    assert moves.pending_recovery() == []


def test_an_ambiguous_crash_is_left_to_the_user(home, monkeypatch) -> None:
    crash_at(monkeypatch, "begun")
    with pytest.raises(Crash):
        run(move(home))
    monkeypatch.setattr(engine, "_hook", lambda *a: None)
    (home / "work/dest/a.txt").write_text("someone else's\n")
    [item] = moves.pending_recovery()
    assert item.conflict == (0,) and not moves.plan_recover(item.batch_id, "finish").ops
    moves.dismiss(item.batch_id)
    assert moves.pending_recovery() == []


def test_the_record_is_on_disk_before_the_change_and_confirmed_after_the_folder(home, monkeypatch) -> None:
    order = []
    real_append, real_rename, real_fsync = journal.append, fsops.rename_noreplace, os.fsync
    monkeypatch.setattr(journal, "append", lambda r, b, rec: (real_append(r, b, rec), order.append(rec["phase"])))
    monkeypatch.setattr(fsops, "rename_noreplace", lambda *a: (order.append("rename"), real_rename(*a)))
    monkeypatch.setattr(os, "fsync", lambda fd: (order.append("sync"), real_fsync(fd)))
    run(move(home))
    begin, rename, end = order.index("begin"), order.index("rename"), order.index("end")
    assert "sync" in order[:begin] and begin < rename < end and order[rename + 1:end].count("sync") >= 2


def test_a_failed_step_stops_the_batch_and_the_rest_can_be_taken_back(home, monkeypatch) -> None:
    (home / "work/b.txt").write_text("b\n")
    (home / "work/c.txt").write_text("c\n")
    plan = moves.plan_move([home / f"work/{n}.txt" for n in "abc"], home / "work/dest", index=None)

    def block(stage, n):
        if (stage, n) == ("before-syscall", 1):
            (home / "work/dest/b.txt").write_text("in the way\n")

    monkeypatch.setattr(engine, "_hook", block)
    result = run(plan)
    assert [s.status for s in result.steps] == ["done", "failed", "skipped"] and (home / "work/c.txt").exists()
    monkeypatch.setattr(engine, "_hook", lambda *a: None)
    assert run(moves.plan_undo(moves.last_undoable())).complete and (home / "work/a.txt").exists()


def test_undo_is_newest_first_and_never_clobbers(home) -> None:
    run(move(home))
    first = moves.last_undoable()
    run(moves.plan_rename(home / "work/dest/a.txt", "b.txt", index=None))
    assert "undo-not-latest" in codes(moves.plan_undo(first))
    second = moves.last_undoable()
    (home / "work/dest/a.txt").write_text("new\n")
    assert "undo-blocked" in codes(moves.plan_undo(second))
    (home / "work/dest/a.txt").unlink()
    (home / "work/dest/b.txt").unlink()
    (home / "work/dest/b.txt").write_text("other\n")
    assert "undo-changed" in codes(moves.plan_undo(second))


def test_undoing_a_new_folder_never_removes_contents(home) -> None:
    run(moves.plan_mkdir(home / "work", "made"))
    (home / "work/made/kept").write_text("k")
    assert "undo-not-empty" in codes(moves.plan_undo(moves.last_undoable()))
    (home / "work/made/kept").unlink()
    assert run(moves.plan_undo(moves.last_undoable())).complete and not (home / "work/made").exists()


def test_a_crash_during_undo_is_recoverable(home, monkeypatch) -> None:
    run(move(home))
    undo = moves.plan_undo(moves.last_undoable())
    crash_at(monkeypatch, "changed")
    with pytest.raises(Crash):
        run(undo)
    monkeypatch.setattr(engine, "_hook", lambda *a: None)
    [item] = moves.pending_recovery()
    assert item.done == (0,) and (home / "work/a.txt").exists()


def test_old_finished_batches_go_and_open_ones_stay(home, monkeypatch) -> None:
    crash_at(monkeypatch, "begun")
    with pytest.raises(Crash):
        run(move(home))
    monkeypatch.setattr(engine, "_hook", lambda *a: None)
    run(moves.plan_mkdir(home / "work", "made"))
    journal.prune(journal.default_root(), keep=0)
    assert [journal.state(journal.default_root(), b) for b in journal.batches(journal.default_root())] == ["open"]


# --- pointers, display, purity --------------------------------------------------------------------
def test_what_names_the_old_path_is_listed_and_left_alone(home, tmp_path) -> None:
    (home / "work/notes.md").write_text("see ~/work/a.txt\n")
    (home / "work/ln").symlink_to(home / "work/a.txt")
    index = RefIndex(tmp_path / "refs.db", root=home)
    index.build()
    plan = move(home, index=index)
    assert {p.src for p in plan.pointers} >= {str(home / "work/notes.md"), str(home / "work/ln")}
    assert run(plan).complete and "work/a.txt" in (home / "work/notes.md").read_text()
    (home / "work/ln2").symlink_to(home / "work/dest/a.txt")
    index.build()
    only_the_link = moves.plan_move([home / "work/ln2"], home / "work/dest", index=index)
    assert all(p.dst.startswith(str(home / "work/ln2")) for p in only_the_link.pointers)
    index.close()


def test_terminal_lines_are_quoted_and_nothing_is_ever_spawned(home, monkeypatch) -> None:
    (home / "work/-x it's").write_text("x")
    plan = move(home, "work/-x it's")
    assert plan.shell[0].startswith("mv -n -T -- ") and "'\"'\"'" in plan.shell[0]
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("spawned a program"))
    monkeypatch.setattr(os, "system", lambda *a: pytest.fail("ran a shell"))
    assert run(plan).complete


def test_the_engine_needs_no_qt() -> None:
    code = "import sys; sys.modules['PySide6'] = None; import aether.moves"
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


def test_command_line_shows_first_then_applies_and_undoes(home, capsys) -> None:
    from aether.toolcli import COMMANDS

    assert COMMANDS["mv"]([str(home / "work/a.txt"), str(home / "work/dest")]) == 0
    shown = capsys.readouterr().out
    assert (home / "work/a.txt").exists() and "nothing has changed" in shown
    last = shown.strip().splitlines()[-1].split("aether mv ")[1].split()
    assert COMMANDS["mv"](last) == 0 and (home / "work/dest/a.txt").exists()
    assert COMMANDS["undo"]([]) == 0
    last = capsys.readouterr().out.strip().splitlines()[-1].split("aether mv ")[1].split()
    assert COMMANDS["mv"](last) == 0 and (home / "work/a.txt").exists()


# --- found by the safety review -------------------------------------------------------------------
def test_an_interrupted_batch_blocks_plain_undo_of_it_and_of_older_ones(home, monkeypatch) -> None:
    (home / "work/b.txt").write_text("b\n")
    run(moves.plan_mkdir(home / "work", "older"))
    crash_at(monkeypatch, "changed", 1)
    plan = moves.plan_move([home / "work/a.txt", home / "work/b.txt"], home / "work/dest", index=None)
    with pytest.raises(Crash):
        run(plan)
    monkeypatch.setattr(engine, "_hook", lambda *a: None)
    for batch in journal.batches(journal.default_root()):
        assert "interrupted-use-recover" in codes(moves.plan_undo(batch))
    [item] = moves.pending_recovery()
    assert run(moves.plan_recover(item.batch_id, "rollback")).complete
    assert (home / "work/a.txt").exists() and (home / "work/b.txt").exists()


def test_rolling_back_with_a_conflict_warns_and_keeps_the_batch_open(home, monkeypatch) -> None:
    (home / "work/b.txt").write_text("b\n")
    crash_at(monkeypatch, "begun", 1)
    with pytest.raises(Crash):
        run(moves.plan_move([home / "work/a.txt", home / "work/b.txt"], home / "work/dest", index=None))
    monkeypatch.setattr(engine, "_hook", lambda *a: None)
    (home / "work/dest/b.txt").write_text("someone else's\n")
    [item] = moves.pending_recovery()
    plan = moves.plan_recover(item.batch_id, "rollback")
    assert "reconcile-conflict" in plan.acks_needed and run(plan).complete
    assert (home / "work/a.txt").exists() and moves.pending_recovery()[0].batch_id == item.batch_id


def test_finishing_an_interrupted_undo_settles_the_batch_it_was_undoing(home, monkeypatch) -> None:
    run(move(home))
    undo = moves.plan_undo(moves.last_undoable())
    crash_at(monkeypatch, "begun")
    with pytest.raises(Crash):
        run(undo)
    monkeypatch.setattr(engine, "_hook", lambda *a: None)
    [item] = moves.pending_recovery()
    assert run(moves.plan_recover(item.batch_id, "finish")).complete
    assert (home / "work/a.txt").exists() and moves.last_undoable() is None


def test_a_pinned_folder_cannot_be_carried_off_by_its_parent(home) -> None:
    (home / "Media/Pics").mkdir(parents=True)
    (home / ".config").mkdir()
    (home / ".config/user-dirs.dirs").write_text('XDG_PICTURES_DIR="$HOME/Media/Pics"\n')
    assert "pinned-root" in move(home, "Media").acks_needed


def test_dismiss_never_writes_outside_the_journal(home) -> None:
    (home / "Documents").mkdir()
    (home / "Documents/STATE").write_text("mine\n")
    with pytest.raises(ValueError):
        moves.dismiss("../../../../Documents")
    assert (home / "Documents/STATE").read_text() == "mine\n"


def test_a_warning_that_appears_after_planning_stops_apply(home) -> None:
    (home / "work/repo").mkdir()
    (home / "work/repo/f").write_text("f")
    plan = move(home, "work/repo/f")
    (home / "work/repo/.git").mkdir()
    stale(plan, "leaves-repo")
    assert (home / "work/repo/f").exists()


def test_a_reused_inode_number_is_not_mistaken_for_the_moved_file(home) -> None:
    was = fsops.identity(str(home / "work/a.txt"))
    assert was.btime_ns, "this filesystem records no creation time"
    later = replace(was, btime_ns=was.btime_ns + 1)          # what ext4 hands a new file: same number
    assert fsops.same_node(was, was) and not fsops.same_node(was, later) and not fsops.same(was, later)


# --- approvals, trash, other drives and pointer updates -------------------------------------------
@pytest.mark.parametrize("rel", [".ssh", ".gnupg", ".local/share/Trash", ".local/state/aether", ".local"])
def test_some_places_stay_refused_whatever_is_approved(home, rel) -> None:
    (home / rel).mkdir(parents=True, exist_ok=True)
    assert "protected-zone" in codes(move(home, rel))
    if rel != ".local":                               # putting a file into ~/.local is only approvable
        assert "protected-zone" in codes(move(home, "work/a.txt", rel))


def test_an_approved_hidden_move_runs_and_undoes(home) -> None:
    (home / ".claude/skills").mkdir(parents=True)
    plan = move(home, "work/a.txt", ".claude/skills")
    assert run(plan).complete and (home / ".claude/skills/a.txt").exists()
    assert run(moves.plan_undo(moves.last_undoable())).complete and (home / "work/a.txt").exists()


def test_an_approval_never_skips_the_other_checks(home) -> None:
    (home / ".claude").mkdir()
    (home / ".claude/a.txt").write_text("keep\n")
    assert "dest-exists" in codes(move(home, "work/a.txt", ".claude"))
    with open(home / "work/a.txt"):
        (home / ".claude/a.txt").unlink()
        sleeper = subprocess.Popen(["sleep", "30"], stdin=(home / "work/a.txt").open())
    try:
        assert "in-use" in codes(move(home, "work/a.txt", ".claude"))
    finally:
        sleeper.kill()
        sleeper.wait()


def test_trash_and_undo_round_trip_without_clobbering_names(home) -> None:
    (home / "work/b").mkdir()
    (home / "work/b/a.txt").write_text("b\n")
    info = home / ".local/share/Trash/info"
    info.mkdir(parents=True)
    (info / "a.txt.trashinfo").write_text("someone else's")
    plan = moves.plan_trash([home / "work/a.txt", home / "work/b/a.txt"], index=None)
    assert run(plan).complete and not (home / "work/a.txt").exists()
    assert (info / "a.txt.trashinfo").read_text() == "someone else's"
    assert f"Path={home}/work/a.txt" in (info / "a.2.txt.trashinfo").read_text()
    assert run(moves.plan_undo(moves.last_undoable())).complete
    assert (home / "work/a.txt").read_text() == "a\n" and (home / "work/b/a.txt").read_text() == "b\n"
    assert sorted(p.name for p in info.iterdir()) == ["a.txt.trashinfo"]


def test_an_emptied_trash_or_a_linked_one_is_refused(home, tmp_path) -> None:
    assert run(moves.plan_trash([home / "work/a.txt"], index=None)).complete
    (home / ".local/share/Trash/files/a.txt").unlink()
    assert "undo-trash-gone" in codes(moves.plan_undo(moves.last_undoable()))
    (home / "work/c").write_text("c")
    files = home / ".local/share/Trash/files"
    files.rmdir()
    files.symlink_to(tmp_path)
    assert "trash-is-symlink" in codes(moves.plan_trash([home / "work/c"], index=None))


@pytest.mark.parametrize("stage", ["before-syscall", "changed"])
def test_a_crash_while_trashing_leaves_a_consistent_trash(home, monkeypatch, stage) -> None:
    crash_at(monkeypatch, stage)
    with pytest.raises(Crash):
        run(moves.plan_trash([home / "work/a.txt"], index=None))
    found = moves.pending_recovery()[0]
    info = home / ".local/share/Trash/info/a.txt.trashinfo"
    done = stage == "changed"
    assert found.done == ((0,) if done else ()) and info.exists() == done and (home / "work/a.txt").exists() != done


@pytest.fixture
def drive(home, tmp_path, monkeypatch):
    """A folder that reports itself as a separate filesystem."""
    base = tmp_path / "drive"
    base.mkdir()
    real = os.lstat

    def lstat(path, *a, **k):
        st = real(path, *a, **k)
        if os.fspath(path).startswith(str(base)):
            values = list(st)
            values[2] = st.st_dev + 1
            return os.stat_result(values)
        return st

    monkeypatch.setattr(os, "lstat", lstat)
    zones = default_zones()
    zones.drives = (str(tmp_path),)
    return base, zones


def test_a_move_to_another_drive_copies_checks_trashes_and_undoes(home, drive) -> None:
    base, zones = drive
    (home / "work/folder").mkdir()
    (home / "work/folder/in").write_text("in\n")
    (home / "work/folder/link").symlink_to("in")
    plan = moves.plan_move([home / "work/folder"], base, index=None, zones=zones)
    assert plan.ok and {"other-drive", "cross-device"} <= plan.acks_needed
    assert run(plan, zones=zones).complete
    assert (base / "folder/in").read_text() == "in\n" and os.readlink(base / "folder/link") == "in"
    assert not (home / "work/folder").exists() and (home / ".local/share/Trash/files/folder/in").exists()
    assert [p.name for p in base.iterdir() if p.name.startswith(".aether")] == []


def test_a_copy_that_does_not_match_leaves_the_original(home, drive, monkeypatch) -> None:
    base, zones = drive
    seen = iter(["one", "two", "one"])
    monkeypatch.setattr(crossdrive, "manifest", lambda _p: next(seen))
    result = run(moves.plan_move([home / "work/a.txt"], base, index=None, zones=zones), zones=zones)
    assert not result.complete and (home / "work/a.txt").exists() and list(base.iterdir()) == []


def test_places_that_are_not_drives_stay_refused(home) -> None:
    for where in ("/tmp", "/etc"):
        assert "outside-home" in codes(moves.plan_move([home / "work/a.txt"], where, index=None))


@pytest.fixture
def pointing(home, tmp_path):
    """A moved file named by a note, a link, a secret file and a hidden config."""
    (home / "work/note.md").write_text(f"see {home}/work/a.txt and ~/work/a.txt\nnot ~/work/a.txt.bak\r\nend")
    (home / "work/link").symlink_to(home / "work/a.txt")
    (home / "work/.env").write_text("P=~/work/a.txt\n")
    index = RefIndex(tmp_path / "refs.db", root=home)
    index.build(use_rg=False)
    return home, index


def test_nothing_is_updated_unless_chosen(pointing) -> None:
    home, index = pointing
    before = (home / "work/note.md").read_bytes()
    plan = moves.plan_move([home / "work/a.txt"], home / "work/dest", index=index)
    assert len(plan.offers) == 2 and run(plan).complete
    assert (home / "work/note.md").read_bytes() == before


def test_chosen_updates_change_only_the_old_path_and_undo(pointing) -> None:
    home, index = pointing
    before, secret = (home / "work/note.md").read_bytes(), (home / "work/.env").read_bytes()
    plan = moves.with_updates(moves.plan_move([home / "work/a.txt"], home / "work/dest", index=index), "all")
    assert run(plan).complete
    assert (home / "work/note.md").read_bytes() == (
        f"see {home}/work/dest/a.txt and ~/work/dest/a.txt\nnot ~/work/a.txt.bak\r\nend".encode())
    assert os.readlink(home / "work/link") == str(home / "work/dest/a.txt")
    assert (home / "work/.env").read_bytes() == secret
    assert run(moves.plan_undo(moves.last_undoable())).complete
    assert (home / "work/note.md").read_bytes() == before
    assert os.readlink(home / "work/link") == str(home / "work/a.txt")


def test_a_file_edited_since_the_plan_is_not_overwritten(pointing) -> None:
    home, index = pointing
    plan = moves.with_updates(moves.plan_move([home / "work/a.txt"], home / "work/dest", index=index), "all")
    (home / "work/note.md").write_text("new words\n")
    stale(plan, "pointer-file-changed")
    assert (home / "work/note.md").read_text() == "new words\n" and (home / "work/a.txt").exists()


def test_relative_links_in_a_moved_folder_are_offered_a_fix(home) -> None:
    (home / "work/folder").mkdir()
    (home / "work/folder/out").symlink_to("../a.txt")
    (home / "work/dest/deeper").mkdir()
    plan = moves.with_updates(moves.plan_move([home / "work/folder"], home / "work/dest/deeper", index=None), "all")
    assert run(plan).complete
    assert (home / "work/dest/deeper/folder/out").read_text() == "a\n"
    assert run(moves.plan_undo(moves.last_undoable())).complete
    assert os.readlink(home / "work/folder/out") == "../a.txt"


def test_a_later_edit_is_kept_and_the_rest_still_undoes(pointing) -> None:
    home, index = pointing
    assert run(moves.with_updates(moves.plan_move([home / "work/a.txt"], home / "work/dest", index=index),
                                  "all")).complete
    (home / "work/note.md").write_text("mine now\n")
    undo = moves.plan_undo(moves.last_undoable())
    assert undo.ok and "edited-since" in undo.acks_needed
    assert run(undo).complete and (home / "work/a.txt").exists()
    assert (home / "work/note.md").read_text() == "mine now\n"


# --- from the second safety review ----------------------------------------------------------------
def test_a_file_that_outgrows_the_edit_limit_is_never_cut_short(pointing) -> None:
    home, index = pointing
    plan = moves.with_updates(moves.plan_move([home / "work/a.txt"], home / "work/dest", index=index), "all")
    big = (home / "work/note.md").read_bytes() + b"x" * 1_100_000
    (home / "work/note.md").write_bytes(big)
    stale(plan, "pointer-file-changed")
    assert (home / "work/note.md").read_bytes() == big


@pytest.mark.parametrize("rel", [".local/share/kwalletd", ".aws", ".config/gh", ".netrc", ".mozilla"])
def test_password_stores_are_refused(home, rel) -> None:
    (home / rel).mkdir(parents=True)
    assert "protected-zone" in codes(move(home, rel))


def test_a_file_another_program_holds_is_not_edited(pointing) -> None:
    home, index = pointing
    plan = moves.plan_move([home / "work/a.txt"], home / "work/dest", index=index)
    holder = subprocess.Popen(["sleep", "30"], stdin=(home / "work/note.md").open())
    try:
        assert "in-use" in codes(moves.with_updates(plan, "all"))
    finally:
        holder.kill()
        holder.wait()


def test_an_original_that_cannot_be_trashed_leaves_no_second_copy(home, drive, monkeypatch) -> None:
    base, zones = drive
    real = fsops.rename_noreplace

    def refuse_trash(src_fd, name, dst_fd, new):
        if "Trash" in os.readlink(f"/proc/self/fd/{dst_fd}"):
            raise OSError("no")
        real(src_fd, name, dst_fd, new)

    monkeypatch.setattr(fsops, "rename_noreplace", refuse_trash)
    result = run(moves.plan_move([home / "work/a.txt"], base, index=None, zones=zones), zones=zones)
    assert not result.complete and (home / "work/a.txt").exists() and list(base.iterdir()) == []
    assert not list((home / ".local/share/Trash/info").iterdir())


def test_a_drive_trash_open_to_others_is_not_used(tmp_path) -> None:
    root = tmp_path / f".Trash-{os.getuid()}"
    (root / "files").mkdir(parents=True)
    (root / "files").chmod(0o777)
    assert trash.linked(str(root / "files/x")) == str(root / "files")


@pytest.mark.parametrize("stage", ["before-syscall", "begun"])
def test_an_interrupted_edit_leaves_no_temporary_copy(pointing, monkeypatch, stage) -> None:
    home, index = pointing
    plan = moves.with_updates(moves.plan_move([home / "work/a.txt"], home / "work/dest", index=index), "all")
    crash_at(monkeypatch, stage, next(n for n, op in enumerate(plan.ops) if isinstance(op, EditOp)))
    with pytest.raises(Crash):
        run(plan)
    batch = moves.pending_recovery()[0].batch_id
    (home / f"work/note.md.aether-tmp-{batch}").write_text("left behind")
    moves.pending_recovery()
    assert not list((home / "work").glob("*.aether-tmp-*"))


# --- protected folders, the organiser and emptying the Trash ----------------------------------------
def test_a_protected_folder_asks_both_ways_until_unprotected(home) -> None:
    (home / "work/keep").mkdir()
    prefs.protect(str(home / "work/keep"))
    assert "protected-folder" in move(home, "work/a.txt", "work/keep").acks_needed
    assert "protected-folder" in move(home, "work/keep").acks_needed
    prefs.protect(str(home / "work/keep"), False)
    assert "protected-folder" not in move(home, "work/keep").acks_needed


def repo(home, name: str, **files) -> Path:
    base = home / "work" / name
    (base / ".git").mkdir(parents=True)
    for key, text in files.items():
        (base / f"{key}.md").write_text(text)
    return base


def test_organise_links_identical_files_leaves_different_ones_and_undoes(home) -> None:
    same = repo(home, "same", AGENTS="rules\n", CLAUDE="rules\n", GEMINI="other\n")
    only = repo(home, "only", CLAUDE="mine\n")
    plan = moves.plan_organise(home / "work")
    assert plan.ok and run(plan).complete
    assert os.readlink(same / "CLAUDE.md") == "AGENTS.md" and (same / "GEMINI.md").read_text() == "other\n"
    assert not (same / "GEMINI.md").is_symlink()
    assert os.readlink(only / "CLAUDE.md") == "AGENTS.md" and (only / "AGENTS.md").read_text() == "mine\n"
    assert run(moves.plan_undo(moves.last_undoable())).complete
    assert not (same / "CLAUDE.md").is_symlink() and (same / "CLAUDE.md").read_text() == "rules\n"
    assert (only / "CLAUDE.md").read_text() == "mine\n" and not (only / "AGENTS.md").exists()


def test_a_crash_between_trash_and_link_can_be_rolled_back(home, monkeypatch) -> None:
    base = repo(home, "r", AGENTS="rules\n", CLAUDE="rules\n")
    crash_at(monkeypatch, "begun", 1)
    with pytest.raises(Crash):
        run(moves.plan_organise(base))
    monkeypatch.setattr(engine, "_hook", lambda *_: None)
    batch = moves.pending_recovery()[0].batch_id
    assert run(moves.plan_recover(batch, "rollback")).complete
    assert (base / "CLAUDE.md").read_text() == "rules\n" and not (base / "CLAUDE.md").is_symlink()


def aged(home, name: str, days: int, mark: bool = True) -> None:
    root = home / ".local/share/Trash"
    (root / "files").mkdir(parents=True, exist_ok=True)
    (root / "info").mkdir(exist_ok=True)
    (root / "files" / name).mkdir()
    (root / "files" / name / "in").write_text("x" * 10)
    when = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - days * 86400))
    (root / "info" / f"{name}.trashinfo").write_text(
        f"[Trash Info]\nPath={home}/{name}\nDeletionDate={when}\n" + (trash.MARK + "\n" if mark else ""))


def test_emptying_deletes_only_the_old_items_that_were_shown(home) -> None:
    aged(home, "old", 40)
    aged(home, "new", 2)
    (home / "outside").write_text("keep")
    (home / ".local/share/Trash/files/old/link").symlink_to(home / "outside")
    chosen = upkeep.older_than(30)
    assert [os.path.basename(i.path) for i in chosen] == ["old"]
    assert upkeep.purge(chosen, confirm="nope")[0] == []
    done, left = upkeep.purge(chosen, confirm=upkeep.plan_id(chosen))
    assert len(done) == 1 and not left and (home / "outside").read_text() == "keep"
    files = home / ".local/share/Trash/files"
    assert [p.name for p in files.iterdir()] == ["new"]


def test_automatic_emptying_is_off_and_then_takes_only_what_aether_trashed(home) -> None:
    aged(home, "ours", 40)
    aged(home, "theirs", 40, mark=False)
    assert upkeep.auto_empty() == []
    prefs.save(auto_empty=True, trash_days=30)
    assert [os.path.basename(i.path) for i in upkeep.auto_empty()] == ["ours"]
    assert (home / ".local/share/Trash/files/theirs").exists()


def test_what_aether_trashes_is_marked_as_its_own(home) -> None:
    assert run(moves.plan_trash([home / "work/a.txt"], index=None)).complete
    assert [i.by_aether for i in upkeep.items()] == [True]


def test_emptying_never_reaches_onto_another_filesystem(home, monkeypatch) -> None:
    aged(home, "old", 40)
    inner = home / ".local/share/Trash/files/old/mounted"
    inner.mkdir()
    (inner / "precious").write_text("keep")
    real = os.lstat

    def lstat(path, *a, **k):
        st = real(path, *a, **k)
        if os.fspath(path) == str(inner):
            values = list(st)
            values[2] = st.st_dev + 1
            return os.stat_result(values)
        return st

    chosen = upkeep.older_than(30)
    monkeypatch.setattr(os, "lstat", lstat)
    done, left = upkeep.purge(chosen, confirm=upkeep.plan_id(chosen))
    assert not done and "another filesystem" in left[0] and (inner / "precious").exists()


def test_a_master_edited_after_the_plan_stops_the_organiser(home) -> None:
    base = repo(home, "r", AGENTS="rules\n", CLAUDE="rules\n")
    plan = moves.plan_organise(base)
    (base / "AGENTS.md").write_text("new rules\n")
    stale(plan, "source-changed")
    assert not (base / "CLAUDE.md").is_symlink()


def test_shell_history_and_program_data_are_never_offered_for_editing(home, tmp_path) -> None:
    line = f"cat {home}/work/a.txt\n"
    for rel in (".local/share/fish/fish_history", ".local/share/klipper/data/clip", "work/.bash_history"):
        (home / rel).parent.mkdir(parents=True, exist_ok=True)
        (home / rel).write_text(line)
    index = RefIndex(tmp_path / "refs.db", root=home)
    index.build(use_rg=False)
    plan = moves.plan_move([home / "work/a.txt"], home / "work/dest", index=index)
    assert not plan.offers
