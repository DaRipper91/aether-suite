"""The loading-order resolver, on a fake home folder."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from aether.agentcfg.resolver import _imports_in, load_rules, resolve, rule_tools


def w(path: Path, text: str = "x\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def names(route, home, loaded_only=True):
    return [os.path.relpath(s.path, home) for s in route.steps if s.loaded or not loaded_only]


@pytest.fixture
def home(tmp_path) -> Path:
    h = tmp_path / "home"
    (h / "work" / "repo" / "pkg" / "deep").mkdir(parents=True)
    (h / "work" / "repo" / ".git").mkdir()
    return h


def test_every_rule_file_is_complete_and_dated() -> None:
    assert {"claude-code", "codex", "gemini-cli", "opencode", "antigravity"} <= set(rule_tools())
    for tool in rule_tools():
        r = load_rules(tool)
        # a rule comes from a documentation page, or from runs of a named version
        assert r["verified_on"] and r["source"] and (r["source"].startswith("http") or r["version_tested"]), tool
        for section in ("global", "project", "lazy", "imports"):
            assert r[section].get("status") in ("tested", "doc", "unverified"), f"{tool}.{section}"
        for note in r.get("note", []):
            assert note["status"] in ("tested", "doc", "unverified") and note["text"], tool
    assert load_rules("claude-code")["imports"]["status"] == "tested"          # the one rule run on the real tool
    assert load_rules("claude-code")["imports"]["max_depth"] == 4
    assert load_rules("gemini-cli")["project"]["status"] == "unverified"


def test_claude_walks_general_to_specific_and_local_comes_last(home) -> None:
    w(home / ".claude" / "CLAUDE.md")
    w(home / "work" / "CLAUDE.md")
    w(home / "work" / "repo" / "CLAUDE.md")
    w(home / "work" / "repo" / "CLAUDE.local.md")
    w(home / "work" / "repo" / "pkg" / "CLAUDE.md")
    r = resolve("claude-code", home / "work" / "repo" / "pkg", home=home, env={})
    assert names(r, home) == [".claude/CLAUDE.md", "work/CLAUDE.md", "work/repo/CLAUDE.md",
                              "work/repo/CLAUDE.local.md", "work/repo/pkg/CLAUDE.md"]
    assert [s.order for s in r.steps] == [1, 2, 3, 4, 5]
    assert all(s.when == "launch" for s in r.steps) and r.steps[0].status == "doc"


def test_claude_reads_agents_md_only_when_no_claude_md_exists(home) -> None:
    w(home / "work" / "repo" / "AGENTS.md")
    r = resolve("claude-code", home / "work" / "repo", home=home, env={})
    assert names(r, home) == ["work/repo/AGENTS.md"] and r.steps[0].status == "tested"
    w(home / "work" / "CLAUDE.md")                                  # a CLAUDE.md anywhere above switches it off
    r = resolve("claude-code", home / "work" / "repo", home=home, env={})
    assert names(r, home) == ["work/CLAUDE.md"]


def test_claude_import_chain_stops_after_four_hops_and_says_so(home) -> None:
    root = home / "work" / "repo"
    w(root / "CLAUDE.md", "Top.\n@l1.md\n")
    for i in range(1, 7):
        w(root / f"l{i}.md", f"Level {i}.\n@l{i + 1}.md\n")
    w(root / "l7.md", "End.\n")
    r = resolve("claude-code", root, home=home, env={})
    assert names(r, home) == ["work/repo/CLAUDE.md"] + [f"work/repo/l{i}.md" for i in range(1, 5)]
    cut = [s for s in r.steps if not s.loaded]
    assert len(cut) == 1 and cut[0].path.endswith("l5.md") and "past the 4-hop limit" in cut[0].why
    assert r.steps[1].via.endswith("CLAUDE.md") and r.steps[1].status == "tested"


def test_imports_skip_code_blocks_spans_emails_and_missing_files(home) -> None:
    text = "See @real.md and `@span.md` and mail me@host.com or @scope/pkg.\n```\n@fenced.md\n```\n@missing.md\n"
    assert _imports_in(text) == ["real.md", "scope/pkg", "missing.md"]
    root = home / "work" / "repo"
    w(root / "CLAUDE.md", text)
    for n in ("real.md", "span.md", "fenced.md"):
        w(root / n)
    assert names(resolve("claude-code", root, home=home, env={}), home) == ["work/repo/CLAUDE.md", "work/repo/real.md"]


def test_import_cycle_stops_instead_of_looping(home) -> None:
    root = home / "work" / "repo"
    w(root / "CLAUDE.md", "@a.md\n")
    w(root / "a.md", "@CLAUDE.md\n@b.md\n")
    w(root / "b.md", "@a.md\n")
    assert names(resolve("claude-code", root, home=home, env={}), home) == \
        ["work/repo/CLAUDE.md", "work/repo/a.md", "work/repo/b.md"]


def test_claude_subfolder_files_load_on_demand_only_with_a_target(home) -> None:
    root = home / "work" / "repo"
    w(root / "CLAUDE.md")
    w(root / "pkg" / "CLAUDE.md")
    w(root / "pkg" / "deep" / "CLAUDE.md")
    assert names(resolve("claude-code", root, home=home, env={}), home) == ["work/repo/CLAUDE.md"]
    r = resolve("claude-code", root, root / "pkg" / "deep" / "x.py", home=home, env={})
    assert names(r, home) == ["work/repo/CLAUDE.md", "work/repo/pkg/CLAUDE.md", "work/repo/pkg/deep/CLAUDE.md"]
    assert [s.when.startswith("on demand") for s in r.steps] == [False, True, True]


def test_claude_rules_dir_scoped_rules_load_only_for_matching_files(home) -> None:
    root = home / "work" / "repo"
    w(root / ".claude" / "rules" / "always.md", "Always.\n")
    w(root / ".claude" / "rules" / "py.md", "---\npaths:\n  - \"pkg/*.py\"\n---\nPython rules.\n")
    base = names(resolve("claude-code", root, home=home, env={}), home)
    assert base == ["work/repo/.claude/rules/always.md"]
    hit = resolve("claude-code", root, root / "pkg" / "a.py", home=home, env={})
    assert "work/repo/.claude/rules/py.md" in names(hit, home)
    miss = resolve("claude-code", root, root / "pkg" / "a.txt", home=home, env={})
    assert "work/repo/.claude/rules/py.md" not in names(miss, home)


def test_codex_one_file_per_directory_override_wins_and_root_is_the_git_root(home) -> None:
    w(home / "work" / "AGENTS.md", "above the repo: never read")
    w(home / "work" / "repo" / "AGENTS.md")
    w(home / "work" / "repo" / "pkg" / "AGENTS.override.md")
    w(home / "work" / "repo" / "pkg" / "AGENTS.md")
    w(home / ".codex" / "AGENTS.md")
    r = resolve("codex", home / "work" / "repo" / "pkg", home=home, env={})
    assert names(r, home) == [".codex/AGENTS.md", "work/repo/AGENTS.md", "work/repo/pkg/AGENTS.override.md"]


def test_codex_global_override_replaces_global_agents_md_and_codex_home_is_honoured(home, tmp_path) -> None:
    w(home / ".codex" / "AGENTS.md")
    w(home / ".codex" / "AGENTS.override.md")
    assert names(resolve("codex", home, home=home, env={}), home) == [".codex/AGENTS.override.md"]
    alt = tmp_path / "elsewhere"
    w(alt / "AGENTS.md")
    r = resolve("codex", home, home=home, env={"CODEX_HOME": str(alt)})
    assert r.steps[0].path == str(alt / "AGENTS.md")


def test_codex_reads_fallback_names_and_byte_cap_from_its_config(home) -> None:
    w(home / ".codex" / "config.toml", 'project_doc_fallback_filenames = ["TEAM.md"]\nproject_doc_max_bytes = 30\n')
    root = home / "work" / "repo"
    w(root / "TEAM.md", "a" * 20)
    w(root / "pkg" / "AGENTS.md", "b" * 20)
    w(root / "pkg" / "deep" / "AGENTS.md", "c" * 20)
    r = resolve("codex", root / "pkg" / "deep", home=home, env={})
    assert names(r, home, loaded_only=False) == ["work/repo/TEAM.md", "work/repo/pkg/AGENTS.md",
                                                 "work/repo/pkg/deep/AGENTS.md"]
    assert [s.loaded for s in r.steps] == [True, True, False]
    assert any("byte cap of 30" in text for _s, text in r.notes)


def test_codex_without_a_git_root_checks_only_the_working_directory(tmp_path) -> None:
    h = tmp_path / "h"
    w(h / "AGENTS.md")
    w(h / "a" / "AGENTS.md")
    assert names(resolve("codex", h / "a", home=h, env={}), h) == ["a/AGENTS.md"]


def test_gemini_global_walk_and_ancestors_of_the_touched_file(home) -> None:
    w(home / ".gemini" / "GEMINI.md")
    w(home / "work" / "repo" / "GEMINI.md")
    w(home / "work" / "repo" / "pkg" / "GEMINI.md")
    r = resolve("gemini-cli", home / "work" / "repo", home=home, env={})
    assert names(r, home) == [".gemini/GEMINI.md", "work/repo/GEMINI.md"] and r.steps[1].status == "unverified"
    r = resolve("gemini-cli", home / "work" / "repo", home / "work" / "repo" / "pkg" / "a.py", home=home, env={})
    assert names(r, home)[-1] == "work/repo/pkg/GEMINI.md" and r.steps[-1].when.startswith("on demand")
    assert r.weakest == "unverified"


def test_gemini_imports_follow_md_files_only(home) -> None:
    root = home / "work" / "repo"
    w(root / "GEMINI.md", "@style.md and @code.py\n")
    w(root / "style.md")
    w(root / "code.py")
    assert names(resolve("gemini-cli", root, home=home, env={}), home) == ["work/repo/GEMINI.md", "work/repo/style.md"]


def test_opencode_alt_names_global_fallback_and_instructions_array(home) -> None:
    root = home / "work" / "repo"
    w(home / ".claude" / "CLAUDE.md", "global fallback")
    w(root / "AGENTS.md")
    w(root / "pkg" / "CLAUDE.md", "read because pkg has no AGENTS.md")
    w(root / "docs" / "style.md")
    w(root / "opencode.json", '{"instructions": ["docs/*.md", "https://example.com/rules.md"]}')
    r = resolve("opencode", root / "pkg", home=home, env={})
    got = names(r, home)
    assert got[0] == ".claude/CLAUDE.md"                              # no global AGENTS.md, so the fallback
    assert got.index("work/repo/pkg/CLAUDE.md") < got.index("work/repo/AGENTS.md")   # nearest first
    assert got[-1] == "work/repo/docs/style.md" and r.steps[-1].status == "tested"
    assert any("example.com" in text for _s, text in r.notes)
    w(home / ".config" / "opencode" / "AGENTS.md")
    assert not any(s.path.endswith(".claude/CLAUDE.md") for s in resolve("opencode", root, home=home, env={}).steps)


def test_symlink_hops_are_recorded_and_credential_files_are_never_opened(home) -> None:
    master = w(home / ".config" / "ai" / "master.md", "master")
    link = home / ".claude" / "CLAUDE.md"
    link.parent.mkdir(parents=True)
    link.symlink_to(master)
    r = resolve("claude-code", home, home=home, env={})
    assert r.steps[0].hops == [str(master)] and r.steps[0].real == str(master)
    w(home / "work" / "repo" / "CLAUDE.md", "@auth.json\n")
    w(home / "work" / "repo" / "auth.json", "{}")
    assert names(resolve("claude-code", home / "work" / "repo", home=home, env={}), home) == \
        [".claude/CLAUDE.md", "work/repo/CLAUDE.md"]


def test_unknown_tool_is_an_error_naming_the_known_ones(home) -> None:
    with pytest.raises(KeyError, match="claude-code"):
        resolve("emacs", home, home=home, env={})


def test_a_file_reached_through_two_links_is_reported_as_loaded_twice(home) -> None:
    master = w(home / ".config" / "ai" / "master.md", "master")
    for link in (home / ".claude" / "CLAUDE.md", home / "AGENTS.md"):
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(master)
    _setting(home, "claude-md-and-agents-md")
    r = resolve("claude-code", home, home=home, env={})
    assert len([s for s in r.steps if s.loaded]) == 2
    assert any("master.md is loaded 2 times" in text for _s, text in r.notes)


def _setting(home: Path, mode: str) -> None:
    cfg = {"pluginConfigs": {"cc-plugin-agents-md@builtin": {"options": {"instructionFiles": mode}}}}
    w(home / ".claude" / "settings.json", json.dumps(cfg))


def test_claude_both_setting_loads_agents_md_in_every_folder_after_its_claude_md(home) -> None:
    root = home / "work" / "repo"
    w(root / "CLAUDE.md")
    w(root / "AGENTS.md")
    w(root / "pkg" / "AGENTS.md")
    _setting(home, "claude-md-and-agents-md")
    r = resolve("claude-code", root / "pkg", home=home, env={})
    assert names(r, home) == ["work/repo/CLAUDE.md", "work/repo/AGENTS.md", "work/repo/pkg/AGENTS.md"]
    _setting(home, "claude-md")
    assert names(resolve("claude-code", root / "pkg", home=home, env={}), home) == ["work/repo/CLAUDE.md"]


def test_claude_drops_a_claude_md_that_is_the_user_file_but_keeps_the_agents_md_link(home) -> None:
    """The master-file case, as run on Claude Code 2.1.352: one real file behind three links."""
    master = w(home / ".config" / "ai" / "master.md", "master")
    for link in (home / ".claude" / "CLAUDE.md", home / "CLAUDE.md", home / "AGENTS.md"):
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(master)
    _setting(home, "claude-md-and-agents-md")
    r = resolve("claude-code", home, home=home, env={})
    assert names(r, home) == [".claude/CLAUDE.md", "AGENTS.md"]                 # the file twice, not three times
    dropped = [s for s in r.steps if not s.loaded]
    assert [os.path.relpath(s.path, home) for s in dropped] == ["CLAUDE.md"]
    assert "same file as one already loaded" in dropped[0].why


def test_claude_managed_only_setting_loads_nothing(home) -> None:
    w(home / ".claude" / "CLAUDE.md")
    w(home / "work" / "repo" / "CLAUDE.md")
    _setting(home, "managed-only")
    r = resolve("claude-code", home / "work" / "repo", home=home, env={})
    assert r.steps == [] and any("managed-only" in text for _s, text in r.notes)


def test_claude_project_settings_override_user_settings(home) -> None:
    root = home / "work" / "repo"
    w(root / "CLAUDE.md")
    w(root / "AGENTS.md")
    _setting(home, "claude-md-and-agents-md")
    w(root / ".claude" / "settings.local.json",
      '{"pluginConfigs": {"cc-plugin-agents-md@builtin": {"options": {"instructionFiles": "claude-md"}}}}')
    assert names(resolve("claude-code", root, home=home, env={}), home) == ["work/repo/CLAUDE.md"]


def test_claude_auto_memory_is_listed_when_it_exists(home) -> None:
    root = home / "work" / "repo"
    slug = str(root).replace("/", "-").replace("_", "-").replace(".", "-")
    w(home / ".claude" / "projects" / slug / "memory" / "MEMORY.md")
    assert names(resolve("claude-code", root, home=home, env={}), home) == [f".claude/projects/{slug}/memory/MEMORY.md"]


def test_opencode_reads_instructions_from_the_dot_opencode_config_too(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / "dot.md").write_text("x\n")
    (tmp_path / ".opencode").mkdir()
    (tmp_path / ".opencode" / "opencode.json").write_text('{"instructions": ["dot.md"]}')
    steps = resolve("opencode", tmp_path, home=tmp_path / "home", env={}).steps
    assert [(Path(s.path).name, s.status) for s in steps] == [("dot.md", "tested")]


def test_claude_reads_dot_claude_agents_md_when_the_folder_has_none_of_its_own(tmp_path: Path) -> None:
    """Seen on 2.1.352: with ~/AGENTS.md gone, ~/.claude/AGENTS.md was loaded as a project file."""
    home = tmp_path
    master = w(home / "master.md", "m")
    (home / ".claude").mkdir()
    for name in ("CLAUDE.md", "AGENTS.md"):
        (home / ".claude" / name).symlink_to(master)

    def claude() -> list[str]:
        route = resolve("claude-code", home, home=home, env={}, claude_mode="claude-md-and-agents-md")
        return [str(Path(s.path).relative_to(home)) for s in route.steps if s.loaded]

    assert claude() == [".claude/CLAUDE.md", ".claude/AGENTS.md"]                  # twice
    (home / "AGENTS.md").symlink_to(master)
    assert claude() == [".claude/CLAUDE.md", "AGENTS.md"]                          # the nearer one wins
