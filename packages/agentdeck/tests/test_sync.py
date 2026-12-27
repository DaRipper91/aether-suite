import json
import shutil

import pytest

from agentdeck import deck, plan, sync
from agentdeck.model import data_dir

from .conftest import tree


@pytest.fixture
def app_scope(home):
    return f"project:{home / 'Projects/app'}"


def get(item_id):
    return next(i for i in deck.load() if i.id == item_id)


def apply(p):
    assert p.actions, p.skipped
    plan.apply(p)


def copy(ref, scope, **kw):
    items = deck.load()
    p = sync.plan_copy(items, deck.resolve(items, [ref]), scope, **kw)
    apply(p)


def push(tid, direction="push", force=False):
    items = deck.load()
    p = sync.plan_sync(items, [next(i for i in items if i.id == tid)], direction, force)
    return p


def test_copy_skill_and_track_states(home, app_scope):
    copy("claude:skill:global:azure-pricing", app_scope)
    tid = f"claude:skill:{app_scope}:azure-pricing"
    dst = home / "Projects/app/.claude/skills/azure-pricing/SKILL.md"
    src = home / ".claude/skills/azure-pricing/SKILL.md"
    assert dst.read_text() == src.read_text()
    assert get(tid).extra["sync"] == "ok"
    assert tid in get("claude:skill:global:azure-pricing").extra["copies"]

    src.write_text(src.read_text() + "\nMore.\n")
    assert get(tid).extra["sync"] == "changed"
    apply(push(tid))
    assert dst.read_text() == src.read_text() and get(tid).extra["sync"] == "ok"
    assert list((data_dir() / "backups").rglob("azure-pricing"))  # old copy kept

    dst.write_text(dst.read_text() + "\nLocal tweak.\n")
    assert get(tid).extra["sync"] == "edited"
    p = push(tid)
    assert not p.actions and "edited" in p.skipped[0]
    apply(push(tid, "pull"))
    assert src.read_text() == dst.read_text() and get(tid).extra["sync"] == "ok"

    src.write_text("a\n")
    dst.write_text("b\n")
    assert get(tid).extra["sync"] == "conflict"
    assert "-a\n+b\n" in sync.diff(deck.load(), get(tid))
    apply(push(tid, force=True))
    assert dst.read_text() == "a\n"

    apply(push(tid, "detach"))
    assert "sync" not in get(tid).extra and sync.records() == {}


def test_orphaned_and_missing(home, app_scope):
    copy("claude:skill:global:azure-cost", app_scope)
    tid = f"claude:skill:{app_scope}:azure-cost"
    shutil.rmtree(home / ".claude/skills/azure-cost")
    assert get(tid).extra["sync"] == "orphaned"
    assert not push(tid).actions
    shutil.rmtree(home / "Projects/app/.claude/skills/azure-cost")
    assert [s for _, _, s in sync.status(deck.load())] == ["missing"]


def test_copy_refuses_existing_unless_forced(home, app_scope):
    items = deck.load()
    p = sync.plan_copy(items, [get("claude:skill:global:pdf-tools")], app_scope)
    assert not p.actions and "already exists" in p.skipped[0]
    copy("claude:skill:global:pdf-tools", app_scope, force=True)
    project_copy = home / "Projects/app/.claude/skills/pdf-tools/SKILL.md"
    assert "Fill, merge" in project_copy.read_text()
    assert any("shadows" in f.read_text() for f in (data_dir() / "backups").rglob("SKILL.md"))


def test_copy_nested_command_and_readonly_source(home, app_scope):
    copy("git:sync", app_scope)
    assert (home / "Projects/app/.claude/commands/git/sync.md").exists()
    copy("docx", "global")  # claude.ai-synced skills are read-only but can be copied out
    assert (home / ".claude/skills/docx/SKILL.md").exists()


def test_copy_mcp_between_config_files(home, app_scope):
    copy("fetch", app_scope)
    mj = json.loads((home / "Projects/app/.mcp.json").read_text())
    assert mj["mcpServers"]["fetch"]["command"] == "sh" and "proj-srv" in mj["mcpServers"]
    tid = f"claude:mcp:{app_scope}:fetch"
    assert get(tid).extra["sync"] == "ok"
    cj = json.loads((home / ".claude.json").read_text())
    cj["mcpServers"]["fetch"]["args"] = ["-c", "echo hi"]
    (home / ".claude.json").write_text(json.dumps(cj))
    assert get(tid).extra["sync"] == "changed"
    apply(push(tid))
    assert json.loads((home / "Projects/app/.mcp.json").read_text())["mcpServers"]["fetch"]["args"][1] == "echo hi"


def test_move_and_undo(home, app_scope):
    before = tree(home / ".claude") | tree(home / "Projects")
    items = deck.load()
    apply(sync.plan_copy(items, deck.resolve(items, ["reviewer"]), app_scope, move=True))
    assert not (home / ".claude/agents/reviewer.md").exists()
    assert (home / "Projects/app/.claude/agents/reviewer.md").exists()
    assert sync.records() == {}  # a move is not a tracked copy
    plan.undo()
    assert tree(home / ".claude") | tree(home / "Projects") == before


def test_undo_copy_trashes_it(home, app_scope):
    copy("claude:skill:global:azure-deploy", app_scope)
    plan.undo()
    assert not (home / "Projects/app/.claude/skills/azure-deploy").exists()
    assert list((data_dir() / "trash").rglob("azure-deploy"))
    assert sync.records() == {}


def test_refusals(home, app_scope):
    items = deck.load()
    skip = lambda refs, scope, **kw: sync.plan_copy(items, deck.resolve(items, refs), scope, **kw).skipped  # noqa: E731
    assert "can't be copied" in skip(["tool@market"], app_scope)[0]
    assert "global scope" in skip(["reviewer"], f"project:{home}")[0]
    assert "already in that scope" in skip(["reviewer"], "global")[0]
    assert "read-only" in skip(["docx"], "global", move=True)[0]
    bulk = skip(["installer", "reviewer"], app_scope)
    assert len(bulk) == 1 and "pipes a download" in bulk[0]
    assert skip(["installer"], app_scope) == []  # alone is fine


def test_parse_scope(home):
    assert sync.parse_scope("global") == "global"
    assert sync.parse_scope("~/Projects/app") == f"project:{home / 'Projects/app'}"
    assert sync.parse_scope(f"project:{home}/Projects/app/") == f"project:{home / 'Projects/app'}"
    with pytest.raises(ValueError):
        sync.parse_scope("~/nope")


def test_sync_filter(home, app_scope):
    copy("claude:skill:global:azure-pricing", app_scope)
    items = deck.load()
    assert [i.name for i in deck.search(items, "sync:yes")] == ["azure-pricing"]
    assert deck.search(items, "sync:attention") == []


def test_mcp_secrets_masked_in_diff_and_rotation_visible(home, app_scope):
    """P12 Task 3: no env/headers value reaches sync.diff, but rotation still shows as a change."""
    import re

    cj = json.loads((home / ".claude.json").read_text())
    srv = cj["mcpServers"]["fetch"]
    srv.update({"env": {"API_KEY": "sk-live-OLD"}, "headers": {"Authorization": "Bearer OLD"}})
    (home / ".claude.json").write_text(json.dumps(cj))
    copy("fetch", app_scope)
    tid = f"claude:mcp:{app_scope}:fetch"

    # rotate the secret on the source
    cj = json.loads((home / ".claude.json").read_text())
    cj["mcpServers"]["fetch"]["env"]["API_KEY"] = "sk-live-NEW"
    (home / ".claude.json").write_text(json.dumps(cj))

    d = sync.diff(deck.load(), get(tid))
    assert "sk-live" not in d and "Bearer OLD" not in d  # neither value leaks
    assert "<masked:" in d
    fps = set(re.findall(r"<masked:[0-9a-f]{4}>", d))
    assert len(fps) >= 2  # rotated value fingerprints differently — the change survived masking

    # the tracked-copy hash still hashes the real config (no phantom/no-missed states)
    assert get(tid).extra["sync"] == "changed"

def test_mcp_secrets_masked_in_cli_show(home, app_scope):
    """show and show --json never print an env/headers value."""
    from typer.testing import CliRunner

    from agentdeck import cli

    cj = json.loads((home / ".claude.json").read_text())
    cj["mcpServers"]["fetch"].update({"env": {"API_KEY": "sk-live-secret"},
                                      "headers": {"Authorization": "Bearer secret"}})
    (home / ".claude.json").write_text(json.dumps(cj))
    runner = CliRunner()

    r = runner.invoke(cli.app, ["show", "fetch"])
    assert r.exit_code == 0 and "sk-live" not in r.output and "Bearer" not in r.output
    r = runner.invoke(cli.app, ["show", "fetch", "--json"])
    assert r.exit_code == 0 and "sk-live" not in r.output and "Bearer" not in r.output
