"""The document walk-through: directives, checked references, type gaps, refusals."""
from __future__ import annotations

from pathlib import Path

from aether import toolcli
from aether.review.directives import references, split_directives
from aether.review.walkthrough import document_type, walk


def w(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_each_sentence_is_its_own_directive_and_read_first_becomes_an_edge(tmp_path: Path) -> None:
    w(tmp_path / "docs" / "PLAN.md", "x")
    text = "- Always run the tests. Never push to main.\n- Read `docs/PLAN.md` before you start work.\n"
    got = split_directives(text, tmp_path, tmp_path)
    assert [d.kind for d in got] == ["do", "never", "read-first"]
    assert got[2].reads == [str(tmp_path / "docs" / "PLAN.md")]


def test_references_are_checked_and_commands_slash_commands_and_refs_are_told_apart(tmp_path: Path) -> None:
    w(tmp_path / "here.md", "x")
    (tmp_path / "gone.md").symlink_to("nowhere")
    text = ("See `here.md`, `gone.md`, `sub/missing.md`, `AGENTS.md`, `/compact`, `origin/main` and "
            "https://example.com/x.\n```bash\n$ definitely-not-installed --x\ncd /tmp\n```\n")
    got = {r.text: r.state for r in references(text, tmp_path, tmp_path)}
    assert got == {"here.md": "ok", "gone.md": "broken link", "sub/missing.md": "missing",
                   "AGENTS.md": "not beside it", "https://example.com/x": "not fetched",
                   "definitely-not-installed": "not installed"}


def test_phrases_and_setting_names_in_backticks_are_not_commands_or_files(tmp_path: Path) -> None:
    got = references("A `not comparable` result for `appearance/current_theme`, or `nope-tool --help`.",
                     tmp_path, tmp_path)
    assert [(r.text, r.state) for r in got] == [("nope-tool", "not installed")]


def test_gaps_depend_on_the_document_type_and_name_their_source(tmp_path: Path) -> None:
    readme = walk(w(tmp_path / "README.md", "# Thing\n\n## Usage\nrun it\n\n## Empty\n\n## Usage\nTODO\n"),
                  home=tmp_path, env={})
    assert readme.type == "readme" and [g.part for g in readme.gaps] == ["install or setup"]
    assert readme.gaps[0].source == "Aether default"
    assert any("empty section 'Empty'" in x for x in readme.leftovers)
    assert any("repeats" in x for x in readme.leftovers) and any("TODO" in x for x in readme.leftovers)
    skill = walk(w(tmp_path / "s" / "SKILL.md", "---\nname: x\n---\nbody\n"), home=tmp_path, env={})
    assert [g.part for g in skill.gaps] == ["a description in the frontmatter"]
    assert document_type(tmp_path / "notes.md", "") == "other"


def test_loaded_by_and_the_agy_cap(tmp_path: Path) -> None:
    doc = w(tmp_path / "p" / "AGENTS.md", "# R\n" + "Never guess. " * 3000)
    got = walk(doc, home=tmp_path, env={})
    assert {"antigravity", "codex", "opencode"} <= set(got.loaded_by)
    assert any("antigravity cuts it off" in x for x in got.over_cap)


def test_credential_files_and_text_are_never_shown(tmp_path: Path, capsys) -> None:
    key = "sk-" + "a" * 40
    assert walk(w(tmp_path / ".env", "A=1"), home=tmp_path).refused
    path = w(tmp_path / "notes.md", f"# n\n{key}\n")
    assert toolcli.run(["review", str(path)]) == 1 and key not in capsys.readouterr().out
