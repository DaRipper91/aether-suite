"""Verify mode: predicted loading order against a session record."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from aether.agentcfg.verify import compare_claude, read_claude_session, verify


def w(path: Path, text: str = "x\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def session(home: Path, cwd: Path, files: list[tuple[str, Path]], nested: list[Path] = (), name="s1",
            started="2026-12-18T10:00:00Z") -> Path:
    listed = [{"type": k, "path": str(p), "content": "x"} for k, p in files]
    rec = [{"type": "user", "cwd": str(cwd), "version": "2.1.352", "timestamp": started, "message": "SECRET TEXT"},
           {"type": "attachment", "attachment": {"type": "instructions", "files": listed}}]
    rec += [{"type": "attachment", "attachment": {"type": "nested_memory", "path": str(p)}} for p in nested]
    out = home / ".claude" / "projects" / "-x" / f"{name}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(json.dumps(r) for r in rec) + "\n", encoding="utf-8")
    return out


@pytest.fixture
def home(tmp_path) -> Path:
    h = tmp_path / "home"
    (h / "repo").mkdir(parents=True)
    w(h / ".claude" / "CLAUDE.md")
    w(h / "repo" / "CLAUDE.md")
    return h


def test_reads_launch_files_and_on_demand_files_but_never_the_conversation(home) -> None:
    sub = w(home / "repo" / "pkg" / "CLAUDE.md")
    both = [("User", home / ".claude" / "CLAUDE.md"), ("Project", home / "repo" / "CLAUDE.md")]
    p = session(home, home / "repo", both, [sub, sub])
    obs = read_claude_session(p)
    assert obs and obs.cwd == str(home / "repo") and obs.version == "2.1.352"
    assert [k for k, _ in obs.launch] == ["User", "Project"] and obs.on_demand == [str(sub)]
    assert "SECRET TEXT" not in repr(obs)


def test_a_session_without_an_instruction_record_is_ignored(home) -> None:
    out = home / ".claude" / "projects" / "-x" / "empty.jsonl"
    out.parent.mkdir(parents=True)
    out.write_text(json.dumps({"type": "user", "cwd": str(home)}) + "\n")
    assert read_claude_session(out) is None


def test_matching_session_is_a_match(home) -> None:
    session(home, home / "repo", [("User", home / ".claude" / "CLAUDE.md"), ("Project", home / "repo" / "CLAUDE.md")])
    [c] = verify("claude-code", home=home, env={})
    assert c.verdict == "match" and not c.missing_from_prediction and not c.not_loaded


def test_a_file_the_resolver_missed_is_reported_as_loaded_but_not_predicted(home) -> None:
    extra = w(home / "repo" / "EXTRA.md")
    session(home, home / "repo", [("User", home / ".claude" / "CLAUDE.md"), ("Project", home / "repo" / "CLAUDE.md"),
                                  ("Project", extra)])
    [c] = verify("claude-code", home=home, env={})
    assert c.verdict == "gap" and c.missing_from_prediction == [str(extra)]


def test_a_predicted_file_that_was_not_loaded_is_a_gap_unless_it_changed_after_the_session(home) -> None:
    p = session(home, home / "repo", [("User", home / ".claude" / "CLAUDE.md")], started="2999-01-01T00:00:00Z")
    [c] = verify("claude-code", home=home, env={})
    assert c.verdict == "gap" and c.not_loaded == [str(home / "repo" / "CLAUDE.md")]
    future = time.time() + 100                       # the file is newer than the session
    os.utime(home / "repo" / "CLAUDE.md", (future, future))
    session(home, home / "repo", [("User", home / ".claude" / "CLAUDE.md")], name="s2", started="2020-01-01T00:00:00Z")
    c2 = [x for x in verify("claude-code", limit=5, home=home, env={}) if x.observed.session == "s2"][0]
    assert c2.verdict == "not comparable" and c2.explained and c2.changed_since == [str(home / "repo" / "CLAUDE.md")]
    assert p.exists()


def test_same_files_in_another_order_is_reported_as_order(home) -> None:
    session(home, home / "repo", [("Project", home / "repo" / "CLAUDE.md"), ("User", home / ".claude" / "CLAUDE.md")])
    [c] = verify("claude-code", home=home, env={})
    assert c.verdict == "order differs"


def test_a_session_whose_folder_is_gone_is_skipped(home) -> None:
    obs = read_claude_session(session(home, home / "gone", [("User", home / ".claude" / "CLAUDE.md")]))
    assert compare_claude(obs, home, {}).verdict == "skipped"


def test_session_can_be_picked_by_id_prefix_and_unknown_tools_are_refused(home) -> None:
    session(home, home / "repo", [("User", home / ".claude" / "CLAUDE.md"), ("Project", home / "repo" / "CLAUDE.md")],
            name="abcd1234")
    assert [c.observed.session for c in verify("claude-code", "abcd", home=home, env={})] == ["abcd1234"]
    assert verify("claude-code", "nope", home=home, env={}) == []
    with pytest.raises(KeyError, match="claude-code"):
        verify("gemini-cli", home=home)


# ---- Codex and OpenCode readers ----------------------------------------------------------------------

import sqlite3  # noqa: E402

from aether.agentcfg.resolver import resolve  # noqa: E402
from aether.agentcfg.verify import compare_paths, compare_text, read_codex_session, read_opencode_sessions  # noqa: E402


def codex_session(home: Path, cwd: Path, body: str, started="2026-12-18T10:00:00Z", name="rollout-a") -> Path:
    text = f"# AGENTS.md instructions for {cwd}\n\n<INSTRUCTIONS>\n{body}\n</INSTRUCTIONS>"
    recs = [{"type": "session_meta", "payload": {"cwd": str(cwd), "cli_version": "0.179.0", "timestamp": started}},
            {"type": "response_item", "payload": {"type": "message", "role": "user",
                                                  "content": [{"type": "input_text", "text": text}]}}]
    out = home / ".codex" / "sessions" / "2026" / f"{name}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(json.dumps(r) for r in recs) + "\n", encoding="utf-8")
    return out


@pytest.fixture
def chome(tmp_path) -> Path:
    h = tmp_path / "ch"
    w(h / ".codex" / "AGENTS.md", "GLOBAL RULES " * 20)
    (h / "repo" / ".git").mkdir(parents=True)
    w(h / "repo" / "AGENTS.md", "PROJECT RULES " * 20)
    return h


def test_codex_session_matches_when_each_files_text_is_in_the_record_in_order(chome) -> None:
    body = ("GLOBAL RULES " * 20).strip() + "\n\n" + ("PROJECT RULES " * 20).strip()
    obs = read_codex_session(codex_session(chome, chome / "repo", body, started="2999-01-01T00:00:00Z"))
    assert obs and obs.version == "0.179.0" and obs.has_body and "BODY" not in repr(obs)
    assert "GLOBAL RULES" not in repr(obs)                                  # the text never reaches a repr or log
    assert compare_text("codex", obs, chome, {}).verdict == "match"


def test_codex_counts_repeats_and_names_a_file_loaded_more_often_than_predicted(chome) -> None:
    g = ("GLOBAL RULES " * 20).strip()
    obs = read_codex_session(codex_session(chome, chome / "repo", f"{g}\n\n{g}\n\n" + ("PROJECT RULES " * 20).strip(),
                                           started="2999-01-01T00:00:00Z"))
    c = compare_text("codex", obs, chome, {})
    assert c.verdict == "gap" and "recorded 2x, predicted 1x" in c.missing_from_prediction[0]


def test_codex_unexplained_text_is_reported_in_bytes(chome) -> None:
    body = ("GLOBAL RULES " * 20).strip() + "\n\n" + ("PROJECT RULES " * 20).strip() + "\n\n" + "EXTRA " * 400
    c = compare_text("codex", read_codex_session(codex_session(chome, chome / "repo", body,
                                                               started="2999-01-01T00:00:00Z")), chome, {})
    assert any("bytes of recorded text match no predicted file" in x for x in c.missing_from_prediction)


def test_a_link_removed_after_the_session_explains_the_difference_instead_of_a_gap(chome, tmp_path,
                                                                                    monkeypatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    g = ("GLOBAL RULES " * 20).strip()
    obs = read_codex_session(codex_session(chome, chome / "repo", f"{g}\n\n{g}\n\n" + ("PROJECT RULES " * 20).strip(),
                                           started="2050-01-01T00:00:00Z"))
    info = tmp_path / "share" / "Trash" / "info"
    info.mkdir(parents=True)
    (info / "AGENTS.md.trashinfo").write_text(f"[Trash Info]\nPath={chome / 'AGENTS.md'}\n"
                                              "DeletionDate=2099-01-01T00:00:00\n")
    c = compare_text("codex", obs, chome, {})
    assert c.verdict == "not comparable" and c.explained and "link was removed" in c.changed_since[0]
    (info / "AGENTS.md.trashinfo").write_text("[Trash Info]\nPath=/elsewhere/AGENTS.md\n"
                                              "DeletionDate=2099-01-01T00:00:00\n")
    assert compare_text("codex", obs, chome, {}).verdict == "gap"              # an unrelated removal explains nothing


def opencode_db(home: Path, directory: Path, entries: list[dict]) -> Path:
    db = home / ".local" / "share" / "opencode" / "opencode.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db)
    con.executescript("create table instruction_state(session_id text, initial_values text);"
                      "create table instruction_blob(hash text, value text);"
                      "create table session_v2(id text, directory text, time_created integer, version text);"
                      "create table credential(id text, value text);")
    con.execute("insert into instruction_state values('ses_1', ?)", (json.dumps({"core/instructions": "h1"}),))
    con.execute("insert into instruction_blob values('h1', ?)", (json.dumps(entries),))
    con.execute("insert into session_v2 values('ses_1', ?, 1766000000000, '2.6.4')", (str(directory),))
    con.execute("insert into credential values('c', 'TOKEN-SHOULD-NEVER-BE-READ')")
    con.commit()
    con.close()
    return db


@pytest.fixture
def ohome(tmp_path) -> Path:
    h = tmp_path / "oh"
    master = w(h / ".config" / "ai" / "master.md", "master")
    (h / ".config" / "opencode").mkdir(parents=True)
    (h / ".config" / "opencode" / "AGENTS.md").symlink_to(master)
    return h


def test_opencode_session_paths_are_read_and_credentials_are_never_touched(ohome) -> None:
    real = str(ohome / ".config" / "ai" / "master.md")
    db = opencode_db(ohome, ohome, [{"path": real, "content": "master"}])
    [obs] = read_opencode_sessions(db, 5)
    assert obs.cwd == str(ohome) and obs.version == "2.6.4" and obs.launch == [("Project", real)]
    assert "TOKEN-SHOULD-NEVER-BE-READ" not in repr(obs) and "master" not in repr(obs.body or "")[:0]
    assert compare_paths("opencode", obs, ohome, {}).verdict == "match"


def test_opencode_repeat_through_a_removed_link_is_reported_as_explained_or_gap(ohome, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    real = str(ohome / ".config" / "ai" / "master.md")
    gone = str(ohome / "AGENTS.md")                      # recorded, but removed since
    db = opencode_db(ohome, ohome, [{"path": real, "content": "m"}, {"path": gone, "content": "m"}])
    [obs] = read_opencode_sessions(db, 5)
    c = compare_paths("opencode", obs, ohome, {})
    assert c.verdict == "not comparable" and c.explained                    # a path that no longer exists is explained
    extra = w(ohome / "EXTRA.md", "x")                            # recorded, exists, but not predicted
    entries = [{"path": real, "content": "m"}, {"path": str(extra), "content": "x"}]
    db2 = opencode_db(ohome.parent / "oh2", ohome, entries)
    [obs2] = read_opencode_sessions(db2, 5)
    assert compare_paths("opencode", obs2, ohome, {}).verdict == "gap"


def test_resolver_can_pretend_a_link_is_gone_and_opencode_then_falls_back_to_claude_md(ohome) -> None:
    master = ohome / ".config" / "ai" / "master.md"
    (ohome / "AGENTS.md").symlink_to(master)
    (ohome / "CLAUDE.md").symlink_to(master)
    base = resolve("opencode", ohome, home=ohome, env={})
    assert [s.path for s in base.steps if s.loaded][-1] == str(ohome / "AGENTS.md")
    after = resolve("opencode", ohome, home=ohome, env={}, hidden=frozenset({str(ohome / "AGENTS.md")}))
    loaded = [s.path for s in after.steps if s.loaded]
    assert str(ohome / "AGENTS.md") not in loaded and str(ohome / "CLAUDE.md") in loaded   # still twice


def test_verify_lists_every_session_reader() -> None:
    from aether.agentcfg.verify import SESSION_READERS

    assert SESSION_READERS == ("claude-code", "codex", "opencode", "antigravity")


def test_codex_header_without_a_folder_is_read_when_only_the_global_file_is_loaded(chome) -> None:
    """Codex 0.179.0 drops ' for <dir>' from the header when no folder file is part of the text."""
    path = codex_session(chome, chome / "repo", ("GLOBAL RULES " * 20).strip(), started="2999-01-01T00:00:00Z")
    path.write_text(path.read_text().replace(f" for {chome / 'repo'}", ""))
    (chome / "repo" / "AGENTS.md").unlink()
    obs = read_codex_session(path)
    assert obs and obs.has_body
    assert compare_text("codex", obs, chome, {}).verdict == "match"
