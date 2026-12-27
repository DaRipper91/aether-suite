import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from agentdeck import sync  # noqa: E402
from agentdeck.web.app import create_app  # noqa: E402

H = {"X-Token": "t"}


@pytest.fixture
def web(home):
    return TestClient(create_app(token="t"), base_url="http://127.0.0.1")


def test_index_search_and_sidebar(web):
    r = web.get("/")
    assert r.status_code == 200 and "azure-pricing" in r.text and "Content-Security-Policy" in r.headers
    assert "azure-pricing" in web.get("/items", params={"q": "prices"}).text
    assert "reviewer" not in web.get("/items", params={"q": "prices"}).text
    only_mcp = web.get("/", params={"f": "kind:mcp"}).text
    assert "fetch" in only_mcp and "pdf-tools</a>" not in only_mcp


def test_preview_escapes_html(web, home):
    (home / ".claude/skills/pdf-tools/SKILL.md").write_text(
        "---\nname: pdf-tools\ndescription: x\n---\n# Title\n<script>alert(1)</script>\n")
    r = web.get("/item", params={"id": "claude:skill:global:pdf-tools"})
    assert "<h1>Title</h1>" in r.text and "<script>" not in r.text and "&lt;script&gt;" in r.text


def test_posts_need_token_and_local_host(web, home):
    assert web.post("/undo").status_code == 403
    assert web.post("/undo", headers={"X-Token": "wrong"}).status_code == 403
    evil = TestClient(create_app(token="t"), base_url="http://evil.example")
    assert evil.get("/").status_code == 400


def test_plan_apply_undo(web, home):
    form = {"verb": "disable", "id": "claude:agent:global:reviewer"}
    r = web.post("/plan", data=form, headers=H)
    assert "reviewer.md" in r.text and "Apply" in r.text
    assert (home / ".claude/agents/reviewer.md").exists()  # planning changes nothing
    r = web.post("/apply", data=form, headers=H)
    assert "Done" in r.text and r.headers["HX-Trigger"] == "changed"
    assert not (home / ".claude/agents/reviewer.md").exists()
    assert "Undid" in web.post("/undo", headers=H).text
    assert (home / ".claude/agents/reviewer.md").exists()


def test_copy_then_sync_buttons(web, home):
    app_dir = home / "Projects/app"
    form = {"verb": "copy", "id": "claude:skill:global:azure-cost", "path": str(app_dir)}
    assert "Done" in web.post("/apply", data=form, headers=H).text
    src = home / ".claude/skills/azure-cost/SKILL.md"
    src.write_text(src.read_text() + "v2\n")
    tid = f"claude:skill:project:{app_dir}:azure-cost"
    preview = web.get("/item", params={"id": tid}).text
    assert "Push source" in preview and "v2" in preview  # diff shown
    assert "Done" in web.post("/apply", data={"verb": "push", "id": tid}, headers=H).text
    assert [s for _, _, s in sync.status(__import__("agentdeck.deck").deck.load())] == ["ok"]
    bad = web.post("/plan", data={"verb": "copy", "id": tid, "path": "~/nope"}, headers=H)
    assert "not a directory" in bad.text


def test_errors_and_misc(web):
    assert "Select at least one" in web.post("/plan", data={"verb": "disable"}, headers=H).text
    assert "unknown action" in web.post("/plan", data={"verb": "rm", "id": "x"}, headers=H).text
    assert "no longer exists" in web.post("/plan", data={"verb": "disable", "id": "nope"}, headers=H).text
    reviewed = web.post("/tag/plan", data={"id": "claude:agent:global:reviewer", "tags": "daily"}, headers=H)
    assert "Review tag change" in reviewed.text and "Apply tags" in reviewed.text
    tags = web.post("/tag", data={"id": "claude:agent:global:reviewer", "tags": "daily"}, headers=H)
    assert "Tags updated" in tags.text
    assert "#daily" in web.get("/").text
    favored = web.post("/fav/plan", data={"id": "claude:agent:global:reviewer"}, headers=H)
    assert "Review favorite change" in favored.text and "Apply" in favored.text
    favorite = web.post("/fav", data={"id": "claude:agent:global:reviewer", "on": "true"}, headers=H)
    assert "Added to favorites" in favorite.text
    assert "ghost" in web.get("/doctor").text
    assert "disable" not in web.get("/history").text.lower() or "No changes" in web.get("/history").text


def test_accessibility_structure(web, home):
    page = web.get("/", params={"f": "kind:mcp"}).text
    assert page.count("<h1") == 1 and 'class="skip" href="#q"' in page and 'id="q"' in page
    assert '<nav id="filters" aria-label="Filters">' in page and "<aside" not in page
    assert "<title>kind:mcp - agentdeck</title>" in page and 'id="count" role="status"' in page
    rows = web.get("/items", params={"q": "tag:azure"}).text
    assert 'hx-swap-oob="true">3 of' in rows  # live count updates with the rows
    assert "Select azure-cost (global)" in rows


def test_state_symbols_have_text(web, home):
    web.post("/apply", data={"verb": "disable", "id": "claude:agent:global:reviewer"}, headers=H)
    rows = web.get("/items", params={"q": "reviewer"}).text
    assert '<span aria-hidden="true">✗</span><span class="sr">disabled</span>' in rows


def test_focus_and_undo_confirm(web, home):
    plan = web.post("/plan", data={"verb": "disable", "id": "claude:agent:global:reviewer"}, headers=H).text
    assert "autofocus>Apply</button>" in plan and 'aria-labelledby="plan-title"' in plan
    web.post("/apply", data={"verb": "disable", "id": "claude:agent:global:reviewer"}, headers=H)
    confirm = web.get("/undo").text  # undo now asks first, naming the change
    assert "Undo: disable 1 item(s)" in confirm and 'hx-post="/undo"' in confirm
    assert not (home / ".claude/agents/reviewer.md").exists()
    err = web.post("/plan", data={"verb": "rm", "id": "x"}, headers=H).text
    assert 'role="alert"' in err and "autofocus" in err


def test_guide_explains_the_web_workflow(web):
    page = web.get("/").text
    assert 'hx-get="/guide" hx-target="#panel"' in page
    guide = web.get("/guide").text
    assert 'id="guide-title"' in guide and "Getting started with agentdeck" in guide
    assert "kind:skill" in guide and "Copy to" in guide and "Push source to copy" in guide
    assert "Doctor" in guide and "Undo" in guide


def test_edit_review_apply_undo_and_stale_file_guard(web, home):
    item_id = "claude:agent:global:reviewer"
    source = home / ".claude/agents/reviewer.md"
    old = source.read_text()
    preview = web.get("/item", params={"id": item_id}).text
    assert 'hx-get="/edit?id=claude%3Aagent%3Aglobal%3Areviewer"' in preview
    editor = web.get("/edit", params={"id": item_id}).text
    assert "Raw file editor" in editor and old in editor
    changed = old + "\nA saved edit.\n"
    review = web.post("/edit/plan", data={"id": item_id, "content": changed}, headers=H).text
    assert "Review edit: reviewer" in review and "Apply edit" in review
    saved = web.post("/edit/apply", data={"id": item_id, "old": old, "content": changed}, headers=H)
    assert "Saved: reviewer" in saved.text and source.read_text() == changed
    assert saved.headers["HX-Retarget"] == "#panel" and 'hx-swap-oob="innerHTML"' in saved.text
    assert "Undid" in web.post("/undo", headers=H).text and source.read_text() == old
    source.write_text("edited elsewhere\n")
    stale = web.post("/edit/apply", data={"id": item_id, "old": old, "content": changed}, headers=H)
    assert "changed since the edit was opened" in stale.text


def test_preference_plans_require_a_selection(web):
    assert "Select at least one item" in web.post("/tag/plan", data={"tags": "daily"}, headers=H).text
    assert "Select at least one item" in web.post("/fav/plan", headers=H).text


def _probe_canary(home):
    """An MCP server whose only effect is creating MARKER, so we can see whether a request spawned it."""
    import json
    marker = home / "MARKER"
    cfg = json.loads((home / ".claude.json").read_text())
    cfg["mcpServers"]["canary"] = {"command": "sh", "args": ["-c", f"touch {marker}"]}
    (home / ".claude.json").write_text(json.dumps(cfg))
    return marker


def test_get_doctor_never_probes(web, home):
    marker = _probe_canary(home)
    cross_site_img = {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site",
                      "Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "image"}
    assert web.get("/doctor?probe=true", headers=cross_site_img).status_code == 403
    r = web.get("/doctor?probe=true")  # even same-site, a GET is read-only
    assert r.status_code == 200 and "Probe MCP servers" in r.text
    assert not marker.exists()


def test_probe_needs_token(web, home):
    marker = _probe_canary(home)
    assert web.post("/doctor/probe").status_code == 403
    assert web.post("/doctor/probe", headers={"X-Token": "wrong"}).status_code == 403
    assert not marker.exists()
    r = web.post("/doctor/probe", headers=H)
    assert r.status_code == 200 and "Probe MCP servers" not in r.text
    assert marker.exists()


def test_cross_site_blocked_but_navigation_allowed(web):
    assert web.post("/undo", headers={**H, "Sec-Fetch-Site": "cross-site"}).status_code == 403
    nav = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"}
    assert web.get("/", headers=nav).status_code == 200
