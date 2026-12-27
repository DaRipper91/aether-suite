"""Reference engine: every edge kind, the secret rule, both scan backends, refresh, and grouping."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from aether.refs import common
from aether.refs.index import RefIndex, group_by_folder, scan_files_py, walk_links_and_secrets

HAS_RG = common.shutil.which("rg") is not None if hasattr(common, "shutil") else __import__("shutil").which("rg")


def w(path: Path, text: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def home(tmp_path):
    """A small fake home folder with one of every kind of reference."""
    h = tmp_path / "home"
    proj = h / "Projects" / "tool"
    w(proj / "tool" / "__init__.py", "")
    w(proj / "tool" / "core.py", "X = 1\n")
    w(proj / "README.md", "docs\n")
    w(h / ".config" / "app.toml", 'path = "~/Projects/tool/README.md"\n')                 # ~/ mention
    w(h / "scripts" / "run.sh", f"source {h}/Projects/tool/README.md\n".replace(str(h), "$HOME"))  # $HOME mention
    w(h / "scripts" / "use.py", "import tool\nfrom tool import core\n")                      # import
    w(h / "scripts" / "other.py", "import os\nimport json\n")
    os.symlink(proj / "README.md", h / "link-to-readme")                                      # symlink
    os.symlink(h / "nowhere", h / "broken-link")                                              # broken
    w(h / ".codex" / "auth.json", '{"token": "sk-abcdefghijklmnopqrstuvwxyz123456"}')         # secret by name
    w(h / "notes" / "leaky.md", "see ~/Projects/tool/README.md and key=ghp_" + "a" * 36 + "\n")  # secret by content
    site = h / "Projects" / "app" / ".venv" / "lib" / "python3.13" / "site-packages"          # another project's venv
    w(site / "tool.pth", str(proj) + "\n")                                                    # editable
    return h


def build(home, tmp_path, rg):
    idx = RefIndex(tmp_path / "idx.sqlite3", home)
    idx.build(use_rg=rg)
    return idx


BACKENDS = [pytest.param(False, id="python"),
            pytest.param(True, id="rg", marks=pytest.mark.skipif(not HAS_RG, reason="ripgrep not installed"))]


@pytest.mark.parametrize("rg", BACKENDS)
def test_refs_to_finds_path_symlink_and_editable_kinds(home, tmp_path, rg) -> None:
    idx = build(home, tmp_path, rg)
    hits = idx.refs_to(home / "Projects" / "tool" / "README.md")
    kinds = {(h.kind, os.path.basename(h.src)) for h in hits}
    assert ("path", "app.toml") in kinds
    assert ("path", "run.sh") in kinds
    assert ("symlink", "link-to-readme") in kinds
    app = next(h for h in hits if os.path.basename(h.src) == "app.toml")
    assert app.confidence == "exact" and app.line == 1 and "README.md" in app.text
    folder = idx.refs_to(home / "Projects" / "tool")
    assert ("editable", "tool.pth") in {(h.kind, os.path.basename(h.src)) for h in folder}


@pytest.mark.parametrize("rg", BACKENDS)
def test_python_imports_are_probable_and_name_matched(home, tmp_path, rg) -> None:
    idx = build(home, tmp_path, rg)
    hits = idx.refs_to(home / "Projects" / "tool" / "tool")
    imports = [h for h in hits if h.kind == "import"]
    assert {os.path.basename(h.src) for h in imports} == {"use.py"}
    assert all(h.confidence == "probable" for h in imports)
    assert not [h for h in idx.refs_to(home / "Projects" / "tool" / "README.md") if h.kind == "import"]


@pytest.mark.parametrize("rg", BACKENDS)
def test_secret_files_are_path_only(home, tmp_path, rg) -> None:
    idx = build(home, tmp_path, rg)
    secret = {os.path.basename(p) for p, _why in idx.secret_paths()}
    assert {"auth.json", "leaky.md"} <= secret
    for h in idx.refs_to(home / "Projects" / "tool" / "README.md"):
        assert "ghp_" not in h.text and "sk-" not in h.text
        if os.path.basename(h.src) == "leaky.md":
            assert h.text == "" and "path only" in h.note
    blob = json.dumps(idx.db.execute("SELECT * FROM mentions").fetchall())
    assert "ghp_" not in blob and "sk-abcdef" not in blob   # nothing credential-shaped reaches the database


def test_broken_links_are_marked(home, tmp_path) -> None:
    idx = build(home, tmp_path, False)
    hits = idx.refs_to(home / "nowhere")
    assert len(hits) == 1 and hits[0].kind == "symlink" and hits[0].note == "broken link"


def test_refs_from_lists_what_a_file_points_at(home, tmp_path) -> None:
    idx = build(home, tmp_path, False)
    out = idx.refs_from(home / ".config" / "app.toml")
    assert [h.dst for h in out] == [str(home / "Projects" / "tool" / "README.md")]
    assert idx.refs_from(home / "scripts")  # a folder: everything its files point at


def test_noise_folders_are_not_scanned(home, tmp_path) -> None:
    w(home / "node_modules" / "pkg" / "x.md", "~/Projects/tool/README.md\n")
    w(home / ".cache" / "y.md", "~/Projects/tool/README.md\n")
    idx = build(home, tmp_path, False)
    srcs = {os.path.basename(h.src) for h in idx.refs_to(home / "Projects" / "tool" / "README.md")}
    assert "x.md" not in srcs and "y.md" not in srcs


def test_files_inside_the_target_do_not_count_as_references_to_it(home, tmp_path) -> None:
    w(home / "Projects" / "tool" / "NOTES.md", "see ~/Projects/tool/README.md\n")
    idx = build(home, tmp_path, False)
    assert "NOTES.md" not in {os.path.basename(h.src) for h in idx.refs_to(home / "Projects" / "tool")}


def test_deleted_sources_are_ignored(home, tmp_path) -> None:
    idx = build(home, tmp_path, False)
    (home / ".config" / "app.toml").unlink()
    assert "app.toml" not in {os.path.basename(h.src) for h in idx.refs_to(home / "Projects" / "tool" / "README.md")}


def test_refresh_picks_up_only_changed_files(home, tmp_path) -> None:
    idx = build(home, tmp_path, False)
    time.sleep(0.05)
    w(home / "new.md", "uses ~/Projects/tool/README.md\n")
    out = idx.refresh()
    assert out["changed_files"] >= 1
    assert "new.md" in {os.path.basename(h.src) for h in idx.refs_to(home / "Projects" / "tool" / "README.md")}
    assert "app.toml" in {os.path.basename(h.src) for h in idx.refs_to(home / "Projects" / "tool" / "README.md")}


def test_group_by_folder(home, tmp_path) -> None:
    idx = build(home, tmp_path, False)
    groups = group_by_folder(idx.refs_to(home / "Projects" / "tool" / "README.md"))
    assert str(home / ".config") in groups and str(home / "scripts") in groups


def test_python_scanner_skips_binary_and_redacts(tmp_path) -> None:
    b = tmp_path / "bin.dat"
    b.write_bytes(b"\0\1\2 ~/x/y")
    t = w(tmp_path / "t.txt", "path ~/a/b and token = abcdefghijklmnopqrstuvwxyz0123\n")
    mentions, _imports, secrets = scan_files_py([b, t], tmp_path)
    assert mentions == [] and str(t) in secrets   # a line with a credential is dropped, the file marked


def test_normalise_and_secret_name_rules() -> None:
    assert common.normalise_mention("$HOME/a/b,", Path("/h")) == "/h/a/b"
    assert common.normalise_mention("${HOME}/a", Path("/h")) == "/h/a"
    assert common.is_secret_path("/x/.env.local") and not common.is_secret_path("/x/environment.py")


def test_walk_finds_links_and_secret_names(home) -> None:
    links, secrets = walk_links_and_secrets(home)
    assert {os.path.basename(s) for s, *_ in links} == {"link-to-readme", "broken-link"}
    assert any(p.endswith("auth.json") for p, _ in secrets)


def test_skip_dir_handles_dot_folders_and_nested_prefixes() -> None:
    """lstrip('./') once stripped the leading dot, so '.local/share/flatpak' never matched."""
    assert common.skip_dir(".local/share", "flatpak") and common.skip_dir(".local/share", "icons")
    assert common.skip_dir(".", ".icons") and common.skip_dir("", "node_modules")
    assert not common.skip_dir(".local/share", "opencode") and not common.skip_dir(".", ".claude")


def test_transcripts_logs_and_backups_are_not_references(home, tmp_path) -> None:
    for rel in ("chat/session.jsonl", "app/run.log", ".claude/backups/x.json.backup.123", "old/notes.md.bak"):
        w(home / rel, "talked about ~/Projects/tool/README.md here\n")
    w(home / "keep" / "notes.md", "real ~/Projects/tool/README.md reference\n")
    idx = build(home, tmp_path, False)
    srcs = {os.path.relpath(h.src, home) for h in idx.refs_to(home / "Projects" / "tool" / "README.md")}
    assert "keep/notes.md" in srcs
    assert not {s for s in srcs if s.endswith((".jsonl", ".log", ".bak")) or ".backup" in s}
    assert common.skip_file("x.jsonl") and common.skip_file("a.backup.17") and not common.skip_file("notes.md")


def test_link_chains_are_reported_as_indirect(home, tmp_path) -> None:
    """a -> b -> target: both point at the target, but only b does so directly."""
    os.symlink(home / "link-to-readme", home / "chain-link")          # chain-link -> link-to-readme -> README.md
    idx = build(home, tmp_path, False)
    by = {os.path.basename(h.src): h for h in idx.refs_to(home / "Projects" / "tool" / "README.md")
          if h.kind == "symlink"}
    assert by["link-to-readme"].note == ""
    assert by["chain-link"].note.startswith("indirect")


def test_secret_detector_ignores_words_that_merely_contain_sk_dash() -> None:
    """'task-observer-2026...' contains 'sk-' plus 20 more characters; it is a folder name, not a key."""
    assert not common.looks_secret("see ~/.claude/rip-backups/task-observer-20261115-203930")
    assert not common.looks_secret("disk-physician-20261115-203926 and risk-analysis-audit-20261115")
    assert common.looks_secret("OPENAI_KEY sk-abcdefghijklmnopqrstuvwxyz0123")
    assert common.looks_secret("key=sk-proj-abcdefghijklmnopqrstuvwxyz0123")


def test_rel_join_keeps_the_leading_dot_of_hidden_folders() -> None:
    assert common.rel_join(".", ".local") == ".local"
    assert common.rel_join("", ".local") == ".local"
    assert common.rel_join(".local", "share") == ".local/share"
    assert common.rel_join(".local/share", "icons") == ".local/share/icons"


def test_scan_levels_normal_detailed_deep(home, tmp_path) -> None:
    transcripts = ("chat/session.jsonl", "app/run.log", "old/notes.md.bak", ".claude/backups/b.md")
    caches = ("node_modules/pkg/doc.md", ".cache/tool/notes.md", "work/.venv/lib/readme.md")
    for rel in (*transcripts, *caches, ".local/share/Trash/files/gone.md"):
        w(home / rel, "talked about ~/Projects/tool/README.md here\n")
    target = home / "Projects" / "tool" / "README.md"

    def srcs(level: str) -> set[str]:
        idx = RefIndex(tmp_path / f"{level}.sqlite3", home, level=level)
        idx.build(use_rg=False)
        assert idx.scan_mode() == level
        return {os.path.relpath(h.src, home) for h in idx.refs_to(target)}

    normal, detailed, deep = srcs("normal"), srcs("detailed"), srcs("deep")
    assert not set(transcripts) & normal and not set(caches) & normal
    assert set(transcripts) <= detailed and not set(caches) & detailed     # detailed adds transcripts only
    assert set(transcripts) | set(caches) <= deep                          # deep adds the caches too
    assert normal <= detailed <= deep
    assert ".local/share/Trash/files/gone.md" not in deep                  # the Trash is never read
    assert common.skip_file("a.log") and not common.skip_file("a.log", "detailed")
    assert common.skip_dir(".claude", "backups") and not common.skip_dir(".claude", "backups", "detailed")
    assert common.skip_dir(".", "node_modules", "detailed") and not common.skip_dir(".", "node_modules", "deep")
    assert common.skip_dir(".local/share", "icons", "detailed")           # pure noise stays skipped until deep
    assert common.skip_dir(".local/share", "Trash", "deep") and common.skip_dir(".git", "objects", "deep")
    assert common.max_file_bytes("deep") > common.max_file_bytes("detailed") == common.max_file_bytes("normal")


def test_deep_scan_never_relaxes_the_credential_rule(home, tmp_path) -> None:
    w(home / "node_modules" / "x" / "leak.md", "see ~/Projects/tool/README.md and key=ghp_" + "b" * 36 + "\n")
    w(home / ".cache" / "auth.json", '{"token": "sk-abcdefghijklmnopqrstuvwxyz123456"}')
    idx = RefIndex(tmp_path / "deep.sqlite3", home, level="deep")
    idx.build(use_rg=False)
    blob = json.dumps(idx.db.execute("SELECT * FROM mentions").fetchall())
    assert "ghp_" not in blob and "sk-abcdef" not in blob
    assert {os.path.basename(p) for p, _w in idx.secret_paths()} >= {"leak.md", "auth.json"}


def test_unknown_scan_level_is_rejected(tmp_path) -> None:
    with pytest.raises(ValueError, match="scan level"):
        RefIndex(tmp_path / "x.sqlite3", tmp_path, level="thorough")
