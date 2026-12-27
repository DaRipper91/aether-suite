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


def test_scan_opencode(home):
    items = {i.id: i for i in deck.load()}
    reviewer = items["opencode:agent:global:oc-reviewer"]
    assert reviewer.description == "Reviews opencode changes for style."
    assert "missing 'description'" in items["opencode:agent:global:no-desc"].warnings[0]

    search = items["opencode:mcp:global:search"]
    assert search.extra["config"]["command"] == ["sh", "-c", "true"] and search.enabled
    remote = items["opencode:mcp:global:oc-remote"]
    assert remote.extra["config"]["url"] == "https://example.com/mcp"

    proj = items[f"opencode:mcp:project:{home}/Projects/app:proj-tool"]
    assert proj.scope == f"project:{home}/Projects/app"
    assert deck.scope_label(search) == "opencode:global"


def test_opencode_agent_disable_enable(home):
    plan.apply(deck.plan("disable", [get("opencode:agent:global:oc-reviewer")]))
    cfg = json.loads((home / ".config/opencode/opencode.jsonc").read_text())
    assert "oc-reviewer" not in cfg["agent"] and "no-desc" in cfg["agent"]  # only the one key is gone
    assert not get("opencode:agent:global:oc-reviewer").enabled

    plan.apply(deck.plan("enable", [get("opencode:agent:global:oc-reviewer")]))
    cfg = json.loads((home / ".config/opencode/opencode.jsonc").read_text())
    assert cfg["agent"]["oc-reviewer"]["description"] == "Reviews opencode changes for style."
    assert get("opencode:agent:global:oc-reviewer").enabled


def test_opencode_agent_delete(home):
    plan.apply(deck.plan("delete", [get("opencode:agent:global:oc-reviewer")]))
    cfg = json.loads((home / ".config/opencode/opencode.jsonc").read_text())
    assert "oc-reviewer" not in cfg["agent"]
    assert not any(i.id == "opencode:agent:global:oc-reviewer" and i.enabled for i in deck.load())


def test_opencode_agent_cannot_be_copied_in(home):
    with pytest.raises(ValueError, match="opencode agents live inline"):
        PROVIDERS["opencode"].destination(Kind.AGENT, "x", "global")


def test_opencode_agent_cannot_be_copied_out(home):
    items = deck.load()
    src = next(i for i in items if i.id == "opencode:agent:global:oc-reviewer")
    with pytest.raises(NotImplementedError, match="opencode agents live inline"):
        sync.plan_copy(items, [src], sync.parse_scope("codex"))


def test_opencode_mcp_to_claude_and_back(home):
    copy("opencode:mcp:global:search", "claude")
    claude_cfg = json.loads((home / ".claude.json").read_text())["mcpServers"]["search"]
    assert claude_cfg["command"] == "sh" and claude_cfg["args"] == ["-c", "true"]
    assert get("claude:mcp:global:search").enabled

    plan.apply(deck.plan("disable", [get("opencode:mcp:global:search")]))
    cfg = json.loads((home / ".config/opencode/opencode.jsonc").read_text())
    assert "search" not in cfg["mcp"] and "oc-remote" in cfg["mcp"]
    plan.apply(deck.plan("enable", [get("opencode:mcp:global:search")]))
    assert get("opencode:mcp:global:search").enabled


def test_claude_mcp_to_opencode(home):
    copy("claude:mcp:global:fetch", "opencode")
    cfg = json.loads((home / ".config/opencode/opencode.jsonc").read_text())["mcp"]["fetch"]
    assert cfg["type"] == "local" and cfg["command"] == ["sh", "-c", "true"]
    assert get("opencode:mcp:global:fetch").enabled


def test_opencode_remote_mcp_round_trips(home):
    copy("opencode:mcp:global:oc-remote", "agy")
    agy_cfg = json.loads((home / ".gemini/config/mcp_config.json").read_text())["mcpServers"]["oc-remote"]
    assert agy_cfg["serverUrl"] == "https://example.com/mcp"


def test_opencode_config_with_comments_is_readable(home):
    text = (home / ".config/opencode/opencode.jsonc").read_text()
    assert "// a comment a real user might write" in text  # still there until agentdeck edits the file
    assert get("opencode:mcp:global:search").extra["config"]["environment"] == {"K": "V"}


def test_opencode_env_masked_in_preview(home):
    # "environment" (opencode's name for the env map), not "env" (the shared/neutral name) -
    # the preview pane must still find and mask it, not print the value in the clear.
    text = deck.preview(get("opencode:mcp:global:search"))
    assert "<masked:" in text and '"K": "<' in text and '"V"' not in text


def test_opencode_agent_preview_shows_only_its_block(home):
    # An inline agent's path is the whole opencode.jsonc: its preview must not leak the MCP
    # servers' env values from the rest of that file (bug B1).
    text = deck.preview(get("opencode:agent:global:oc-reviewer"))
    assert "Reviews opencode changes for style." in text
    assert '"V"' not in text and "search" not in text


def test_opencode_agent_has_no_raw_editor(home):
    # Editing it raw would open the whole shared config, secrets included.
    assert deck.editable_path(get("opencode:agent:global:oc-reviewer")) is None


def test_mask_secrets_nested():
    from agentdeck.model import masked

    masked_out = deck._mask_secrets({"prompt": "hi", "headers": {"Authorization": "x"},
                                     "tools": [{"api_key": "y", "name": "z"}]})
    assert masked_out == {"prompt": "hi", "headers": {"Authorization": masked("x")},
                          "tools": [{"api_key": masked("y"), "name": "z"}]}


def test_masked_fingerprint_is_stable_but_differs_on_rotation():
    """Equal secrets mask identically; a rotated secret produces a different mask (P12 Task 3)."""
    from agentdeck.model import mask_secrets

    old = mask_secrets({"headers": {"Authorization": "Bearer OLD"}})
    again = mask_secrets({"headers": {"Authorization": "Bearer OLD"}})
    rotated = mask_secrets({"headers": {"Authorization": "Bearer NEW"}})
    assert old == again and old != rotated
    assert "OLD" not in json.dumps(old) and "Bearer" not in json.dumps(rotated)


def test_single_config_raises_no_drift_warning(home):
    assert not [w for i in deck.load() for w in i.warnings if "both exist" in w]


def test_shadowed_config_is_warned_about(home):
    # _find_config takes the first CONFIG_NAMES hit, so a second config file is invisible:
    # its agents and MCP servers drop out of the deck with no error, and agentdeck's writes
    # land in the file the user isn't looking at. A drop-in opencode.jsonc (what capdeck's
    # transpiler writes) is the realistic way to reach this state.
    d = home / ".config/opencode"
    (d / "opencode.json").write_text(json.dumps(
        {"agent": {"shadowed": {"description": "Only in the ignored file."}},
         "mcp": {"shadowed-mcp": {"type": "local", "command": ["sh"]}}}, indent=2))

    assert not any(i.id == "opencode:agent:global:shadowed" for i in deck.load())

    warned = [i for i in deck.load() if any("both exist" in w for w in i.warnings)]
    assert warned, "items must carry a drift warning naming the shadowed file"
    message = warned[0].warnings[-1]
    assert "opencode.jsonc" in message and "ignoring opencode.json" in message
    assert str(d) in message


def test_project_config_drift_is_warned(home):
    app = home / "Projects/app"
    (app / ".opencode").mkdir(parents=True)
    (app / ".opencode/opencode.jsonc").write_text(json.dumps(
        {"agent": {"nested-shadow": {"description": "Ignored."}}}, indent=2))

    warned = [i for i in deck.load() if any("both exist" in w for w in i.warnings)]
    assert warned and any("nested-shadow" not in i.name for i in warned)


def test_opencode_nested_mcp_servers(home):
    cfg_file = home / ".config/opencode/opencode.jsonc"
    cfg_file.write_text(json.dumps({
        "mcp": {
            "servers": {
                "context7": {
                    "type": "remote",
                    "url": "https://mcp.context7.com/mcp"
                },
                "local-tool": {
                    "type": "local",
                    "command": ["tool-bin", "--arg"]
                }
            }
        }
    }, indent=2))

    items = {i.id: i for i in deck.load()}
    assert "opencode:mcp:global:context7" in items
    assert "opencode:mcp:global:local-tool" in items
    assert "opencode:mcp:global:servers" not in items

    c7 = items["opencode:mcp:global:context7"]
    assert c7.extra["keys"] == ["mcp", "servers", "context7"]
    assert c7.description == "remote: https://mcp.context7.com/mcp"

    lt = items["opencode:mcp:global:local-tool"]
    assert lt.extra["keys"] == ["mcp", "servers", "local-tool"]
    assert lt.description == "local: tool-bin --arg"

