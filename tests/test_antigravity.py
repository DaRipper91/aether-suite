"""Antigravity (`agy`) loading rules and session reader. The expectations come from runs of agy 1.5.32."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from aether.agentcfg.resolver import resolve
from aether.agentcfg.verify import verify


def w(path: Path, text: str = "rule\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def loaded(tool_home: Path, cwd: Path) -> list[str]:
    route = resolve("antigravity", cwd, home=tool_home, env={})
    return [str(Path(s.path).relative_to(tool_home)) for s in route.steps if s.loaded]


def test_without_a_git_repository_only_the_start_folder_is_read(tmp_path: Path) -> None:
    w(tmp_path / "a" / "AGENTS.md")
    w(tmp_path / "a" / "b" / "AGENTS.md")
    assert loaded(tmp_path, tmp_path / "a" / "b") == ["a/b/AGENTS.md"]


def test_repository_walk_rule_triggers_and_one_load_per_real_file(tmp_path: Path) -> None:
    repo = tmp_path / "r"
    (repo / ".git").mkdir(parents=True)
    w(repo / "AGENTS.md")
    w(repo / "sub" / "AGENTS.md")
    (repo / "sub" / "GEMINI.md").symlink_to("AGENTS.md")
    w(repo / ".agents" / "rules" / "always.md", "---\ntrigger: always_on\n---\nx\n")
    w(repo / ".agents" / "rules" / "plain.md")
    w(repo / "CLAUDE.md")
    w(repo / ".gemini" / "GEMINI.md")
    assert loaded(tmp_path, repo / "sub") == ["r/AGENTS.md", "r/sub/AGENTS.md", "r/.agents/rules/always.md"]


def test_global_and_plugin_rules_and_a_long_file_is_reported(tmp_path: Path) -> None:
    w(tmp_path / ".gemini" / "GEMINI.md", "x" * 30_000)
    w(tmp_path / ".gemini" / "config" / "plugins" / "p" / "rules" / "AGENTS.md")
    w(tmp_path / ".gemini" / "config" / "plugins" / "p" / "rules" / "on-demand.md")
    (tmp_path / "GEMINI.md").symlink_to(".gemini/GEMINI.md")
    route = resolve("antigravity", tmp_path, home=tmp_path, env={})
    assert loaded(tmp_path, tmp_path) == [".gemini/GEMINI.md", ".gemini/config/plugins/p/rules/AGENTS.md",
                                          "GEMINI.md"]         # the global file is not de-duplicated
    assert any("cut off" in text for _status, text in route.notes)


def message(number: int, value: bytes) -> bytes:
    """One length-delimited protobuf field."""
    size = len(value)
    out = bytearray([number << 3 | 2])
    while size >= 0x80:
        out.append(size & 0x7F | 0x80)
        size >>= 7
    out.append(size)
    return bytes(out) + value


def conversation(home: Path, cwd: Path, rules: list[str], seconds: int = 2**31 - 1) -> None:
    db = home / ".gemini" / "antigravity-cli" / "conversations" / "abc.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    stamp, value = bytearray([0x08]), seconds
    while value >= 0x80:
        stamp.append(value & 0x7F | 0x80)
        value >>= 7
    stamp.append(value)
    meta = message(1, message(1, f"file://{cwd}".encode())) + message(2, bytes(stamp))
    block = "".join(f"<RULE[{name}]>\nbody\n</RULE[{name}]>\n" for name in rules)
    with sqlite3.connect(db) as c:
        c.execute("create table trajectory_metadata_blob (id text, data blob)")
        c.execute("create table gen_metadata (idx integer, data blob)")
        c.execute("insert into trajectory_metadata_blob values ('main', ?)", (meta,))
        c.execute("insert into gen_metadata values (0, ?)", ((block * 2).encode(),))


def test_verify_reads_the_rule_list_of_a_conversation(tmp_path: Path) -> None:
    w(tmp_path / ".gemini" / "GEMINI.md")
    project = tmp_path / "my project"
    w(project / "AGENTS.md")
    conversation(tmp_path, Path(str(project).replace(" ", "%20")), ["user_global", str(project / "AGENTS.md")])
    [result] = verify("antigravity", home=tmp_path, env={})
    assert result.observed.cwd == str(project)
    assert result.verdict == "match"


def test_a_file_written_after_the_session_is_not_a_gap(tmp_path: Path) -> None:
    w(tmp_path / ".gemini" / "GEMINI.md")
    w(tmp_path / "p" / "AGENTS.md")
    conversation(tmp_path, tmp_path / "p", ["user_global"], seconds=1_000_000_000)
    [result] = verify("antigravity", home=tmp_path, env={})
    assert result.verdict == "not comparable"
