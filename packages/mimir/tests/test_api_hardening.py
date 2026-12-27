"""Tests for salvaged Mímir API hardening: rate limiting, body size cap, quarantine purge, /scan pagination."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from mimir.__main__ import build_app
from mimir.api import Engine


def _make_home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    (home / ".claude" / "skills" / "alpha").mkdir(parents=True)
    (home / ".claude" / "skills" / "alpha" / "SKILL.md").write_text("# Alpha\n", encoding="utf-8")
    (home / ".claude" / "skills" / "beta").mkdir(parents=True)
    (home / ".claude" / "skills" / "beta" / "SKILL.md").write_text("# Beta\n", encoding="utf-8")
    return home


def _make_client(
    tmp_path: Path,
    *,
    rate_limit_requests: int = 120,
    rate_limit_window: float = 60.0,
    max_body_bytes: int = 2 * 1024 * 1024,
) -> tuple[TestClient, Engine, Path, dict[str, str]]:
    home = _make_home(tmp_path)
    eng = Engine(home=home, projects=[], data_dir=tmp_path / "data", quarantine_dir=tmp_path / "q")
    token = "test-secret-token"
    app = build_app(
        eng,
        token,
        set(),
        rate_limit_requests=rate_limit_requests,
        rate_limit_window=rate_limit_window,
        max_body_bytes=max_body_bytes,
    )
    client = TestClient(app, base_url="http://127.0.0.1:8766")
    headers = {"X-Mimir-Token": token}
    return client, eng, home, headers


def test_rate_limit_middleware_blocks_after_threshold(tmp_path: Path) -> None:
    client, _eng, _home, headers = _make_client(tmp_path, rate_limit_requests=3, rate_limit_window=60.0)
    for _ in range(3):
        assert client.get("/api/mimir/scan", headers=headers).status_code == 200
    r = client.get("/api/mimir/scan", headers=headers)
    assert r.status_code == 429
    assert "Rate limit exceeded" in r.text


def test_body_size_limit_rejects_content_length_and_chunked(tmp_path: Path) -> None:
    client, _eng, _home, headers = _make_client(tmp_path, max_body_bytes=64)

    # 1. Explicit Content-Length rejected immediately with 413
    big = json.dumps({"dry_run": True, "pad": "x" * 200})
    r1 = client.post("/api/mimir/quarantine/clear", headers=headers, content=big)
    assert r1.status_code == 413

    # 2. Chunked stream without Content-Length also rejected with 413
    def chunks():
        yield b'{"dry_run": true, "pad": "'
        yield b"y" * 100
        yield b'"}'

    r2 = client.post(
        "/api/mimir/quarantine/clear",
        headers={**headers, "Content-Type": "application/json"},
        content=chunks(),
    )
    assert r2.status_code == 413

    # 3. Small body passes
    r3 = client.post("/api/mimir/quarantine/clear", headers=headers, json={"dry_run": True})
    assert r3.status_code == 200


def test_scan_query_and_pagination(tmp_path: Path) -> None:
    client, _eng, _home, headers = _make_client(tmp_path)

    full = client.get("/api/mimir/scan", headers=headers).json()
    assert full["total"] == len(full["items"])
    assert full["total"] >= 2
    assert full["limit"] is None
    assert full["offset"] == 0

    filtered = client.get("/api/mimir/scan?q=alpha", headers=headers).json()
    assert filtered["query"] == "alpha"
    assert filtered["total"] >= 1
    assert all("alpha" in i["path"].lower() for i in filtered["items"])

    page = client.get("/api/mimir/scan?limit=1&offset=1", headers=headers).json()
    assert page["limit"] == 1
    assert page["offset"] == 1
    assert len(page["items"]) == 1
    assert page["total"] == full["total"]


def test_quarantine_clear_purges_safely_and_blocks_outside_qdir(tmp_path: Path) -> None:
    client, eng, home, headers = _make_client(tmp_path)
    scan = eng.scan(refresh=True)
    alpha = next(i for i in scan["items"] if "alpha" in i["path"])
    eng.store.quarantine(alpha, alpha["abs"], dry_run=False, reason="test")

    # Inject a tampered manifest entry pointing outside qdir AND a restored entry
    outside_victim = tmp_path / "do_not_delete.txt"
    outside_victim.write_text("precious", encoding="utf-8")
    manifest = eng.store.manifest()
    manifest.append(
        {
            "id": "tampered1",
            "kind": "file",
            "status": "off",
            "stored": str(outside_victim),
            "origin": str(outside_victim),
            "origin_display": str(outside_victim),
        }
    )
    manifest.append(
        {
            "id": "restored1",
            "kind": "file",
            "status": "restored",
            "stored": str(eng.store.qdir / "old"),
            "origin": str(home / "old"),
            "origin_display": "~/old",
        }
    )
    eng.store._save_manifest(manifest)

    # Dry-run previews safe deletion and flags tampered entry without deleting anything
    dry = client.post("/api/mimir/quarantine/clear", headers=headers, json={"dry_run": True}).json()
    assert dry["count"] == 1
    assert len(dry["errors"]) == 1
    assert outside_victim.exists()

    # Live call without X-Mimir-Write header is forbidden
    r_forbid = client.post("/api/mimir/quarantine/clear", headers=headers, json={"dry_run": False})
    assert r_forbid.status_code == 403

    # Live call with X-Mimir-Write purges confined item, leaves victim untouched, keeps restored entry
    r_live = client.post(
        "/api/mimir/quarantine/clear",
        headers={**headers, "X-Mimir-Write": "1"},
        json={"dry_run": False},
    )
    assert r_live.status_code == 200
    body = r_live.json()
    assert body["removed"] == 1
    assert outside_victim.exists(), "tampered manifest path outside qdir must never be deleted"

    post_manifest = {x["id"]: x for x in eng.store.manifest()}
    assert post_manifest["restored1"]["status"] == "restored"
    assert post_manifest["tampered1"]["status"] == "off"
    purged = [x for x in post_manifest.values() if x["status"] == "purged"]
    assert len(purged) == 1
