"""The device scan: what it finds, what it deliberately doesn't, and what it refuses to touch.

The snapshot design means `deck.load()` never walks. These tests therefore scan explicitly
and then assert against the snapshot, which is also the only way to be sure a fresh install
(no snapshot) degrades to an empty catalog rather than a slow or broken load.
"""

from pathlib import Path

import pytest

from agentdeck import deck, plan, sync
from agentdeck.model import Kind
from agentdeck.providers import PROVIDERS, device


@pytest.fixture
def scanned(home) -> list:
    """Run a device scan and write its snapshot, the way `agentdeck scan --device` does."""
    items, warns = device.scan_snapshot()
    assert not warns, warns
    device.write_snapshot(items, warns, home)
    return items


def a_skill(root: Path, name: str) -> Path:
    """A <dir>/SKILL.md bundle, the shape every tool's skills dir uses."""
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: A skill called {name}.\n---\n")
    return d / "SKILL.md"


# ---------------------------------------------------------------- what it finds


def test_scans_every_four_categories(scanned, home):
    kinds = {str(i.kind) for i in deck.load() if i.provider == "device"}
    assert kinds == {"chain", "rules", "skill", "agent", "mcp"}

    chain = next(i for i in deck.load() if i.name == "recon")
    assert chain.kind is Kind.CHAIN and chain.description == "Read-only recon pass"
    assert chain.extra["stages"] == 2

    orphan = next(i for i in deck.load() if i.name == "orphan-skill")
    assert orphan.kind is Kind.SKILL and orphan.description.startswith("A skill no tool")

    stray = next(i for i in deck.load() if i.name == "stray")
    assert stray.kind is Kind.MCP and stray.extra["keys"] == ["mcpServers", "stray"]


def test_rules_files_are_catalogued_per_directory(home, scanned):
    rules = {i.name for i in deck.load() if i.provider == "device" and i.kind is Kind.RULES}
    assert {"AGENTS.md", "CLAUDE.md"} <= rules

    agents_md = next(i for i in deck.load() if i.name == "AGENTS.md" and "loose" in i.path)
    assert agents_md.scope == f"project:{home}/Projects/loose"
    # The scope is what keeps 1,900 same-named files from colliding on id.
    assert len({i.id for i in deck.load()}) == len(deck.load())


def test_orphan_agent_outside_any_provider_root(scanned, home):
    agent = next(i for i in deck.load() if i.name == "loose-agent")
    assert agent.kind is Kind.AGENT
    assert agent.path == str(home / ".agents/agents/loose-agent.md")


# ---------------------------------------------------------------- what it must not find


def test_provider_roots_are_never_double_listed(home, scanned):
    """The whole point of pruning by subtree. ~/Projects/app/.claude/skills/pdf-tools is a
    real Claude item; listing it again as an orphan would make two items sharing a path."""
    items = deck.load()
    mine = {i.path for i in items if i.provider == "device" and i.kind is not Kind.MCP}
    theirs = {i.path for i in items if i.provider != "device" and i.kind is not Kind.MCP}
    assert not (mine & theirs), mine & theirs


def test_nested_project_dedupe_holds_at_depth(home, scanned):
    # ~/Projects/deep/nested/ is two levels below a project root, and the marker dir
    # ~/Projects/app/.claude/ is a child of a plain project dir. Neither may leak.
    assert not [i for i in deck.load() if i.provider == "device" and i.path.endswith("hidden.md")]


def test_a_claimed_project_config_is_not_a_stray_mcp(home, scanned):
    # ~/Projects/loose/nested/.mcp.json sits under a project root, so ClaudeProvider already
    # reads it. Only manifests outside every registered project are orphans. The server is
    # still listed -- once, by Claude.
    assert not [i for i in deck.load() if i.provider == "device" and i.name == "claimed"]
    assert [i for i in deck.load() if i.name == "claimed"]


def test_mentions_of_mcp_servers_are_not_mcp_manifests(home, scanned):
    """capdeck crawler.py:123: `("mcp" in name and endswith(".json")) or "mcpServers" in content`
    bound as `(A and B) or C`, so any file *mentioning* mcpServers became an MCP artifact.
    AGENTS.md here says the word and must stay a rules file."""
    item = next(i for i in deck.load() if i.path.endswith("loose/AGENTS.md"))
    assert item.kind is Kind.RULES
    assert not [i for i in deck.load() if i.provider == "device" and i.kind is Kind.MCP
                and "loose" in i.path and i.name == "AGENTS.md"]


def test_pyproject_is_not_an_agent(home, scanned):
    """capdeck crawler.py:113 classified any .toml containing `name =` as an agent, which is
    every pyproject.toml on the machine."""
    assert not [i for i in deck.load() if i.provider == "device" and i.path.endswith("pyproject.toml")]
    assert not [i for i in deck.load() if i.provider == "device" and i.name == "loose"]


def test_malformed_files_warn_instead_of_raising(home, scanned):
    # broken.toml is invalid TOML and sits in a hot zone; the scan must survive it.
    assert any(i.provider == "device" for i in deck.load())


def test_config_adds_to_the_defaults_and_never_replaces_them(home):
    """capdeck config.py:78 shallow-merged the user's `blacklist` over the default one, so
    naming a single directory to skip silently restored every *other* blacklisted directory.
    Here the user's key is unioned, so the defaults survive and only `jules` is added."""
    a_skill(home / "Projects/keepme", "kept")
    a_skill(home / "Projects/node_modules", "pruned")
    a_skill(home / "Projects/jules", "jules")
    a_skill(home / "Projects/other", "kept-too")
    cfg = home / ".config/agentdeck"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "config.toml").write_text('[device]\nskip_dirs = ["jules"]\n')

    names = {i.path for i in device.scan_snapshot()[0]}
    assert not [p for p in names if "node_modules" in p], "the default skip list was lost"
    assert not [p for p in names if "jules" in p]
    assert [p for p in names if "keepme" in p]
    assert [p for p in names if "other" in p]


def test_a_malformed_device_config_is_ignored(home, scanned):
    cfg = home / ".config/agentdeck"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "config.toml").write_text("[device\nbroken = ")
    assert [i for i in device.scan_snapshot()[0] if i.name == "orphan-skill"]


# ---------------------------------------------------------------- the snapshot


def test_load_does_not_walk(home, monkeypatch):
    """`deck.load()` reads the snapshot and nothing else. If this regresses, every front-end
    pays for a $HOME walk."""
    def boom(*a, **k):
        raise AssertionError("deck.load() must not walk the filesystem for device items")

    monkeypatch.setattr(device, "scan_snapshot", boom)
    assert not [i for i in deck.load() if i.provider == "device"]  # empty, but it did not walk


def test_no_snapshot_means_no_device_items(home):
    assert not [i for i in deck.load() if i.provider == "device"]
    assert "never run" in device.footer()


def test_snapshot_drops_items_that_vanished(home, scanned):
    """A device scan is a point-in-time read of $HOME, so it goes stale. Items that
    disappeared must leave the catalog rather than keep pointing at nothing."""
    orphan = next(i for i in deck.load() if i.name == "orphan-skill")
    total = len([i for i in deck.load() if i.provider == "device"])
    Path(orphan.path).rename(Path(f"{orphan.path}.moved"))
    assert not [i for i in deck.load() if i.name == "orphan-skill"]
    assert len([i for i in deck.load() if i.provider == "device"]) == total - 1
    assert f"{total - 1} of {total} item(s) still present" in device.footer()


def test_footer_reports_the_scan_time(home, scanned):
    assert "device scan:" in device.footer() and "still present" in device.footer()


# ---------------------------------------------------------------- ownership


@pytest.mark.parametrize("verb", ["disable", "delete"])
def test_device_items_refuse_disable_and_delete(home, scanned, verb):
    item = next(i for i in deck.load() if i.provider == "device" and i.kind is Kind.SKILL)
    p = deck.plan(verb, [item])
    assert not p.actions
    assert "not owned by agentdeck" in p.skipped[0]
    assert Path(item.path).exists()


def test_device_items_are_editable(home, scanned):
    """The other half of the decision: refusing to manage them must not mean read-only.
    Opening a stray AGENTS.md in the raw editor is the main thing a catalog is for."""
    item = next(i for i in deck.load() if i.provider == "device" and i.kind is Kind.RULES)
    assert not item.readonly
    assert deck.editable_path(item) == Path(item.path)


def test_copy_is_allowed_so_an_orphan_can_be_adopted(home, scanned):
    """Copy, not move: adopting a stray AGENTS.md into ~/.claude/ must leave the project's
    own file intact, or a tool that reads both would change behaviour silently."""
    orphan = next(i for i in deck.load() if i.name == "orphan-skill")
    p = sync.plan_copy(deck.load(), [orphan], "claude:global")
    assert p.actions and not p.skipped
    plan.apply(p)
    assert (home / ".claude/skills/orphan-skill/SKILL.md").exists()
    assert Path(orphan.path).exists(), "the original must survive a copy"


def test_adopting_refuses_to_guess_which_tool(home, scanned):
    """`--to global` means "this item's own tool's global scope". The device scan has no
    directories, so it asks for a tool rather than picking one for you."""
    orphan = next(i for i in deck.load() if i.name == "orphan-skill")
    p = sync.plan_copy(deck.load(), [orphan], "global")
    assert not p.actions
    assert "--to claude" in p.skipped[0]


def test_move_is_refused_so_adopting_never_consumes_the_original(home, scanned):
    """A move would consume the source. For a stray AGENTS.md that belongs to a project, a
    catalog that could move it is a foot-gun -- so move is refused and copy is the way."""
    orphan = next(i for i in deck.load() if i.name == "orphan-skill")
    p = sync.plan_copy(deck.load(), [orphan], "claude:global", move=True)
    assert not p.actions
    assert "not owned by agentdeck" in p.skipped[0]
    assert Path(orphan.path).exists()


def test_chains_and_rules_are_not_copyable_at_all(home, scanned):
    """Catalog-only. `sync.COPYABLE` excludes them, so `copy` is refused regardless of provider."""
    chain = next(i for i in deck.load() if i.name == "recon")
    p = sync.plan_copy(deck.load(), [chain], "global")
    assert not p.actions and "can't be copied" in p.skipped[0]


def test_device_is_not_a_copy_destination(home, scanned):
    # It owns no directories, so offering it as a `--to` target would only produce errors.
    assert "device" not in deck.destinations(deck.load())
    with pytest.raises(ValueError):
        PROVIDERS["device"].destination(Kind.SKILL, "x", "global")


# ---------------------------------------------------------------- the filters


def test_nav_rows_are_all_reachable(home, scanned):
    """No `kind:` or `provider:` row in the nav may match zero items.

    `kind:chain`, `kind:rules` and `provider:device` were all dead rows that shipped green,
    because no test asserted the nav against the catalog.
    """
    items = deck.load()
    dead = []
    for value, label in deck.NAV:
        if value.startswith(("kind:", "provider:", "scope:")):
            key, _, val = value.partition(":")
            if not deck.search(items, value):
                dead.append(f"{value} ({label})")
    assert not dead, f"nav rows matching nothing: {dead}"


def test_device_items_are_filterable_and_tagged(home, scanned):
    items = deck.load()
    assert deck.search(items, "kind:chain")
    assert deck.search(items, "provider:device")
    assert deck.search(items, "scope:project")
    assert not deck.search(items, "provider:kimi kind:chain")
