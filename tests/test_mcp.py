"""The MCP tab: list, probe and switch MCP servers through agentdeck's engine, in a throwaway home."""
from __future__ import annotations

import json
import sys

import pytest

pytest.importorskip("agentdeck", reason="optional guest agentdeck is not installed")

from aether.core.bus import SignalBus  # noqa: E402
from aether.data import mcp  # noqa: E402
from aether.ui.views.mcp import McpView  # noqa: E402

SECRET = "sk-test-0123456789abcdefghijklmnop"
ECHO = ("import sys,json\nsys.stdin.readline()\n"
        "print(json.dumps({'jsonrpc':'2.0','id':1,'result':{}}),flush=True)\nsys.stdin.read()\n")


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".config/opencode").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    for var, sub in (("XDG_CONFIG_HOME", ".config"), ("XDG_DATA_HOME", ".local/share"),
                     ("XDG_STATE_HOME", ".local/state"), ("XDG_CACHE_HOME", ".cache")):
        monkeypatch.setenv(var, str(home / sub))
    for var in ("CODEX_HOME", "CLAUDE_CONFIG_DIR", "COPILOT_HOME"):
        monkeypatch.delenv(var, raising=False)
    (home / ".claude.json").write_text(json.dumps({"mcpServers": {"echo": {
        "command": sys.executable, "args": ["-c", ECHO], "env": {"API_KEY": SECRET}}}}))
    (home / ".config/opencode/opencode.json").write_text(json.dumps({"mcp": {"servers": {
        "off": {"type": "local", "command": ["nope-not-a-command", "--token", SECRET], "disabled": True},
        "web": {"type": "remote", "url": f"https://u:{SECRET}@example.invalid/mcp?key={SECRET}",
                "headers": {"Authorization": f"Bearer {SECRET}"}}}}}))
    return home


def _named(name):
    return next(s for s in mcp.servers() if s.name == name)


def _config(home):
    return json.loads((home / ".config/opencode/opencode.json").read_text())["mcp"]["servers"]


def test_lists_servers_from_both_tools_without_secrets(home) -> None:
    rows = mcp.servers()
    assert {(r.name, r.tool, r.enabled) for r in rows} == {
        ("echo", "claude", True), ("off", "opencode", False), ("web", "opencode", True)}
    shown = " ".join(f"{r.target} {r.kind} {r.scope}" for r in rows)
    assert SECRET not in shown
    assert "https://example.invalid/mcp" in shown


def test_a_pinned_git_source_stays_readable() -> None:
    url = "git+https://github.com/googlecolab/colab-mcp@b9ab3899e0f1fa493390b1fd6d54aa2e464ecdf1"
    assert mcp.safe_target({"command": "uvx", "args": [url]}) == f"uvx {url}"


def test_turning_off_and_on_again_restores_the_entry(home) -> None:
    before = json.loads((home / ".claude.json").read_text())["mcpServers"]["echo"]
    mcp.apply(mcp.plan_toggle(_named("echo").id))
    assert "echo" not in json.loads((home / ".claude.json").read_text())["mcpServers"]
    assert _named("echo").enabled is False
    mcp.apply(mcp.plan_toggle(_named("echo").id))
    assert json.loads((home / ".claude.json").read_text())["mcpServers"]["echo"] == before


def test_turning_on_clears_a_disabled_flag_in_the_file(home) -> None:
    mcp.apply(mcp.plan_toggle(_named("off").id))
    assert "disabled" not in _config(home)["off"]
    assert _named("off").enabled is True


def test_a_file_changed_after_planning_is_left_alone(home) -> None:
    plan = mcp.plan_toggle(_named("off").id)
    path = home / ".config/opencode/opencode.json"
    data = json.loads(path.read_text())
    data["mcp"]["servers"]["off"]["timeout"] = 5
    path.write_text(json.dumps(data))
    with pytest.raises(mcp.ApplyError):
        mcp.apply(plan)
    assert _config(home)["off"]["disabled"] is True


def test_probe_answers_and_reports_a_broken_server(home) -> None:
    assert mcp.probe(_named("echo").id) == "ok"
    assert "command not found" in mcp.probe(_named("off").id)


def test_view_lists_and_only_writes_after_confirmation(qapp, qtbot, theme, home) -> None:
    view = McpView(theme, SignalBus())
    view.refresh()
    qtbot.waitUntil(lambda: view.table.rowCount() == 3, timeout=15000)
    view.select("echo")
    view.confirm = lambda _text: False
    view.toggle_selected()
    assert _named("echo").enabled is True
    seen: list[str] = []
    view.confirm = lambda text: seen.append(text) or True
    view.toggle_selected()
    assert _named("echo").enabled is False
    assert "mcpServers.echo" in seen[0] and SECRET not in seen[0]
    view.close()


def test_view_probes_in_the_background(qapp, qtbot, theme, home) -> None:
    view = McpView(theme, SignalBus())
    view.refresh()
    qtbot.waitUntil(lambda: view.table.rowCount() == 3, timeout=15000)
    view.select("echo")
    view.probe_selected()
    qtbot.waitUntil(lambda: view.result_for("echo") == "ok", timeout=20000)
    view.close()


def test_view_without_agentdeck_shows_the_install_line(qapp, theme, monkeypatch) -> None:
    monkeypatch.setattr(mcp, "available", lambda: False)
    view = McpView(theme, SignalBus())
    assert "agentdeck" in view.card.command.text()
