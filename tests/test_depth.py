"""Depth defaults an agent can set, and the rule block that tells it to."""
from __future__ import annotations

import io
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from aether import depth, toolcli

DOC = Path(__file__).resolve().parents[1] / "docs" / "agent-depth-rule.md"


def test_environment_sets_the_defaults_and_bad_values_are_refused(monkeypatch) -> None:
    monkeypatch.delenv("AETHER_SCAN", raising=False)
    monkeypatch.delenv("AETHER_READ", raising=False)
    assert depth.default_scan() is None and depth.default_read() is None
    monkeypatch.setenv("AETHER_SCAN", "Deep")
    monkeypatch.setenv("AETHER_READ", "ends")
    assert depth.default_scan() == "deep" and depth.default_read() == "ends"
    monkeypatch.setenv("AETHER_SCAN", "thorough")
    with pytest.raises(SystemExit, match="AETHER_SCAN"):
        depth.default_scan()


def test_tools_take_their_default_from_the_environment_and_a_flag_wins(monkeypatch, tmp_path) -> None:
    import argparse
    monkeypatch.setenv("AETHER_SCAN", "detailed")
    monkeypatch.setenv("AETHER_READ", "half")
    p = argparse.ArgumentParser()
    toolcli._add_scan(p, "sort")
    toolcli._add_read(p)
    assert (p.parse_args([]).scan, p.parse_args([]).read) == ("detailed", "half")
    assert (p.parse_args(["--scan", "deep", "--read", "glance"]).scan,
            p.parse_args(["--scan", "deep", "--read", "glance"]).read) == ("deep", "glance")
    monkeypatch.delenv("AETHER_SCAN")
    monkeypatch.delenv("AETHER_READ")
    q = argparse.ArgumentParser()
    toolcli._add_scan(q, "sort")
    toolcli._add_read(q)
    assert (q.parse_args([]).scan, q.parse_args([]).read) == ("normal", "standard")


def test_environment_read_depth_applies_to_a_real_tool_run(monkeypatch, tmp_path) -> None:
    f = tmp_path / "n.md"
    f.write_text("# Title\n\n" + "word " * 5000, encoding="utf-8")
    out = io.StringIO()
    monkeypatch.setenv("AETHER_READ", "glance")
    with redirect_stdout(out):
        toolcli.run(["sort", str(f)])
    assert "read      glance: 4,096 of" in out.getvalue()


def test_the_rule_block_names_every_level_and_matches_the_shipped_doc() -> None:
    from aether.readdepth import READ_DEPTHS
    from aether.refs.common import SCAN_LEVELS
    for name in (*SCAN_LEVELS, *READ_DEPTHS, *depth.PROFILE_NAMES):
        assert name in depth.RULE_BLOCK, name
    assert "AETHER_DEPTH" in depth.RULE_BLOCK and "never opened" in depth.RULE_BLOCK
    assert depth.RULE_BLOCK in DOC.read_text(encoding="utf-8")
    out = io.StringIO()
    with redirect_stdout(out):
        assert toolcli.run(["depth", "--prompt"]) == 0
    assert out.getvalue() == depth.RULE_BLOCK


def test_every_profile_is_a_valid_pairing_and_they_get_deeper() -> None:
    from aether.readdepth import READ_DEPTHS
    from aether.refs.common import SCAN_LEVELS
    scans = [depth.PROFILES[n][0] for n in depth.PROFILE_NAMES]
    reads = [depth.PROFILES[n][1] for n in depth.PROFILE_NAMES]
    assert all(s in SCAN_LEVELS for s in scans) and all(r in READ_DEPTHS for r in reads)
    assert [SCAN_LEVELS.index(s) for s in scans] == sorted(SCAN_LEVELS.index(s) for s in scans)
    assert [READ_DEPTHS.index(r) for r in reads] == sorted(READ_DEPTHS.index(r) for r in reads)


def test_precedence_flags_then_depth_flag_then_scan_read_env_then_depth_env(monkeypatch) -> None:
    for var in ("AETHER_SCAN", "AETHER_READ", "AETHER_DEPTH"):
        monkeypatch.delenv(var, raising=False)
    depth.set_flag_profile(None)
    assert (depth.default_scan(), depth.default_read()) == (None, None)
    monkeypatch.setenv("AETHER_DEPTH", "thorough")
    assert (depth.default_scan(), depth.default_read()) == ("detailed", "ends")
    monkeypatch.setenv("AETHER_READ", "glance")                 # a single-setting variable beats the profile variable
    assert (depth.default_scan(), depth.default_read()) == ("detailed", "glance")
    depth.set_flag_profile("exhaustive")                         # the --depth flag beats every variable
    try:
        assert (depth.default_scan(), depth.default_read()) == ("deep", "full")
    finally:
        depth.set_flag_profile(None)
    monkeypatch.setenv("AETHER_DEPTH", "everything")
    with pytest.raises(SystemExit, match="AETHER_DEPTH"):
        depth.default_scan()


def test_depth_flag_reaches_a_real_tool_and_a_scan_or_read_flag_still_wins(monkeypatch, tmp_path) -> None:
    for var in ("AETHER_SCAN", "AETHER_READ", "AETHER_DEPTH"):
        monkeypatch.delenv(var, raising=False)
    f = tmp_path / "n.md"
    f.write_text("# Title\n\n" + "word " * 5000, encoding="utf-8")

    def run(*args: str) -> str:
        out = io.StringIO()
        with redirect_stdout(out):
            toolcli.run(["sort", str(f), *args])
        return out.getvalue()

    assert "read      glance: 4,096 of" in run("--depth", "quick")
    assert "read      glance: 4,096 of" in run("--depth=quick")
    assert "read      standard:" in run("--depth", "quick", "--read", "standard")
    assert "read      standard:" in run()
    with pytest.raises(SystemExit):
        run("--depth", "everything")
