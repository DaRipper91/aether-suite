"""Tests for PeerProvider: cross-device fleet matrix, snapshot ingestion, and fetch planning."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from agentdeck.providers.peer import (
    PeerProvider,
    build_matrix,
    find_ai_where_bin,
    find_armory_dir,
    find_inventory_dir,
    load_inventory_snapshots,
)


@pytest.fixture
def mock_armory(tmp_path: Path) -> Path:
    """Create a mock ai-armory directory structure with sample inventory and bin."""
    armory = tmp_path / "ai-armory"
    inv_dir = armory / "inventory"
    bin_dir = armory / "bin"
    inv_dir.mkdir(parents=True)
    bin_dir.mkdir(parents=True)

    # Create dummy ai-where script
    ai_where = bin_dir / "ai-where"
    ai_where.write_text("#!/bin/sh\necho 'FETCH PLAN · '$*")
    ai_where.chmod(0o755)

    # Host 1: asahi (local)
    asahi_data = {
        "schema": 1,
        "host": "asahi",
        "generated": "2026-10-20T16:00:00",
        "sensitive_count": 0,
        "items": [
            {
                "kind": "skill",
                "name": "pdf-extractor",
                "tool": "claude",
                "path": ".claude/skills/pdf-extractor",
                "sha": "aaaa1111",
                "library": "same",
                "desc": "Extract PDF text",
            },
            {
                "kind": "agent",
                "name": "code-reviewer",
                "tool": "claude",
                "path": ".claude/agents/code-reviewer.md",
                "sha": "bbbb2222",
                "library": "differs",
                "desc": "Review pull requests",
            },
        ],
        "mcp": [
            {"name": "filesystem", "command": "npx", "tool": "claude", "transport": "stdio"}
        ],
    }
    (inv_dir / "asahi.json").write_text(json.dumps(asahi_data))

    # Host 2: desktop (remote)
    hp_data = {
        "schema": 1,
        "host": "desktop",
        "generated": "2026-10-21T15:00:00",
        "sensitive_count": 0,
        "items": [
            {
                "kind": "skill",
                "name": "pdf-extractor",
                "tool": "opencode",
                "path": ".config/opencode/skills/pdf-extractor",
                "sha": "aaaa1111",  # Matches asahi
                "library": "same",
                "desc": "Extract PDF text",
            },
            {
                "kind": "agent",
                "name": "code-reviewer",
                "tool": "opencode",
                "path": ".config/opencode/agents/code-reviewer.md",
                "sha": "cccc3333",  # Divergent sha
                "library": "same",
                "desc": "Review pull requests",
            },
            {
                "kind": "skill",
                "name": "remote-only-skill",
                "tool": "claude",
                "path": ".claude/skills/remote-only-skill",
                "sha": "dddd4444",
                "library": "device-only",
                "desc": "Only on hp",
            },
        ],
        "mcp": [],
    }
    (inv_dir / "desktop.json").write_text(json.dumps(hp_data))

    return armory


def test_path_resolution(mock_armory: Path, monkeypatch):
    monkeypatch.setenv("AI_ARMORY_PATH", str(mock_armory))
    armory = find_armory_dir()
    assert armory == mock_armory
    inv = find_inventory_dir(armory)
    assert inv == mock_armory / "inventory"
    bin_file = find_ai_where_bin(armory)
    assert bin_file == mock_armory / "bin" / "ai-where"


def test_load_inventory_snapshots(mock_armory: Path):
    inv_dir = mock_armory / "inventory"
    hosts, warns = load_inventory_snapshots(inv_dir)
    assert not warns
    assert set(hosts.keys()) == {"asahi", "desktop"}
    assert len(hosts["asahi"]["items"]) == 2
    assert len(hosts["desktop"]["items"]) == 3

    # Malformed file test
    bad = inv_dir / "broken.json"
    bad.write_text("invalid json{{")
    hosts, warns = load_inventory_snapshots(inv_dir)
    assert len(warns) == 1
    assert "broken.json" in warns[0]
    bad.unlink()


def test_build_matrix_parity_and_divergence(mock_armory: Path):
    inv_dir = mock_armory / "inventory"
    hosts, _ = load_inventory_snapshots(inv_dir)
    rows = build_matrix(hosts, local_host="asahi", ordered_hosts=["asahi", "desktop"])

    by_name = {r.name: r for r in rows}
    assert "pdf-extractor" in by_name
    assert "code-reviewer" in by_name
    assert "remote-only-skill" in by_name
    assert "filesystem" in by_name

    # 1. Matching sha item
    pdf = by_name["pdf-extractor"]
    assert pdf.kind == "skill"
    assert not pdf.is_differing
    assert not pdf.missing_on_local
    assert pdf.status_by_host["asahi"] == "✓ claude"
    assert pdf.status_by_host["desktop"] == "✓ opencode"
    assert pdf.library == "same"

    # 2. Divergent sha item
    reviewer = by_name["code-reviewer"]
    assert reviewer.kind == "agent"
    assert reviewer.is_differing
    assert reviewer.status_by_host["asahi"] == "✓ claude"
    assert reviewer.status_by_host["desktop"] == "≠ opencode"

    # 3. Missing on local item
    remote = by_name["remote-only-skill"]
    assert remote.kind == "skill"
    assert remote.missing_on_local
    assert remote.status_by_host["asahi"] == "✗"
    assert remote.status_by_host["desktop"] == "✓ claude"
    assert remote.library == "device-only"

    # 4. MCP item
    fs = by_name["filesystem"]
    assert fs.kind == "mcp"
    assert fs.status_by_host["asahi"] == "✓ claude"
    assert fs.status_by_host["desktop"] == "✗"


def test_peer_provider_filtering(mock_armory: Path):
    provider = PeerProvider(armory_dir=mock_armory, local_host="asahi")
    assert provider.host_names() == ["asahi", "desktop"]

    # All items
    all_rows = provider.matrix()
    assert len(all_rows) == 4

    # Filter by kind
    skills = provider.matrix(kind="skill")
    assert {s.name for s in skills} == {"pdf-extractor", "remote-only-skill"}

    # Filter by query text
    query_hit = provider.matrix(query="extractor")
    assert [q.name for q in query_hit] == ["pdf-extractor"]

    # Filter by diff
    diff_rows = provider.matrix(only_diff=True)
    assert [d.name for d in diff_rows] == ["code-reviewer"]

    # Filter by missing local
    missing_rows = provider.matrix(missing_local=True)
    assert [m.name for m in missing_rows] == ["remote-only-skill"]

    # Query with filter syntax: kind:skill status:missing
    combo = provider.matrix(query="kind:skill status:missing")
    assert [c.name for c in combo] == ["remote-only-skill"]


def test_peer_provider_metadata(mock_armory: Path):
    provider = PeerProvider(armory_dir=mock_armory, local_host="asahi")
    meta = provider.hosts_metadata()
    assert len(meta) == 2
    asahi_meta = next(m for m in meta if m["host"] == "asahi")
    assert asahi_meta["is_local"] is True
    assert asahi_meta["items_count"] == 2
    assert asahi_meta["mcp_count"] == 1


def test_plan_and_execute_fetch(mock_armory: Path):
    provider = PeerProvider(armory_dir=mock_armory, local_host="asahi")

    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout="FETCH PLAN PREVIEW", stderr="")
        code, out = provider.plan_fetch("remote-only-skill", "skill")
        assert code == 0
        assert "FETCH PLAN PREVIEW" in out
        mock_run.assert_called_once()
        args = mock_run.call_args[0][0]
        assert "--dry-run" in args
        assert "remote-only-skill" in args

    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout="FETCH SUCCESSFUL", stderr="")
        code, out = provider.execute_fetch("remote-only-skill", "skill", force=True)
        assert code == 0
        assert "FETCH SUCCESSFUL" in out
        args = mock_run.call_args[0][0]
        assert "--yes" in args
        assert "--force" in args
