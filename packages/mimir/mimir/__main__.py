"""Standalone Mímir server (use this on any machine until it's wired into Huginn).

  python -m mimir                 serve on http://127.0.0.1:8766 (token required)
  python -m mimir token           print the login URL
  python -m mimir open            start the server if needed and open the panel, logged in
  python -m mimir stop            stop the user service and any server `open` started
  python -m mimir report [--out]  write agent_audit.py's markdown report and exit
  python -m mimir scan            print a one-screen summary and exit (read-only)

Listens on 127.0.0.1 only. To reach it from another device, use `tailscale serve`
and add that hostname with --allow-host.
"""

import argparse
import contextlib
import fcntl
import hmac
import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

CFG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "mimir"
STATIC = Path(__file__).parent / "static"
ONCE_TTL = 60          # seconds a one-time login link stays valid
_once_lock = threading.Lock()


@contextlib.contextmanager
def _once_txn():
    """Serialise read-modify-write of the `once` file across threads *and* processes (the launcher and the
    server are different processes). The lock lives on a separate, never-replaced file."""
    CFG.mkdir(parents=True, exist_ok=True, mode=0o700)
    with _once_lock:
        fd = os.open(CFG / "once.lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)            # closing releases the flock


def same_secret(a: str, b: str) -> bool:
    """Constant-time equality that never raises. `hmac.compare_digest` throws TypeError on non-ASCII `str`,
    which turned a garbage token into a 500 instead of a 401; bytes compare fine for any input."""
    return hmac.compare_digest(a.encode("utf-8", "surrogatepass"), b.encode("utf-8", "surrogatepass"))


def _private_write(p: Path, text: str):
    """Write a 0600 file atomically (never briefly world-readable)."""
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, p)


def get_token() -> str:
    env = os.environ.get("MIMIR_TOKEN")
    if env:
        return env
    tf = CFG / "token"
    if tf.exists():
        return tf.read_text().strip()
    t = secrets.token_urlsafe(24)
    _private_write(tf, t + "\n")
    return t


# One-time login codes: `mimir open` (the app-drawer launcher) puts one of these in the browser URL instead of
# the long-lived token, so the token never shows up in another process's command line. Single use, 60 s.
def _read_once() -> dict:
    try:
        d = json.loads((CFG / "once").read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def make_once() -> str:
    code = secrets.token_urlsafe(18)
    with _once_txn():
        now = time.time()
        codes = {c: e for c, e in _read_once().items() if isinstance(e, (int, float)) and e > now}
        codes[code] = now + ONCE_TTL
        _private_write(CFG / "once", json.dumps(codes))
    return code


def take_once(code: str) -> bool:
    """True once for a fresh code; the code is removed either way."""
    with _once_txn():
        now, ok = time.time(), False
        codes = _read_once()
        for c in list(codes):
            if same_secret(c, code):
                ok = isinstance(codes[c], (int, float)) and codes[c] > now
                del codes[c]
        codes = {c: e for c, e in codes.items() if isinstance(e, (int, float)) and e > now}
        _private_write(CFG / "once", json.dumps(codes))
        return ok


def _listening(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def open_panel(port: int, serve_args: list[str]) -> int:
    """Start the server if nothing is listening, then open the panel in the browser, already logged in.

    The packaged systemd user service is only used for the default setup (port 8766, no --home / --projects /
    --allow-host), because its ExecStart is fixed. Anything else starts a detached `mimir serve` with exactly
    the requested options and records its PID so `mimir stop` can stop it."""
    if not _listening(port):
        started = False
        if port == 8766 and not serve_args and shutil.which("systemctl"):
            started = subprocess.run(["systemctl", "--user", "start", "mimir.service"],
                                     capture_output=True).returncode == 0
        if not started:
            child = subprocess.Popen([sys.executable, "-m", "mimir", "serve", "--port", str(port), *serve_args],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     start_new_session=True)
            _private_write(CFG / "server.pid", f"{child.pid}\n")
        for _ in range(75):
            if _listening(port):
                break
            time.sleep(0.2)
        else:
            msg = f"Mímir didn't start on port {port}. Run `mimir serve` in a terminal to see why."
            print(msg, file=sys.stderr)
            if shutil.which("notify-send"):
                subprocess.run(["notify-send", "-i", "io.github.daripper91.mimir", "Mímir", msg])
            return 1
    import webbrowser
    url = f"http://127.0.0.1:{port}/?o={make_once()}"
    if not webbrowser.open(url):
        print(f"Open this in a browser within {ONCE_TTL} s: {url}")
    return 0


def _is_mimir_server(pid: int) -> bool:
    try:
        argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except OSError:
        return False
    words = [a.decode(errors="replace") for a in argv]
    return "mimir" in words and "serve" in words


def stop_server() -> int:
    """Stop the user service and any detached server `mimir open` started. Never signals an unrelated process."""
    stopped = []
    if shutil.which("systemctl"):
        quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}   # no user bus (e.g. a container) is fine
        r = subprocess.run(["systemctl", "--user", "is-active", "--quiet", "mimir.service"], **quiet)
        if r.returncode == 0 and subprocess.run(["systemctl", "--user", "stop", "mimir.service"], **quiet).returncode == 0:
            stopped.append("the mimir.service user service")
    pf = CFG / "server.pid"
    try:
        pid = int(pf.read_text().strip())
    except (OSError, ValueError):
        pid = None
    if pid and _is_mimir_server(pid):
        try:
            os.kill(pid, signal.SIGTERM)
            stopped.append(f"the server started by `mimir open` (pid {pid})")
        except ProcessLookupError:
            pass
    with contextlib.suppress(OSError):
        pf.unlink()
    print("Stopped " + " and ".join(stopped) + "." if stopped else "No Mímir server was running.")
    return 0


def build_app(
    engine,
    token: str,
    allow_hosts: set[str],
    *,
    rate_limit_requests: int = 120,
    rate_limit_window: float = 60.0,
    max_body_bytes: int = 2 * 1024 * 1024,
):
    from fastapi import FastAPI, HTTPException, Request
    from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
    from fastapi.staticfiles import StaticFiles

    from .api import BodySizeLimitMiddleware, RateLimitMiddleware, make_router

    app = FastAPI(title="Mímir", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(RateLimitMiddleware, max_requests=rate_limit_requests, window_seconds=rate_limit_window)
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=max_body_bytes)
    hosts = {"127.0.0.1", "localhost", "::1", "[::1]"} | allow_hosts

    @app.middleware("http")
    async def host_check(request: Request, call_next):
        h = (request.headers.get("host") or "").rsplit(":", 1)[0] if not (request.headers.get("host") or "").startswith("[") \
            else (request.headers.get("host") or "").split("]")[0] + "]"
        if h not in hosts:
            from fastapi.responses import PlainTextResponse
            return PlainTextResponse("Host not allowed (use --allow-host).", status_code=421)
        resp = await call_next(request)
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Content-Security-Policy"] = ("default-src 'self'; style-src 'self'; script-src 'self'; "
                                                   "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'")
        return resp

    def auth(request: Request):
        got = request.headers.get("x-mimir-token") or request.cookies.get("mimir_token") or ""
        if not same_secret(got, token):
            raise HTTPException(401, "Missing or wrong token. Run `python -m mimir token`.")

    app.include_router(make_router(engine, auth=auth))

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request, t: str = "", o: str = ""):
        if o:
            if not take_once(o):
                return HTMLResponse("<p>That login link has expired or was already used. Open Mímir again.</p>",
                                    status_code=401)
            r = RedirectResponse("/", status_code=303)
            r.set_cookie("mimir_token", token, httponly=True, samesite="strict")
            return r
        if t:
            if not same_secret(t, token):
                raise HTTPException(401, "Wrong token.")
            r = RedirectResponse("/", status_code=303)
            r.set_cookie("mimir_token", token, httponly=True, samesite="strict")
            return r
        if not same_secret(request.cookies.get("mimir_token", ""), token):
            return HTMLResponse("<p>Open the URL from <code>python -m mimir token</code>.</p>",
                                status_code=401)
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def serve_args(a) -> list[str]:
    """The options `open` must hand to the server it starts, so it serves what was asked for."""
    out = ["--home", str(a.home)] if a.home else []
    if a.projects:
        out += ["--projects", *a.projects]
    env_hosts = {h for h in os.environ.get("MIMIR_ALLOW_HOSTS", "").split(",") if h.strip()}
    for h in a.allow_host:
        if h not in env_hosts:              # the child inherits MIMIR_ALLOW_HOSTS itself
            out += ["--allow-host", h]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m mimir", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", default="serve",
                    choices=["serve", "token", "open", "stop", "report", "scan", "catalog"])
    ap.add_argument("subcmd", nargs="?", default="status",
                    choices=["status", "list", "enable", "disable", "sync-rip"],
                    help="catalog action (when cmd=catalog)")
    ap.add_argument("topic", nargs="?", default="", help="topic set name (for catalog enable/disable)")
    ap.add_argument("--targets", nargs="*", help="target agent environments (agy, claude, codex, gemini)")
    ap.add_argument("--vault", help="explicit path to catalog vault")
    ap.add_argument("--write", action="store_true", help="apply changes (default is dry-run preview)")
    ap.add_argument("--port", type=int, default=int(os.environ.get("MIMIR_PORT", 8766)))
    ap.add_argument("--home", default=os.environ.get("MIMIR_HOME"), help="scan this home folder (testing)")
    ap.add_argument("--projects", nargs="*", help="repo folders to scan (default ~/Projects)")
    ap.add_argument("--allow-host", action="append",
                    default=[h for h in os.environ.get("MIMIR_ALLOW_HOSTS", "").split(",") if h.strip()],
                    help="extra Host header to accept, e.g. your tailscale serve name (or MIMIR_ALLOW_HOSTS=a,b)")
    ap.add_argument("--out", help="report: write here instead of stdout")
    a = ap.parse_args(argv)

    from .api import Engine
    home = Path(a.home).expanduser() if a.home else None
    eng = Engine(home, [Path(p).expanduser() for p in a.projects] if a.projects else None, vault_path=a.vault)

    if a.cmd == "catalog":
        cat = eng.catalog
        if not cat.vault_path:
            print("❌ Skill catalog vault not found. Set MIMIR_SKILLS_VAULT or pass --vault.", file=sys.stderr)
            sys.exit(1)

        if a.subcmd == "status":
            st = cat.status()
            print("=================================================================")
            print(f"             Mímir Skill Catalog Arsenal ({st['total_sets']} Sets)           ")
            print("=================================================================")
            print(f"Vault: {st['vault']}")
            print(f"Total catalog skills: {st['total_catalog_skills']}")
            print(f"rip-it-apart family: {st['total_rip_skills']} skills")
            print("-----------------------------------------------------------------")
            for t_name, t_info in st["targets"].items():
                print(f"{t_name.upper():<8} : {t_info['total_skills']:>4} total skills | rip: {t_info['rip_count']:>2}/{st['total_rip_skills']} ({t_info['rip_pct']:>5.1f}%) | {t_info['path']}")
            print("-----------------------------------------------------------------")
            active = [f"{k} ({v['total_skills']})" for k, v in st["sets"].items() if v["status"] == "active"]
            partial = [f"{k} ({v['status']})" for k, v in st["sets"].items() if v["status"] == "partial"]
            print(f"Active Sets: {', '.join(active) if active else 'None'}")
            print(f"Partial Sets: {', '.join(partial) if partial else 'None'}")
            print("=================================================================")
            return

        if a.subcmd == "list":
            sets = cat.get_sets()
            print(f"{'Topic Skill Set':<32} {'Skills':>8} {'Status':>12}")
            print("-" * 56)
            st = cat.status()
            for topic, data in sets.items():
                s_stat = st["sets"].get(topic, {}).get("status", "unknown")
                print(f"{topic:<32} {len(data['skills']):>8} {s_stat:>12}")
            print("-" * 56)
            print("To preview: python -m mimir catalog enable <topic>")
            print("To apply:   python -m mimir catalog enable <topic> --write")
            return

        if a.subcmd == "enable":
            if not a.topic:
                print("❌ Specify topic: python -m mimir catalog enable <topic> [--write]", file=sys.stderr)
                sys.exit(1)
            if a.write:
                res = cat.apply_enable_set(a.topic, a.targets, store=eng.store)
                print(f"✅ {res['summary']}")
            else:
                prev = cat.preview_enable_set(a.topic, a.targets)
                print(f"Preview: {prev['summary']}")
                if prev["diff"]:
                    print("\nDiff:\n" + prev["diff"])
                print("\n(Run with --write to apply)")
            return

        if a.subcmd == "disable":
            if not a.topic:
                print("❌ Specify topic: python -m mimir catalog disable <topic> [--write]", file=sys.stderr)
                sys.exit(1)
            if a.write:
                res = cat.apply_disable_set(a.topic, a.targets, store=eng.store)
                print(f"✅ {res['summary']}")
            else:
                prev = cat.preview_disable_set(a.topic, a.targets)
                print(f"Preview: {prev['summary']}")
                if prev["diff"]:
                    print("\nDiff:\n" + prev["diff"])
                print("\n(Run with --write to apply)")
            return

        if a.subcmd == "sync-rip":
            if a.write:
                res = cat.apply_sync_rip(a.targets, store=eng.store)
                print(f"✅ {res['summary']}")
            else:
                prev = cat.preview_sync_rip(a.targets)
                print(f"Preview: {prev['summary']}")
                if prev["diff"]:
                    print("\nDiff:\n" + prev["diff"])
                print("\n(Run with --write to apply)")
            return

    if a.cmd == "open":
        sys.exit(open_panel(a.port, serve_args(a)))
    if a.cmd == "stop":
        sys.exit(stop_server())
    if a.cmd == "token":
        print(f"http://127.0.0.1:{a.port}/?t={get_token()}")
        return
    if a.cmd == "report":
        text = eng.report()
        if a.out:
            Path(a.out).expanduser().write_text(text)
            print(f"wrote {a.out} ({len(text)} bytes)")
        else:
            sys.stdout.write(text)
        return
    if a.cmd == "scan":
        s = eng.scan()
        print(f"ᛗ {s['host']}  scanned in {s['seconds']}s  " + "  ".join(f"{k}:{v}" for k, v in sorted(s["counts"].items())))
        for f in s["flags"]:
            print(f"  [{f['level']:6}] {f['title']}")
        if s["running_agents"]:
            print("  running now: " + ", ".join(f"{r['agent']}×{r['count']}" for r in s["running_agents"]))
        return

    import uvicorn
    token = get_token()
    print(f"ᛗ Mímir on http://127.0.0.1:{a.port}/  (login: python -m mimir token)", file=sys.stderr)
    uvicorn.run(build_app(eng, token, set(a.allow_host)), host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
