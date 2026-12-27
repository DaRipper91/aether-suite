"""agentdeck web UI: FastAPI + htmx, localhost only.

Every change goes through the same plan → confirm → apply engine as the CLI and TUI.
POSTs need the per-run token in the X-Token header (htmx sends it from <body hx-headers>),
which other websites can't set on a cross-origin request; TrustedHost blocks DNS rebinding.
"""

from __future__ import annotations

import contextlib
import secrets
import threading
import time
from difflib import ndiff
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markdown_it import MarkdownIt
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .. import deck, health, sync
from .. import plan as planmod
from ..model import Item, short, state_file

HERE = Path(__file__).parent
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
VERBS = {"disable", "enable", "delete", "copy", "move", "push", "pull", "detach"}
md = MarkdownIt("commonmark", {"html": False}).enable("table")  # raw HTML in skill files stays text

class Cache:
    """deck.load() takes ~0.4 s, too slow per keystroke; reuse it for a few seconds."""

    # ponytail: time-based staleness; a file watcher would catch edits instantly, add if 5 s feels stale
    def __init__(self, ttl: float = 5) -> None:
        self.ttl, self.lock, self.at, self.items = ttl, threading.Lock(), 0.0, []

    def get(self, fresh: bool = False) -> list[Item]:
        with self.lock:
            if fresh or time.monotonic() - self.at > self.ttl:
                self.items, self.at = deck.load(), time.monotonic()
            return self.items



def _mark(item: Item) -> str:
    if not item.enabled:
        return "✗"
    if state := item.extra.get("sync"):
        return sync.STATES[state][0]
    return "★" if item.extra.get("favorite") else "⚠" if item.warnings else "·"


TOKEN_FILE = None


def pairing_token_path() -> Path:
    from agentdeck.model import data_dir

    p = data_dir() / "pairing-token"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def load_or_create_token(token: str | None = None) -> str:
    if token:
        return token
    path = pairing_token_path()
    try:
        existing = path.read_text().strip()
        if existing:
            return existing
    except FileNotFoundError:
        pass
    new_token = secrets.token_urlsafe(32)
    path.write_text(new_token)
    with contextlib.suppress(OSError):
        path.chmod(0o600)
    return new_token


def create_app(token: str | None = None, allowed_hosts=("127.0.0.1", "localhost")) -> FastAPI:
    token = load_or_create_token(token)
    cache = Cache()
    templates = Jinja2Templates(directory=str(HERE / "templates"))
    templates.env.globals.update(short=short, scope=deck.scope_label, mark=_mark, STATES=sync.STATES,
                                 state_text=deck.state_text, usage_text=deck.usage_text)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(allowed_hosts))
    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # defence in depth: browsers mark requests from other sites; only a top-level navigation may be cross-site
        if request.headers.get("sec-fetch-site") == "cross-site" and not (
                request.method == "GET" and request.headers.get("sec-fetch-mode") == "navigate"):
            return HTMLResponse("Cross-site requests are not allowed.", status_code=403)
        if request.method == "POST" and not secrets.compare_digest(
                request.headers.get("x-token", "").encode(), token.encode()):
            return HTMLResponse("Missing or invalid session token. Reload the page.", status_code=403)
        resp = await call_next(request)
        resp.headers.update({"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff",
                             "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
        return resp

    def render(request: Request, name: str, **ctx) -> HTMLResponse:
        return templates.TemplateResponse(request, name, {"token": token, **ctx})

    def find(items: list[Item], ids: list[str]) -> list[Item]:
        by_id = {i.id: i for i in items}
        missing = [i for i in ids if i not in by_id]
        if missing:
            raise HTTPException(404, f"no longer exists: {', '.join(missing)}")
        return [by_id[i] for i in ids]

    def build(verb: str, ids: list[str], scope: str, path: str) -> planmod.Plan:
        if verb not in VERBS:
            raise HTTPException(400, f"unknown action: {verb}")
        if not ids:
            raise HTTPException(400, "Select at least one item.")
        items = cache.get(fresh=True)  # plan against disk as it is now
        targets = find(items, ids)
        if verb in ("copy", "move"):
            try:
                dest = sync.parse_scope(path.strip() or scope)
            except ValueError as e:
                raise HTTPException(400, str(e)) from None
            return sync.plan_copy(items, targets, dest, move=verb == "move")
        if verb in ("push", "pull", "detach"):  # the user has the diff in front of them
            return sync.plan_sync(items, targets, verb, force=True)
        return deck.plan(verb, targets)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return render(request, "_message.html", level="error", message=exc.detail)

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request, f: str = "", q: str = ""):
        items = cache.get()
        counts = {flt: len(items) if not flt else len(deck.search(items, flt)) for flt, _ in deck.NAV}
        tags = deck.tag_counts(items).most_common(30)
        scopes = deck.destinations(items)
        shown = deck.search(items, f"{f} {q}".strip()) if (f or q) else sorted(items, key=lambda i: (i.kind, i.name))
        theme = deck.prefs().get("theme", "")
        return render(request, "index.html", nav=deck.NAV, counts=counts, tags=tags, f=f, q=q, items=shown,
                      total=len(items), scopes=scopes, theme=theme)

    @app.get("/items", response_class=HTMLResponse)
    def rows(request: Request, f: str = "", q: str = ""):
        items = cache.get()
        shown = deck.search(items, f"{f} {q}".strip()) if (f or q) else sorted(items, key=lambda i: (i.kind, i.name))
        return render(request, "_rows.html", items=shown, total=len(items), oob=True)

    @app.get("/item", response_class=HTMLResponse)
    def item(request: Request, id: str):
        items = cache.get(fresh=True)  # one click, so read disk: sync state must not be stale
        it = find(items, [id])[0]
        body = deck.preview(it)
        diff = sync.diff(items, it) if it.extra.get("sync") not in (None, "ok") else ""
        recs = sync.records()
        copies = [sync.target_label(recs[c]) for c in it.extra.get("copies", []) if c in recs]
        return render(request, "_item.html", it=it, html=md.render(body), diff=diff, copies=copies,
                      editable=deck.editable_path(it) is not None)

    def edit_target(items: list[Item], item_id: str) -> tuple[Item, Path]:
        it = find(items, [item_id])[0]
        path = deck.editable_path(it)
        if not path:
            raise HTTPException(400, "This item is read-only or needs a dedicated configuration editor.")
        return it, path

    @app.get("/edit", response_class=HTMLResponse)
    def edit(request: Request, id: str):
        it, path = edit_target(cache.get(fresh=True), id)
        return render(request, "_edit.html", it=it, content=path.read_text())

    @app.post("/edit/plan", response_class=HTMLResponse)
    def edit_plan(request: Request, id: str = Form(...), content: str = Form(...)):
        it, path = edit_target(cache.get(fresh=True), id)
        old = path.read_text()
        if content == old:
            return render(request, "_message.html", level="warn", message="Nothing changed.")
        p = planmod.Plan(summary=f"edit {it.name}")
        p.replace(path, old, content)
        changed = sum(line[:2] in ("- ", "+ ") for line in ndiff(old.splitlines(), content.splitlines()))
        return render(request, "_edit_plan.html", it=it, path=path, old=old, content=content, changed=changed,
                      line=planmod.describe(p.actions[0]))

    @app.post("/edit/apply", response_class=HTMLResponse)
    def edit_apply(request: Request, id: str = Form(...), old: str = Form(...), content: str = Form(...)):
        it, path = edit_target(cache.get(fresh=True), id)
        p = planmod.Plan(summary=f"edit {it.name}")
        p.replace(path, old, content)
        try:
            planmod.apply(p)
        except planmod.ApplyError as e:
            return render(request, "_message.html", level="error", message=f"Nothing changed: {e}")
        cache.get(fresh=True)
        resp = render(request, "_edit_saved.html", item_name=it.name)
        resp.headers["HX-Retarget"] = "#panel"
        resp.headers["HX-Trigger"] = "changed"
        return resp

    @app.post("/plan", response_class=HTMLResponse)
    def plan(request: Request, verb: str = Form(...), id: list[str] = Form(default=[]),
             scope: str = Form("global"), path: str = Form("")):
        p = build(verb, id, scope, path)
        lines = [planmod.describe(a) for a in p.actions if a.get("file") != str(state_file())] or [
            planmod.describe(a) for a in p.actions]
        return render(request, "_plan.html", p=p, lines=lines, verb=verb, ids=id, scope=scope, path=path)

    @app.post("/apply", response_class=HTMLResponse)
    def apply(request: Request, verb: str = Form(...), id: list[str] = Form(default=[]),
              scope: str = Form("global"), path: str = Form("")):
        p = build(verb, id, scope, path)
        if not p.actions:
            return render(request, "_message.html", level="warn", message="Nothing to do. " + " ".join(p.skipped))
        try:
            planmod.apply(p)
        except planmod.ApplyError as e:
            return render(request, "_message.html", level="error", message=f"Nothing changed: {e}")
        cache.get(fresh=True)
        resp = render(request, "_message.html", level="ok", message=f"Done: {p.summary}. Undo is available.")
        resp.headers["HX-Trigger"] = "changed"
        return resp

    @app.get("/undo", response_class=HTMLResponse)
    def undo_confirm(request: Request):
        entries = planmod.history()
        if not entries:
            return render(request, "_message.html", level="warn", message="Nothing to undo.")
        last = entries[-1]
        lines = [planmod.describe(planmod.invert(a)) for a in reversed(last["actions"])
                 if a.get("file") != str(state_file())] or ["(agentdeck bookkeeping only)"]
        return render(request, "_plan.html", p=planmod.Plan(summary=last["summary"]), lines=lines,
                      title=f"Undo: {last['summary']}", action="/undo", button="Undo", verb="", ids=[],
                      scope="", path="")

    @app.post("/undo", response_class=HTMLResponse)
    def undo(request: Request):
        try:
            last = planmod.undo()
        except planmod.ApplyError as e:
            return render(request, "_message.html", level="error", message=f"Nothing changed: {e}")
        cache.get(fresh=True)
        resp = render(request, "_message.html", level="ok" if last else "warn",
                      message=f"Undid: {last['summary']}" if last else "Nothing to undo.")
        resp.headers["HX-Trigger"] = "changed"
        return resp

    def preference_targets(ids: list[str]) -> tuple[list[Item], list[Item]]:
        if not ids:
            raise HTTPException(400, "Select at least one item.")
        items = cache.get(fresh=True)
        return items, find(items, ids)

    @app.post("/tag/plan", response_class=HTMLResponse)
    def tag_plan(request: Request, id: list[str] = Form(default=[]), tags: str = Form("")):
        _, targets = preference_targets(id)
        words = tags.split()
        p = deck.plan_tags(targets, [w.lstrip("+") for w in words if not w.startswith("-")],
                           [w[1:] for w in words if w.startswith("-")])
        lines = [planmod.describe(action) for action in p.actions]
        return render(request, "_tag_plan.html", ids=id, tags=tags, lines=lines)

    @app.post("/tag", response_class=HTMLResponse)
    def tag(request: Request, id: list[str] = Form(default=[]), tags: str = Form("")):
        _, targets = preference_targets(id)
        words = tags.split()
        p = deck.plan_tags(targets, [w.lstrip("+") for w in words if not w.startswith("-")],
                           [w[1:] for w in words if w.startswith("-")])
        try:
            planmod.apply(p)
        except planmod.ApplyError as e:
            return render(request, "_message.html", level="error", message=f"Nothing changed: {e}")
        cache.get(fresh=True)
        resp = render(request, "_message.html", level="ok", message="Tags updated.")
        resp.headers["HX-Trigger"] = "changed"
        return resp

    @app.post("/fav/plan", response_class=HTMLResponse)
    def fav_plan(request: Request, id: list[str] = Form(default=[])):
        _, targets = preference_targets(id)
        on = not all(i.extra.get("favorite") for i in targets)
        p = deck.plan_favorite(targets, on)
        lines = [planmod.describe(action) for action in p.actions]
        return render(request, "_fav_plan.html", ids=id, on=on, lines=lines)

    @app.post("/fav", response_class=HTMLResponse)
    def fav(request: Request, id: list[str] = Form(default=[]), on: bool = Form(...)):
        _, targets = preference_targets(id)
        try:
            planmod.apply(deck.plan_favorite(targets, on))
        except planmod.ApplyError as e:
            return render(request, "_message.html", level="error", message=f"Nothing changed: {e}")
        cache.get(fresh=True)
        resp = render(request, "_message.html", level="ok", message="Added to favorites." if on else "Unfavorited.")
        resp.headers["HX-Trigger"] = "changed"
        return resp

    @app.get("/blank", response_class=HTMLResponse)
    def blank(request: Request):
        return render(request, "_message.html", level="ok", message="Cancelled. Nothing changed.")

    @app.get("/doctor", response_class=HTMLResponse)
    def doctor(request: Request):  # read-only: a GET must never start an MCP server
        return render(request, "_doctor.html", findings=health.doctor(cache.get(), False), probe=False)

    @app.post("/doctor/probe", response_class=HTMLResponse)
    def doctor_probe(request: Request):  # spawns every configured MCP server, so it sits behind the POST token
        return render(request, "_doctor.html", findings=health.doctor(cache.get(), True), probe=True)

    @app.get("/history", response_class=HTMLResponse)
    def history(request: Request):
        return render(request, "_history.html", entries=list(reversed(planmod.history())))

    @app.get("/guide", response_class=HTMLResponse)
    def guide(request: Request):
        return render(request, "_guide.html")

    # ---- JSON API (for APK / machine clients) ----
    def _item_dict(item: Item) -> dict:
        return {
            "id": item.id,
            "name": item.name,
            "kind": item.kind.value if hasattr(item.kind, "value") else str(item.kind),
            "provider": item.provider,
            "path": str(item.path) if item.path else "",
            "state": deck.state_text(item),
            "disabled": bool(item.extra.get("disabled")),
        }

    @app.get("/api/items")
    def api_items(f: str = "", q: str = ""):
        items = deck.load()
        if f:
            items = [i for i in items if (i.kind.value if hasattr(i.kind, "value") else str(i.kind)) == f]
        if q:
            ql = q.lower()
            items = [i for i in items if ql in i.name.lower() or ql in i.id.lower()]
        return {"items": [_item_dict(i) for i in items]}

    @app.get("/api/item/{item_id:path}")
    def api_item(item_id: str):
        items = deck.load()
        found = [i for i in items if i.id == item_id]
        if not found:
            raise HTTPException(status_code=404, detail="item not found")
        item = found[0]
        content = ""
        try:
            p = deck.editable_path(item)
            if p and p.exists():
                content = p.read_text(errors="replace")
        except Exception:
            content = ""
        return {"item": _item_dict(item), "content": content}

    @app.get("/api/chains")
    def api_chains():
        # best-effort: reuse deck items of kind chain
        items = [i for i in deck.load() if str(i.kind).lower().endswith("chain")]
        return {"chains": [_item_dict(i) for i in items]}

    @app.post("/api/plan")
    async def api_plan(request: Request):
        # accept JSON or form; minimal: require JSON body
        try:
            body = await request.json()
        except Exception:
            body = {}
        verb = body.get("verb", "")
        ids = body.get("ids", [])
        scope = body.get("scope", "global")
        path = body.get("path", "")
        find(deck.load(), ids)
        try:
            plan = build(verb, ids, scope, path)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"plan": planmod.describe(plan) if hasattr(planmod, "describe") else str(plan)}

    @app.post("/api/apply")
    async def api_apply(request: Request):
        # reuse last plan not stored; client must send plan text? Instead apply by re-planning is unsafe.
        # Minimal implementation: echo not implemented.
        raise HTTPException(status_code=501, detail="apply via JSON not yet wired; use /apply form endpoint")

    @app.post("/api/undo")
    def api_undo():
        try:
            planmod.undo()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        return {"ok": True}

    return app


def serve(port: int = 8765, open_browser: bool = True, host: str = "127.0.0.1") -> None:
    import webbrowser

    import uvicorn

    url = f"http://{host}:{port}/"
    print(f"agentdeck web UI on {url}  (Ctrl+C to stop)")
    if open_browser and host in ("127.0.0.1", "localhost"):
        threading.Timer(1.0, webbrowser.open, [url]).start()
    allowed = (host, "127.0.0.1", "localhost") if host not in ("127.0.0.1", "localhost") else ("127.0.0.1", "localhost")
    uvicorn.run(create_app(allowed_hosts=allowed), host=host, port=port,
                log_level="warning")
