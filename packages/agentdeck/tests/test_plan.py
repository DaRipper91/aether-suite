import json

import pytest

from agentdeck import deck, plan
from agentdeck.model import data_dir

from .conftest import tree


def one(ref):
    return deck.resolve(deck.load(), [ref])


def run(verb, ref):
    p = deck.plan(verb, one(ref))
    plan.apply(p)
    return p


@pytest.mark.parametrize("ref", [
    "claude:skill:global:pdf-tools",
    "claude:skill:global:linked-skill",
    "reviewer",
    "git:sync",
    "fetch",
    "local-db",
    "web",
])
def test_disable_enable_undo_roundtrip(home, ref):
    before = tree(home / ".claude") | tree(home / "Projects") | {"cj": json.loads((home / ".claude.json").read_text())}
    item = one(ref)[0]

    run("disable", ref)
    after = deck.load()
    assert not any(i.id == item.id and i.enabled for i in after)
    disabled = [i for i in after if i.id == item.id]
    assert len(disabled) == 1 and not disabled[0].enabled

    run("enable", item.id)
    assert next(i for i in deck.load() if i.id == item.id).enabled

    plan.undo()  # undo enable → disabled again
    plan.undo()  # undo disable → original
    now = tree(home / ".claude") | tree(home / "Projects") | {"cj": json.loads((home / ".claude.json").read_text())}
    assert {k: v for k, v in now.items() if "agentdeck" not in k} == before
    assert json.loads((data_dir() / "state.json").read_text()).get("disabled", {}) == {}  # undo removes what it created


def test_mcp_disable_keeps_other_keys(home):
    run("disable", "fetch")
    cj = json.loads((home / ".claude.json").read_text())
    assert "fetch" not in cj["mcpServers"] and "ghost" in cj["mcpServers"]
    assert cj["numStartups"] == 7
    backups = list((data_dir() / "backups").rglob(".claude.json"))
    assert backups and "fetch" in backups[0].read_text()


def test_conflict_aborts_and_rolls_back(home):
    p = deck.plan("disable", one("fetch") + one("reviewer"))
    # Claude Code rewrites the server between plan and apply
    cj = json.loads((home / ".claude.json").read_text())
    cj["mcpServers"]["fetch"]["args"] = ["changed"]
    (home / ".claude.json").write_text(json.dumps(cj))
    before = tree(home / ".claude")
    with pytest.raises(plan.Conflict):
        plan.apply(p)
    assert tree(home / ".claude") == before
    assert plan.history() == []


def test_move_refuses_to_overwrite(home):
    p = deck.plan("disable", one("reviewer"))
    stash = p.actions[0]["dst"]
    (home / "x").write_text("")
    import pathlib
    pathlib.Path(stash).parent.mkdir(parents=True)
    pathlib.Path(stash).write_text("already here")
    with pytest.raises(plan.Conflict):
        plan.apply(p)
    assert (home / ".claude/agents/reviewer.md").exists()


def test_readonly_items_are_skipped(home):
    items = deck.load()
    targets = [i for i in items if i.name in ("docx", "tool-skill")]
    p = deck.plan("disable", targets)
    assert p.actions == [] and len(p.skipped) == 2


def test_plugin_toggle(home):
    run("disable", "tool@market")
    s = json.loads((home / ".claude/settings.json").read_text())
    assert s["enabledPlugins"]["tool@market"] is False and s["theme"] == "dark"
    items = deck.load()
    assert not next(i for i in items if i.name == "tool-skill").enabled
    run("enable", "tool@market")
    assert json.loads((home / ".claude/settings.json").read_text())["enabledPlugins"]["tool@market"] is True


def test_replace_is_undoable_and_refuses_a_stale_editor(home):
    path = home / ".claude/agents/reviewer.md"
    old = path.read_text()
    p = plan.Plan(summary="edit reviewer")
    p.replace(path, old, old + "\nA saved edit.\n")
    plan.apply(p)
    assert path.read_text().endswith("A saved edit.\n")
    plan.undo()
    assert path.read_text() == old
    path.write_text("edited elsewhere\n")
    with pytest.raises(plan.Conflict, match="changed since the edit was opened"):
        plan.apply(p)


def test_delete_goes_to_trash_and_undoes(home):
    run("delete", "reviewer")
    assert not (home / ".claude/agents/reviewer.md").exists()
    assert list((data_dir() / "trash").rglob("reviewer.md"))
    plan.undo()
    assert (home / ".claude/agents/reviewer.md").exists()


def test_delete_disabled_item(home):
    run("disable", "reviewer")
    run("delete", "reviewer")
    assert not any(i.name == "reviewer" for i in deck.load())
    assert list((data_dir() / "trash").rglob("reviewer.md"))


def test_tags_and_favorites(home):
    items = one("reviewer")
    plan.apply(deck.plan_tags(items, ["review", "daily"], []))
    plan.apply(deck.plan_favorite(items, True))
    i = one("reviewer")[0]
    assert {"review", "daily"} <= set(i.extra["tags"]) and i.extra["favorite"]
    assert [x.name for x in deck.search(deck.load(), "fav:yes tag:daily")] == ["reviewer"]
    plan.apply(deck.plan_tags(items, [], ["review", "daily"]))
    assert "review" not in one("reviewer")[0].extra["tags"]


def test_undo_removes_only_parents_it_created(home):
    import json

    f = home / "cfg.json"
    f.write_text(json.dumps({"keep": {}}))
    p = plan.Plan(summary="nested")
    p.json_set(f, ["keep", "a", "b", "c"], new=1)
    plan.apply(p)
    assert json.loads(f.read_text()) == {"keep": {"a": {"b": {"c": 1}}}}
    plan.undo()
    assert json.loads(f.read_text()) == {"keep": {}}  # pre-existing empty "keep" survives


def test_apply_wraps_unexpected_exceptions(home, monkeypatch):
    """Any non-Conflict failure out of apply is an ApplyError with a cause (P12 Task 5)."""

    def boom(a, backup_dir):
        raise ValueError("boom")

    monkeypatch.setattr(plan, "_run", boom)
    with pytest.raises(plan.ApplyError, match="boom"):
        plan.apply(deck.plan("disable", one("claude:skill:global:pdf-tools")))
    assert issubclass(plan.Conflict, plan.ApplyError)  # old catches keep working


def test_undo_wraps_unexpected_exceptions(home, monkeypatch):
    plan.apply(deck.plan("disable", one("claude:skill:global:pdf-tools")))

    def boom(a, backup_dir):
        raise RuntimeError("disk exploded")

    monkeypatch.setattr(plan, "_run", boom)
    with pytest.raises(plan.ApplyError, match="disk exploded"):
        plan.undo()


def test_history_survives_torn_line(home):
    """A half-written history line (Ctrl+C mid-write) is skipped, not a crash."""
    h = data_dir() / "history.jsonl"
    h.parent.mkdir(parents=True, exist_ok=True)
    h.write_text('{"at": "1", "summary": "good", "actions": []}\n{"at": "2", "summary": "TOR\n', encoding="utf-8")
    entries = plan.history()
    assert len(entries) == 1 and entries[0]["summary"] == "good"
    assert plan.undo() is not None  # undo still works off the torn history
