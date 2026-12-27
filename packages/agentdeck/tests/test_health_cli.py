import json
import sys

from typer.testing import CliRunner

from agentdeck import deck, health
from agentdeck.cli import app

runner = CliRunner()


def messages(findings, name):
    return [f.message for f in findings if f.item and f.item.name == name]


def test_doctor(home):
    f = health.doctor(deck.load())
    assert "command not found: /nope/bin/server" in messages(f, "ghost")
    assert messages(f, "fetch") == []
    assert any("no description" in m for m in messages(f, "vague"))
    assert any("pipes a download into a shell" in m for m in messages(f, "installer"))
    assert any("defined 2×" in m for m in messages(f, "pdf-tools"))
    assert any("bad frontmatter" in m for m in messages(f, "broken"))


def test_probe_stdio(home, tmp_path):
    server = tmp_path / "srv.py"
    server.write_text("import sys\nsys.stdin.readline()\n"
                      "print('{\"jsonrpc\":\"2.0\",\"id\":1,\"result\":{}}', flush=True)\n")
    ok = {"command": sys.executable, "args": [str(server)]}
    dead = {"command": "sh", "args": ["-c", "exit 3"]}
    assert health._probe_stdio(ok, 5) is None
    assert "exited with code 3" in health._probe_stdio(dead, 5)


def test_probe_stdio_fast_exit_and_stdin_close_without_exit(home, monkeypatch):
    import subprocess

    dead = {"command": "sh", "args": ["-c", "exit 3"]}
    for _ in range(10):
        assert "exited with code 3" in health._probe_stdio(dead, 5)

    class _StdinClosingProc:
        pid = 999999

        class _Stdin:
            def write(self, _data):
                raise BrokenPipeError

            def flush(self):
                pass

            def close(self):
                pass

        stdin = _Stdin()
        stdout = None

        def poll(self):
            return None

        def wait(self, timeout=None):
            if timeout is not None:
                raise subprocess.TimeoutExpired(cmd="fake", timeout=timeout)
            return 0

    monkeypatch.setattr(health.subprocess, "Popen", lambda *a, **kw: _StdinClosingProc())
    monkeypatch.setattr(health, "_stop_process_group", lambda _proc: None)
    assert "closed its input" in health._probe_stdio({"command": "fake"}, 2)


def test_probe_http_unreachable(home):
    assert "unreachable" in health._probe_http("http://127.0.0.1:9/mcp", 2)


def test_cli_ls_search_show(home):
    r = runner.invoke(app, ["ls", "mcp", "--json"])
    assert r.exit_code == 0
    assert {"fetch", "ghost", "web"} <= {x["name"] for x in json.loads(r.stdout)}
    r = runner.invoke(app, ["search", "azure", "--json"])
    assert len(json.loads(r.stdout)) == 3
    r = runner.invoke(app, ["show", "fetch"])
    assert r.exit_code == 0 and "stdio" in r.stdout
    assert runner.invoke(app, ["show", "pdf-tools"]).exit_code == 1  # ambiguous


def test_cli_disable_confirm_and_undo(home):
    r = runner.invoke(app, ["disable", "-q", "tag:azure"], input="n\n")
    assert r.exit_code == 1 and (home / ".claude/skills/azure-cost").exists()
    assert r.stdout.count("move") == 3 and "state.json" not in r.stdout
    r = runner.invoke(app, ["disable", "-q", "tag:azure", "--yes"])
    assert r.exit_code == 0 and not (home / ".claude/skills/azure-cost").exists()
    r = runner.invoke(app, ["undo", "--yes"])
    assert r.exit_code == 0 and (home / ".claude/skills/azure-cost").exists()
    assert "Nothing to undo" in runner.invoke(app, ["undo"]).stdout


def test_cli_doctor_exit_code(home):
    r = runner.invoke(app, ["doctor", "--json"])
    assert any(x["level"] == "error" for x in json.loads(r.stdout))
    assert runner.invoke(app, ["doctor"]).exit_code == 1


def test_cli_copy_status_sync_diff(home):
    app_dir = home / "Projects/app"
    r = runner.invoke(app, ["copy", "claude:skill:global:azure-pricing", "--to", str(app_dir), "--yes"])
    assert r.exit_code == 0, r.stdout
    assert "tracked copies" in runner.invoke(app, ["status"]).stdout
    src = home / ".claude/skills/azure-pricing/SKILL.md"
    src.write_text(src.read_text() + "new line\n")
    r = runner.invoke(app, ["status", "--json"])
    assert json.loads(r.stdout)[0]["state"] == "changed"
    assert "+new line" not in runner.invoke(app, ["diff", f"claude:skill:project:{app_dir}:azure-pricing"]).stdout
    assert "-new line" in runner.invoke(app, ["diff", f"claude:skill:project:{app_dir}:azure-pricing"]).stdout
    r = runner.invoke(app, ["sync", "--yes"])  # no refs: everything that needs attention
    assert r.exit_code == 0 and "new line" in (app_dir / ".claude/skills/azure-pricing/SKILL.md").read_text()
    assert runner.invoke(app, ["status", "--json"]).stdout.strip() == "[]"
    assert runner.invoke(app, ["copy", "reviewer", "--to", "~/nope"]).exit_code == 2
