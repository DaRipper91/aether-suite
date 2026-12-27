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


def test_scan_cursor(home):
    items = {i.id: i for i in deck.load()}
    rule = items["cursor:rules:global:no-secrets"]
    assert rule.description == "Never commit secrets."
    assert rule.extra["globs"] == "**/*.env" and rule.extra["alwaysApply"] is False
    cmd = items["cursor:command:global:deploy"]
    assert cmd.description == "Run the deploy pipeline."
    mcp = items["cursor:mcp:global:cursor-search"]
    assert mcp.extra["config"]["command"] == "sh" and mcp.enabled
    proj_rule = items[f"cursor:rules:project:{home}/Projects/app:app-style"]
    assert proj_rule.scope == f"project:{home}/Projects/app" and proj_rule.extra["alwaysApply"] is True
    proj_mcp = items[f"cursor:mcp:project:{home}/Projects/app:proj-cursor"]
    assert proj_mcp.extra["config"]["command"] == "sh"


def test_cursor_owned_not_device(home):
    """The device scan must never double-list anything under ~/.cursor or a project's .cursor."""
    for i in deck.load():
        if ".cursor" in i.path:
            assert i.provider == "cursor", i


def test_cursor_rule_disable_enable(home):
    plan.apply(deck.plan("disable", [get("cursor:rules:global:no-secrets")]))
    assert not (home / ".cursor/rules/no-secrets.mdc").exists()
    assert not get("cursor:rules:global:no-secrets").enabled
    plan.apply(deck.plan("enable", [get("cursor:rules:global:no-secrets")]))
    assert (home / ".cursor/rules/no-secrets.mdc").exists()


def test_cursor_mcp_to_claude_and_back(home):
    copy("cursor:mcp:global:cursor-search", "claude")
    claude_cfg = json.loads((home / ".claude.json").read_text())["mcpServers"]["cursor-search"]
    assert claude_cfg["command"] == "sh" and claude_cfg["args"] == ["-c", "true"]

    copy("claude:mcp:global:fetch", "cursor")
    cfg = json.loads((home / ".cursor/mcp.json").read_text())["mcpServers"]["fetch"]
    assert cfg["command"] == "sh"

    plan.apply(deck.plan("disable", [get("cursor:mcp:global:cursor-search")]))
    cfg = json.loads((home / ".cursor/mcp.json").read_text())
    assert "cursor-search" not in cfg["mcpServers"]
    plan.apply(deck.plan("enable", [get("cursor:mcp:global:cursor-search")]))
    assert get("cursor:mcp:global:cursor-search").enabled


def test_cursor_rule_copy_between_scopes_keeps_mdc_frontmatter(home):
    copy("cursor:rules:global:no-secrets", f"project:{home / 'Projects/app'}")
    dst = home / "Projects/app/.cursor/rules/no-secrets.mdc"
    txt = dst.read_text()
    assert "description: Never commit secrets." in txt
    assert "globs: '**/*.env'" in txt and "Keep redacted env files out of commits." in txt


def test_cursor_has_no_agents(home):
    with pytest.raises(ValueError, match="Cursor has no"):
        PROVIDERS["cursor"].destination(Kind.AGENT, "x", "global")
