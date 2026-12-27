import json

import pytest

from agentdeck import deck, plan, sync
from agentdeck.model import Kind
from agentdeck.providers import PROVIDERS


def get(item_id):
    return next(i for i in deck.load() if i.id == item_id)


def copy(item_id, dest, **kw):
    items = deck.load()
    p = sync.plan_copy(items, [next(i for i in items if i.id == item_id)], sync.parse_scope(dest), **kw)
    assert p.actions, p.skipped
    plan.apply(p)


def test_scan_kimi(home):
    items = {i.id: i for i in deck.load()}
    assert items["kimi:skill:global:kimi-skill"].description == "A global Kimi Code skill used in the agentdeck tests."
    search = items["kimi:mcp:global:kimi-search"]
    assert search.extra["config"]["command"] == "sh" and search.enabled
    proj = items[f"kimi:mcp:project:{home}/Projects/app:proj-kimi"]
    assert proj.scope == f"project:{home}/Projects/app"
    assert deck.scope_label(search) == "kimi:global"


def test_kimi_skill_disable_enable(home):
    plan.apply(deck.plan("disable", [get("kimi:skill:global:kimi-skill")]))
    assert not (home / ".kimi-code/skills/kimi-skill").exists()
    assert not get("kimi:skill:global:kimi-skill").enabled
    plan.apply(deck.plan("enable", [get("kimi:skill:global:kimi-skill")]))
    assert (home / ".kimi-code/skills/kimi-skill/SKILL.md").exists()


def test_kimi_mcp_to_claude_and_back(home):
    copy("kimi:mcp:global:kimi-search", "claude")
    claude_cfg = json.loads((home / ".claude.json").read_text())["mcpServers"]["kimi-search"]
    assert claude_cfg["command"] == "sh" and claude_cfg["args"] == ["-c", "true"]

    copy("claude:mcp:global:fetch", "kimi")
    kimi_cfg = json.loads((home / ".kimi-code/mcp.json").read_text())["mcpServers"]["fetch"]
    assert kimi_cfg["command"] == "sh" and kimi_cfg["args"] == ["-c", "true"]

    plan.apply(deck.plan("disable", [get("kimi:mcp:global:kimi-search")]))
    cfg = json.loads((home / ".kimi-code/mcp.json").read_text())
    assert "kimi-search" not in cfg["mcpServers"]
    plan.apply(deck.plan("enable", [get("kimi:mcp:global:kimi-search")]))
    assert get("kimi:mcp:global:kimi-search").enabled


def test_kimi_has_no_agents_or_commands(home):
    with pytest.raises(ValueError, match="Kimi has no"):
        PROVIDERS["kimi"].destination(Kind.AGENT, "x", "global")
    with pytest.raises(ValueError, match="Kimi has no"):
        PROVIDERS["kimi"].destination(Kind.COMMAND, "x", "global")
