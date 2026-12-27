import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fakehome  # noqa: E402
from mimir.__main__ import build_app  # noqa: E402
from mimir.api import Engine  # noqa: E402
from mimir.skills_catalog import find_vault_path, parse_skill_meta  # noqa: E402


@pytest.fixture()
def fake_vault(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir(parents=True)

    # Setup topic sets
    topic_skills = vault / "catalog" / "test-topic" / "skills" / "sample-skill"
    topic_skills.mkdir(parents=True)
    (topic_skills / "SKILL.md").write_text(
        "---\nname: sample-skill\ndescription: Test skill for catalog validation\n---\n# Sample\n"
    )

    # Setup rip family
    rip_skill = vault / "rip-it-apart-family" / "core" / "skills" / "rip-tester"
    rip_skill.mkdir(parents=True)
    (rip_skill / "SKILL.md").write_text(
        "---\nname: rip-tester\ndescription: Diagnostic rip lens\n---\n# Lens\n"
    )

    return vault


@pytest.fixture()
def eng_with_vault(tmp_path, fake_vault):
    home = fakehome.build(tmp_path / "home")
    return Engine(home=home, vault_path=fake_vault)


def test_parse_skill_meta(tmp_path):
    sdir = tmp_path / "my-skill"
    sdir.mkdir()
    (sdir / "SKILL.md").write_text(
        '---\nname: "awesome-skill"\ndescription: "Does amazing things"\n---\n# Readme\n'
    )
    meta = parse_skill_meta(sdir)
    assert meta["name"] == "awesome-skill"
    assert meta["dir_name"] == "my-skill"
    assert meta["description"] == "Does amazing things"


def test_find_vault_path(tmp_path, fake_vault):
    # Explicit custom path
    assert find_vault_path(fake_vault) == fake_vault.resolve()

    # Environment variable override
    old_env = os.environ.get("MIMIR_SKILLS_VAULT")
    try:
        os.environ["MIMIR_SKILLS_VAULT"] = str(fake_vault)
        assert find_vault_path() == fake_vault.resolve()
    finally:
        if old_env is not None:
            os.environ["MIMIR_SKILLS_VAULT"] = old_env
        else:
            os.environ.pop("MIMIR_SKILLS_VAULT", None)


def test_find_vault_path_prefers_aether_agentic_without_hardcoded_fallback(tmp_path, monkeypatch):
    monkeypatch.delenv("MIMIR_SKILLS_VAULT", raising=False)
    empty_home = tmp_path / "empty_home"
    empty_home.mkdir()
    # Must NOT leak hardcoded /home/you/Projects/AI_Agentic when home has no vault
    assert find_vault_path(home=empty_home) is None

    # Resolves canonical Aether/agentic when standalone AI_Agentic is absent
    aether_vault = empty_home / "Projects" / "Aether" / "agentic"
    (aether_vault / "catalog").mkdir(parents=True)
    assert find_vault_path(home=empty_home) == aether_vault.resolve()

    # Prefers canonical Aether/agentic even if legacy AI_Agentic also exists
    legacy_vault = empty_home / "Projects" / "AI_Agentic"
    (legacy_vault / "catalog").mkdir(parents=True)
    assert find_vault_path(home=empty_home) == aether_vault.resolve()


def test_catalog_manager_discovery(eng_with_vault, fake_vault):
    mgr = eng_with_vault.catalog
    assert mgr.vault_path == fake_vault.resolve()

    sets = mgr.get_sets()
    assert "test-topic" in sets
    assert len(sets["test-topic"]["skills"]) == 1
    assert sets["test-topic"]["skills"][0]["name"] == "sample-skill"

    rip = mgr.get_rip_skills()
    assert "rip-tester" in rip

    st = mgr.status()
    assert st["vault"] == str(fake_vault.resolve())
    assert st["total_sets"] == 1
    assert st["total_catalog_skills"] == 1
    assert st["total_rip_skills"] == 1
    assert "test-topic" in st["sets"]


def test_enable_disable_set_dry_run_and_apply(eng_with_vault):
    mgr = eng_with_vault.catalog
    topic = "test-topic"

    # Preview enable
    prev = mgr.preview_enable_set(topic, target_names=["agy", "codex"])
    assert prev["changed"] is True
    assert len(prev["to_create"]) == 2
    assert "+++" in prev["diff"]

    # Verify no symlinks exist yet on disk
    targets = mgr.targets()
    assert not (targets["agy"] / "sample-skill").exists()
    assert not (targets["codex"] / "sample-skill").exists()

    # Apply enable
    res = mgr.apply_enable_set(topic, target_names=["agy", "codex"], store=eng_with_vault.store)
    assert res["created"] == 2
    assert (targets["agy"] / "sample-skill").is_symlink()
    assert (targets["codex"] / "sample-skill").is_symlink()

    # Status should reflect active targets
    st = mgr.status()
    assert "agy" in st["sets"][topic]["active_targets"]
    assert "codex" in st["sets"][topic]["active_targets"]

    # Preview disable
    prev_dis = mgr.preview_disable_set(topic, target_names=["agy", "codex"])
    assert prev_dis["changed"] is True
    assert len(prev_dis["to_remove"]) == 2
    assert "---" in prev_dis["diff"]

    # Apply disable
    res_dis = mgr.apply_disable_set(topic, target_names=["agy", "codex"], store=eng_with_vault.store)
    assert res_dis["removed"] == 2
    assert not (targets["agy"] / "sample-skill").exists()
    assert not (targets["codex"] / "sample-skill").exists()


def test_safety_cannot_disable_external_symlinks(eng_with_vault, tmp_path):
    mgr = eng_with_vault.catalog
    targets = mgr.targets()

    # Create an external skill directory outside the catalog
    external_skill = tmp_path / "external-curated-skill"
    external_skill.mkdir()
    (external_skill / "SKILL.md").write_text("---\nname: external-skill\n---\n")

    # Symlink into agy
    agy_dest = targets["agy"] / "external-skill"
    agy_dest.parent.mkdir(parents=True, exist_ok=True)
    agy_dest.symlink_to(external_skill)

    # Attempting to disable a topic should NEVER remove external symlinks
    plan = mgr.preview_disable_set("test-topic", target_names=["agy"])
    assert all(r["name"] != "external-skill" for r in plan["to_remove"])
    assert agy_dest.is_symlink()


def test_api_catalog_endpoints(eng_with_vault):
    token = "test-token"
    app = build_app(eng_with_vault, token, set())
    client = TestClient(app, base_url="http://127.0.0.1", cookies={"mimir_token": token})

    # Status endpoint
    r = client.get("/api/mimir/catalog/status")
    assert r.status_code == 200
    data = r.json()
    assert data["total_sets"] == 1
    assert "test-topic" in data["sets"]

    # Sets endpoint
    r = client.get("/api/mimir/catalog/sets")
    assert r.status_code == 200
    sets = r.json()
    assert "test-topic" in sets

    # Single set detail
    r = client.get("/api/mimir/catalog/set/test-topic")
    assert r.status_code == 200
    assert r.json()["name"] == "test-topic"

    # Single set 404
    r = client.get("/api/mimir/catalog/set/nonexistent")
    assert r.status_code == 404

    # Dry-run enable preview
    r = client.post("/api/mimir/catalog/set/test-topic/enable", json={"dry_run": True})
    assert r.status_code == 200
    assert r.json()["changed"] is True

    # Real write without X-Mimir-Write header must fail 403 Forbidden
    r = client.post("/api/mimir/catalog/set/test-topic/enable", json={"dry_run": False})
    assert r.status_code == 403

    # Real write with X-Mimir-Write header must succeed
    r = client.post(
        "/api/mimir/catalog/set/test-topic/enable",
        json={"dry_run": False},
        headers={"X-Mimir-Write": "1"},
    )
    assert r.status_code == 200
    assert r.json()["created"] > 0
