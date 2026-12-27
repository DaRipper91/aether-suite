"""``aether serve``: the dashboard's data as read-only JSON, for the Android app and anything else on your tailnet.

Rules, in the order a request meets them: the ``Host`` header must be one we expect (421), only GET is allowed (405),
the bearer token must match (401), at most 120 requests a minute (429). The one exception to the token is ``/``,
the browser page from ``aether/web.py``, which holds no data. Nothing here writes, proxies Mímir or
Hexmind, or returns an absolute path: paths become short labels and the home folder is written ``~``.

No Qt and nothing outside the standard library, so it runs in Termux. The contract is ``docs/ANDROID-API.md``."""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from aether import web
from aether.data import FleetSource, ReposSource, SkillsSource, defaults
from aether.data.activity import ActivitySource
from aether.data.checkpoints import collect
from aether.data.labels import labels, scrub, strip_paths
from aether.data.skillsets import SkillSetsSource
from aether.data.source import MAX_BYTES, Result

API_VERSION = 1
DEFAULT_PORT = 8767
RATE_LIMIT = 120               # requests per minute, all clients together
CACHE_SECONDS = 10.0           # one scan serves every client that asks within this time
CACHE_SECONDS_COSTLY = 60.0    # ?ci=1 and ?remotes=1 contact GitHub and remotes
SLOW_ROUTES = {"skillsets": 30.0, "activity": 20.0, "repos": 15.0, "checkpoints": 120.0}  # measured on a real setup
LOOPBACK = ("127.0.0.1", "localhost", "::1")
WILDCARDS = ("0.0.0.0", "::", "")
ROUTES = ("fleet", "skills", "skillsets", "repos", "activity", "checkpoints")
PREFIX = "/api/aether/"
FIXED_TIME = 1766270000.0      # what ``--dump-fixtures`` writes as fetched_at, so the files do not churn


def ttl(route: str, costly: bool = False) -> float:
    """How long an answer for ``route`` is reused."""
    return max(SLOW_ROUTES.get(route, CACHE_SECONDS), CACHE_SECONDS_COSTLY if costly else 0.0)


def token_path() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "aether" / "server-token"


def load_token(path: Path | None = None) -> str:
    """AETHER_TOKEN, else the token file, created with mode 600 on first use. The token is never printed."""
    env = os.environ.get("AETHER_TOKEN")
    if env:
        return env
    path = path or token_path()
    try:
        return path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(token + "\n")
    return token


@dataclass
class Dirs:
    armory: Path
    agentic: Path
    projects: Path
    home: Path
    moves_root: Path | None = None
    mimir_url: str = ""
    mimir_token: str = ""


def default_dirs() -> Dirs:
    return Dirs(Path(defaults.armory_dir()), Path(defaults.agentic_dir()), Path(defaults.projects_dir()),
                Path.home(), None, f"http://127.0.0.1:{defaults.port('MIMIR_PORT', 8766)}", defaults.mimir_token())


# --- what each route returns ---------------------------------------------------------------------------------------

def _key(path: str) -> str:
    return path.rstrip("/") or "/"


def _shape_repos(data: dict) -> dict:
    names = labels([data.get("root", ""), *[r["path"] for r in data.get("repos", [])]])
    rows = [{"path": names[_key(r["path"])], "branch": r["branch"], "dirty": r["dirty"], "ahead": r["ahead"],
             "behind": r["behind"], "upstream": r["upstream"], "error": r["error"], "ci": r["ci"]}
            for r in data.get("repos", [])]
    return {"root": names.get(_key(data.get("root", "")), ""), "ci_asked": data.get("ci_asked", False), "repos": rows}


def _shape_activity(data: dict) -> dict:
    names = labels([e["path"] for e in data.get("events", []) if e.get("path")])
    events = []
    for e in data.get("events", []):
        row = {"when": e["when"], "source": e["source"], "text": e["text"]}
        if e.get("path"):
            row["path"] = names[_key(e["path"])]
        events.append(row)
    return {"events": events, "notes": list(data.get("notes", []))}


def _shape_checkpoints(rows: list[dict]) -> dict:
    names = labels([r["repo"] for r in rows if r["repo"]])
    out = []
    for r in rows:
        out.append({"repo": names.get(_key(r["repo"]), "") if r["repo"] else "", "kind": r["kind"],
                    "name": os.path.basename(r["name"]) if r["kind"] == "bundle" else r["name"],
                    "date": r["date"], "state": r["state"]})
    return {"rows": out}


class Backend:
    """The six data routes. One instance per server: it keeps the repos' CI memory and a short answer cache."""

    def __init__(self, dirs: Dirs) -> None:
        self.dirs = dirs
        self._repos = ReposSource(dirs.projects)
        self._locks = {route: threading.Lock() for route in ROUTES}   # a slow route never holds up another
        self._cache: dict[tuple, tuple[float, dict]] = {}
        self._home = str(dirs.home)

    def _fetch(self, route: str, costly: bool) -> Result:
        d = self.dirs
        if route == "fleet":
            return FleetSource(d.armory).fetch()
        if route == "skills":
            return SkillsSource(d.agentic).fetch()
        if route == "skillsets":
            return SkillSetsSource(d.agentic, d.armory, d.home).fetch()
        if route == "repos":
            if costly:
                self._repos.ask_ci()
            result = self._repos.fetch()
            return Result.success(_shape_repos(result.data)) if result.ok else result
        if route == "activity":
            result = ActivitySource(d.projects, d.mimir_url or "http://127.0.0.1:1", d.mimir_token,
                                    d.moves_root).fetch()
            return Result.success(_shape_activity(result.data)) if result.ok else result
        try:
            return Result.success(_shape_checkpoints(collect(d.projects, d.home, remotes=costly)))
        except Exception as exc:  # noqa: BLE001 - a route reports its failure, it does not raise
            return Result.failure(f"{type(exc).__name__}: {exc}")

    def get(self, route: str, costly: bool = False, now: float | None = None, fixed_time: float | None = None) -> dict:
        """The envelope for one route. Never raises."""
        now = time.monotonic() if now is None else now
        key = (route, costly)
        with self._locks[route]:       # requests for the same route queue here and share the one scan
            hit = self._cache.get(key)
            if hit and now - hit[0] < ttl(route, costly):
                return hit[1]
            result = self._fetch(route, costly)
            envelope = {"ok": result.ok, "data": scrub(result.data, self._home),
                        "error": "".join(c if c.isprintable() else " " for c in strip_paths(result.error)),
                        "fetched_at": fixed_time if fixed_time is not None else result.fetched_at}
            self._cache[key] = (now, envelope)
            return envelope

    def health(self) -> dict:
        from aether import environment
        from aether.cli import version

        return {"version": version(), "api": API_VERSION, "platform": environment.detect().target,
                "sources": list(ROUTES)}


# --- the HTTP layer ------------------------------------------------------------------------------------------------

class Limiter:
    def __init__(self, per_minute: int = RATE_LIMIT) -> None:
        self._max, self._hits, self._lock = per_minute, deque(), threading.Lock()

    def allow(self, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            while self._hits and now - self._hits[0] >= 60.0:
                self._hits.popleft()
            if len(self._hits) >= self._max:
                return False
            self._hits.append(now)
            return True


def host_name(header: str) -> str:
    """The host in a Host header, without the port."""
    header = header.strip().lower()
    if header.startswith("["):
        return header[1:].split("]", 1)[0]
    return header.rsplit(":", 1)[0] if header.count(":") == 1 else header


def make_handler(backend: Backend, token: str, allowed: set[str], limiter: Limiter):
    class Handler(BaseHTTPRequestHandler):
        server_version = "aether-serve"
        sys_version = ""

        def log_message(self, fmt: str, *args: Any) -> None:  # method, path and status only; never a header
            status = args[1] if len(args) > 1 else ""
            sys.stderr.write(f"aether serve: {self.command} {self.path.split('?')[0]} {status}\n")

        def _send(self, status: int, body: Any, extra: dict[str, str] | None = None) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def _page(self) -> None:
            raw, policy = web.page()
            self.send_response(200)
            for k, v in (("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(raw))),
                         ("Content-Security-Policy", policy), ("Referrer-Policy", "no-referrer"),
                         ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def _refuse(self, status: int, message: str, extra: dict[str, str] | None = None) -> None:
            self._send(status, {"ok": False, "data": {}, "error": message, "fetched_at": time.time()}, extra)

        def _not_allowed(self) -> None:
            if host_name(self.headers.get("Host", "")) not in allowed:
                return self._refuse(421, "Host not allowed. Start with --allow-host NAME.")
            self._refuse(405, "Read only: GET is the only method.", {"Allow": "GET"})

        do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _not_allowed

        def do_GET(self) -> None:
            if host_name(self.headers.get("Host", "")) not in allowed:
                return self._refuse(421, "Host not allowed. Start with --allow-host NAME.")
            url = urlsplit(self.path)
            if url.path == "/":
                return self._page()
            sent = self.headers.get("Authorization", "")
            given = sent[7:] if sent.lower().startswith("bearer ") else ""
            if not token or not hmac.compare_digest(given.encode(), token.encode()):
                return self._refuse(401, "Token missing or wrong.", {"WWW-Authenticate": "Bearer"})
            if not limiter.allow():
                return self._refuse(429, "Too many requests.", {"Retry-After": "30"})
            if not url.path.startswith(PREFIX):
                return self._refuse(404, "No such route.")
            route = url.path[len(PREFIX):]
            query = parse_qs(url.query)
            if route == "health":
                return self._send(200, backend.health())
            if route not in ROUTES:
                return self._refuse(404, "No such route.")
            costly = (route == "repos" and query.get("ci") == ["1"]) or \
                     (route == "checkpoints" and query.get("remotes") == ["1"])
            body = backend.get(route, costly)
            if len(json.dumps(body).encode()) > MAX_BYTES:
                body = {"ok": False, "data": {}, "error": "response too large", "fetched_at": body["fetched_at"]}
            self._send(200, body)

    return Handler


def make_server(host: str, port: int, backend: Backend, token: str, allow_hosts: list[str] | None = None,
                limiter: Limiter | None = None) -> ThreadingHTTPServer:
    allowed = {*LOOPBACK, host.lower(), *[h.lower() for h in (allow_hosts or [])]}
    server = ThreadingHTTPServer((host, port), make_handler(backend, token, allowed, limiter or Limiter()))
    server.daemon_threads = True
    return server


# --- fixtures ------------------------------------------------------------------------------------------------------

def _git(repo: Path, *args: str) -> None:
    env = {**os.environ, "GIT_AUTHOR_NAME": "Sample", "GIT_AUTHOR_EMAIL": "sample@example.invalid",
           "GIT_COMMITTER_NAME": "Sample", "GIT_COMMITTER_EMAIL": "sample@example.invalid"}
    subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", "-C", str(repo), *args],
                   check=True, capture_output=True, env=env, stdin=subprocess.DEVNULL)


def build_sample(root: Path) -> Dirs:
    """A tiny tree of invented names, so fixtures hold no real path, host or repository."""
    armory, agentic, projects, home = root / "armory", root / "agentic", root / "projects", root / "home"
    (armory / "hosts").mkdir(parents=True)
    (armory / "inventory").mkdir()
    (armory / "hosts" / "registry.toml").write_text(
        '[laptop]\nkind = "linux"\narch = "x86_64"\npkg = "pacman"\naliases = ["lap"]\n\n'
        '[phone]\nkind = "android"\narch = "aarch64"\npkg = "pkg"\naliases = []\n', encoding="utf-8")
    skill = "---\nname: demo-skill\n---\nA sample skill.\n"
    sha = hashlib.sha256(skill.encode()).hexdigest()[:16]
    (armory / "inventory" / "laptop.json").write_text(json.dumps({
        "generated": "2026-12-01T08:00:00Z",
        "items": [{"kind": "skill", "name": "demo-skill", "sha": sha}, {"kind": "agent", "name": "helper", "sha": "x"}],
        "mcp": [{"name": "files"}]}), encoding="utf-8")
    family = agentic / "rip-it-apart-family" / "core" / "skills" / "demo-skill"
    family.mkdir(parents=True)
    (family / "SKILL.md").write_text(skill, encoding="utf-8")
    (agentic / "ledger.json").write_text(json.dumps([
        {"kind": "skill", "name": "demo-skill", "enhanced": True,
         "audit": {"ERROR": 0, "HIGH": 0, "MED": 1, "LOW": 2}},
        {"kind": "agent", "name": "helper", "audit": {"ERROR": 1, "HIGH": 0, "MED": 0, "LOW": 0}}]), encoding="utf-8")
    (home / ".claude" / "skills" / "demo-skill").mkdir(parents=True)
    (home / ".claude" / "skills" / "demo-skill" / "SKILL.md").write_text(skill, encoding="utf-8")
    for name in ("alpha", "beta"):
        repo = projects / name
        repo.mkdir(parents=True)
        _git(repo, "init", "-q", "-b", "main")
        (repo / "README.md").write_text(f"# {name}\n", encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", f"Start {name}")
    (projects / "alpha" / "notes.txt").write_text("untracked\n", encoding="utf-8")
    _git(projects / "alpha", "tag", "archive/2026-12-01")
    return Dirs(armory, agentic, projects, home, root / "moves", "http://127.0.0.1:1", "")


def dump_fixtures(target: Path) -> list[Path]:
    """One JSON file per route, from the sample tree, with fixed timestamps. Returns the files written."""
    target.mkdir(parents=True, exist_ok=True)
    written = []
    with tempfile.TemporaryDirectory() as tmp:
        backend = Backend(build_sample(Path(tmp)))
        docs = {route: backend.get(route, fixed_time=FIXED_TIME) for route in ROUTES}
        for i, event in enumerate(docs["activity"]["data"].get("events", [])):
            event["when"] = FIXED_TIME - 3600.0 * (i + 1)          # the sample commits were made just now
        for row in docs["checkpoints"]["data"].get("rows", []):
            row["date"] = "2026-12-01"
        docs["health"] = {**backend.health(), "version": "0.0.0", "platform": "linux"}
    for name, doc in docs.items():
        path = target / f"{name}.json"
        path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        written.append(path)
    return written


# --- the command ---------------------------------------------------------------------------------------------------

def tailscale_address() -> str:
    done = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=10, check=True)
    return done.stdout.split()[0]


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="aether serve", description="The dashboard as read-only JSON. Changes nothing.")
    p.add_argument("--host", default="127.0.0.1", help="address to listen on (default: this machine only)")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--allow-host", action="append", default=[], metavar="NAME",
                   help="also accept this Host header, e.g. laptop.your-tailnet.ts.net")
    p.add_argument("--tailscale", action="store_true", help="listen on this machine's Tailscale address")
    p.add_argument("--dump-fixtures", metavar="DIR", help="write sample JSON for every route into DIR and exit")
    a = p.parse_args(argv)
    if a.dump_fixtures:
        for path in dump_fixtures(Path(a.dump_fixtures)):
            print(path)
        return 0
    host = a.host
    if a.tailscale:
        try:
            host = tailscale_address()
        except (OSError, subprocess.SubprocessError, IndexError):
            print("Could not read the Tailscale address (is tailscale running?).", file=sys.stderr)
            return 1
    if host in WILDCARDS:
        print("Refusing to listen on every address. Give this machine's own address, or use --tailscale.",
              file=sys.stderr)
        return 1
    token = load_token()
    server = make_server(host, a.port, Backend(default_dirs()), token, a.allow_host)
    if host not in LOOPBACK:
        print(f"Listening beyond this machine ({host}). Anyone on that network with the token can read your "
              "dashboard data. Keep it on a network you control.", file=sys.stderr)
    print(f"aether serve: open http://{host}:{a.port}/ in a browser   token file: {token_path()}", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 0
    finally:
        server.server_close()
    return 0


__all__ = ["Backend", "Dirs", "Limiter", "build_sample", "dump_fixtures", "load_token", "main", "make_server"]
