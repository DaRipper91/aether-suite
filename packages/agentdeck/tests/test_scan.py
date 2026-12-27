import json

from agentdeck import deck, health
from agentdeck.model import Kind, state_file


def by_id(items):
    return {i.id: i for i in items}


def test_scans_every_kind_and_scope(home):
    items = by_id(deck.load())
    app = home / "Projects/app"
    for iid in [
        "claude:skill:global:pdf-tools",
        f"claude:skill:project:{app}:pdf-tools",
        "claude:skill:synced:docx",
        "claude:agent:global:reviewer",
        f"claude:agent:project:{app}:app-helper",
        f"claude:agent:project:{home}/Projects/deep/nested:deep",
        "claude:command:global:deploy",
        "claude:command:global:git:sync",
        "claude:mcp:global:fetch",
        f"claude:mcp:project:{app}:local-db",
        f"claude:mcp:project:{app}:proj-srv",
        f"claude:mcp:project:{home}:web",
        "claude:plugin:global:tool@market",
        "claude:skill:plugin:tool@market:tool-skill",
        "claude:command:plugin:tool@market:tool-cmd",
        "claude:mcp:plugin:tool@market:tool-mcp",
    ]:
        assert iid in items, iid
    assert not any(i.name == "hidden" for i in items.values()), "node_modules must be skipped"
    assert len(items) == len(deck.load()), "ids must be unique"


def test_descriptions_and_warnings(home):
    items = by_id(deck.load())
    assert items["claude:skill:global:bom"].description.startswith("Saved by a Windows")
    assert items["claude:command:global:deploy"].description == "Deploy the current branch to staging."
    assert items["claude:command:global:git:sync"].description == "Pull, rebase, push."
    assert "bad frontmatter" in items["claude:skill:global:broken"].warnings[0]
    assert items["claude:skill:global:nofile"].warnings == ["no SKILL.md"]
    assert "frontmatter missing 'name'" in items["claude:agent:global:nameless"].warnings
    assert items["claude:skill:global:linked-skill"].extra["link"].endswith("elsewhere/linked-skill")


def test_readonly_and_plugin_state(home):
    items = by_id(deck.load())
    assert items["claude:skill:synced:docx"].readonly
    assert items["claude:skill:plugin:tool@market:tool-skill"].readonly
    assert not items["claude:skill:global:pdf-tools"].readonly
    assert items["claude:plugin:global:tool@market"].enabled


def test_malformed_json_does_not_crash(home):
    (home / ".claude.json").write_text("{not json")
    items = deck.load()
    assert any(i.kind is Kind.SKILL for i in items)


def test_bad_disabled_records_do_not_break_the_catalog_or_doctor(home):
    state_file().parent.mkdir(parents=True)
    state_file().write_text(json.dumps({"disabled": {"broken": {"provider": "claude"}}}))
    assert any(i.kind is Kind.SKILL for i in deck.load())
    assert any("disabled record 'broken' is missing required fields" in f.message for f in health.doctor(deck.load()))


def test_auto_tags(home):
    items = by_id(deck.load())
    assert "azure" in items["claude:skill:global:azure-pricing"].extra["tags"]
    assert "pdf" in items["claude:skill:global:pdf-tools"].extra["tags"]  # 3 pdf-* items (2 Claude, 1 Codex)
    assert items["claude:agent:global:reviewer"].extra["tags"] == []  # no shared prefix


def test_search(home):
    items = deck.load()
    names = lambda q: [i.name for i in deck.search(items, q)]
    assert names("pdf-tools kind:skill scope:global provider:claude") == ["pdf-tools"]
    assert names("pdf-tools")[0] == "pdf-tools"
    assert set(names("tag:azure")) == {"azure-pricing", "azure-deploy", "azure-cost"}
    assert names("prices kind:skill") == ["azure-pricing"]  # description match
    assert "azure-pricing" in names("azprc")  # fuzzy subsequence
    assert all(i.kind is Kind.MCP for i in deck.search(items, "kind:mcp"))
    assert names("scope:~/Projects/app kind:agent") == ["app-helper"]
    assert names('warn:yes "no SKILL"') == [] and "nofile" in names("warn:yes")


def test_resolve(home):
    items = deck.load()
    assert deck.resolve(items, ["reviewer"])[0].kind is Kind.AGENT
    try:
        deck.resolve(items, ["pdf-tools"])
    except LookupError as e:
        assert "ambiguous" in str(e)
    else:
        raise AssertionError("pdf-tools exists in two scopes")
