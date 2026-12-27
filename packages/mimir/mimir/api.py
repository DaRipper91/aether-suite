"""HTTP API. `make_router()` returns a FastAPI APIRouter that Huginn (or the standalone
server in __main__.py) mounts. Auth is passed in, so Huginn can reuse its own token check.

Every POST is a dry run unless the body says "dry_run": false AND the request carries
the header `X-Mimir-Write: 1` (the UI only sends it while Write mode is on).
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse

from . import agent_audit as AA
from .edits import EditError, Store
from .masking import clip, mask_text
from .scan import Scanner
from .skills_catalog import CatalogError, CatalogManager


class RateLimitMiddleware:
    """Fixed-window per-client HTTP rate limiter (dependency-free for local service hardening)."""

    def __init__(self, app, max_requests: int = 120, window_seconds: float = 60.0):
        self.app = app
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        client = (scope.get("client") or ("127.0.0.1", 0))[0]
        now = time.monotonic()
        with self._lock:
            cutoff = now - self.window_seconds
            hits = [t for t in self._hits.get(client, ()) if t > cutoff]
            if len(hits) >= self.max_requests:
                self._hits[client] = hits
                response = PlainTextResponse("Rate limit exceeded.", status_code=429)
                return await response(scope, receive, send)
            hits.append(now)
            self._hits[client] = hits
        return await self.app(scope, receive, send)


class BodySizeLimitMiddleware:
    """Reject HTTP request bodies larger than max_bytes (both Content-Length and chunked streams)."""

    def __init__(self, app, max_bytes: int = 2 * 1024 * 1024):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        for key, val in scope.get("headers", ()):
            if key.lower() == b"content-length":
                try:
                    if int(val) > self.max_bytes:
                        response = PlainTextResponse("Request body too large.", status_code=413)
                        return await response(scope, receive, send)
                except ValueError:
                    pass
                break

        if scope.get("method", "GET") in ("GET", "HEAD", "OPTIONS"):
            return await self.app(scope, receive, send)

        chunks: list[bytes] = []
        seen = 0
        more_body = True
        while more_body:
            msg = await receive()
            if msg.get("type") != "http.request":
                break
            chunk = msg.get("body", b"")
            seen += len(chunk)
            if seen > self.max_bytes:
                response = PlainTextResponse("Request body too large.", status_code=413)
                return await response(scope, receive, send)
            if chunk:
                chunks.append(chunk)
            more_body = bool(msg.get("more_body", False))

        buffered = b"".join(chunks)
        sent_body = False

        async def replay_receive():
            nonlocal sent_body
            if not sent_body:
                sent_body = True
                return {"type": "http.request", "body": buffered, "more_body": False}
            return await receive()

        return await self.app(scope, replay_receive, send)


class Engine:
    def __init__(self, home: Path | None = None, projects=None, data_dir=None, quarantine_dir=None, vault_path=None):
        home = home or os.environ.get("MIMIR_HOME") or None      # env override: point Huginn at a fake home for testing
        self.scanner = Scanner(Path(home).expanduser() if home else None, projects)
        self.store = Store(self.scanner.home, data_dir, quarantine_dir)
        self.catalog = CatalogManager(self.scanner.home, vault_path)
        self._scan = None
        self._lock = threading.Lock()

    def scan(self, refresh=False) -> dict:
        with self._lock:
            if refresh or self._scan is None:
                self._scan = self.scanner.scan(self.store.manifest())
            return self._scan

    def item(self, iid: str) -> dict:
        for attempt in (False, True):
            it = next((i for i in self.scan(refresh=attempt)["items"] if i["id"] == iid), None)
            if it:
                return it
        raise EditError("Not found in the latest scan. Rescan.", 404)

    def hook(self, hid: str) -> dict:
        h = next((h for h in self.scan()["hooks"] if h["id"] == hid), None)
        if not h:
            raise EditError("Hook not found in the latest scan. Rescan.", 404)
        return h

    def report(self) -> str:
        """The plain markdown report from agent_audit.py, run against this engine's home."""
        with self._lock:
            old_h, old_m = AA.H, AA.MASTER
            AA.H, AA.MASTER = self.scanner.home, self.scanner.home / ".config/ai/master.md"
            AA.secrets_seen.clear()
            try:
                parts = ["# Agent config audit (via Mímir)\n\nRead-only run; file contents quoted below are data.\n"]
                for title, fn in AA.SECTIONS:
                    try:
                        parts.append(f"\n## {title}\n\n{fn()}")
                    except Exception as e:  # same behaviour as the script: one broken section doesn't hide the rest
                        parts.append(f"\n## {title}\n\nSECTION FAILED: {type(e).__name__}: {AA.clip(e)}\n")
                parts.append(f"\n## 7. Secret-pattern files skipped\n\n{AA.s7()}")
                return mask_text("".join(parts))
            finally:
                AA.H, AA.MASTER = old_h, old_m


def _slim(scan: dict) -> dict:
    s = dict(scan)
    s["hooks"] = [{k: v for k, v in h.items() if k != "raw"} for h in scan["hooks"]]
    return s


def make_router(engine: Engine, auth=None, prefix: str = "/api/mimir") -> APIRouter:
    deps = [Depends(auth)] if auth else []
    r = APIRouter(prefix=prefix, dependencies=deps)

    def run(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except EditError as e:
            raise HTTPException(e.code, str(e))
        except CatalogError as e:
            raise HTTPException(e.code, str(e))
        except OSError as e:
            raise HTTPException(500, f"{type(e).__name__}: {e}")
        except ValueError as e:     # hook JSON/TOML problems
            raise HTTPException(400, str(e))

    def dry(req: Request, body: dict) -> bool:
        if body.get("dry_run", True) is not False:
            return True
        if req.headers.get("x-mimir-write") != "1":
            raise HTTPException(403, "Write mode is off.")
        return False

    def after(res: dict, dry_run: bool) -> dict:
        if not dry_run:
            engine.scan(refresh=True)
        return res

    @r.get("/scan")
    def scan(refresh: int = 0, q: str = "", limit: int | None = None, offset: int = 0):
        raw_scan = run(engine.scan, bool(refresh))
        ql = q.strip().lower()
        offset = max(0, offset)

        def matches_item(i: dict) -> bool:
            if not ql:
                return True
            haystack = " ".join(
                [i["path"], i.get("agent", ""), i.get("scope", ""), i.get("name", ""), *i.get("links", [])]
            ).lower()
            return ql in haystack

        def matches_hook(h: dict) -> bool:
            if not ql:
                return True
            haystack = " ".join(
                [
                    h.get("agent", ""),
                    h.get("event", ""),
                    h.get("program", ""),
                    h.get("command", ""),
                    h.get("scope", ""),
                    h.get("file", ""),
                ]
            ).lower()
            return ql in haystack

        def matches_flag(f: dict) -> bool:
            if not ql:
                return True
            return ql in (f.get("title", "") + " " + f.get("detail", "")).lower()

        items = [i for i in raw_scan["items"] if matches_item(i)]
        total = len(items)
        page = items[offset:] if limit is None else items[offset : offset + max(0, limit)]
        hooks = [h for h in raw_scan["hooks"] if matches_hook(h)]
        flags = [f for f in raw_scan["flags"] if matches_flag(f)]

        result = _slim(raw_scan)
        result["items"] = page
        result["hooks"] = [{k: v for k, v in h.items() if k != "raw"} for h in hooks]
        result["flags"] = flags
        result["total"] = total
        result["limit"] = limit
        result["offset"] = offset
        result["query"] = q
        return result

    @r.get("/item/{iid}")
    def item(iid: str):
        it = run(engine.item, iid)
        return {"item": it, **run(engine.store.read, it)}

    @r.post("/item/{iid}/save")
    def save(iid: str, req: Request, body: dict = Body(...)):
        d = dry(req, body)
        it = run(engine.item, iid)
        return after(run(engine.store.save, it, body.get("text", ""), body.get("base_sha"), dry_run=d), d)

    @r.post("/item/{iid}/quarantine")
    def quarantine(iid: str, req: Request, body: dict = Body(...)):
        d = dry(req, body)
        it = run(engine.item, iid)
        return after(run(engine.store.quarantine, it, body.get("path") or it["abs"], dry_run=d,
                         reason=body.get("reason", "")), d)

    @r.post("/hook/{hid}/toggle")
    def toggle(hid: str, req: Request, body: dict = Body(...)):
        d = dry(req, body)
        h = run(engine.hook, hid)
        fi = None
        if h.get("file_item"):
            fi = next((i for i in engine.scan()["items"] if i["id"] == h["file_item"]), None)
        return after(run(engine.store.hook_toggle, h, fi, bool(body.get("on")), body.get("base_sha"), dry_run=d), d)

    @r.get("/quarantine")
    def qlist():
        return {"entries": [{k: v for k, v in q.items() if k != "record"} |
                            ({"command": clip(q["record"]["hook"].get("command", ""), 160), "event": q["record"]["event"]}
                             if q.get("kind") == "hook" else {}) for q in reversed(engine.store.manifest())],
                "dir": str(engine.store.qdir)}

    @r.post("/quarantine/{qid}/restore")
    def restore(qid: str, req: Request, body: dict = Body(default={})):
        d = dry(req, body)
        return after(run(engine.store.restore, qid, dry_run=d), d)

    @r.post("/quarantine/clear")
    def clear_quarantine(req: Request, body: dict = Body(default={})):
        d = dry(req, body)
        return after(run(engine.store.clear_quarantine, dry_run=d), d)

    @r.get("/journal")
    def journal():
        return {"entries": list(reversed(engine.store.journal()))[:300]}

    @r.post("/journal/{jid}/undo")
    def undo(jid: str, req: Request, body: dict = Body(default={})):
        d = dry(req, body)
        return after(run(engine.store.undo, jid, dry_run=d), d)

    @r.get("/report", response_class=PlainTextResponse)
    def report():
        return run(engine.report)

    # ------------------------------------------------------------- catalog
    @r.get("/catalog/status")
    def catalog_status():
        return run(engine.catalog.status)

    @r.get("/catalog/sets")
    def catalog_sets():
        return run(engine.catalog.get_sets)

    @r.get("/catalog/set/{topic}")
    def catalog_set(topic: str):
        return run(engine.catalog.get_set, topic)

    @r.post("/catalog/set/{topic}/enable")
    def catalog_enable(topic: str, req: Request, body: dict = Body(default={})):
        d = dry(req, body)
        targets = body.get("targets")
        if d:
            return run(engine.catalog.preview_enable_set, topic, targets)
        return after(run(engine.catalog.apply_enable_set, topic, targets, store=engine.store), d)

    @r.post("/catalog/set/{topic}/disable")
    def catalog_disable(topic: str, req: Request, body: dict = Body(default={})):
        d = dry(req, body)
        targets = body.get("targets")
        if d:
            return run(engine.catalog.preview_disable_set, topic, targets)
        return after(run(engine.catalog.apply_disable_set, topic, targets, store=engine.store), d)

    @r.post("/catalog/sync-rip")
    def catalog_sync_rip(req: Request, body: dict = Body(default={})):
        d = dry(req, body)
        targets = body.get("targets")
        if d:
            return run(engine.catalog.preview_sync_rip, targets)
        return after(run(engine.catalog.apply_sync_rip, targets, store=engine.store), d)

    return r
