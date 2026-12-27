"""Copy to phone (aether/moves/phone.py). A folder under tmp_path stands in for the phone's storage."""
from __future__ import annotations

import errno
import os

import pytest

from aether import moves
from aether.moves import kdeconnect, phone


class Crash(BaseException):
    pass


@pytest.fixture
def home(tmp_path, monkeypatch):
    base = tmp_path / "home"
    (base / "work/folder/deep").mkdir(parents=True)
    (base / "work/a.txt").write_text("a\n")
    (base / "work/folder/one").write_text("one\n" * 400)
    (base / "work/folder/deep/two").write_text("two\n")
    monkeypatch.setenv("HOME", str(base))
    for var, rel in (("XDG_DATA_HOME", ".local/share"), ("XDG_STATE_HOME", ".local/state"),
                     ("XDG_CACHE_HOME", ".cache"), ("XDG_CONFIG_HOME", ".config")):
        monkeypatch.setenv(var, str(base / rel))
    return base


@pytest.fixture
def card(tmp_path, monkeypatch):
    """The phone's storage, mounted."""
    mount = tmp_path / "run/phone"
    storage = mount / phone.STORAGE
    (storage / "Download").mkdir(parents=True)
    mounted = [str(mount)]
    monkeypatch.setattr(phone, "mounts", lambda: list(mounted))
    real_symlink = os.symlink

    def no_links(src, dst, *args, **kwargs):
        assert not str(dst).startswith(str(mount)), "the phone cannot hold links"
        real_symlink(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "symlink", no_links)

    class Card:
        root = storage / "Download"

        def unplug(self):
            mounted.clear()

        def plug(self):
            mounted[:] = [str(mount)]

    return Card()


def plan(home, card, *names):
    return moves.plan_phone_copy([home / "work" / n for n in names or ("a.txt",)], card.root)


def run(p, **kw):
    return moves.apply(p, confirm=p.plan_id, acks=p.acks_needed, **kw)


def refused(p) -> set[str]:
    return {i.code for i in p.issues if i.level == "refuse"}


def crash_after(monkeypatch, n):
    def hook(stage, i):
        if i == n:
            raise Crash

    monkeypatch.setattr(phone, "_hook", hook)


def test_copies_checks_and_keeps_the_original(home, card) -> None:
    p = plan(home, card, "a.txt", "folder")
    assert p.ok and not p.acks_needed
    assert run(p).complete
    assert (card.root / "folder/deep/two").read_text() == "two\n"
    assert (card.root / "a.txt").stat().st_mtime_ns == (home / "work/a.txt").stat().st_mtime_ns
    assert (home / "work/a.txt").exists() and (home / "work/folder/one").exists()
    assert moves.last_undoable() is None and not moves.pending_recovery()


def test_the_original_is_trashed_only_when_chosen_and_undo_leaves_the_phone_copy(home, card) -> None:
    p = moves.with_updates(plan(home, card, "a.txt", "folder"), "all")
    assert [type(o).__name__ for o in p.ops] == ["PhoneCopyOp", "PhoneCopyOp", "TrashOp", "TrashOp"]
    assert run(p).complete and not (home / "work/a.txt").exists()
    back = moves.plan_undo(moves.last_undoable())
    assert "phone-copy-stays" in back.acks_needed
    assert run(back).complete
    assert (home / "work/a.txt").read_text() == "a\n" and (card.root / "a.txt").exists()


def test_nothing_is_trashed_when_a_copy_fails(home, card, monkeypatch) -> None:
    p = moves.with_updates(plan(home, card, "a.txt", "folder"), "all")

    def hook(stage, i):
        if i == 2:
            raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(phone, "_hook", hook)
    assert not run(p).complete
    assert (home / "work/a.txt").exists() and (home / "work/folder/one").exists()
    assert not (card.root / "folder").exists() and not moves.pending_recovery()


@pytest.mark.parametrize("name", ["a.txt", "A.TXT"])
def test_an_existing_name_is_refused_whatever_its_capitals(home, card, name) -> None:
    (card.root / name).write_text("mine\n")
    assert "dest-exists" in refused(plan(home, card))
    assert (card.root / name).read_text() == "mine\n"


def test_a_name_that_appears_after_the_plan_is_left_alone(home, card) -> None:
    p = plan(home, card)
    (card.root / "a.txt").write_text("mine\n")
    with pytest.raises(moves.PlanStale):
        run(p)
    assert (card.root / "a.txt").read_text() == "mine\n"


@pytest.mark.parametrize(("name", "code"), [("what?.txt", "phone-bad-name"), ("id_rsa", "phone-secret"),
                                            (".env", "phone-secret")])
def test_names_the_phone_must_not_get(home, card, name, code) -> None:
    (home / "work/folder" / name).write_text("x\n")
    assert code in refused(plan(home, card, "folder"))


def test_links_case_twins_and_size_are_refused(home, card, monkeypatch) -> None:
    (home / "work/folder/link").symlink_to("one")
    (home / "work/folder/ONE").write_text("x\n")
    assert {"phone-symlink", "phone-case-collision"} <= refused(plan(home, card, "folder"))
    monkeypatch.setattr(phone, "MAX_BYTES", 3)
    assert "phone-too-big" in refused(plan(home, card, "a.txt", "folder/one"))


def test_credential_shaped_text_and_the_executable_bit_need_a_yes(home, card) -> None:
    (home / "work/notes").write_text("token = " + "x1" * 20 + "\n")
    (home / "work/notes").chmod(0o755)
    p = plan(home, card, "notes")
    assert p.ok and {"phone-looks-secret", "phone-exec-lost"} <= p.acks_needed


def test_only_a_mounted_phone_is_a_destination(home, card, tmp_path) -> None:
    assert "phone-not-mounted" in refused(moves.plan_phone_copy([home / "work/a.txt"], tmp_path))
    p = plan(home, card)
    card.unplug()
    with pytest.raises(moves.PlanStale):
        run(p)


def test_keys_are_never_copied(home, card) -> None:
    (home / ".ssh").mkdir()
    (home / ".ssh/config").write_text("x\n")
    assert "protected-zone" in refused(moves.plan_phone_copy([home / ".ssh"], card.root))


def test_cancel_takes_back_what_was_written(home, card) -> None:
    said = []
    result = run(plan(home, card, "folder"), cancel=lambda: len(said) > 2, on_progress=said.append)
    assert not result.complete and "cancelled" in result.steps[0].error
    assert not list(card.root.iterdir()) and not moves.pending_recovery()


def test_a_copy_that_reads_back_wrong_is_taken_back(home, card, monkeypatch) -> None:
    def hook(stage, i):
        (card.root / "a.txt").write_text("damaged\n")

    monkeypatch.setattr(phone, "_hook", hook)
    result = run(plan(home, card))
    assert not result.complete and "read back" in result.steps[0].error and not list(card.root.iterdir())


@pytest.mark.parametrize("at", [0, 1, 2, 3])
@pytest.mark.parametrize("action", ["finish", "rollback"])
def test_recovery_after_a_crash_at_any_write(home, card, monkeypatch, at, action) -> None:
    p = plan(home, card, "folder")
    crash_after(monkeypatch, at)
    with pytest.raises(Crash):
        run(p)
    monkeypatch.setattr(phone, "_hook", lambda *a: None)
    found = moves.pending_recovery()[0]
    assert found.not_done == (0,)
    again = moves.plan_recover(found.batch_id, action)
    assert again.ok and run(again).complete
    assert (card.root / "folder/deep/two").exists() == (action == "finish")
    assert action == "finish" or not (card.root / "folder").exists()
    assert not moves.pending_recovery() and (home / "work/folder/one").exists()


def test_recovery_removes_only_what_is_the_start_of_the_original(home, card, monkeypatch) -> None:
    p = plan(home, card, "folder")
    crash_after(monkeypatch, 3)
    with pytest.raises(Crash):
        run(p)
    monkeypatch.setattr(phone, "_hook", lambda *a: None)
    (card.root / "folder/one").write_text("someone else's\n")
    (card.root / "folder/new-from-phone").write_text("keep\n")
    again = moves.plan_recover(moves.pending_recovery()[0].batch_id, "rollback")
    assert "phone-left" in again.acks_needed
    run(again)
    assert sorted(x.name for x in (card.root / "folder").iterdir()) == ["new-from-phone", "one"]


def test_unplugging_mid_copy_keeps_the_batch_open(home, card, monkeypatch) -> None:
    def hook(stage, i):
        if i == 1:
            card.unplug()
            raise OSError(errno.ENOTCONN, "Transport endpoint is not connected")

    monkeypatch.setattr(phone, "_hook", hook)
    result = run(plan(home, card, "folder"))
    assert not result.complete and "Interrupted" in result.steps[0].error
    found = moves.pending_recovery()[0]
    assert "phone-not-mounted" in refused(moves.plan_recover(found.batch_id, "rollback"))
    card.plug()
    monkeypatch.setattr(phone, "_hook", lambda *a: None)
    assert run(moves.plan_recover(found.batch_id, "finish")).complete
    assert (card.root / "folder/deep/two").read_text() == "two\n" and not moves.pending_recovery()


def dead_link(monkeypatch, card):
    """The mount is still listed but every call on it fails, as a dropped sshfs does. Returns a repair."""
    real = {name: getattr(os, name) for name in ("lstat", "unlink", "rmdir", "mkdir", "listdir")}
    for name, call in real.items():
        def broken(path, *a, _call=call, **k):
            if str(path).startswith(str(card.root)):
                raise OSError(errno.ENOTCONN, "Transport endpoint is not connected")
            return _call(path, *a, **k)

        monkeypatch.setattr(os, name, broken)
    return lambda: [monkeypatch.setattr(os, name, call) for name, call in real.items()]


def test_a_dead_link_leaves_the_batch_open_until_it_is_really_cleared(home, card, monkeypatch) -> None:
    repair = []

    def hook(stage, i):
        if (stage, i) == ("wrote", 1):
            repair.append(dead_link(monkeypatch, card))
            raise OSError(errno.ENOTCONN, "Transport endpoint is not connected")

    monkeypatch.setattr(phone, "_hook", hook)
    result = run(plan(home, card, "folder"))
    assert not result.complete and "Interrupted" in result.steps[0].error
    batch = moves.pending_recovery()[0].batch_id
    assert "phone-unreadable" in refused(moves.plan_recover(batch, "rollback"))
    repair[0]()
    ready = moves.plan_recover(batch, "rollback")
    dead = dead_link(monkeypatch, card)          # it drops again between the plan and Apply
    with pytest.raises(moves.PlanStale):
        run(ready)
    dead()
    assert [f.batch_id for f in moves.pending_recovery()] == [batch]
    monkeypatch.setattr(phone, "_hook", lambda *a: None)
    assert run(moves.plan_recover(batch, "rollback")).complete
    assert not list(card.root.iterdir()) and not moves.pending_recovery()


def test_a_clear_up_that_fails_keeps_the_record(home, card, monkeypatch) -> None:
    crash_after(monkeypatch, 3)
    with pytest.raises(Crash):
        run(plan(home, card, "folder"))
    monkeypatch.setattr(phone, "_hook", lambda *a: None)
    batch = moves.pending_recovery()[0].batch_id
    ready = moves.plan_recover(batch, "rollback")
    real = os.unlink

    def stuck(path, *a, **k):
        if str(path).startswith(str(card.root)):
            raise OSError(errno.EIO, "Input/output error")
        real(path, *a, **k)

    monkeypatch.setattr(os, "unlink", stuck)
    assert not run(ready).complete
    assert [f.batch_id for f in moves.pending_recovery()] == [batch]
    monkeypatch.setattr(os, "unlink", real)
    assert run(moves.plan_recover(batch, "rollback")).complete and not moves.pending_recovery()


def test_recovery_keeps_a_file_it_never_confirmed_it_made(home, card, monkeypatch) -> None:
    def hook(stage, i):
        if stage == "created":
            raise Crash

    monkeypatch.setattr(phone, "_hook", hook)
    with pytest.raises(Crash):
        run(plan(home, card))
    monkeypatch.setattr(phone, "_hook", lambda *a: None)
    batch = moves.pending_recovery()[0].batch_id
    journal_file = next((home / ".local/state/aether/moves").glob("*/journal.jsonl"))
    lines = journal_file.read_text().splitlines()
    journal_file.write_text("\n".join(x for x in lines if '"made"' not in x) + "\n")
    (card.root / "a.txt").write_text("a\n")          # someone else's identical copy
    again = moves.plan_recover(batch, "rollback")
    assert "phone-left" in again.acks_needed
    run(again)
    assert (card.root / "a.txt").read_text() == "a\n"


@pytest.mark.parametrize("interrupted", [False, True])
def test_an_original_edited_after_its_copy_is_not_trashed(home, card, monkeypatch, interrupted) -> None:
    p = moves.with_updates(plan(home, card, "folder", "a.txt"), "all")

    def hook(stage, i):
        if stage == "wrote" and (card.root / "a.txt").exists():       # folder/ is copied and checked
            (home / "work/folder/one").write_text("edited\n")
            if interrupted:
                raise Crash

    monkeypatch.setattr(phone, "_hook", hook)
    if interrupted:
        with pytest.raises(Crash):
            run(p)
        monkeypatch.setattr(phone, "_hook", lambda *a: None)
        result = run(moves.plan_recover(moves.pending_recovery()[0].batch_id, "finish"))
    else:
        result = run(p)
    assert not result.complete and (home / "work/folder/one").read_text() == "edited\n"


def test_every_path_behind_a_yes_is_listed(home, card) -> None:
    for name in ("one.cfg", "two.cfg"):
        (home / "work/folder" / name).write_text("token = " + "x1" * 20 + "\n")
    listed = [i.path for i in plan(home, card, "folder").issues if i.code == "phone-looks-secret"]
    assert len(listed) == 2
    (home / "work/folder/logins.json").write_text("{}\n")
    assert "phone-secret" in refused(plan(home, card, "folder"))


def test_only_sshfs_counts_as_a_phone(tmp_path, monkeypatch) -> None:
    info = tmp_path / "mountinfo"
    info.write_text("1 2 0:1 / /run/user/1000/abc rw - fuse.sshfs kdeconnect@x:/ rw\n"
                    "3 2 0:2 / /mnt/usb rw - ext4 /dev/sda1 rw\n")
    monkeypatch.setattr(phone, "MOUNTINFO", str(info))
    assert phone.mounts() == ["/run/user/1000/abc"]
    assert phone.storage_of("/run/user/1000/abc/storage/emulated/0/x")
    assert not phone.storage_of("/run/user/1000/abc/data") and not phone.storage_of("/mnt/usb/storage/emulated/0")


def test_kde_connect_mounts_only_when_asked(tmp_path, monkeypatch) -> None:
    storage = tmp_path / "m" / phone.STORAGE
    storage.mkdir(parents=True)
    monkeypatch.setattr(phone, "mounts", lambda: [str(tmp_path / "m")])
    calls = []

    def fake(path, interface, method, *args, **kwargs):
        calls.append(method)
        return {"deviceNames": [{"abc_1": "Pixel", "../x": "odd"}], "isMounted": [False], "mountAndWait": [True],
                "mountPoint": [str(tmp_path / "m") + "/"]}[method]

    monkeypatch.setattr(kdeconnect, "_call", fake)
    assert kdeconnect.phones() == {"abc_1": "Pixel"} and calls == ["deviceNames"]
    assert kdeconnect.storage("abc_1") == str(storage) and "mountAndWait" in calls


def test_no_kde_connect_means_no_phones() -> None:
    assert kdeconnect.phones() == {}


# --- the Map and the command line -----------------------------------------------------------------
@pytest.fixture
def paired(card, monkeypatch):
    monkeypatch.setattr(kdeconnect, "phones", lambda: {"abc": "Pixel"})
    monkeypatch.setattr(kdeconnect, "storage", lambda device: str(card.root.parent))
    return card


def test_the_map_offers_the_phone_and_copies_only_on_apply(qapp, home, paired, tmp_path, monkeypatch, settings,
                                                           theme) -> None:
    from aether.core.bus import SignalBus
    from aether.ui.views import map as map_view

    monkeypatch.setattr(map_view, "pick_folder", lambda parent, title, start: start)
    view = map_view.MapView(settings, theme, SignalBus(), root=str(home / "work"), refs_db=tmp_path / "none.db")
    view.follow = lambda _folder: False

    def settle():
        for _ in range(3):
            assert view.wait()
            qapp.processEvents()

    view.show()
    settle()
    assert view.action_buttons["phone"].isVisible()
    names = [n.name for _r, n in view._map.boxes()]
    view._map.select_index(names.index("a.txt"))
    view.action_buttons["phone"].click()
    settle()
    dialog = view.plan_dialog
    assert dialog is not None and dialog.plan.kind == "phone-copy"
    assert [b.text() for b in dialog.update_boxes.values()][0].endswith("to the Trash")
    assert not any(b.isChecked() for b in dialog.update_boxes.values())
    assert not (paired.root / "a.txt").exists()
    dialog.apply_button.click()
    settle()
    assert (paired.root / "a.txt").read_text() == "a\n" and (home / "work/a.txt").exists()
    assert "Copied to the phone" in view._status.text()
    view.close()


def test_without_a_phone_there_is_no_button(qapp, home, settings, theme, tmp_path) -> None:
    from aether.core.bus import SignalBus
    from aether.ui.views.map import MapView

    view = MapView(settings, theme, SignalBus(), root=str(home / "work"), refs_db=tmp_path / "none.db")
    view.follow = lambda _folder: False
    view.show()
    assert view.wait()
    qapp.processEvents()
    assert not view.action_buttons["phone"].isVisible()
    view.close()


def test_the_command_line_plans_then_copies(home, paired, capsys) -> None:
    from aether import toolcli

    assert toolcli.run(["cp", "--phone", str(home / "work/a.txt")]) == 0
    said = capsys.readouterr().out
    assert "originals are kept" in said and not (paired.root / "a.txt").exists()
    plan_id = said.split("--apply ")[1].split()[0]
    assert toolcli.run(["cp", "--phone", "--apply", plan_id]) == 0
    assert (paired.root / "a.txt").exists() and (home / "work/a.txt").exists()
