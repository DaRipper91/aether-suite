"""Registry, agent-file finder and leftovers finder, on a fake home folder with injected probes."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from aether.agentcfg.finder import _peek, find_agent_files
from aether.agentcfg.leftovers import find_leftovers
from aether.agentcfg.registry import Probe, installed_evidence, load_tools
from aether.refs.index import RefIndex


def w(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def probe(*installed: str) -> Probe:
    return Probe(which=lambda name: f"/usr/bin/{name}" if name in installed else None, rpm=lambda _p: False)


def test_registry_loads_every_tool_with_unique_ids() -> None:
    tools = load_tools(home=Path("/h"))
    ids = [t.id for t in tools]
    assert len(ids) == len(set(ids)) and {"claude-code", "codex", "gemini-cli", "antigravity", "opencode"} <= set(ids)
    for t in tools:
        assert t.binaries, t.id
        assert all(str(p).startswith("/h/") for p in t.paths), t.id          # ~/ expanded against the given home
        if t.verified_on:
            assert t.source.startswith("http"), f"{t.id} is marked verified but names no source"
        for d in t.dictated:   # a location the tool dictates has to be inside the tool's own folders
            assert any(d == q or q in d.parents for q in t.paths), f"{t.id}: {d} is outside its paths"


def test_unverified_tools_say_so() -> None:
    by = {t.id: t for t in load_tools()}
    assert by["codex"].verified and not by["aider"].verified and not by["antigravity"].verified


def test_installed_evidence_uses_binaries_and_packages() -> None:
    codex = next(t for t in load_tools() if t.id == "codex")
    assert installed_evidence(codex, probe("codex")) == ["binary codex at /usr/bin/codex"]
    assert installed_evidence(codex, probe()) == []
    cursor = next(t for t in load_tools() if t.id == "cursor")
    only_rpm = Probe(which=lambda _n: None, rpm=lambda p: p == "cursor")
    assert installed_evidence(cursor, only_rpm) == ["rpm package cursor"]


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    w(h / ".cline" / "data" / "state.json", "{}")                                   # uninstalled, harmless
    w(h / ".aider" / "oauth-keys.env", "ANTHROPIC_API_KEY=sk-abcdefghijklmnopqrstuvwxyz0123")  # login, by name
    w(h / ".aider" / "installs.json", "{}")
    w(h / ".gemini" / "GEMINI.md", "rules")                                          # shared: gemini-cli gone, agy here
    w(h / ".claude" / "CLAUDE.md", "global")                                         # installed tool
    w(h / ".qwen" / "settings.json", "{}")
    return h


def test_leftovers_lists_uninstalled_tools_and_flags_credentials_by_name(home) -> None:
    tools = load_tools(home=home)
    res = find_leftovers(tools, probe("claude", "agy", "qwen"))
    by = {lo.tool: lo for lo in res["leftovers"]}
    assert set(by) == {"Aider", "Cline"}
    assert by["Aider"].holds_credentials and by["Aider"].credential_files[0].endswith("oauth-keys.env")
    assert not by["Cline"].holds_credentials
    assert by["Aider"].size_bytes > 0 and by["Aider"].last_modified > 0
    assert "Claude Code" not in by and "Qwen Code" not in by             # installed: never leftovers


def test_shared_folders_are_never_leftovers(home) -> None:
    tools = load_tools(home=home)
    res = find_leftovers(tools, probe("agy"))                            # gemini-cli missing, antigravity present
    assert str(home / ".gemini") in {p for p, _o in res["shared"]}
    assert all(lo.path != home / ".gemini" for lo in res["leftovers"])
    # and with neither installed it IS a leftover
    res2 = find_leftovers(tools, probe())
    assert any(lo.path == home / ".gemini" for lo in res2["leftovers"])


def test_credential_contents_are_never_in_the_result(home) -> None:
    res = find_leftovers(load_tools(home=home), probe())
    assert "sk-abcdef" not in repr(res)


def test_leftover_still_pointed_at_is_marked(home, tmp_path) -> None:
    os.symlink(home / ".cline" / "data", home / "cline-data-link")
    idx = RefIndex(tmp_path / "i.sqlite3", home)
    idx.build(use_rg=False)
    res = find_leftovers(load_tools(home=home), probe(), index=idx)
    cline = next(lo for lo in res["leftovers"] if lo.tool == "Cline")
    assert cline.pointers_checked and cline.in_use_by_link
    aider = next(lo for lo in res["leftovers"] if lo.tool == "Aider")
    assert aider.pointers_checked and not aider.in_use_by_link


def test_finder_classifies_scopes_and_collapses_skills(tmp_path) -> None:
    h = tmp_path / "home"
    w(h / ".claude" / "CLAUDE.md")
    w(h / "Projects" / "app" / "AGENTS.md")
    os.symlink("AGENTS.md", h / "Projects" / "app" / "CLAUDE.md")
    w(h / "Projects" / "app" / "pkg" / "AGENTS.md")                                  # nested in the same project
    (h / "Projects" / "app" / ".git").mkdir()
    for n in range(3):
        w(h / ".agents" / "skills" / f"s{n}" / "SKILL.md")
    w(h / ".claude" / "agents" / "reviewer.md")
    w(h / "Projects" / "app" / "node_modules" / "x" / "AGENTS.md")                   # noise: skipped
    w(h / ".codex" / "plugins" / "cache" / "p" / "AGENTS.md")                        # shipped inside a plugin
    w(h / ".gemini" / "extensions" / "git-expert" / "GEMINI.md")                     # shipped inside an extension
    w(h / "AGENTS.md")                                                               # the home's own file
    w(h / "Projects" / "loose" / "AGENTS.md")                                        # a project with no git repo
    res = find_agent_files(h, load_tools(home=h), home=h)
    by = {f.path.replace(str(h), "~"): f for f in res["files"]}
    # an ancestor OUTSIDE the repository does not make a file nested
    assert by["~/Projects/app/AGENTS.md"].scope == "project" and by["~/Projects/loose/AGENTS.md"].scope == "project"
    assert by["~/.claude/CLAUDE.md"].scope == "global" and by["~/.claude/CLAUDE.md"].tool == "claude-code"
    assert by["~/Projects/app/AGENTS.md"].scope == "project"
    assert by["~/Projects/app/pkg/AGENTS.md"].scope == "nested"
    link = by["~/Projects/app/CLAUDE.md"]
    assert link.is_symlink and link.real == str(h / "Projects/app/AGENTS.md")
    assert str(h / "Projects/app/AGENTS.md") in link.also_via or by["~/Projects/app/AGENTS.md"].also_via
    assert by["~/.claude/agents/reviewer.md"].role == "agent"
    assert by["~/.codex/plugins/cache/p/AGENTS.md"].scope == "bundled"
    assert by["~/.gemini/extensions/git-expert/GEMINI.md"].scope == "bundled"
    assert by["~/.claude/CLAUDE.md"].scope == "global"                               # your own file stays global
    assert not any("node_modules" in p for p in by)
    assert [(s.count, s.root.replace(str(h), "~")) for s in res["skill_families"]] == [(3, "~/.agents/skills")]
    assert not any(f.role == "skill" for f in res["files"])
    assert len(find_agent_files(h, load_tools(home=h), collapse_skills=False, home=h)["files"]) == len(res["files"]) + 3


def test_agents_levels_prune_read_and_never_open_credentials(tmp_path) -> None:
    home = tmp_path / "h"
    w(home / "proj" / "AGENTS.md", "# Project rules\n\nSee ~/Projects/tool/README.md and\n@docs/extra.md\n")
    w(home / ".claude" / "backups" / "old" / "CLAUDE.md", "# Old backup rules\n")          # a transcript/backup folder
    w(home / "proj" / "node_modules" / "dep" / "AGENTS.md", "# Vendored rules\n")          # a dependency folder
    w(home / "proj" / ".claude" / "settings.json", '{"token": "sk-abcdefghijklmnopqrstuvwxyz123456"}')
    tools = load_tools(home=home)

    def found(level: str, read: str | None = "standard") -> dict:
        res = find_agent_files(home, tools, home=home, level=level, read=read)
        return {os.path.relpath(f.path, home): f for f in res["files"]}

    normal, detailed, deep = found("normal"), found("detailed"), found("deep")
    assert "proj/AGENTS.md" in normal and ".claude/backups/old/CLAUDE.md" not in normal
    assert ".claude/backups/old/CLAUDE.md" in detailed and "proj/node_modules/dep/AGENTS.md" not in detailed
    assert "proj/node_modules/dep/AGENTS.md" in deep and set(normal) <= set(detailed) <= set(deep)
    names_only = {os.path.relpath(f.path, home): f for f in
                  find_agent_files(home, tools, home=home, level="normal")["files"]}
    assert names_only["proj/AGENTS.md"].title == "" and names_only["proj/AGENTS.md"].imports == []   # no --read
    assert normal["proj/AGENTS.md"].title == "Project rules"                                          # --read standard
    assert detailed["proj/AGENTS.md"].title == "Project rules"
    assert any("docs/extra.md" in x for x in detailed["proj/AGENTS.md"].imports)
    secret = w(home / "auth.json", '{"token": "x"}')
    assert _peek(str(secret), "full", ["token"]) == ("", [], "credential-looking file name: contents not read")
    big = w(home / "big.md", "# big\n" + "x" * 1_100_000)
    assert "read 200,000 of" in _peek(str(big), "standard")[2]            # a long file is read in part, and says so
    assert _peek(str(big), "glance")[0] == "big" and "read 4,096 of" in _peek(str(big), "glance")[2]
    with pytest.raises(ValueError, match="scan level"):
        find_agent_files(home, tools, home=home, level="thorough")


def test_leftover_levels_add_name_matches_and_label_them(tmp_path) -> None:
    home = tmp_path / "h"
    tools = load_tools(home=home)
    w(home / ".crush" / "state.json", "{}")                              # a registry path
    w(home / ".cache" / "crush-helper" / "x.bin", "x")                   # a name match in an XDG folder
    w(home / "Documents" / "old" / "crush-notes" / "n.md", "n")         # a name match only a deep scan finds
    w(home / "Documents" / "icons" / "crushed-ice.svg", "n")            # a different word: never a match
    pr = probe("claude")

    def paths(level: str) -> dict[str, str]:
        res = find_leftovers(tools, pr, level=level, home=home)
        return {os.path.relpath(str(lo.path), home): lo.how_found for lo in res["leftovers"] if lo.tool == "Crush"}

    normal, detailed, deep = paths("normal"), paths("detailed"), paths("deep")
    assert normal == {".crush": "registry"}
    assert detailed == {".crush": "registry", ".cache/crush-helper": "name match"}
    assert deep == {**detailed, "Documents/old/crush-notes": "name match"}
    with pytest.raises(ValueError, match="scan level"):
        find_leftovers(tools, pr, level="thorough", home=home)
