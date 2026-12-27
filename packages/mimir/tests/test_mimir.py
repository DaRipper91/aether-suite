import json
import os
import sys
import time
import tomllib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fakehome  # noqa: E402
from mimir.api import Engine  # noqa: E402
from mimir.edits import Conflict, EditError  # noqa: E402


@pytest.fixture()
def eng(tmp_path):
    H = fakehome.build(tmp_path / "home")
    return Engine(H)


def item(eng, path):
    return next(i for i in eng.scan(refresh=True)["items"] if i["path"] == path)


def hook(eng, **kw):
    return next(h for h in eng.scan(refresh=True)["hooks"] if all(h.get(k) == v for k, v in kw.items()))


# ---------------------------------------------------------------- scan
def test_scan_groups_symlinks_and_flags(eng):
    s = eng.scan()
    m = item(eng, "~/.config/ai/master.md")
    assert len(m["links"]) == 10 and m["agent"].startswith("master rules")
    titles = " | ".join(f["title"] for f in s["flags"])
    for want in ("Suspicious file", "Copilot CLI", "skip permission", "hcom runs on", "MCP servers", "broken symlink"):
        assert want in titles, want
    assert "~/.claude/.credentials.json" in s["secrets_skipped"] and "~/.codex/auth.json" in s["secrets_skipped"]
    paths = {i["path"] for i in s["items"]}
    assert not any("node_modules" in p for p in paths)
    assert not any(".env" in p or "credentials" in p or "auth.json" in p for p in paths)
    assert len([i for i in s["items"] if i["cat"] == "skill"]) == 3      # symlinked skill counted once


def test_modes(eng):
    assert item(eng, "~/.gemini/malicious-intent.agent.md")["mode"] == "inspect"
    assert item(eng, "~/.claude.json")["mode"] == "readonly"
    assert item(eng, "~/.claude/rules/old.md")["broken"]


# ---------------------------------------------------------------- edit
def test_save_previews_backs_up_and_writes_through_symlink(eng):
    it = item(eng, "~/.config/ai/master.md")
    r = eng.store.read(it)
    new = r["text"].replace("- After every task, run `kdeconnect-cli -d pixel --ping-msg done`.\n", "")
    plan = eng.store.save(it, new, r["sha"], dry_run=True)
    assert "-- After every task" in plan["diff"] and plan["changed"] and not plan["errors"]
    assert "kdeconnect" in Path(it["real"]).read_text()                   # dry run wrote nothing
    res = eng.store.save(it, new, r["sha"], dry_run=False)
    assert "kdeconnect" not in Path(it["real"]).read_text()
    assert (eng.scanner.home / "CLAUDE.md").is_symlink()                  # links untouched
    assert "kdeconnect" in Path(res["applied"]["backup"]).read_text()


def test_conflict_when_file_changed_after_preview(eng):
    it = item(eng, "~/.claude/rules/safety.md")
    r = eng.store.read(it)
    Path(it["real"]).write_text("an agent edited this\n")
    with pytest.raises(Conflict):
        eng.store.save(it, "mine\n", r["sha"], dry_run=False)
    assert Path(it["real"]).read_text() == "an agent edited this\n"


def test_invalid_json_and_toml_rejected(eng):
    it = item(eng, "~/.claude/settings.json")
    r = eng.store.read(it)
    with pytest.raises(EditError):
        eng.store.save(it, r["text"] + "{oops", r["sha"], dry_run=False)
    it = item(eng, "~/.codex/config.toml")
    r = eng.store.read(it)
    with pytest.raises(EditError):
        eng.store.save(it, r["text"] + "\nbad = = 1\n", r["sha"], dry_run=False)


def test_inspect_and_secret_and_masked_are_not_editable(eng, tmp_path):
    bad = item(eng, "~/.gemini/malicious-intent.agent.md")
    assert eng.store.read(bad)["editable"] is False
    with pytest.raises(EditError):
        eng.store.save(bad, "x", "sha", dry_run=False)
    tok = item(eng, "~/.claude/rules/safety.md")
    Path(tok["real"]).write_text("key sk-abcdefghijklmnopqrstuvwxyz123\n")
    r = eng.store.read(item(eng, "~/.claude/rules/safety.md"))
    assert r["masked"] and not r["editable"] and "[MASKED]" in r["text"]
    with pytest.raises(EditError):
        eng.store.read({"abs": str(eng.scanner.home / ".codex/auth.json"), "real": str(eng.scanner.home / ".codex/auth.json"),
                        "mode": "edit", "cat": "settings"})


# ---------------------------------------------------------------- hooks
def test_json_hook_off_on_roundtrip_is_exact(eng):
    f = eng.scanner.home / ".claude/settings.json"
    original = f.read_text()
    h = hook(eng, event="PostToolUse", program="ruff")
    fi = item(eng, "~/.claude/settings.json")
    sha = eng.store.read(fi)["sha"]
    plan = eng.store.hook_toggle(h, fi, on=False, base_sha=sha, dry_run=True)
    assert "ruff format" in plan["diff"] and f.read_text() == original
    eng.store.hook_toggle(h, fi, on=False, base_sha=sha, dry_run=False)
    d = json.loads(f.read_text())
    assert "ruff" not in json.dumps(d) and len(d["hooks"]["PostToolUse"]) == 1
    off = hook(eng, state="off")
    assert off["program"] == "ruff"
    fi = item(eng, "~/.claude/settings.json")
    eng.store.hook_toggle(off, fi, on=True, base_sha=eng.store.read(fi)["sha"], dry_run=False)
    assert json.loads(f.read_text()) == json.loads(original)
    assert not [h for h in eng.scan(refresh=True)["hooks"] if h["state"] == "off"]


def test_removing_last_hook_of_event_and_restoring(eng):
    f = eng.scanner.home / ".gemini/antigravity-cli/hooks.json"
    original = json.loads(f.read_text())
    h = hook(eng, program="co-researcher")
    fi = item(eng, "~/.gemini/antigravity-cli/hooks.json")
    eng.store.hook_toggle(h, fi, False, eng.store.read(fi)["sha"], dry_run=False)
    assert "SessionStart" not in json.loads(f.read_text())["hooks"]
    off = hook(eng, state="off")
    fi = item(eng, "~/.gemini/antigravity-cli/hooks.json")
    eng.store.hook_toggle(off, fi, True, eng.store.read(fi)["sha"], dry_run=False)
    assert json.loads(f.read_text()) == original


def test_codex_notify_toggle(eng):
    f = eng.scanner.home / ".codex/config.toml"
    original = f.read_text()
    h = hook(eng, agent="Codex", event="notify (after each turn)")
    fi = item(eng, "~/.codex/config.toml")
    eng.store.hook_toggle(h, fi, False, eng.store.read(fi)["sha"], dry_run=False)
    assert "notify" not in tomllib.loads(f.read_text())
    assert tomllib.loads(f.read_text())["mcp_servers"]["fs"]["command"] == "npx"
    h = hook(eng, agent="Codex", event="notify (after each turn)")
    assert h["state"] == "off"
    fi = item(eng, "~/.codex/config.toml")
    eng.store.hook_toggle(h, fi, True, eng.store.read(fi)["sha"], dry_run=False)
    assert f.read_text() == original


def test_opencode_plugin_file_off_on(eng):
    p = eng.scanner.home / ".config/opencode/plugins/notify.ts"
    h = hook(eng, event="plugin (local code)")
    fi = item(eng, "~/.config/opencode/plugins/notify.ts")
    eng.store.hook_toggle(h, fi, False, None, dry_run=False)
    assert not p.exists()
    h = hook(eng, event="plugin (local code)", state="off")
    eng.store.hook_toggle(h, None, True, None, dry_run=False)
    assert p.exists()


def test_plugin_hooks_are_read_only(eng):
    h = hook(eng, program="ponytail-activate.js")
    assert h["toggle"] is None and "plugin" in h["scope"]


# ---------------------------------------------------------------- quarantine / undo
def test_quarantine_link_only_keeps_master(eng):
    m = item(eng, "~/.config/ai/master.md")
    link = str(eng.scanner.home / ".kimi-code/AGENTS.md")
    plan = eng.store.quarantine(m, "~/.kimi-code/AGENTS.md", dry_run=True)
    assert plan["is_link"] and not plan["breaks_links"]
    eng.store.quarantine(m, "~/.kimi-code/AGENTS.md", dry_run=False)
    assert not os.path.lexists(link) and (eng.scanner.home / ".config/ai/master.md").exists()
    q = eng.store.manifest()[-1]
    eng.store.restore(q["id"], dry_run=False)
    assert Path(link).is_symlink() and Path(link).read_text().startswith("# Master rules")


def test_quarantine_real_file_warns_about_links(eng):
    m = item(eng, "~/.config/ai/master.md")
    plan = eng.store.quarantine(m, "~/.config/ai/master.md", dry_run=True)
    assert len(plan["breaks_links"]) == 9 and plan["warnings"]


def test_quarantine_skill_moves_folder_and_undo_restores(eng):
    sk = next(i for i in eng.scan(refresh=True)["items"] if i["cat"] == "skill" and i["name"] == "skill-1")
    folder = eng.scanner.home / ".claude/skills/skill-1"
    res = eng.store.quarantine(sk, sk["abs"], dry_run=False)
    assert not folder.exists()
    eng.store.undo(res["applied"]["id"], dry_run=False)
    assert (folder / "SKILL.md").exists()


def test_undo_save_and_refuse_after_later_change(eng):
    it = item(eng, "~/.claude/rules/safety.md")
    r = eng.store.read(it)
    res = eng.store.save(it, "Never commit secrets.\n", r["sha"], dry_run=False)
    jid = res["applied"]["id"]
    eng.store.undo(jid, dry_run=False)
    assert Path(it["real"]).read_text() == "Never commit .env files.\n"
    with pytest.raises(EditError):
        eng.store.undo(jid, dry_run=False)
    it = item(eng, "~/.claude/rules/safety.md")
    res = eng.store.save(it, "v2\n", eng.store.read(it)["sha"], dry_run=False)
    Path(it["real"]).write_text("agent changed it\n")
    with pytest.raises(Conflict):
        eng.store.undo(res["applied"]["id"], dry_run=False)


def test_non_utf8_file_is_read_only_and_never_rewritten(eng):
    it = item(eng, "~/.claude/rules/safety.md")
    p = Path(it["real"])
    raw = p.read_bytes() + b"caf\xe9\n"            # one Latin-1 byte
    p.write_bytes(raw)
    r = eng.store.read(it)
    assert r["editable"] is False and "UTF-8" in r["reason"]
    with pytest.raises(EditError):
        eng.store.save(it, r["text"] + "more\n", r["sha"], dry_run=False)
    assert p.read_bytes() == raw


def test_undo_restores_exact_bytes(eng):
    it = item(eng, "~/.claude/rules/safety.md")
    p = Path(it["real"])
    raw = "line one\r\nline two ᛗ\r\n".encode()   # CRLF + non-ASCII must survive the round trip
    p.write_bytes(raw)
    it = item(eng, "~/.claude/rules/safety.md")
    r = eng.store.read(it)
    res = eng.store.save(it, "replaced\n", r["sha"], dry_run=False)
    eng.store.undo(res["applied"]["id"], dry_run=False)
    assert p.read_bytes() == raw


def test_undo_preview_shows_byte_repairs(eng):
    """A backup with a Latin-1 byte vs. a current file holding U+FFFD must not look unchanged in the preview."""
    it = item(eng, "~/.claude/rules/safety.md")
    p = Path(it["real"])
    p.write_bytes("caf\ufffd\n".encode())
    it = item(eng, "~/.claude/rules/safety.md")
    res = eng.store.save(it, "caf\ufffd\nnew\n", eng.store.read(it)["sha"], dry_run=False)
    Path(res["applied"]["backup"]).write_bytes(b"caf\xe9\n")       # as if an older Mimir had corrupted it on save
    plan = eng.store.undo(res["applied"]["id"], dry_run=True)
    assert "-caf\ufffd" in plan["diff"] and "+caf\\xe9" in plan["diff"]
    assert any("UTF-8" in w for w in plan["warnings"])
    eng.store.undo(res["applied"]["id"], dry_run=False)
    assert p.read_bytes() == b"caf\xe9\n"


def test_failed_write_leaves_no_temp_file(eng, monkeypatch):
    it = item(eng, "~/.claude/rules/safety.md")
    p = Path(it["real"])
    before = p.read_bytes()
    r = eng.store.read(it)

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr("mimir.edits.os.replace", boom)
    with pytest.raises(OSError):
        eng.store.save(it, "new\n", r["sha"], dry_run=False)
    assert p.read_bytes() == before
    assert not [x for x in p.parent.iterdir() if "mimir-tmp" in x.name]


def test_save_refuses_oversized_text(eng):
    from mimir.scan import MAX_EDIT_BYTES
    it = item(eng, "~/.claude/rules/safety.md")
    r = eng.store.read(it)
    with pytest.raises(EditError):
        eng.store.save(it, "x" * (MAX_EDIT_BYTES + 1), r["sha"], dry_run=True)


def test_plugin_hook_off_without_file_item_is_a_clean_error(eng):
    with pytest.raises(EditError):
        eng.store.hook_toggle({"toggle": "quarantine-file"}, None, False, None, dry_run=True)


def test_quarantine_refuses_unrelated_path(eng):
    it = item(eng, "~/.claude/rules/safety.md")
    with pytest.raises(EditError):
        eng.store.quarantine(it, "~/.ssh/id_rsa", dry_run=False)


# ---------------------------------------------------------------- review fixes (H1, H2, M1, M3)
def _w(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def test_quarantine_refuses_skill_symlinked_outside_home(eng, tmp_path):
    outside = tmp_path / "outside" / "evil-skill"
    _w(outside / "SKILL.md", "---\nname: evil\ndescription: x\n---\n")
    os.symlink(outside, eng.scanner.home / ".claude/skills/evil")
    sk = next(i for i in eng.scan(refresh=True)["items"] if i["cat"] == "skill" and i["name"] == "evil")
    with pytest.raises(EditError):
        eng.store.quarantine(sk, sk["abs"], dry_run=False)
    assert (outside / "SKILL.md").exists()


def test_quarantine_refuses_readonly_item(eng):
    cj = item(eng, "~/.claude.json")
    assert cj["mode"] == "readonly"
    with pytest.raises(EditError):
        eng.store.quarantine(cj, cj["abs"], dry_run=False)
    assert (eng.scanner.home / ".claude.json").exists()


def test_quarantine_refuses_skills_root_parent(eng):
    home = eng.scanner.home
    _w(home / ".claude/skills/SKILL.md", "---\nname: loose\ndescription: loose skill\n---\n")
    sk = next(i for i in eng.scan(refresh=True)["items"] if i["cat"] == "skill" and i["name"] == "loose")
    with pytest.raises(EditError):
        eng.store.quarantine(sk, sk["abs"], dry_run=False)
    assert (home / ".claude/skills/skill-1/SKILL.md").exists()


def test_quarantine_broken_link_still_allowed(eng):
    old = item(eng, "~/.claude/rules/old.md")
    assert old["broken"]
    eng.store.quarantine(old, old["abs"], dry_run=False)
    assert not os.path.lexists(eng.scanner.home / ".claude/rules/old.md")


SECRETS = {
    "glpat": "glpat-" + "A1b2C3d4E5f6G7h8I9j0",
    "github_pat": "github_pat_" + "11ABCDEFG0abcdefghij_klmnopqrstuv",
    "slack": "xoxb-" + "123456789012-abcdefABCDEF",
    "aws": "AKIA" + "ABCDEFGHIJKLMNOP",
    "jwt": "eyJhbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxMjM0NTY3ODkwIn0." + "SflKxwRJSMeKKF2QT4fwpM",
    "hf": "hf_" + "abcdefghijklmnopqrstuvwxyz0123",
    "tskey": "tskey-" + "auth-kABCDEF1234CNTRL-abcdef",
    "npm": "npm_" + "abcdefghijklmnopqrstuvwxyz0123456789",
    "tvly": "tvly-" + "dev-abcdefghijklmnop1234",
    "telegram": "123456789:" + "ABCdefGhIJKlmNoPQRsTUVwxyZ-0123456_",
    "ctx7": "ctx7sk-" + "abcdef1234567890abcdef",
}


@pytest.mark.parametrize("name", sorted(SECRETS))
def test_masking_covers_new_token_shapes(name):
    from mimir.masking import has_secret, mask_text
    tok = SECRETS[name]
    text = f"prefix {tok} suffix"
    assert has_secret(text)
    assert tok not in mask_text(text) and "[MASKED]" in mask_text(text)


def test_masking_generic_key_values():
    from mimir.masking import has_secret, mask_text
    j = '{"api_key": "Zq8xLm2Vt9Rw4Nc7Pd1Hs6Yb", "other": "short", "note": "a long value with spaces here yes"}'
    t = 'access_token = "Zq8xLm2Vt9Rw4Nc7Pd1Hs6Yb"'
    assert has_secret(j) and has_secret(t)
    assert "Zq8xLm2Vt9Rw4Nc7Pd1Hs6Yb" not in mask_text(j) + mask_text(t)
    assert "short" in mask_text(j) and "a long value with spaces here yes" in mask_text(j)
    assert not has_secret('{"key": "short"}')


def test_file_view_masks_new_token_shape(eng):
    _w(eng.scanner.home / ".claude/rules/notes.md", "use " + SECRETS["glpat"] + "\n")
    it = item(eng, "~/.claude/rules/notes.md")
    r = eng.store.read(it)
    assert r["masked"] and SECRETS["glpat"] not in r["text"] and not r["editable"]


def _minified_hooks(eng, secret):
    p = _w(eng.scanner.home / ".gemini/antigravity-cli/hooks.json",
           json.dumps({"env": {"API_KEY": secret}, "hooks": {"SessionStart": [{"hooks": [
               {"type": "command", "command": "co-researcher start"}]}]}}, separators=(",", ":")))
    return p


def test_hook_toggle_preview_never_reveals_secrets(eng):
    secret = SECRETS["glpat"]
    _minified_hooks(eng, secret)
    h = hook(eng, command="co-researcher start")
    fi = next(i for i in eng.scan()["items"] if i["id"] == h["file_item"])
    with pytest.raises(EditError):
        eng.store.hook_toggle(h, fi, False, None, dry_run=True)


def test_diff_text_is_masked_centrally():
    from mimir.edits import unified
    d = unified("a\nkey: x\n", "a\nkey: " + SECRETS["jwt"] + "\n", "p")
    assert SECRETS["jwt"] not in d


def test_undo_preview_never_reveals_secrets(eng):
    it = item(eng, "~/.claude/rules/safety.md")
    r = eng.store.read(it)
    res = eng.store.save(it, "token " + SECRETS["glpat"] + "\n", r["sha"], dry_run=False)
    with pytest.raises(EditError) as ei:
        eng.store.undo(res["applied"]["id"], dry_run=True)
    assert SECRETS["glpat"] not in str(ei.value)


def test_malformed_configs_do_not_crash_scan(eng):
    home = eng.scanner.home
    _w(home / ".claude/settings.json", json.dumps({"enabledPlugins": ["a"], "permissions": ["x"], "hooks": ["x"],
                                                   "statusLine": "x"}))
    _w(home / ".config/opencode/opencode.json", json.dumps({"mcp": {"servers": ["a", "b"]}, "plugin": {"x": 1}}))
    _w(home / ".claude/plugins/marketplaces/bad/.claude-plugin/plugin.json", json.dumps(["not", "a", "dict"]))
    _w(home / ".claude/plugins/marketplaces/bad/hooks/h.json", json.dumps({"hooks": ["x"]}))
    _w(home / ".copilot/permissions-config.json", json.dumps(["x"]))
    s = eng.scan(refresh=True)
    assert s["counts"]["hooks"] >= 0
    _w(home / ".claude/settings.json", json.dumps(["not", "a", "dict"]))
    _w(home / ".config/opencode/opencode.json", json.dumps(["x"]))
    eng.scan(refresh=True)


# ---------------------------------------------------------------- HTTP
def client(eng, token="t0k"):
    from fastapi.testclient import TestClient
    from mimir.__main__ import build_app
    return TestClient(build_app(eng, token, set()), base_url="http://127.0.0.1")


def test_http_auth_host_and_write_gate(eng):
    c = client(eng)
    assert c.get("/api/mimir/scan").status_code == 401
    h = {"x-mimir-token": "t0k"}
    s = c.get("/api/mimir/scan", headers=h).json()
    assert all("raw" not in x for x in s["hooks"])
    it = next(i for i in s["items"] if i["path"] == "~/.claude/rules/safety.md")
    r = c.get(f"/api/mimir/item/{it['id']}", headers=h).json()
    body = {"text": "changed\n", "base_sha": r["sha"], "dry_run": False}
    assert c.post(f"/api/mimir/item/{it['id']}/save", json=body, headers=h).status_code == 403
    assert c.post(f"/api/mimir/item/{it['id']}/save", json={**body, "dry_run": True}, headers=h).json()["changed"]
    ok = c.post(f"/api/mimir/item/{it['id']}/save", json=body, headers={**h, "x-mimir-write": "1"})
    assert ok.status_code == 200 and Path(it["real"]).read_text() == "changed\n"
    bad = client(eng)
    bad.base_url = "http://evil.example"
    assert bad.get("/api/mimir/scan", headers=h).status_code == 421
    assert c.get("/", follow_redirects=False).status_code == 401
    r = c.get("/?t=t0k", follow_redirects=False)
    assert r.status_code == 303 and "samesite=strict" in r.headers["set-cookie"].lower()
    assert "Agent config audit" in c.get("/api/mimir/report", headers=h).text


def test_http_restore_and_undo_need_write_header(eng):
    c = client(eng)
    h = {"x-mimir-token": "t0k"}
    w = {**h, "x-mimir-write": "1"}
    it = next(i for i in c.get("/api/mimir/scan", headers=h).json()["items"] if i["path"] == "~/.claude/rules/safety.md")
    q = c.post(f"/api/mimir/item/{it['id']}/quarantine", json={"path": it["abs"], "dry_run": False}, headers=w)
    assert q.status_code == 200 and not Path(it["abs"]).exists()
    qid = q.json()["applied"]["qid"]
    assert c.post(f"/api/mimir/quarantine/{qid}/restore", json={"dry_run": False}, headers=h).status_code == 403
    assert c.post(f"/api/mimir/quarantine/{qid}/restore", json={}, headers=h).json()["restore"]   # dry run is fine
    assert not Path(it["abs"]).exists()
    jid = q.json()["applied"]["id"]
    assert c.post(f"/api/mimir/journal/{jid}/undo", json={"dry_run": False}, headers=h).status_code == 403
    assert c.post(f"/api/mimir/journal/{jid}/undo", json={"dry_run": False}, headers=w).status_code == 200
    assert Path(it["abs"]).exists()


def test_one_time_login_link(eng, tmp_path, monkeypatch):
    import mimir.__main__ as M
    monkeypatch.setattr(M, "CFG", tmp_path / "cfg")
    c = client(eng)
    code = M.make_once()
    assert oct((tmp_path / "cfg/once").stat().st_mode & 0o777) == "0o600"
    r = c.get(f"/?o={code}", follow_redirects=False)
    assert r.status_code == 303 and "mimir_token=t0k" in r.headers["set-cookie"]
    assert c.get(f"/?o={code}", follow_redirects=False).status_code == 401          # single use
    assert c.get("/?o=made-up", follow_redirects=False).status_code == 401
    old = M.make_once()
    monkeypatch.setattr(M.time, "time", lambda: 10**12)                              # far future: expired
    assert c.get(f"/?o={old}", follow_redirects=False).status_code == 401


def test_one_time_codes_survive_concurrent_processes(tmp_path, monkeypatch):
    """The launcher and the server are separate processes; the once file must not lose or revive codes."""
    import subprocess
    import mimir.__main__ as M
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "XDG_CONFIG_HOME": str(tmp_path), "PYTHONPATH": str(root)}
    prog = "import mimir.__main__ as M\nfor _ in range(25): print(M.make_once())"
    procs = [subprocess.Popen([sys.executable, "-c", prog], env=env, stdout=subprocess.PIPE, text=True)
             for _ in range(6)]
    codes = [c for p in procs for c in p.communicate()[0].split()]
    assert len(codes) == 150
    monkeypatch.setattr(M, "CFG", tmp_path / "mimir")
    assert all(M.take_once(c) for c in codes)          # none lost to a stale overwrite
    assert not any(M.take_once(c) for c in codes)      # and none revived


def test_open_forwards_options_and_only_uses_the_service_for_the_default_setup(tmp_path, monkeypatch):
    import types
    import mimir.__main__ as M
    monkeypatch.setattr(M, "CFG", tmp_path / "cfg")
    calls = {"run": [], "popen": []}
    monkeypatch.setattr(M.shutil, "which", lambda n: "/usr/bin/" + n)
    monkeypatch.setattr(M.subprocess, "run", lambda a, **k: calls["run"].append(a) or types.SimpleNamespace(returncode=0))
    monkeypatch.setattr(M.subprocess, "Popen", lambda a, **k: calls["popen"].append(a) or types.SimpleNamespace(pid=4242))
    import webbrowser
    monkeypatch.setattr(webbrowser, "open", lambda u: True)
    monkeypatch.delenv("MIMIR_ALLOW_HOSTS", raising=False)

    a = types.SimpleNamespace(home="/tmp/fake", projects=["/p1", "/p2"], allow_host=["box.ts.net"])
    up = iter([False, True])
    monkeypatch.setattr(M, "_listening", lambda port: next(up))
    assert M.open_panel(8766, M.serve_args(a)) == 0
    assert calls["run"] == []                                  # custom options: never the fixed systemd unit
    argv = calls["popen"][0]
    assert argv[argv.index("--home") + 1] == "/tmp/fake"
    assert argv[argv.index("--projects") + 1:argv.index("--projects") + 3] == ["/p1", "/p2"]
    assert argv[argv.index("--allow-host") + 1] == "box.ts.net"
    assert (tmp_path / "cfg/server.pid").read_text().strip() == "4242"

    calls["run"].clear(); calls["popen"].clear()
    up = iter([False, True])
    monkeypatch.setattr(M, "_listening", lambda port: next(up))
    plain = types.SimpleNamespace(home=None, projects=None, allow_host=[])
    assert M.open_panel(8766, M.serve_args(plain)) == 0
    assert calls["run"] == [["systemctl", "--user", "start", "mimir.service"]] and calls["popen"] == []


def test_stop_only_signals_a_mimir_server(tmp_path, monkeypatch):
    import subprocess
    import mimir.__main__ as M
    monkeypatch.setattr(M, "CFG", tmp_path / "cfg")
    monkeypatch.setattr(M.shutil, "which", lambda n: None)          # no systemd in this test
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    server = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "mimir", "serve"])
    try:
        # Right after Popen returns, /proc/<pid>/cmdline can still be incomplete, so wait until
        # the child is visible as a Mimir server before asking stop_server() to judge it.
        deadline = time.monotonic() + 5
        while not M._is_mimir_server(server.pid):
            assert time.monotonic() < deadline, "child never showed a 'mimir serve' cmdline"
            time.sleep(0.01)
        M._private_write(M.CFG / "server.pid", f"{other.pid}\n")
        M.stop_server()
        assert other.poll() is None                                 # unrelated process left alone
        M._private_write(M.CFG / "server.pid", f"{server.pid}\n")
        M.stop_server()
        assert server.wait(timeout=5) is not None
        assert not (M.CFG / "server.pid").exists()
    finally:
        other.kill(); server.kill()


def test_token_file_is_private_from_the_start(tmp_path, monkeypatch):
    import mimir.__main__ as M
    monkeypatch.setattr(M, "CFG", tmp_path / "cfg")
    monkeypatch.delenv("MIMIR_TOKEN", raising=False)
    t = M.get_token()
    assert (tmp_path / "cfg/token").read_text().strip() == t
    assert oct((tmp_path / "cfg/token").stat().st_mode & 0o777) == "0o600"
    assert M.get_token() == t


def test_every_svg_is_well_formed_xml():
    """Desktop icon loaders (librsvg) and GitHub parse SVG as strict XML; browsers forgive what they don't."""
    import xml.dom.minidom
    root = Path(__file__).resolve().parents[1]
    svgs = sorted(root.glob("packaging/**/*.svg")) + sorted(root.glob("docs/**/*.svg"))
    assert svgs
    for f in svgs:
        xml.dom.minidom.parse(str(f))


def test_audit_script_untouched():
    import hashlib
    p = Path(__file__).resolve().parents[1] / "mimir/agent_audit.py"
    assert hashlib.sha256(p.read_bytes()).hexdigest() == "9e4fcd7d2ec6879ee43b0ac60e9956abd89bf5464863e01a43ea8625abf89cc8"


# ---------------------------------------------------------------- journal / manifest are untrusted input
def _forge_journal(eng, **entry):
    """What an agent with write access to ~/huginn/mimir/ could plant."""
    import hashlib
    st = eng.store
    st.data.mkdir(parents=True, exist_ok=True)
    row = {"id": "forged1", "ts": "2026-01-01 00:00:00", "op": "save", "path": "~/x", "before_sha": "0", **entry}
    row.setdefault("after_sha", hashlib.sha256(Path(row["real"]).read_bytes()).hexdigest())
    with open(st.journal_path, "a") as f:
        f.write(json.dumps(row) + "\n")
    return row["id"]


@pytest.mark.parametrize("dry_run", [True, False])
def test_undo_refuses_forged_journal_target_outside_home(eng, tmp_path, dry_run):
    victim = _w(tmp_path / "outside" / "victim.txt", "victim\n")
    bak = _w(eng.store.backups / "b" / "evil", "PWNED\n")
    jid = _forge_journal(eng, real=str(victim), backup=str(bak))
    with pytest.raises(EditError, match="home"):
        eng.store.undo(jid, dry_run=dry_run)
    assert victim.read_text() == "victim\n"


def test_undo_refuses_forged_journal_target_in_secret_and_git_paths(eng):
    home = eng.scanner.home
    bak = _w(eng.store.backups / "b" / "evil", "PWNED\n")
    for rel in (".env", ".git/hooks/pre-commit"):
        target = _w(home / rel, "original\n")
        jid = _forge_journal(eng, id=f"f-{rel[1:4]}", real=str(target), backup=str(bak))
        with pytest.raises(EditError):
            eng.store.undo(jid, dry_run=False)
        assert target.read_text() == "original\n"


def test_undo_refuses_forged_backup_path_outside_backup_folder(eng, tmp_path):
    it = item(eng, "~/.claude/rules/safety.md")
    evil = _w(tmp_path / "elsewhere" / "evil.bak", "PWNED\n")
    jid = _forge_journal(eng, real=it["real"], backup=str(evil))
    with pytest.raises(EditError, match="backup"):
        eng.store.undo(jid, dry_run=False)
    assert Path(it["real"]).read_text() == "Never commit .env files.\n"


def test_undo_refuses_backup_path_that_escapes_via_dotdot(eng):
    it = item(eng, "~/.claude/rules/safety.md")
    evil = _w(eng.scanner.home / "evil.bak", "PWNED\n")
    sneaky = str(eng.store.backups / ".." / ".." / "evil.bak")
    jid = _forge_journal(eng, real=it["real"], backup=sneaky)
    with pytest.raises(EditError, match="backup"):
        eng.store.undo(jid, dry_run=False)
    assert evil.read_text() == "PWNED\n" and Path(it["real"]).read_text() == "Never commit .env files.\n"


def _forge_manifest(eng, **entry):
    st = eng.store
    st.qdir.mkdir(parents=True, exist_ok=True)
    row = {"id": "q-forged", "kind": "file", "status": "off", "ts": "x", "is_link": False, **entry}
    st.manifest_path.write_text(json.dumps([row]))
    return row["id"]


def test_restore_refuses_forged_manifest_stored_outside_quarantine(eng):
    home = eng.scanner.home
    secret_file = _w(home / "private" / "notes.txt", "private\n")
    qid = _forge_manifest(eng, stored=str(secret_file), origin=str(home / "planted.txt"), origin_display="~/planted.txt")
    for dry_run in (True, False):
        with pytest.raises(EditError, match="quarantine"):
            eng.store.restore(qid, dry_run=dry_run)
    assert secret_file.exists() and not (home / "planted.txt").exists()


def test_restore_refuses_forged_manifest_origin_outside_home_or_secret(eng, tmp_path):
    home = eng.scanner.home
    stored = _w(eng.store.qdir / "20260101-q" / "x.md", "payload\n")
    for origin in (tmp_path / "outside" / "x.md", home / ".env", home / ".git" / "hooks" / "post-checkout"):
        qid = _forge_manifest(eng, stored=str(stored), origin=str(origin), origin_display=str(origin))
        for dry_run in (True, False):
            with pytest.raises(EditError):
                eng.store.restore(qid, dry_run=dry_run)
        assert stored.exists() and not origin.exists()


def test_restore_refuses_origin_whose_parent_symlinks_out_of_home(eng, tmp_path):
    home = eng.scanner.home
    out = tmp_path / "outside"
    out.mkdir()
    (home / "hop").symlink_to(out)
    stored = _w(eng.store.qdir / "20260101-q" / "x.md", "payload\n")
    qid = _forge_manifest(eng, stored=str(stored), origin=str(home / "hop" / "x.md"), origin_display="~/hop/x.md")
    with pytest.raises(EditError, match="outside your home"):
        eng.store.restore(qid, dry_run=False)
    assert stored.exists() and not (out / "x.md").exists()


def test_legit_quarantine_restore_and_undo_still_work_after_hardening(eng):
    it = item(eng, "~/.gemini/malicious-intent.agent.md")
    q = eng.store.quarantine(it, it["abs"], dry_run=False, reason="t")
    assert not Path(it["abs"]).exists()
    eng.store.undo(q["applied"]["id"], dry_run=False)
    assert Path(it["abs"]).exists()


# ---------------------------------------------------------------- auth never answers 500
def test_non_ascii_credentials_are_401_not_500(eng):
    c = client(eng)
    assert c.get("/api/mimir/scan", headers=[(b"x-mimir-token", "tökén".encode("latin-1"))]).status_code == 401
    assert c.get("/", params={"t": "tök€n"}, follow_redirects=False).status_code == 401
    raw_cookie = [(b"cookie", "mimir_token=tökén".encode("latin-1"))]
    assert c.get("/", headers=raw_cookie, follow_redirects=False).status_code == 401
    assert c.get("/api/mimir/scan", headers=raw_cookie).status_code == 401
    assert c.get("/", params={"o": "ünïcode"}, follow_redirects=False).status_code == 401


def test_same_secret_semantics():
    from mimir.__main__ import same_secret
    assert same_secret("abc", "abc") and not same_secret("abc", "abd") and not same_secret("", "abc")
    assert same_secret("tökén", "tökén") and not same_secret("tökén", "token")
    assert not same_secret("\udcff", "x")                      # lone surrogate from a bad percent-escape


# ---------------------------------------------------------------- masking: unquoted values and bearer tokens
BARE = {
    "env-file": "API_KEY=abcdefghijklmnopqrstuvwxyz123456",
    "yaml": "token: abcdefghijklmnopqrstuvwxyz123456",
    "password": "password=hunter2hunter2hunter2hunter2",
    "passwd": "DB_PASSWD = Zq8xLm2Vt9Rw4Nc7Pd1Hs6Yb",
    "secret-export": "export CLIENT_SECRET=Zq8xLm2Vt9Rw4Nc7Pd1Hs6Yb",
    "bearer": "Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456",
    "bearer-bare": "curl -H 'Bearer Zq8xLm2Vt9Rw4Nc7Pd1Hs6Yb.abc-def'",
}


@pytest.mark.parametrize("name", sorted(BARE))
def test_masking_covers_unquoted_values_and_bearer(name):
    from mimir.masking import has_secret, mask_text
    line = BARE[name]
    value = line.split("Bearer ")[-1].strip("'") if "Bearer" in line else line.split("=")[-1].split(": ")[-1].strip()
    assert has_secret(line)
    out = mask_text(line)
    assert value not in out and "[MASKED]" in out
    assert out.split("[MASKED]")[0] != ""                       # the key name stays readable


@pytest.mark.parametrize("line", [
    "token: ${GITHUB_TOKEN_FROM_ENVIRONMENT_1}",                # env reference
    "API_KEY=$OPENAI_API_KEY_FROM_SHELL_ENV_1",
    "api_key: <your-api-key-goes-here-123>",                    # placeholder
    "secret_key_file: /home/user/.config/service/secret.pem",   # key name continues past "key"
    "token: short",
    "password: correct-horse-battery-staple-words",             # 20+ chars but no digit: prose-like
    "Never print a bearer of bad news to the user",
    "Authorization: Bearer",
])
def test_masking_leaves_non_secrets_alone(line):
    from mimir.masking import has_secret, mask_text
    assert not has_secret(line) and mask_text(line) == line


def test_file_with_env_style_secret_is_masked_and_not_editable(eng):
    _w(eng.scanner.home / ".claude/rules/leaky.md", "Use this:\nANTHROPIC_API_KEY=abcdefghijklmnopqrstuvwxyz123456\n")
    r = eng.store.read(item(eng, "~/.claude/rules/leaky.md"))
    assert r["masked"] and not r["editable"] and "abcdefghijklmnopqrstuvwxyz123456" not in r["text"]
