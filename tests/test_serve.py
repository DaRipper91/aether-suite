""":mod:`aether.serve`: the read-only JSON server. Real sockets on a free port, a sample tree of invented names."""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import stat
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from aether import serve
from aether.data import Result
from aether.data.labels import labels, scrub, strip_paths

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/android"
TOKEN = "t0k3n-for-tests"


@pytest.fixture
def sample(tmp_path) -> serve.Dirs:
    return serve.build_sample(tmp_path / "sample")


@pytest.fixture
def server(sample):
    backend = serve.Backend(sample)
    limiter = serve.Limiter(1000)
    httpd = serve.make_server("127.0.0.1", 0, backend, TOKEN, ["phone.example.ts.net"], limiter)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd, backend, limiter
    httpd.shutdown()
    httpd.server_close()
    thread.join(5)


def call(httpd, path, method="GET", token=TOKEN, host=None):
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=30)
    headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
    if host:
        headers["Host"] = host
    conn.request(method, path, headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    return resp.status, (json.loads(raw) if raw else None), raw.decode("utf-8", "replace"), resp


def test_every_route_answers_in_the_envelope(server) -> None:
    httpd, *_ = server
    for route in serve.ROUTES:
        status, body, _, _ = call(httpd, f"/api/aether/{route}")
        assert status == 200 and set(body) == {"ok", "data", "error", "fetched_at"}, route
        assert body["ok"] is True, (route, body["error"])
    status, health, _, _ = call(httpd, "/api/aether/health")
    assert status == 200 and health["api"] == serve.API_VERSION and health["sources"] == list(serve.ROUTES)


def test_no_absolute_path_or_home_folder_leaves(server, sample) -> None:
    httpd, *_ = server
    text = " ".join(call(httpd, f"/api/aether/{r}")[2] for r in serve.ROUTES)
    assert str(sample.projects) not in text and str(sample.home) not in text and str(sample.armory) not in text
    assert "/tmp/" not in text
    repos = call(httpd, "/api/aether/repos")[1]["data"]
    assert repos["root"] == "projects" and [r["path"] for r in repos["repos"]] == ["alpha", "beta"]


def test_wrong_or_missing_token_is_401_and_never_echoed(server, capfd) -> None:
    httpd, *_ = server
    for token in (None, "nope", ""):
        status, body, raw, resp = call(httpd, "/api/aether/fleet", token=token)
        assert status == 401 and body["ok"] is False and resp.getheader("WWW-Authenticate") == "Bearer"
        assert "nope" not in raw
    call(httpd, "/api/aether/fleet")
    assert TOKEN not in capfd.readouterr().err


def test_unknown_host_is_421_and_an_allowed_one_works(server) -> None:
    httpd, *_ = server
    assert call(httpd, "/api/aether/fleet", host="evil.example.com")[0] == 421
    assert call(httpd, "/api/aether/fleet", host="phone.example.ts.net:8767")[0] == 200
    assert call(httpd, "/api/aether/fleet", host="localhost")[0] == 200


def test_only_get_is_allowed(server) -> None:
    httpd, *_ = server
    for method in ("POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"):
        status, _, _, resp = call(httpd, "/api/aether/fleet", method=method)
        assert status == 405 and resp.getheader("Allow") == "GET", method


def test_the_page_needs_no_token_holds_no_data_and_allows_only_its_own_code(server, sample) -> None:
    httpd, *_ = server
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=30)
    conn.request("GET", "/")
    resp = conn.getresponse()
    html = resp.read().decode()
    conn.close()
    assert resp.status == 200 and resp.getheader("Content-Type").startswith("text/html")
    policy = resp.getheader("Content-Security-Policy")
    for part in ("style", "script"):
        body = html.split(f"<{part}>", 1)[1].split(f"</{part}>", 1)[0]
        digest = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
        assert f"{part}-src 'sha256-{digest}'" in policy
    assert "default-src 'none'" in policy and "innerHTML" not in html
    for secret in (TOKEN, "alpha", "laptop", str(sample.home)):
        assert secret not in html


def test_the_page_still_checks_the_host(server) -> None:
    httpd, *_ = server
    assert call(httpd, "/", host="evil.example.com")[0] == 421


def test_unknown_route_is_404(server) -> None:
    httpd, *_ = server
    assert call(httpd, "/api/aether/nothing")[0] == 404 and call(httpd, "/elsewhere")[0] == 404


def test_rate_limit_is_429_after_the_budget() -> None:
    limiter = serve.Limiter(3)
    assert [limiter.allow(now=float(i)) for i in range(4)] == [True, True, True, False]
    assert limiter.allow(now=61.0) is True        # the minute has passed


def test_rate_limit_over_http(sample) -> None:
    httpd = serve.make_server("127.0.0.1", 0, serve.Backend(sample), TOKEN, None, serve.Limiter(2))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        codes = [call(httpd, "/api/aether/health")[0] for _ in range(3)]
        assert codes == [200, 200, 429]
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_a_failing_source_is_ok_false_not_a_500(tmp_path) -> None:
    dirs = serve.build_sample(tmp_path / "s")
    dirs.armory = tmp_path / "gone"
    httpd = serve.make_server("127.0.0.1", 0, serve.Backend(dirs), TOKEN)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        status, body, _, _ = call(httpd, "/api/aether/fleet")
        assert status == 200 and body["ok"] is False and body["error"] and str(tmp_path) not in body["error"]
        assert call(httpd, "/api/aether/skills")[1]["ok"] is True          # the others are unaffected
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_answers_are_cached_briefly_and_costly_flags_use_the_longer_time(sample, monkeypatch) -> None:
    backend = serve.Backend(sample)
    calls = []
    monkeypatch.setattr(backend, "_fetch", lambda route, costly: calls.append((route, costly)) or Result.success({}))
    backend.get("fleet", now=0.0)
    backend.get("fleet", now=5.0)
    backend.get("fleet", now=11.0)
    backend.get("repos", True, now=0.0)
    backend.get("repos", True, now=30.0)
    backend.get("repos", True, now=61.0)
    backend.get("checkpoints", now=0.0)
    backend.get("checkpoints", now=100.0)
    backend.get("checkpoints", now=121.0)
    assert calls == [("fleet", False), ("fleet", False), ("repos", True), ("repos", True),
                     ("checkpoints", False), ("checkpoints", False)]
    assert serve.ttl("checkpoints") > serve.ttl("fleet") and serve.ttl("fleet", True) == serve.CACHE_SECONDS_COSTLY


def test_a_slow_route_does_not_hold_up_another(sample, monkeypatch) -> None:
    backend = serve.Backend(sample)
    gate, started = threading.Event(), threading.Event()

    def fetch(route, costly):
        if route == "checkpoints":
            started.set()
            gate.wait(10)
        return Result.success({})

    monkeypatch.setattr(backend, "_fetch", fetch)
    slow = threading.Thread(target=backend.get, args=("checkpoints",), daemon=True)
    slow.start()
    assert started.wait(5)
    done = []
    fast = threading.Thread(target=lambda: done.append(backend.get("fleet")), daemon=True)
    fast.start()
    fast.join(5)
    gate.set()
    slow.join(5)
    assert done and done[0]["ok"] is True


def test_ci_flag_asks_the_repos_source_for_ci(sample, monkeypatch) -> None:
    backend = serve.Backend(sample)
    asked = []
    monkeypatch.setattr(backend._repos, "ask_ci", lambda: asked.append(True))
    backend.get("repos", False, now=0.0)
    assert asked == []
    backend.get("repos", True, now=0.0)
    assert asked == [True]


def test_too_large_a_response_becomes_an_error_envelope(server, monkeypatch) -> None:
    httpd, *_ = server
    monkeypatch.setattr(serve, "MAX_BYTES", 10)
    status, body, _, _ = call(httpd, "/api/aether/skills")
    assert status == 200 and body["ok"] is False and body["error"] == "response too large"


def test_token_file_is_created_private_and_stable(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("AETHER_TOKEN", raising=False)
    path = tmp_path / "cfg" / "server-token"
    first = serve.load_token(path)
    assert len(first) >= 32 and stat.S_IMODE(path.stat().st_mode) == 0o600
    assert serve.load_token(path) == first
    monkeypatch.setenv("AETHER_TOKEN", "from-env")
    assert serve.load_token(path) == "from-env"


def test_refuses_every_address_and_reports_tailscale_trouble(monkeypatch, capsys) -> None:
    assert serve.main(["--host", "0.0.0.0"]) == 1 and "Refusing" in capsys.readouterr().err
    monkeypatch.setattr(serve, "tailscale_address", lambda: (_ for _ in ()).throw(OSError("no tailscale")))
    assert serve.main(["--tailscale"]) == 1 and "Tailscale" in capsys.readouterr().err


def test_labels_are_folder_names_and_grow_only_on_a_clash() -> None:
    got = labels(["/h/a/Aether", "/h/a/hexmind", "/h/b/Aether", "/h/c/Aether", "/h/x/y/Aether"])
    assert got["/h/a/hexmind"] == "hexmind"
    assert got["/h/a/Aether"] == "a/Aether" and got["/h/b/Aether"] == "b/Aether"
    assert len(set(got.values())) == len(got)
    assert labels(["/solo/proj/"]) == {"/solo/proj": "proj"}
    assert scrub({"a": ["/home/u/x", 3, {"b": "/home/u"}]}, "/home/u") == {"a": ["~/x", 3, {"b": "~"}]}


def test_error_messages_lose_their_absolute_paths() -> None:
    assert strip_paths("FileNotFoundError: [Errno 2] No such file or directory: '/opt/x/y/registry.toml'") == \
        "FileNotFoundError: [Errno 2] No such file or directory: 'registry.toml'"
    assert strip_paths("unreachable: [Errno 111] Connection refused") == "unreachable: [Errno 111] Connection refused"
    assert strip_paths("HTTP 401 from http://127.0.0.1:8766/api/mimir/journal") == \
        "HTTP 401 from http://127.0.0.1:8766/api/mimir/journal"
    assert strip_paths("/a/b and /c/d/e.txt") == "b and e.txt"


def test_skill_set_summary_matches_tally(sample) -> None:
    from aether.data.skillsets import SkillSetsSource, tally

    data = SkillSetsSource(sample.agentic, sample.armory, sample.home).fetch().data
    for group in data["sets"]:
        for place, row in group["summary"].items():
            assert (row["present"], row["total"], row["differs"]) == tally(group["members"], place)
    assert set(data["sets"][0]["summary"]) == {"claude", "laptop"}


def _shape(value):
    if isinstance(value, dict):
        return {k: _shape(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_shape(value[0])] if value else []
    return type(value).__name__


def test_checked_in_fixtures_have_the_shape_the_server_produces(tmp_path) -> None:
    written = serve.dump_fixtures(tmp_path)
    assert sorted(p.name for p in written) == sorted(p.name for p in FIXTURES.glob("*.json"))
    for path in written:
        fresh, kept = json.loads(path.read_text()), json.loads((FIXTURES / path.name).read_text())
        assert _shape(fresh) == _shape(kept), path.name


def test_fixtures_hold_no_real_path_or_name() -> None:
    text = " ".join(p.read_text() for p in FIXTURES.glob("*.json"))
    for needle in (str(Path.home()), "/home/", "/tmp/", "daripper", "DaRipper"):
        assert needle not in text, needle


def test_it_runs_with_neither_pyside6_nor_pyte(tmp_path) -> None:
    code = ("import sys; sys.modules['PySide6'] = None; sys.modules['pyte'] = None; "
            "from aether.cli import main; raise SystemExit(main(['serve', '--dump-fixtures', sys.argv[1]]))")
    env = {**os.environ, "HOME": str(tmp_path), "PYTHONPATH": str(ROOT)}
    done = subprocess.run([sys.executable, "-c", code, str(tmp_path / "out")], capture_output=True, text=True,
                          env=env, timeout=120)
    assert done.returncode == 0, done.stderr
    assert len(done.stdout.split()) == 7
