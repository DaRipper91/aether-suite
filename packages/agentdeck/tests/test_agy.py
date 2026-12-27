import json

from agentdeck import deck, plan, sync


def get(item_id):
    return next(i for i in deck.load() if i.id == item_id)


def copy(item_id, dest):
    items = deck.load()
    p = sync.plan_copy(items, [next(i for i in items if i.id == item_id)], sync.parse_scope(dest))
    assert p.actions, p.skipped
    plan.apply(p)


def test_scan_agy(home):
    items = {i.id: i for i in deck.load() if i.provider == "agy"}
    app = home / "Projects/app"
    assert "agy:skill:global:agy-skill" in items
    assert f"agy:skill:project:{app}:workspace-skill" in items
    assert not any(i.name == "gemini-cli-only" for i in items.values())  # Gemini CLI's folder isn't agy's
    assert items["agy:agent:global:helper"].description == "Helps with agy things in tests."
    assert items["agy:agent:global:bare"].warnings == ["no YAML frontmatter: agy ignores this agent"]
    assert items["agy:mcp:global:remote"].extra["config"]["serverUrl"].startswith("https://")
    assert items["agy:plugin:global:kit"].enabled and not items["agy:plugin:global:off"].enabled
    assert items["agy:skill:plugin:kit:kit-skill"].readonly


def test_plugin_toggle_writes_config_json(home):
    plan.apply(deck.plan("disable", [get("agy:plugin:global:kit")]))
    cfg = json.loads((home / ".gemini/config/config.json").read_text())
    assert cfg["plugins"]["kit"] == {"enabled": False} and cfg["userSettings"] == {"theme": "dark"}
    assert not get("agy:skill:plugin:kit:kit-skill").enabled
    plan.apply(deck.plan("enable", [get("agy:plugin:global:off")]))  # override plugin.json's "disabled"
    assert get("agy:plugin:global:off").enabled
    plan.undo()
    plan.undo()
    assert "plugins" not in json.loads((home / ".gemini/config/config.json").read_text())


def test_claude_to_agy_agent_skill_and_mcp(home):
    copy("claude:agent:global:reviewer", "agy")
    md = (home / ".gemini/agents/reviewer.agent.md").read_text()
    assert md.startswith("---\nname: reviewer\ndescription: Reviews diffs") and "You review code." in md
    assert get("agy:agent:global:reviewer").extra["sync"] == "ok"

    copy("claude:skill:global:azure-cost", "agy")
    assert (home / ".gemini/config/skills/azure-cost/SKILL.md").exists()
    copy("claude:skill:global:azure-pricing", f"agy:{home}/Projects/app")
    assert (home / "Projects/app/.agents/skills/azure-pricing/SKILL.md").exists()

    copy("agy:mcp:global:remote", "claude")
    cfg = json.loads((home / ".claude.json").read_text())["mcpServers"]["remote"]
    assert cfg == {"url": "https://example.com/sse", "type": "http"}
    copy("claude:mcp:global:remote", "codex")  # and on to Codex: url survives the round trip
    assert get("codex:mcp:global:remote").extra["config"] == {"url": "https://example.com/sse"}


def test_agy_to_claude_and_refusals(home):
    copy("agy:agent:global:helper", "claude")
    assert (home / ".claude/agents/helper.md").read_text().endswith("Be helpful.\n")
    items = deck.load()
    skip = lambda iid, dest: sync.plan_copy(  # noqa: E731
        items, [next(i for i in items if i.id == iid)], sync.parse_scope(dest)).skipped
    assert "agy has no commands" in skip("claude:command:global:deploy", "agy")[0]
    assert "only has per-project skills" in skip("claude:agent:global:reviewer", f"agy:{home}/Projects/app")[0]
    assert sync.parse_scope("agy") == "agy:global" and "agy" in deck.destinations(items)


def test_symlinked_agent_shows_link(home):
    target = home / "repo/agents/linked.agent.md"
    target.parent.mkdir(parents=True)
    target.write_text("---\nname: linked\ndescription: An agent that lives in another repo.\n---\nHi.\n")
    (home / ".gemini/agents/linked.agent.md").symlink_to(target)
    assert get("agy:agent:global:linked").extra["link"] == str(target)


def test_doctor_understands_serverurl(home):
    from agentdeck import health

    remote = get("agy:mcp:global:remote")
    assert health.check_mcp(remote) == []  # serverUrl counts as configured


def test_antigravity_alias_support(home):
    items = deck.load()
    # Search by alias
    agy_items = deck.search(items, "provider:antigravity")
    assert len(agy_items) > 0
    assert all(i.provider == "agy" for i in agy_items)

    # Scope parsing with alias
    assert sync.parse_scope("antigravity") == "agy:global"
    assert sync.parse_scope("antigravity:global") == "agy:global"
    assert sync.parse_scope(f"antigravity:{home}/Projects/app") == f"agy:project:{home}/Projects/app"

    # Resolving ID by alias prefix
    resolved = deck.resolve(items, ["antigravity:agent:global:helper"])
    assert len(resolved) == 1 and resolved[0].id == "agy:agent:global:helper"

    # Copying using alias destination
    copy("claude:skill:global:pdf-tools", "antigravity")
    assert (home / ".gemini/config/skills/pdf-tools/SKILL.md").exists()
