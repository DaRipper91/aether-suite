"""The Map's plan dialog and the actions behind it."""
from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from aether import moves
from aether.ui.views.map_moves import PlanDialog


@pytest.fixture
def home(tmp_path, monkeypatch):
    base = tmp_path / "home"
    (base / "work/dest").mkdir(parents=True)
    (base / ".claude").mkdir()
    (base / "work/a.txt").write_text("a\n")
    (base / "work/link").symlink_to(base / "work/a.txt")
    monkeypatch.setenv("HOME", str(base))
    for var, rel in (("XDG_DATA_HOME", ".local/share"), ("XDG_STATE_HOME", ".local/state"),
                     ("XDG_CACHE_HOME", ".cache"), ("XDG_CONFIG_HOME", ".config")):
        monkeypatch.setenv(var, str(base / rel))
    return base


def test_apply_stays_off_until_each_approval_is_ticked(qapp, home) -> None:
    plan = moves.plan_move([home / "work/a.txt"], home / ".claude", index=None)
    dialog = PlanDialog(plan)
    assert not dialog.apply_button.isEnabled()
    for box in dialog.ack_boxes.values():
        box.setChecked(True)
    assert dialog.apply_button.isEnabled() and dialog.acks() == plan.acks_needed
    dialog.close()


def test_a_refused_plan_cannot_be_applied(qapp, home) -> None:
    dialog = PlanDialog(moves.plan_move([home / "work/a.txt"], "/etc", index=None))
    for box in dialog.ack_boxes.values():
        box.setChecked(True)
    assert not dialog.apply_button.isEnabled()
    dialog.close()


def test_updates_start_unticked_and_ticking_one_changes_the_plan(qapp, home, tmp_path) -> None:
    (home / "work/folder").mkdir()
    (home / "work/folder/out").symlink_to("../a.txt")
    (home / "work/dest/deeper").mkdir()
    dialog = PlanDialog(moves.plan_move([home / "work/folder"], home / "work/dest/deeper", index=None))
    assert dialog.update_boxes and not any(b.isChecked() for b in dialog.update_boxes.values())
    before = dialog.plan.plan_id
    dialog.update_boxes["1"].setChecked(True)
    assert dialog.plan.plan_id != before and len(dialog.plan.ops) == 2
    dialog.close()


def test_the_delete_key_plans_a_trash_and_applies_only_on_apply(qapp, home, tmp_path, settings, theme) -> None:
    from aether.core.bus import SignalBus
    from aether.ui.views.map import MapView

    view = MapView(settings, theme, SignalBus(), root=str(home / "work"), refs_db=tmp_path / "none.db")
    view.follow = lambda _folder: False
    view.rescan()
    assert view.wait()
    qapp.processEvents()
    names = [n.name for _r, n in view._map.boxes()]
    view._map.select_index(names.index("a.txt"))
    QTest.keyClick(view._map, Qt.Key.Key_Delete)
    assert view.wait()
    qapp.processEvents()
    assert view.plan_dialog is not None and view.plan_dialog.plan.kind == "trash"
    assert (home / "work/a.txt").exists()
    for box in view.plan_dialog.ack_boxes.values():
        box.setChecked(True)
    view.plan_dialog.apply_button.click()
    assert view.wait()
    qapp.processEvents()
    assert not (home / "work/a.txt").exists()
    view.close()


def test_an_approval_is_asked_again_when_an_update_adds_paths(qapp, home, tmp_path) -> None:
    from aether.refs.index import RefIndex

    (home / ".config").mkdir()
    (home / ".config/app.conf").write_text("f=~/work/a.txt\n")
    index = RefIndex(tmp_path / "r.db", root=home)
    index.build(use_rg=False)
    dialog = PlanDialog(moves.plan_move([home / "work/a.txt"], home / ".claude", index=index))
    assert dialog.update_boxes
    dialog.ack_boxes["hidden-place"].setChecked(True)
    for box in dialog.update_boxes.values():
        box.setChecked(True)
    assert any(i.path.endswith("app.conf") for i in dialog.plan.issues)
    assert not dialog.ack_boxes["hidden-place"].isChecked() and not dialog.apply_button.isEnabled()
    dialog.close()


def test_the_cleanup_dialog_deletes_only_on_the_button(qapp, home) -> None:
    from aether.ui.views.map_trash import TrashDialog

    root = home / ".local/share/Trash"
    (root / "files").mkdir(parents=True)
    (root / "info").mkdir()
    (root / "files/old").write_text("x")
    (root / "info/old.trashinfo").write_text("[Trash Info]\nPath=/x/old\nDeletionDate=2000-01-01T00:00:00\n"
                                             "X-Aether=1\n")
    dialog = TrashDialog()
    assert (root / "files/old").exists() and dialog.delete.text() == "Delete 1 forever"
    assert not dialog.delete.isDefault() and not dialog.delete.autoDefault()
    dialog.delete.click()
    assert not (root / "files/old").exists()
    dialog.close()


def test_every_entry_stays_readable_when_one_dwarfs_the_rest(qapp, theme) -> None:
    from aether.mapview.scan import Node
    from aether.ui.views.map import MIN_H, MIN_W, TreemapWidget

    children = [Node("/x/big", "big", "dir", 10**10)]
    children += [Node(f"/x/s{n}", f"small-{n}", "dir", 1000) for n in range(80)]
    widget = TreemapWidget(theme)
    widget.resize(700, 400)
    widget.show_folder(Node("/x", "x", "dir", 10**10, children=children))
    boxes = widget.boxes()
    assert len(boxes) == 81
    for index, (rect, _node) in enumerate(boxes):
        assert rect.height() >= (MIN_H if index < widget._big else 24) and rect.width() >= MIN_W
    widget.select_index(80)                                   # the last row scrolls into view
    last = widget.boxes()[80][0]
    assert last.top() >= 0 and last.bottom() <= 400


def test_why_apply_is_off_is_said_beside_the_button(qapp, home) -> None:
    dialog = PlanDialog(moves.plan_move([home / "work/a.txt"], home / ".claude", index=None))
    assert "tick" in dialog.why.text()
    for box in dialog.ack_boxes.values():
        box.setChecked(True)
    assert dialog.why.text() == ""
    refused = PlanDialog(moves.plan_move([home / "work/a.txt"], "/etc", index=None))
    assert refused.why.text().startswith("Apply is off.")


def test_pressing_ok_in_settings_without_changes_announces_nothing(qapp, settings) -> None:
    seen = []
    settings.changed.connect(lambda *a: seen.append(a))
    for category, key in (("general", "workspace_root"), ("appearance", "glass")):
        settings.set(category, key, settings.get(category, key))
    assert seen == []


def test_dragging_shows_what_is_held_and_escape_lets_go(qapp, theme) -> None:
    from PySide6.QtCore import QEvent, QPoint, QPointF
    from PySide6.QtGui import QMouseEvent

    from aether.mapview.scan import Node
    from aether.ui.views.map import TreemapWidget

    widget = TreemapWidget(theme)
    widget.resize(600, 300)
    widget.show_folder(Node("/x", "x", "dir", 20, children=[Node("/x/a", "a", "file", 10),
                                                            Node("/x/d", "d", "dir", 10)]))
    moved = []
    widget.dragged.connect(lambda a, b: moved.append((a.name, b.name)))
    start, end = (widget.boxes()[i][0].center() for i in (0, 1))

    def move(to: QPointF) -> None:
        event = QMouseEvent(QEvent.Type.MouseMove, to, widget.mapToGlobal(to), Qt.MouseButton.NoButton,
                            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        qapp.sendEvent(widget, event)

    def press_and_move() -> None:
        QTest.mousePress(widget, Qt.MouseButton.LeftButton, pos=start.toPoint())
        move(end)

    plain = widget.grab().toImage()
    press_and_move()
    assert widget.cursor().shape() == Qt.CursorShape.DragMoveCursor and widget.grab().toImage() != plain
    QTest.keyClick(widget, Qt.Key.Key_Escape)
    QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=end.toPoint())
    assert moved == [] and widget.cursor().shape() == Qt.CursorShape.ArrowCursor
    press_and_move()
    QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=QPoint(int(end.x()), int(end.y())))
    assert moved == [("a", "d")]


def test_protected_items_show_a_padlock_and_the_button_says_unprotect(qapp, home, tmp_path, settings, theme) -> None:
    from aether.core.bus import SignalBus
    from aether.ui.views.map import MapView

    view = MapView(settings, theme, SignalBus(), root=str(home / "work"), refs_db=tmp_path / "none.db")
    view.follow = lambda _folder: False
    view.rescan()
    assert view.wait()
    qapp.processEvents()
    view._map.resize(600, 300)
    names = [n.name for _r, n in view._map.boxes()]
    view._map.select_index(names.index("a.txt"))
    node = view._map.boxes()[names.index("a.txt")][1]
    plain = view._map.grab().toImage()
    view.act("protect")
    assert view._map.guard(node) == "protected" and view._map.grab().toImage() != plain
    assert view.action_buttons["protect"].text() == "Unprotect" and "Protected" in view._inspector.toPlainText()
    view.act("protect")
    assert view._map.guard(node) == "" and view.action_buttons["protect"].text() == "Protect"
    view.close()


def test_only_mounted_drives_are_offered_as_places() -> None:
    from aether.ui.views.map import drive_folders

    class Volume:
        def __init__(self, path: str) -> None:
            self.path = path

        def rootPath(self) -> str:  # noqa: N802 - Qt's spelling
            return self.path

    found = drive_folders([Volume(p) for p in ("/", "/home", "/run/media/u/STICK", "/mnt/disk", "/boot")])
    assert found == ["/mnt/disk", "/run/media/u/STICK"]


def test_a_file_dragged_from_outside_stays_accepted_while_it_moves(qapp, settings, theme, tmp_path) -> None:
    from PySide6.QtCore import QMimeData, QPoint, QUrl
    from PySide6.QtGui import QDragMoveEvent

    from aether.core.bus import SignalBus
    from aether.ui.views.map import MapView

    view = MapView(settings, theme, SignalBus(), root=str(tmp_path), refs_db=tmp_path / "none.db")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(tmp_path / "a"))])
    event = QDragMoveEvent(QPoint(5, 5), Qt.DropAction.MoveAction | Qt.DropAction.CopyAction, mime,
                           Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    event.ignore()
    view.dragMoveEvent(event)
    assert event.isAccepted() and event.dropAction() == Qt.DropAction.CopyAction and view._map._drop_hint
    view.close()


def test_boxes_glide_and_changes_pulse_only_when_asked(qapp, theme) -> None:
    from PySide6.QtCore import QVariantAnimation

    from aether.mapview.scan import Node
    from aether.ui.views.map import TreemapWidget

    def folder(size: int) -> Node:
        return Node("/x", "x", "dir", size + 10, children=[Node("/x/a", "a", "file", size),
                                                           Node("/x/b", "b", "file", 10)])

    widget = TreemapWidget(theme)
    widget.resize(600, 300)
    widget.show()
    widget.show_folder(folder(10))
    widget.show_folder(folder(30))
    running = QVariantAnimation.State.Running
    assert widget._glide.state() == running and widget._changed == {"/x/a"}
    final = widget.boxes()[0][0]
    assert widget._moving(final, "/x/a") != final
    QTest.qWait(900)
    assert widget._glide.state() != running and widget._moving(final, "/x/a") == final
    widget.animate = False
    widget.show_folder(folder(50))
    assert widget._glide.state() != running and widget._flash.state() != running
    widget.close()


def test_a_file_dropped_from_outside_on_a_folder_box_can_be_moved_there(qapp, home, tmp_path, settings, theme) -> None:
    from PySide6.QtCore import QMimeData, QPointF, QUrl
    from PySide6.QtGui import QDropEvent

    from aether.core.bus import SignalBus
    from aether.ui.views.map import MapView

    view = MapView(settings, theme, SignalBus(), root=str(home / "work"), refs_db=tmp_path / "none.db")
    view.follow = lambda _folder: False
    view.resize(1200, 700)
    view.show()
    view.rescan()
    assert view.wait()
    qapp.processEvents()
    box = next(r for r, n in view._map.boxes() if n.name == "dest")
    spot = QPointF(view._map.mapTo(view, box.center().toPoint()))
    incoming = tmp_path / "home" / "in.txt" if (tmp_path / "home").is_dir() else home / "in.txt"
    incoming.write_text("x")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(incoming))])
    view.dropEvent(QDropEvent(spot, Qt.DropAction.MoveAction | Qt.DropAction.CopyAction, mime,
                              Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    qapp.processEvents()
    actions = [a for a in view.drop_menu.actions() if not a.isSeparator()]
    assert actions[0].text() == "dest/ (here)" and incoming.exists()
    actions[0].trigger()
    assert view.wait()
    qapp.processEvents()
    plan = view.plan_dialog.plan
    assert plan.ok and plan.ops[0].dst == str(home / "work/dest/in.txt") and incoming.exists()
    view.plan_dialog.close()
    view.drop_menu.close()
    view.close()


def test_the_drop_menu_reaches_folders_inside_the_folder(qapp, home, tmp_path, settings, theme) -> None:
    from aether.core.bus import SignalBus
    from aether.ui.views.map import MapView

    (home / "work/dest/sub/deeper").mkdir(parents=True)
    (home / "work/dest/plain").mkdir()
    (home / "work/dest/.hidden").mkdir()
    view = MapView(settings, theme, SignalBus(), root=str(home / "work"), refs_db=tmp_path / "none.db")
    view._ask_drop([str(home / "work/a.txt")], str(home / "work/dest"), outside=False)
    rows = {a.text(): a for a in view.drop_menu.actions() if a.text()}
    assert {"dest/ (here)", "plain/", "sub/", "Another folder…", "Cancel"} <= set(rows)
    assert ".hidden/" not in rows and "Suggest where it goes" not in rows
    flyout = rows["sub/"].menu()
    flyout.aboutToShow.emit()
    inner = {a.text(): a for a in flyout.actions()}
    assert set(inner) == {"sub/ (here)", "deeper/"}
    inner["deeper/"].trigger()
    assert view.wait()
    qapp.processEvents()
    assert view.plan_dialog.plan.ops[0].dst == str(home / "work/dest/sub/deeper/a.txt")
    view.plan_dialog.close()
    view.drop_menu.close()
    view.close()
