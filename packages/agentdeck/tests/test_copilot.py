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


def test_scan_copilot(home):
    items = {i.id: i for i in deck.load()}
    agent = items["copilot:agent:global:copilot-reviewer"]
    assert agent.description == "A personal Copilot custom agent used in the agentdeck tests."
    flat = items["copilot:skill:global:copilot-flat"]
    assert flat.description == "A flat Copilot skill used in the agentdeck tests."
    bundled = items["copilot:skill:global:copilot-skill"]
    assert bundled.description == "A personal Copilot skill used in the agentdeck tests."
    fetch = items["copilot:mcp:global:copilot-fetch"]
    assert fetch.extra["config"]["command"] == "sh" and fetch.enabled
    proj = items[f"copilot:mcp:project:{home}/Projects/app:proj-copilot"]
    assert proj.scope == f"project:{home}/Projects/app"


def test_copilot_skills_not_double_listed(home):
    """A SKILL.md bundle must not ALSO appear via the flat-file scan (live-scan bug:
    _markdown's rglob listed icon-design twice on a real ~/.copilot/skills tree)."""
    items = [i for i in deck.load() if i.provider == "copilot" and i.kind is Kind.SKILL]
    assert {i.name for i in items} == {"copilot-skill", "copilot-flat"}
    assert not any(":" in i.name for i in items)


def test_copilot_agent_disable_enable(home):
    plan.apply(deck.plan("disable", [get("copilot:agent:global:copilot-reviewer")]))
    assert not (home / ".copilot/agents/copilot-reviewer.agent.md").exists()
    assert not get("copilot:agent:global:copilot-reviewer").enabled
    plan.apply(deck.plan("enable", [get("copilot:agent:global:copilot-reviewer")]))
    assert (home / ".copilot/agents/copilot-reviewer.agent.md").exists()


def test_copilot_mcp_to_claude_and_back(home):
    copy("copilot:mcp:global:copilot-fetch", "claude")
    claude_cfg = json.loads((home / ".claude.json").read_text())["mcpServers"]["copilot-fetch"]
    assert claude_cfg["command"] == "sh" and claude_cfg["args"] == ["-c", "true"]

    copy("claude:mcp:global:fetch", "copilot")
    # render_mcp backfills Copilot's "type": "local" (and a tools allowlist) for a command server
    cfg = json.loads((home / ".copilot/mcp-config.json").read_text())["mcpServers"]["fetch"]
    assert cfg["command"] == "sh" and cfg["type"] == "local" and cfg["tools"] == ["*"]

    plan.apply(deck.plan("disable", [get("copilot:mcp:global:copilot-fetch")]))
    cfg = json.loads((home / ".copilot/mcp-config.json").read_text())
    assert "copilot-fetch" not in cfg["mcpServers"]
    plan.apply(deck.plan("enable", [get("copilot:mcp:global:copilot-fetch")]))
    assert get("copilot:mcp:global:copilot-fetch").enabled


def test_copilot_agent_copy_roundtrip(home):
    copy("copilot:agent:global:copilot-reviewer", "claude")
    txt = (home / ".claude/agents/copilot-reviewer.md").read_text()
    assert "name: copilot-reviewer" in txt and "Be thorough." in txt

    copy("claude:agent:global:copilot-reviewer", "copilot", force=True)
    txt = (home / ".copilot/agents/copilot-reviewer.agent.md").read_text()
    assert "name: copilot-reviewer" in txt and "Be thorough." in txt


def test_copilot_has_no_rules(home):
    with pytest.raises(ValueError, match="Copilot has no"):
        PROVIDERS["copilot"].destination(Kind.RULES, "x", "global")
