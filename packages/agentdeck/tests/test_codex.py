import json
import tomllib

import pytest

from agentdeck import deck, health, plan, sync
from agentdeck.providers import PROVIDERS


def get(item_id):
    return next(i for i in deck.load() if i.id == item_id)


def copy(item_id, dest, **kw):
    items = deck.load()
    p = sync.plan_copy(items, [next(i for i in items if i.id == item_id)], sync.parse_scope(dest), **kw)
    assert p.actions, p.skipped
    plan.apply(p)


def state(item_id):
    return get(item_id).extra.get("sync")


def test_scan_codex(home):
    items = {i.id: i for i in deck.load()}
    assert items["codex:skill:global:niri-forge"].description.startswith("Seven-phase")
    guard = items["codex:agent:global:niri-guard"]
    assert guard.description == "Read-only validator for niri drafts." and guard.extra["model"] == "gpt-5.6"
    assert "bad TOML" in items["codex:agent:global:broken"].warnings[0]
    assert items["codex:mcp:global:search"].extra["config"]["command"] == "sh"
    assert deck.scope_label(guard) == "codex:global"
    assert [i.name for i in deck.search(list(items.values()), "provider:codex kind:agent")] == ["broken", "niri-guard"]


def test_same_name_in_two_tools_is_not_a_duplicate(home):
    msgs = [f.message for f in health.doctor(deck.load()) if f.item and f.item.name == "pdf-tools"]
    assert any("defined 2×" in m for m in msgs)  # Claude global + Claude project, not the Codex one
    assert not any("3×" in m for m in msgs)


def test_codex_skill_to_claude_tracked(home):
    copy("codex:skill:global:niri-forge", "claude:global")
    tid = "claude:skill:global:niri-forge"
    assert (home / ".claude/skills/niri-forge/SKILL.md").read_text() == (
        home / ".codex/skills/niri-forge/SKILL.md").read_text()
    assert state(tid) == "ok"
    src = home / ".codex/skills/niri-forge/SKILL.md"
    src.write_text(src.read_text() + "Phase 8.\n")
    assert state(tid) == "changed"
    plan.apply(sync.plan_sync(deck.load(), [get(tid)], "push"))
    assert "Phase 8." in (home / ".claude/skills/niri-forge/SKILL.md").read_text() and state(tid) == "ok"


def test_codex_agent_converts_to_claude_and_back(home):
    copy("codex:agent:global:niri-guard", "claude")
    tid = "claude:agent:global:niri-guard"
    md = (home / ".claude/agents/niri-guard.md").read_text()
    assert md.startswith("---\nname: niri-guard\ndescription: Read-only validator for niri drafts.\n---\n")
    assert "Validate the draft.\nNever write." in md and "gpt-5.6" not in md  # Codex model id doesn't carry over
    assert state(tid) == "ok"  # converted copies hash consistently

    (home / ".claude/agents/niri-guard.md").write_text(md.replace("Never write.", "Never write. Ever."))
    assert state(tid) == "edited"
    plan.apply(sync.plan_sync(deck.load(), [get(tid)], "pull"))
    back = tomllib.loads((home / ".codex/agents/niri-guard.toml").read_text())
    assert "Never write. Ever." in back["developer_instructions"]
    assert back["model"] == "gpt-5.6" and back["model_reasoning_effort"] == "high"  # Codex settings kept
    assert back["name"] == "niri_guard" and state(tid) == "ok"


def test_claude_agent_to_codex(home):
    copy("claude:agent:global:reviewer", "codex")
    data = tomllib.loads((home / ".codex/agents/reviewer.toml").read_text())
    assert data == {"name": "reviewer", "description": "Reviews diffs for bugs and style problems.",
                    "developer_instructions": "\nYou review code.\n"}
    assert state("codex:agent:global:reviewer") == "ok"
    plan.undo()
    assert not (home / ".codex/agents/reviewer.toml").exists()


def test_mcp_between_json_and_toml_keeps_comments(home):
    copy("claude:mcp:global:fetch", "codex")
    text = (home / ".codex/config.toml").read_text()
    assert "# my codex settings" in text and "# keep this comment" in text
    assert tomllib.loads(text)["mcp_servers"]["fetch"] == {"command": "sh", "args": ["-c", "true"]}
    assert state("codex:mcp:global:fetch") == "ok"

    copy("codex:mcp:global:search", "claude")
    assert json.loads((home / ".claude.json").read_text())["mcpServers"]["search"]["command"] == "sh"

    plan.apply(deck.plan("disable", [get("codex:mcp:global:search")]))
    text = tomllib.loads((home / ".codex/config.toml").read_text())
    assert "search" not in text["mcp_servers"] and "fetch" in text["mcp_servers"]
    plan.apply(deck.plan("enable", [get("codex:mcp:global:search")]))
    assert "# keep this comment" in (home / ".codex/config.toml").read_text()
    assert get("codex:mcp:global:search").enabled


def test_codex_file_disable_enable(home):
    plan.apply(deck.plan("disable", [get("codex:skill:global:niri-forge")]))
    assert not (home / ".codex/skills/niri-forge").exists()
    assert not get("codex:skill:global:niri-forge").enabled
    plan.apply(deck.plan("enable", [get("codex:skill:global:niri-forge")]))
    assert (home / ".codex/skills/niri-forge/SKILL.md").exists()


def test_refusals_and_parsing(home):
    items = deck.load()
    skip = lambda iid, dest, **kw: sync.plan_copy(  # noqa: E731
        items, [next(i for i in items if i.id == iid)], sync.parse_scope(dest), **kw).skipped
    assert "Codex has no commands" in skip("claude:command:global:deploy", "codex")[0]
    assert "per-project" in skip("claude:skill:global:azure-cost", f"codex:{home}/Projects/app")[0]
    assert "moving between tools" in skip("claude:skill:global:azure-cost", "codex", move=True)[0]
    assert "already exists" in skip("claude:skill:global:pdf-tools", "codex")[0]
    assert sync.parse_scope("codex") == "codex:global"
    assert sync.parse_scope("claude:~/Projects/app") == f"claude:project:{home}/Projects/app"
    assert "codex" in deck.destinations(items)
    with pytest.raises(ValueError):
        PROVIDERS["codex"].destination(__import__("agentdeck.model").model.Kind.COMMAND, "x", "global")
