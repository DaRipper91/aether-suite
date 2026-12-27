import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox  # noqa: E402

from agentdeck import plan, sync  # noqa: E402
from agentdeck.qt.widget import DeckWidget  # noqa: E402


@pytest.fixture
def w(home, monkeypatch):
    app = QApplication.instance() or QApplication([])
    answers = {"box": QMessageBox.StandardButton.Apply}
    monkeypatch.setattr(QMessageBox, "exec", lambda self: answers["box"])
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    widget = DeckWidget()
    widget.answers = answers
    yield widget
    widget.deleteLater()
    app.processEvents()


def names(w):
    result = []
    for r in range(w.items_list.count()):
        item = w.items_list.item(r)
        card = w.items_list.itemWidget(item)
        if card is not None:
            result.append(card.item.name)
    return result


def test_loads_filters_and_previews(w):
    assert w.items_list.count() == len(w.items)
    w.search.setText("tag:azure")
    assert sorted(names(w)) == ["azure-cost", "azure-deploy", "azure-pricing"]
    w.search.setText("installer")
    assert "curl" in w.body.toPlainText() and "installer" in w.meta.text()
    w.search.clear()
    mcp_row = next(r for r in range(w.nav.count()) if w.nav.item(r).text().startswith("MCP servers"))
    w.nav.setCurrentRow(mcp_row)
    assert set(names(w)) == {"fetch", "ghost", "web", "local-db", "proj-srv", "tool-mcp", "search", "remote",
                             "oc-remote", "proj-tool", "kimi-search", "proj-kimi",
                             "copilot-fetch", "proj-copilot", "cursor-search", "proj-cursor", "claimed"}


def test_disable_cancel_apply_undo(w, home, monkeypatch):
    w.search.setText("tag:azure")
    w.items_list.selectAll()
    w.answers["box"] = QMessageBox.StandardButton.Cancel
    w._act("disable")
    assert (home / ".claude/skills/azure-cost").exists()
    w.answers["box"] = QMessageBox.StandardButton.Apply
    w.search.setText("tag:azure")
    w.items_list.selectAll()
    w._act("disable")
    assert not (home / ".claude/skills/azure-cost").exists()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    w._undo()
    assert (home / ".claude/skills/azure-cost").exists() and plan.history() == []


def test_copy_to_project_and_sync(w, home, monkeypatch):
    app_dir = home / "Projects/app"
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: (str(app_dir), True))
    w.search.setText("azure-pricing scope:global")
    w._copy(False)
    dst = app_dir / ".claude/skills/azure-pricing/SKILL.md"
    assert dst.exists()
    src = home / ".claude/skills/azure-pricing/SKILL.md"
    src.write_text(src.read_text() + "v2\n")
    w.reload()
    w.search.setText("sync:attention")
    assert names(w) == ["azure-pricing"]
    w._sync()  # source changed only → plain push through the confirm dialog
    assert "v2" in dst.read_text()
    assert [s for _, _, s in sync.status(w.items)] == ["ok"]


def test_open_signal_and_select_id(w, home):
    got = []
    w.openRequested.connect(got.append)
    w.select_id("claude:skill:global:pdf-tools")
    assert [i.id for i in w.selected()] == ["claude:skill:global:pdf-tools"]
    w._open_by_id("claude:skill:global:pdf-tools")
    assert got and got[0].endswith("skills/pdf-tools/SKILL.md")


def test_keyboard_reaches_every_action(w, home):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    assert all(not a.shortcut().isEmpty() for a in w.toolbar.actions())
    assert w.items_list.contextMenuPolicy() == Qt.ContextMenuPolicy.ActionsContextMenu
    assert all(x.accessibleName() for x in (w.search, w.nav, w.items_list, w.meta, w.body))
    w.show()
    w.activateWindow()
    assert QTest.qWaitForWindowActive(w, 2000)  # shortcuts only reach the active window
    w.search.setText("reviewer kind:agent")
    w.items_list.setFocus()
    QTest.keyClick(w.items_list, Qt.Key.Key_D, Qt.KeyboardModifier.ControlModifier)  # Ctrl+D → disable (auto-Apply)
    assert not (home / ".claude/agents/reviewer.md").exists()
    got = []
    w.openRequested.connect(got.append)
    w.search.setText("pdf-tools scope:global")
    w.items_list.setFocus()
    w.items_list.setCurrentRow(0)
    QTest.keyClick(w.items_list, Qt.Key.Key_Return)
    assert got and got[0].endswith("pdf-tools/SKILL.md")


def test_state_column_speaks(w):
    w.search.setText("enabled:no")
    w.search.setText("warn:yes nofile")
    item = w.items_list.item(0)
    card = w.items_list.itemWidget(item)
    assert card.badge.text() == "Needs attention"


def test_package_exports_deck_widget_for_hosts():
    import agentdeck.qt
    from agentdeck.qt.widget import DeckWidget
    assert agentdeck.qt.DeckWidget is DeckWidget


# ---------------------------------------------------------------- Spec A scaffolding
# Failing-first tests for docs/superpowers/plans/2026-09-28-qt-friendly-foundation.md.
# strict xfail: the task that makes one pass must delete its marker (an XPASS fails the suite).

def _spec_a(task):
    return pytest.mark.xfail(strict=True, reason=f"Spec A {task} not implemented yet")


def _item(name):
    from agentdeck import deck
    return next(i for i in deck.load() if i.name == name and i.scope == "global" and i.provider == "claude")


def test_mode_toggle_persists(w):
    from agentdeck import deck
    w.set_mode("advanced")
    assert deck.prefs().get("qt_mode") == "advanced" and w.mode == "advanced"
    w.set_mode("basic")
    assert deck.prefs().get("qt_mode") == "basic"
    assert DeckWidget().mode == "basic"  # a fresh widget reads the saved mode


def test_basket_bar_and_basic_keeps_shortcuts(w):
    w.set_mode("basic")
    w.search.setText("tag:azure")
    w.items_list.selectAll()
    assert w.basket_label.text() == "3 selected"
    assert w.basket.isVisibleTo(w)
    copy = w.actions_by_label["Copy to…"]
    # Aether seam: Basic drops the button, never the action (a hidden QAction ignores its shortcut).
    assert copy not in w.toolbar.actions()
    assert copy in w.items_list.actions() and copy.isVisible() and copy.isEnabled()
    w.set_mode("advanced")
    assert copy in w.toolbar.actions()
    assert not w.basket.isVisibleTo(w)  # Advanced has the buttons already; the basket would repeat them


def test_nothing_selected_is_a_no_op(w, monkeypatch):
    """No selection is not a request to act on everything: no plan, no dialog, no prompt."""
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: pytest.fail("asked for tags with no selection"))
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: pytest.fail("asked for a destination"))
    seen = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: seen.append(a[-1]))
    w.search.setText("nothing-matches-this")
    assert w.items_list.count() == 0
    assert w.basket_label.text() == "" and not w.basket.isVisibleTo(w)
    for call in (lambda: w._act("delete"), w._fav, w._tag, lambda: w._copy(False)):
        assert call() is None
    assert not plan.history() and not seen
    w._sync()  # the one action that explains itself instead of going quiet
    assert not plan.history() and len(seen) == 1 and "tracked copy" in seen[0]


def test_fav_asks_confirm(w):
    w.search.setText("pdf-tools scope:global")
    w.answers["box"] = QMessageBox.StandardButton.Cancel
    w._fav()
    assert not _item("pdf-tools").extra["favorite"]
    w.answers["box"] = QMessageBox.StandardButton.Apply
    w._fav()
    assert _item("pdf-tools").extra["favorite"]


def test_tag_confirm_and_plus_parse(w, monkeypatch):
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("+old", True))
    w.search.setText("pdf-tools scope:global")
    w._tag()
    assert "old" in _item("pdf-tools").extra["tags"]

    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("+azure + - -old", True))
    w.search.setText("pdf-tools scope:global")
    w.answers["box"] = QMessageBox.StandardButton.Cancel
    w._tag()
    tags = _item("pdf-tools").extra["tags"]
    assert "azure" not in tags and "old" in tags  # Cancel leaves both alone
    w.answers["box"] = QMessageBox.StandardButton.Apply
    w._tag()
    tags = _item("pdf-tools").extra["tags"]
    assert "azure" in tags and "old" not in tags
    assert not {"zure", "+", "-", ""} & set(tags)


def test_apply_error_shows_warning(w, home, monkeypatch):
    seen = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: seen.append(a[-1]))
    monkeypatch.setattr(plan, "apply", lambda p: (_ for _ in ()).throw(PermissionError("denied")))
    w.search.setText("tag:azure")
    w.items_list.selectAll()
    assert w._act("disable") is None and seen and "denied" in seen[0]
    assert (home / ".claude/skills/azure-cost").exists()


def test_only_apply_plan_calls_planmod_apply():
    import inspect
    offenders = [n for n, f in inspect.getmembers(DeckWidget, inspect.isfunction)
                 if n != "_apply_plan" and "planmod.apply(" in inspect.getsource(f)]
    assert offenders == []


def test_mark_shows_symbol_plus_word(w):
    w.search.setText("enabled:no")
    item = w.items_list.item(0)
    card = w.items_list.itemWidget(item)
    assert card.badge.text() == "Off" and card.badge.styleSheet()


def test_search_placeholder_lists_all_filters(w):
    ph = w.search.placeholderText()
    assert all(t in ph for t in ("kind:", "scope:", "provider:", "tag:", "enabled:", "warn:", "fav:", "sync:",
                                 "used:"))
    w.search.setText("pdf-tools scope:global")
    assert "provider: claude" in w.meta.text()


def test_settings_saves_project_roots_via_plan(w, home, monkeypatch, tmp_path):
    import tomllib

    from PySide6.QtWidgets import QDialog, QFileDialog, QPushButton

    from agentdeck.model import config_file
    proj = tmp_path / "proj"
    proj.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(proj))

    def run(dlg):  # stand-in for the user: click "Add folder…", then Save
        next(b for b in dlg.findChildren(QPushButton) if b.text() == "Add folder…").click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", run)
    assert "Settings…" in w.actions_by_label  # reachable by keyboard like every other action
    w._settings()
    assert str(proj) in tomllib.loads(config_file().read_text())["project_roots"]
    assert plan.history()  # written through plan-confirm, so it can be undone


# ------------------------------------------- edge cases the pre-audit flagged as untested


def test_tag_strips_one_leading_plus_only(w, monkeypatch):
    """`++foo` is a tag whose name is `+foo`, not a way to spell `foo` twice."""
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("++foo + -", True))
    w.search.setText("pdf-tools scope:global")
    before = set(_item("pdf-tools").extra["tags"])
    w._tag()
    tags = set(_item("pdf-tools").extra["tags"])
    assert tags - before == {"+foo"}, tags


def _save_settings(w, monkeypatch, click=None, clear=False):
    """Drive `_settings` to its Save branch: optionally clear the list or click a button, then accept."""
    from PySide6.QtWidgets import QDialog, QListWidget, QPushButton

    def run(dlg):
        if clear:
            dlg.findChild(QListWidget).clear()  # the user hit Remove on every row
        if click:
            next(b for b in dlg.findChildren(QPushButton) if b.text() == click).click()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", run)
    w._settings()


def test_settings_can_clear_every_project_folder(w, monkeypatch, tmp_path):
    """No folder left is a legitimate answer, so it is written as `project_roots = []`."""
    import tomllib

    from agentdeck.model import config_file, project_roots
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    config_file().parent.mkdir(parents=True, exist_ok=True)
    config_file().write_text(f'project_roots = ["{one}", "{two}"]\n')
    assert [str(p) for p in project_roots()] == [str(one), str(two)]

    _save_settings(w, monkeypatch, clear=True)

    # project_roots() then falls back to ~/Projects: the dialog emptied the list, it didn't corrupt it.
    assert tomllib.loads(config_file().read_text())["project_roots"] == []
    plan.undo()  # saved through a plan, so Ctrl+Z puts the two folders back
    assert tomllib.loads(config_file().read_text())["project_roots"] == [str(one), str(two)]


def test_settings_cancel_writes_nothing(w, monkeypatch):
    from PySide6.QtWidgets import QDialog

    from agentdeck.model import config_file
    monkeypatch.setattr(QDialog, "exec", lambda dlg: QDialog.DialogCode.Rejected)
    w._settings()
    assert not config_file().exists() and not plan.history()


def test_settings_rejects_a_folder_that_is_no_longer_there(w, monkeypatch, tmp_path):
    import tomllib

    from PySide6.QtWidgets import QDialog

    from agentdeck.model import config_file
    gone = tmp_path / "deleted"
    gone.mkdir()
    config_file().parent.mkdir(parents=True, exist_ok=True)
    config_file().write_text(f'project_roots = ["{gone}"]\n')
    gone.rmdir()  # the folder is deleted while the dialog sits open
    seen = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: seen.append(a[-1]))
    monkeypatch.setattr(QDialog, "exec", lambda dlg: QDialog.DialogCode.Accepted)

    w._settings()

    assert seen and "Not a folder" in seen[0]
    assert tomllib.loads(config_file().read_text())["project_roots"] == [str(gone)]
    assert not plan.history()


def test_settings_adds_missing_project_roots_and_keeps_other_keys(w, monkeypatch, tmp_path):
    """A config that never had `project_roots` takes the insert branch: the key must be absent."""
    import tomllib

    from PySide6.QtWidgets import QFileDialog

    from agentdeck.model import config_file
    proj = tmp_path / "proj"
    proj.mkdir()
    config_file().parent.mkdir(parents=True, exist_ok=True)
    config_file().write_text('# mine\ntheme = "dark"  # keep this comment\n')
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(proj))

    _save_settings(w, monkeypatch, click="Add folder…")

    raw = config_file().read_text()
    assert tomllib.loads(raw) == {"theme": "dark", "project_roots": [str(proj)]}
    assert "keep this comment" in raw  # tomlkit round-trips; we only ever touch one key


def test_settings_conflict_warns_and_leaves_config_alone(w, monkeypatch, tmp_path):
    """A config rewritten between the dialog opening and Save is a warning, not a silent overwrite."""
    import tomllib

    from PySide6.QtWidgets import QDialog

    from agentdeck.model import config_file
    stale, theirs = tmp_path / "stale", tmp_path / "theirs"
    stale.mkdir()
    theirs.mkdir()
    config_file().parent.mkdir(parents=True, exist_ok=True)
    config_file().write_text(f'project_roots = ["{stale}"]\n')
    seen = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: seen.append(a[-1]))

    def run(dlg):  # someone else edits the file while the dialog is open
        config_file().write_text(f'project_roots = ["{theirs}"]\n')
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", run)
    w._settings()

    assert seen and "changed since" in seen[0]
    assert tomllib.loads(config_file().read_text())["project_roots"] == [str(theirs)]


def test_settings_invalid_toml_warns_and_writes_nothing(w, monkeypatch):
    from agentdeck.model import config_file
    config_file().parent.mkdir(parents=True, exist_ok=True)
    config_file().write_text("project_roots = [oops\n")
    seen = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: seen.append(a[-1]))

    _save_settings(w, monkeypatch)

    assert seen and "not valid TOML" in seen[0]
    assert config_file().read_text() == "project_roots = [oops\n"


@pytest.mark.parametrize("key", __import__("agentdeck.qt.themes", fromlist=["THEMES"]).THEMES)
def test_theme_text_meets_wcag_aa(key):
    from agentdeck.qt.themes import THEMES, contrast
    t = THEMES[key]
    pairs = [(fg, bg) for fg in ("foreground", "primary") for bg in ("background", "surface", "panel")]
    pairs += [("placeholder", "surface"), ("foreground", "selection"), ("background", "primary")]
    low = {f"{a} on {b}": round(contrast(t[a], t[b]), 2) for a, b in pairs if contrast(t[a], t[b]) < 4.5}
    assert not low, low


def test_hosted_deck_keeps_its_own_backgrounds(home, monkeypatch):
    """A host that sets gold text and no backgrounds (Aether) must not leave the list on white (B2)."""
    from PySide6.QtGui import QColor

    from agentdeck.qt.themes import THEMES
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    old = app.styleSheet()
    app.setStyleSheet("QWidget { color: #c9a84c; }")
    try:
        widget = DeckWidget()
        widget.resize(900, 600)
        img = widget.items_list.viewport().grab().toImage()
        corner = img.pixelColor(img.width() - 2, img.height() - 2)  # below the last row: bare background
        # The deck layout puts cards (surface) on the window ground; older layouts fill the list itself.
        ground = "background" if widget.sidebar_style == "deck" else "surface"
        assert corner.name() == QColor(THEMES[widget.theme][ground]).name()
        widget.deleteLater()
    finally:
        app.setStyleSheet(old)
        app.processEvents()


def test_theme_choice_is_saved_as_a_pref(w, monkeypatch):
    from PySide6.QtWidgets import QComboBox, QDialog

    from agentdeck import deck

    def run(dlg):
        box = dlg.findChild(QComboBox)
        box.setCurrentIndex(box.findData("workshop-purple"))
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, "exec", run)
    w._settings()
    assert deck.prefs()["qt_theme"] == "workshop-purple" and w.theme == "workshop-purple"


def test_devices_view_switching_and_matrix_rendering(home, tmp_path, monkeypatch):
    import json

    from agentdeck.providers.peer import PeerProvider

    # Set up mock inventory for the test
    inv_dir = tmp_path / "inventory"
    inv_dir.mkdir(parents=True)
    asahi_data = {
        "host": "asahi",
        "generated": "2026-10-20T16:00:00",
        "items": [
            {"kind": "skill", "name": "shared-tool", "tool": "claude", "sha": "1111", "desc": "Shared skill"},
            {"kind": "agent", "name": "divergent-agent", "tool": "claude", "sha": "2222", "desc": "Divergent agent"},
        ],
        "mcp": [{"name": "mock-mcp", "command": "npx", "tool": "claude", "transport": "stdio"}],
    }
    hp_data = {
        "host": "desktop",
        "generated": "2026-10-21T15:00:00",
        "items": [
            {"kind": "skill", "name": "shared-tool", "tool": "opencode", "sha": "1111", "desc": "Shared skill"},
            {"kind": "agent", "name": "divergent-agent", "tool": "opencode", "sha": "9999", "desc": "Divergent agent"},
            {"kind": "skill", "name": "hp-only-tool", "tool": "claude", "sha": "3333", "desc": "HP only skill"},
        ],
        "mcp": [],
    }
    (inv_dir / "asahi.json").write_text(json.dumps(asahi_data))
    (inv_dir / "desktop.json").write_text(json.dumps(hp_data))

    peer = PeerProvider(inventory_dir=inv_dir, local_host="asahi")

    app = QApplication.instance() or QApplication([])
    widget = DeckWidget(peer=peer)
    try:
        # Default view is items
        assert widget.current_view == "items"
        assert widget.views_bar.currentIndex() == 0
        assert widget.view_stack.currentIndex() == 0

        # Switch to devices view
        widget.set_view("devices")
        assert widget.current_view == "devices"
        assert widget.views_bar.currentIndex() == 2
        assert widget.view_stack.currentIndex() == 2

        # Check table population
        assert widget.devices_table.rowCount() == 4
        cols = [widget.devices_table.horizontalHeaderItem(c).text() for c in range(widget.devices_table.columnCount())]
        assert cols == ["kind", "name", "asahi", "desktop", "library"]

        # Check differential marks
        row_names = [widget.devices_table.item(r, 1).text() for r in range(widget.devices_table.rowCount())]
        assert "shared-tool" in row_names
        assert "divergent-agent" in row_names
        assert "hp-only-tool" in row_names

        r_div = row_names.index("divergent-agent")
        assert "≠" in widget.devices_table.item(r_div, 3).text()  # desktop has divergent sha

        r_hp = row_names.index("hp-only-tool")
        assert "✗" in widget.devices_table.item(r_hp, 2).text()  # asahi missing
        assert "✓" in widget.devices_table.item(r_hp, 3).text()  # desktop present

        # Selection & preview
        widget.devices_table.selectRow(r_hp)
        assert "hp-only-tool" in widget.devices_meta.text()
        assert "Fleet presence: 1 of 2 devices" in widget.devices_meta.text()
        assert "hp-only-tool" in widget.devices_body.toPlainText()

        # Nav filter: Missing here
        widget.devices_nav.setCurrentRow(1)  # "Missing here (asahi)"
        assert widget.devices_table.rowCount() == 1
        assert widget.devices_table.item(0, 1).text() == "hp-only-tool"

        # Search filter
        widget.devices_nav.setCurrentRow(0)  # All
        widget.search.setText("shared")
        assert widget.devices_table.rowCount() == 1
        assert widget.devices_table.item(0, 1).text() == "shared-tool"

        # Switch back to items
        widget.set_view("items")
        assert widget.current_view == "items"
        assert widget.views_bar.currentIndex() == 0
    finally:
        widget.deleteLater()
        app.processEvents()


def test_devices_fetch_action_and_mcp_guard(home, tmp_path, monkeypatch):
    import json

    from PySide6.QtWidgets import QDialog

    from agentdeck.providers.peer import PeerProvider

    inv_dir = tmp_path / "inventory"
    inv_dir.mkdir(parents=True)
    (inv_dir / "asahi.json").write_text(json.dumps({
        "host": "asahi", "generated": "2026-10-20", "items": [],
        "mcp": [{"name": "secret-mcp", "command": "npx", "tool": "claude", "transport": "stdio"}]
    }))
    (inv_dir / "desktop.json").write_text(json.dumps({
        "host": "desktop", "generated": "2026-10-21",
        "items": [{"kind": "skill", "name": "fetchable-tool", "tool": "claude", "sha": "1234", "desc": "tool"}],
        "mcp": []
    }))

    peer = PeerProvider(inventory_dir=inv_dir, local_host="asahi")
    monkeypatch.setattr(peer, "plan_fetch", lambda name, kind: (0, f"FETCH PLAN · {name} → asahi\n   from desktop\n"))
    executed = []
    monkeypatch.setattr(peer, "execute_fetch", lambda name, kind, force=False: (executed.append(name) or 0, "OK"))

    warns = []
    infos = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warns.append(a))
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: infos.append(a))
    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.DialogCode.Accepted)

    app = QApplication.instance() or QApplication([])
    widget = DeckWidget(peer=peer)
    try:
        widget.set_view("devices")
        row_names = [widget.devices_table.item(r, 1).text() for r in range(widget.devices_table.rowCount())]

        # 1. Fetch MCP server -> refused
        r_mcp = row_names.index("secret-mcp")
        widget.devices_table.selectRow(r_mcp)
        widget._fetch_device()
        assert warns and "MCP servers carry environment variables" in str(warns[-1])
        assert not executed

        # 2. Fetch standard skill -> plans and executes
        r_skill = row_names.index("fetchable-tool")
        widget.devices_table.selectRow(r_skill)
        widget._fetch_device()
        assert executed == ["fetchable-tool"]
        assert infos and "Successfully fetched 'fetchable-tool'" in str(infos[-1])
    finally:
        widget.deleteLater()
        app.processEvents()


def test_chains_view_editor_and_stage_ops(home, tmp_path, monkeypatch):
    import json

    from PySide6.QtWidgets import QInputDialog

    from agentdeck import chain as chainmod
    from agentdeck.providers.peer import PeerProvider

    # Setup dummy chain in home
    chains_dir = home / ".config/hexmind/chains"
    chains_dir.mkdir(parents=True, exist_ok=True)
    (chains_dir / "recon.toml").unlink(missing_ok=True)
    chain_file = chains_dir / "sample-pipeline.toml"
    chain_file.write_text(
        'name = "sample-pipeline"\n'
        'description = "A pipeline for test"\n\n'
        '[[stages]]\n'
        'name = "recon"\n'
        'agent = "opencode"\n'
        'domain = "research"\n'
        'instructions = "Scout repo"\n\n'
        '[[stages]]\n'
        'name = "build"\n'
        'from = "code-implementer"\n'
        'skills = ["rapid-tdd-loop"]\n'
        'depends_on = ["recon"]\n'
        'instructions = "Implement code"\n'
    )
    monkeypatch.setattr(chainmod, "chain_roots", lambda: [chains_dir])

    inv_dir = tmp_path / "inventory"
    inv_dir.mkdir(parents=True)
    (inv_dir / "asahi.json").write_text(json.dumps({"host": "asahi", "items": [], "mcp": []}))
    peer = PeerProvider(inventory_dir=inv_dir, local_host="asahi")

    monkeypatch.setattr(QMessageBox, "exec", lambda self: QMessageBox.StandardButton.Apply)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)

    app = QApplication.instance() or QApplication([])
    widget = DeckWidget(peer=peer)
    try:
        # Switch to chains view
        widget.set_view("chains")
        assert widget.current_view == "chains"
        assert widget.views_bar.currentIndex() == 1
        assert widget.view_stack.currentIndex() == 1

        # Check chain is loaded
        assert widget.chains_table.rowCount() == 1
        assert widget.current_chain is not None
        assert widget.current_chain.name == "sample-pipeline"
        assert widget.chain_name_edit.text() == "sample-pipeline"
        assert widget.chain_desc_edit.text() == "A pipeline for test"

        # Check stages table
        assert widget.stages_table.rowCount() == 2
        assert widget.stages_table.item(0, 1).text() == "recon"
        assert widget.stages_table.item(1, 1).text() == "build"

        # Select stage 1
        widget.stages_table.selectRow(1)
        assert widget.stage_name_edit.text() == "build"
        assert widget.stage_from_edit.text() == "code-implementer"
        assert widget.stage_skills_edit.text() == "rapid-tdd-loop"
        assert widget.stage_depends_edit.text() == "recon"

        # Edit stage 1 instructions
        widget.stage_instructions_edit.setPlainText("Updated instructions")
        assert widget.current_chain.stages[1].instructions == "Updated instructions"

        # Add stage
        widget._add_stage()
        assert len(widget.current_chain.stages) == 3
        assert widget.stages_table.rowCount() == 3

        # Move stage up
        widget.stages_table.selectRow(2)
        widget._move_stage_up()
        assert widget.current_chain.stages[1].name == "step-3"

        # Save chain
        widget._save_chain()
        reloaded = chainmod.load_chain(chain_file)
        assert len(reloaded.stages) == 3

        # Doctor check
        widget._check_doctor_chain()

        # New chain dialog
        answers = iter([("brand-new-chain", True), ("Brand new description", True)])
        monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: next(answers))
        widget._new_chain_dialog()
        assert any(c.name == "brand-new-chain" for c in widget.chains)
    finally:
        widget.deleteLater()
        app.processEvents()


def test_code_editor_edits_saves_through_plan_and_reverts(home, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QMessageBox, "exec", lambda self: QMessageBox.StandardButton.Apply)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)

    widget = DeckWidget()
    try:
        # Select first item (e.g. reviewer agent or pdf-tools skill)
        widget.items_list.setCurrentRow(0)
        assert len(widget.selected()) == 1

        # Switch to Code Editor tab
        widget.detail_tabs.setCurrentIndex(1)
        assert widget.detail_stack.currentIndex() == 1
        assert widget.code_editor.file_path is not None
        assert not widget.code_editor.is_dirty

        orig_text = widget.code_editor.toPlainText()
        assert len(orig_text) > 0

        # Modify content
        widget.code_editor.setPlainText(orig_text + "\n# Modified comment")
        assert widget.code_editor.is_dirty
        assert widget.btn_save_edit.isEnabled()
        assert widget.btn_revert_edit.isEnabled()

        # Revert
        widget._revert_code_edit()
        assert not widget.code_editor.is_dirty
        assert widget.code_editor.toPlainText() == orig_text

        # Modify again and Save through plan
        widget.code_editor.setPlainText(orig_text + "\n# Saved through plan")
        widget._save_code_edit()
        assert not widget.code_editor.is_dirty

        # Verify disk updated
        disk_content = widget.code_editor.file_path.read_text()
        assert "# Saved through plan" in disk_content
    finally:
        widget.deleteLater()
        app.processEvents()


def test_new_item_dialog_and_creation(home, monkeypatch):
    from PySide6.QtWidgets import QDialog, QMessageBox

    from agentdeck.qt.dialogs import NewItemDialog

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QMessageBox, "exec", lambda self: QMessageBox.StandardButton.Apply)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)

    # Monkeypatch NewItemDialog.exec to simulate filling the dialog
    def mock_exec(self):
        # Pick Claude Agent target
        self.target_combo.setCurrentIndex(0)
        self.name_edit.setText("scout-agent")
        self.desc_edit.setText("Reconnaissance agent")
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(NewItemDialog, "exec", mock_exec)

    widget = DeckWidget()
    try:
        widget._new_item_dialog()
        created_file = home / ".claude/agents/scout-agent.md"
        assert created_file.exists()
        text = created_file.read_text()
        assert "name: scout-agent" in text
        assert "Reconnaissance agent" in text

        # Check that it opened in code editor
        assert widget.detail_tabs.currentIndex() == 1
        assert widget.code_editor.file_path.resolve() == created_file.resolve()
    finally:
        widget.deleteLater()
        app.processEvents()


def test_code_editor_shared_config_protection(home):
    from agentdeck.model import Kind
    from agentdeck.qt.widget import ID_ROLE

    app = QApplication.instance() or QApplication([])
    widget = DeckWidget()
    try:
        # Find an MCP item or inline item in list
        mcp_item = None
        for r in range(widget.items_list.count()):
            item = widget.items_list.item(r)
            item_id = item.data(ID_ROLE)
            it = widget.by_id.get(item_id)
            if it and it.kind == Kind.MCP:
                mcp_item = item
                break

        if mcp_item is not None:
            widget.items_list.setCurrentItem(mcp_item)
            widget.items_list.scrollToItem(mcp_item)
            app.processEvents()
            widget.detail_tabs.setCurrentIndex(1)
            assert widget.code_editor.isReadOnly()
            assert not widget.btn_save_edit.isEnabled()
            assert widget.editor_warn.isVisibleTo(widget)
    finally:
        widget.deleteLater()
        app.processEvents()






def test_deck_layout_is_the_default(w):
    assert w.sidebar_style == "deck"
    assert w.nav.objectName() == "deck-filters" and w.items_list.objectName() == "deck-list"
    assert set(w.deck_rail_buttons) == {"catalog", "chains", "devices", "doctor", "history", "settings"}
    w.set_view("chains")
    assert w.deck_rail_buttons["chains"].isChecked() and not w.deck_rail_buttons["catalog"].isChecked()


def test_header_counts_filter_the_deck(w):
    stats = w.header.stats
    assert stats["items"].number.text() == str(len(w.items))
    assert stats["attention"].number.text() == str(sum(bool(i.warnings) for i in w.items))
    stats["off"].click()
    assert w.search.text() == "enabled:no"
    assert all(not w.items_list.itemWidget(w.items_list.item(r)).item.enabled
               for r in range(w.items_list.count()))


def test_card_shows_tool_pill_and_marks_selection(w):
    w.items_list.setCurrentRow(0)
    card = w.items_list.itemWidget(w.items_list.item(0))
    assert card.item.provider in card.pill.text()
    assert card.property("selected") is True
    w.items_list.clearSelection()
    assert card.property("selected") is False


def test_status_mark_is_symbol_plus_word():
    from agentdeck.model import Item, Kind
    from agentdeck.qt import themes
    from agentdeck.qt.widget import status_mark

    roles = themes.roles("banner")
    item = Item(Kind.SKILL, "x", "claude", "global", "/x")
    assert status_mark(item, roles)[:2] == ("✓", "On")
    item.extra["sync"] = "conflict"
    assert status_mark(item, roles) == ("≠", "Out of step", roles["error"])
    item.enabled = False
    assert status_mark(item, roles)[:2] == ("○", "Off")


def test_provider_filter_toast_does_not_crash(w):
    w._filter_provider("claude")  # the toast label used to shadow the toast() method
    assert w.search.text() == "provider:claude" and w.toast_label.text() == "Filtered to claude items"


def test_banner_light_is_the_light_default():
    from agentdeck.qt import themes

    assert themes.DEFAULT_LIGHT == "banner-light" and themes.is_light("banner-light")
    for key in ("banner", "banner-light"):
        r = themes.roles(key)
        for ground in ("background", "surface", "panel"):
            assert themes.contrast(r["line_strong"], r[ground]) >= 3.0, (key, ground)


def test_reload_async_matches_reload(w, home):
    """Spec C: the scan runs on a QThread but reload_async's end state equals reload's,
    deterministic (a local event loop pumps the worker signals)."""
    d = home / ".claude/skills/late-added"
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(
        "---\nname: late-added\ndescription: Added after the widget was built.\n---\nBody.", encoding="utf-8")
    w.reload()  # baseline, sync
    assert [i.name for i in w.items if i.name == "late-added"] == ["late-added"]

    d2 = home / ".claude/skills/late-added-2"
    d2.mkdir(parents=True, exist_ok=True)
    (d2 / "SKILL.md").write_text(
        "---\nname: late-added-2\ndescription: Second one.\n---\nBody.", encoding="utf-8")
    w.reload_async()  # thread scan + event loop, still deterministic
    assert "late-added-2" in [i.name for i in w.items]
    assert w._loading is False  # guard flag released
    w.reload_async()  # re-entry safe
    assert "late-added-2" in [i.name for i in w.items]


def test_worker_module_speeds_nothing_up_when_sync():
    from agentdeck.qt.worker import LoadDeckWorker, ThreadWorker, run_in_thread  # noqa: F401  (import is the contract)
    assert hasattr(LoadDeckWorker, "run")  # QThread contract
    assert ThreadWorker is not None and callable(run_in_thread)


def test_devices_page_fills_a_large_fleet_quickly(home, tmp_path):
    """A couple of thousand fleet rows must not freeze the page.

    The header's ResizeToContents mode re-measures every row on each insert, which is quadratic
    (minutes for ~2,300 rows). The fill runs with Interactive sizing and measures once afterwards."""
    import json
    import time

    from PySide6.QtWidgets import QHeaderView

    from agentdeck.providers.peer import PeerProvider

    inv = tmp_path / "inventory"
    inv.mkdir(parents=True)
    for host, tool in (("asahi", "claude"), ("desktop", "opencode")):
        items = [{"kind": "skill", "name": f"skill-{n}", "tool": tool, "sha": str(n % 7), "desc": "x"}
                 for n in range(1500)]
        (inv / f"{host}.json").write_text(json.dumps(
            {"host": host, "generated": "2026-10-20T16:00:00", "items": items, "mcp": []}))
    peer = PeerProvider(inventory_dir=inv, local_host="asahi")

    QApplication.instance() or QApplication([])
    widget = DeckWidget(peer=peer)
    try:
        widget.resize(1100, 700)
        widget.show()
        QApplication.processEvents()
        started = time.monotonic()
        widget.set_view("devices")
        elapsed = time.monotonic() - started
        assert widget.devices_table.rowCount() >= 1500
        assert elapsed < 15, f"filling {widget.devices_table.rowCount()} rows took {elapsed:.0f}s"
        header = widget.devices_table.horizontalHeader()
        assert header.sectionResizeMode(1) == QHeaderView.ResizeMode.ResizeToContents
        assert widget.devices_table.updatesEnabled()
    finally:
        widget.close()


def test_cards_are_built_only_for_rows_near_the_view(w):
    from agentdeck.model import Item, Kind

    w._populate([Item(Kind.SKILL, f"s{n:04}", "claude", "global", f"/x/{n}", "d") for n in range(600)])
    lst = w.items_list
    built = sum(lst.itemWidget(lst.item(r)) is not None for r in range(lst.count()))
    assert lst.count() == 600 and 0 < built < 100
    lst.scrollToBottom()
    assert lst.itemWidget(lst.item(599)).item.name == "s0599"
