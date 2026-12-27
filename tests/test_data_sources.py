"""Data layer tests. No Qt, no network beyond a throwaway loopback server."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from aether.data import FleetSource, HexmindSource, MimirSource
from aether.data.source import get_json

REGISTRY = """
[asahi]
aliases = ["m1"]
kind = "linux"
arch = "aarch64"
pkg = "dnf"

[desktop]
kind = "linux"
arch = "x86_64"
pkg = "pacman"
"""


@pytest.fixture
def armory(tmp_path):
    (tmp_path / "hosts").mkdir()
    (tmp_path / "inventory").mkdir()
    (tmp_path / "hosts" / "registry.toml").write_text(REGISTRY)
    (tmp_path / "inventory" / "asahi.json").write_text(json.dumps({
        "generated": "2026-10-20",
        "items": [{"kind": "agent", "name": "a", "path": "/secret/p"}, {"kind": "skill", "name": "b"},
                  {"kind": "skill", "name": "c"}],
        "mcp": [{"name": "m", "env": {"KEY": "hunter2"}}],
    }))
    return tmp_path


def test_fleet_lists_hosts_and_snapshot_counts(armory):
    res = FleetSource(armory).fetch()
    assert res.ok
    hosts = res.data["hosts"]
    assert set(hosts) == {"asahi", "desktop"}
    assert hosts["asahi"]["snapshot"]["by_kind"] == {"agent": 1, "skill": 2}
    assert hosts["asahi"]["snapshot"]["mcp_servers"] == 1
    assert hosts["desktop"]["snapshot"] is None  # no snapshot file is not an error


def test_fleet_never_leaks_paths_or_env(armory):
    text = json.dumps(FleetSource(armory).fetch().data)
    assert "hunter2" not in text and "/secret/p" not in text


def test_fleet_missing_registry_degrades(tmp_path):
    res = FleetSource(tmp_path).fetch()
    assert not res.ok and res.error


class _Handler(BaseHTTPRequestHandler):
    routes: dict[str, object] = {}
    seen: list[dict] = []

    def do_GET(self):  # noqa: N802
        type(self).seen.append({"path": self.path, "headers": dict(self.headers)})
        if self.path in self.routes:
            body = json.dumps(self.routes[self.path]).encode()
            self.send_response(200)
        else:
            body, _ = b"{}", self.send_response(404)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture
def server():
    _Handler.routes, _Handler.seen = {}, []
    srv = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", _Handler
    srv.shutdown()


def test_mimir_summary_and_token_header(server):
    url, h = server
    h.routes = {
        "/api/mimir/scan": {"counts": {"skill": 3}, "flags": [{"kind": "x", "msg": "m", "secret": "s"}],
                            "running_agents": [1]},
        "/api/mimir/quarantine": {"entries": [1, 2]},
        "/api/mimir/journal": {"entries": [1]},
    }
    res = MimirSource(url, token="tok").fetch()
    assert res.ok
    assert res.data["flag_count"] == 1 and res.data["quarantined"] == 2 and res.data["running_agents"] == 1
    assert "secret" not in res.data["flags"][0]
    assert all(r["headers"].get("X-Mimir-Token") == "tok" for r in h.seen)
    assert all("tok" not in r["path"] for r in h.seen)  # never in the URL


def test_hexmind_summary(server):
    url, h = server
    h.routes = {"/api/status": {"lead": "claude", "members": ["a", "b"], "is_busy": True,
                                "active_tasks": [1, 2], "pending_plan": {"tasks": [1]}}}
    res = HexmindSource(url, token="t").fetch()
    assert res.data["busy"] and res.data["active_tasks"] == 2 and res.data["pending_plan_tasks"] == 1
    assert h.seen[0]["headers"]["Authorization"] == "Bearer t"


def test_http_error_and_down_server_degrade(server):
    url, _ = server
    assert "404" in MimirSource(url).fetch().error
    assert "unreachable" in HexmindSource("http://127.0.0.1:1", timeout=0.5).fetch().error


def test_get_json_rejects_non_http():
    with pytest.raises(ValueError):
        get_json("file:///etc/passwd")


def test_data_layer_has_no_qt_imports():
    import pathlib
    for f in pathlib.Path("aether/data").glob("*.py"):
        assert "PySide6" not in f.read_text(), f


def test_mimir_flag_keeps_level_title_detail_and_item(monkeypatch) -> None:
    from aether.data.security import _flag

    kept = _flag({"level": "high", "title": "t", "detail": "d", "item": "i", "secret": "s"})
    assert kept == {"level": "high", "title": "t", "detail": "d", "item": "i"}


def test_hexmind_token_comes_from_env_then_the_server_file(monkeypatch, tmp_path):
    from aether.data.defaults import hexmind_token

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("HEXMIND_TOKEN", raising=False)
    assert hexmind_token() == ""
    (tmp_path / ".config" / "hexmind").mkdir(parents=True)
    (tmp_path / ".config" / "hexmind" / "server-token").write_text("from-file\n")
    assert hexmind_token() == "from-file"
    monkeypatch.setenv("HEXMIND_TOKEN", "from-env")
    assert hexmind_token() == "from-env"
