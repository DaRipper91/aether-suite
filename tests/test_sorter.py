"""File classifier and subject extractor: kind by content, subject with sources, secrets never read."""
from __future__ import annotations

import zipfile
from pathlib import Path

from aether.sorter.classify import classify
from aether.sorter.subject import extract_subject


def w(path: Path, text: str = "", mode: int | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if mode is not None:
        path.chmod(mode)
    return path


PY = '''#!/usr/bin/env python3
"""Rebuild the Droidian boot image and flash it to the phone slot."""
import os
import agentdeck
from pathlib import Path


def build_boot_image(slot):
    return flash_slot(slot)
'''


def test_script_by_shebang_with_evidence(tmp_path) -> None:
    c = classify(w(tmp_path / "flash", PY, 0o755))              # no extension: content decides
    assert (c.kind, c.language) == ("script", "Python") and "shebang" in c.evidence[0]
    sh = classify(w(tmp_path / "go.sh", "#!/usr/bin/env bash\necho hi\n", 0o755))
    assert (sh.kind, sh.language) == ("script", "Bash")


def test_code_without_shebang_is_source_not_script(tmp_path) -> None:
    c = classify(w(tmp_path / "util.py", "def f():\n    return 1\n", 0o644))
    assert (c.kind, c.language) == ("code", "Python")
    assert classify(w(tmp_path / "run.py", "print(1)\n", 0o755)).kind == "script"   # executable bit


def test_documents_config_data_logs(tmp_path) -> None:
    assert classify(w(tmp_path / "RUNBOOK.md", "# Runbook\n\nsteps\n")).kind == "document"
    assert classify(w(tmp_path / "plain", "just some notes about things\n")).kind == "document"
    toml = classify(w(tmp_path / "c.toml", 'a = 1\n[t]\nb = "x"\n'))
    assert toml.kind == "config" and "parses as TOML" in toml.evidence[0]
    assert classify(w(tmp_path / "c.json", '{"a": 1}')).kind == "config"
    assert classify(w(tmp_path / "rows.csv", "a,b\n1,2\n")).kind == "data"
    log = "\n".join(f"2026-12-18 10:0{i}:00 INFO step {i}" for i in range(8))
    assert classify(w(tmp_path / "out", log)).kind == "log"


def test_binary_formats_are_decided_by_magic_bytes_not_names(tmp_path) -> None:
    (tmp_path / "not-a-png.txt").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 20)
    assert classify(tmp_path / "not-a-png.txt").detail == "PNG image"
    (tmp_path / "prog").write_bytes(b"\x7fELF" + b"\0" * 60)
    assert classify(tmp_path / "prog").kind == "binary"
    (tmp_path / "doc.pdf").write_bytes(b"%PDF-1.7\n" + b"x" * 20)
    assert classify(tmp_path / "doc.pdf").kind == "document"
    with zipfile.ZipFile(tmp_path / "app.apk", "w") as z:
        z.writestr("AndroidManifest.xml", "x")
    apk = classify(tmp_path / "app.apk")
    assert (apk.kind, apk.detail) == ("installer", "Android package")
    with zipfile.ZipFile(tmp_path / "x.zip", "w") as z:
        z.writestr("a", "x")
    assert classify(tmp_path / "x.zip").kind == "archive"


def test_agent_files_are_recognised(tmp_path) -> None:
    c = classify(w(tmp_path / "proj" / "AGENTS.md", "# Rules\n\nAlways verify before claiming done.\n"))
    assert c.kind == "agentic" and "agent instructions" in c.detail


def test_secret_files_are_never_read(tmp_path) -> None:
    named = classify(w(tmp_path / ".env", "TOKEN=sk-abcdefghijklmnopqrstuvwxyz0123\n"))
    assert named.kind == "secret-file" and not named.readable
    by_content = classify(w(tmp_path / "notes.txt", "my key is ghp_" + "a" * 36 + "\n"))
    assert by_content.kind == "secret-file" and not by_content.readable
    subject = extract_subject(named)
    assert subject.terms and all(t.sources == ["file name"] for t in subject.terms)
    assert subject.title == "" and "contents not read" in subject.notes[0]


def test_folder_and_missing(tmp_path) -> None:
    assert classify(tmp_path).kind == "folder"
    assert classify(tmp_path / "nope").detail == "does not exist"


def test_subject_of_a_python_script_with_sources(tmp_path) -> None:
    f = w(tmp_path / "flash_boot.py", PY, 0o755)
    names = {"agentdeck": str(tmp_path), "droidian": ""}
    s = extract_subject(classify(f), names)
    assert s.title.startswith("Rebuild the Droidian boot image")
    by = {t.word: t for t in s.terms}
    assert "boot" in by and {"file name", "docstring"} <= set(by["boot"].sources)
    assert "identifier" in by["build"].sources          # words from function names count, with their source
    assert s.local_modules == ["agentdeck"] and s.projects == ["agentdeck", "droidian"]
    assert "os" not in s.local_modules


def test_subject_of_a_markdown_document(tmp_path) -> None:
    f = w(tmp_path / "notes.md", "# Fedora Asahi kernel update\n\n## Steps\n\nRun the dnf update for the kernel, "
                                  "then reboot into the new Asahi kernel. See ~/Projects/asahi-dnf for scripts.\n")
    s = extract_subject(classify(f), {"asahi-dnf": "x"})
    assert s.title == "Fedora Asahi kernel update"
    words = [t.word for t in s.terms]
    assert "kernel" in words[:3] and "asahi" in words
    assert s.paths and s.paths[0].endswith("/Projects/asahi-dnf")


def test_common_words_are_down_weighted_when_document_frequency_is_known(tmp_path) -> None:
    f = w(tmp_path / "n.md", "# Notes\n\nthe kernel kernel kernel and the config config config for the build build\n")
    flat = extract_subject(classify(f))
    weighted = extract_subject(classify(f), doc_freq={"config": 900, "kernel": 3}, n_docs=1000)
    flat_order = [t.word for t in flat.terms]
    weighted_order = [t.word for t in weighted.terms]
    assert flat_order.index("config") < flat_order.index("kernel")        # equal counts: alphabetical tie
    assert weighted_order.index("kernel") < weighted_order.index("config")  # 'config' is in 90% of documents


def test_git_repo_is_reported(tmp_path) -> None:
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    f = w(tmp_path / "repo" / "src" / "mod.py", "x = 1\n")
    assert extract_subject(classify(f)).repo == str(tmp_path / "repo")
    assert extract_subject(classify(w(tmp_path / "loose.py", "x = 1\n"))).repo == ""


def test_code_subject_comes_from_docstrings_and_comments_not_variable_names(tmp_path) -> None:
    f = w(tmp_path / "tool.py", '"""Sync the Gemini skills folder across machines."""\n'
                                "def run(rows, src, dst, cur):\n"
                                "    # copy each skill into the shared armory folder\n"
                                "    for kind in rows:\n"
                                "        cur = str(src) + str(dst) + kind\n"
                                "    return cur\n")
    words = [t.word for t in extract_subject(classify(f)).terms]
    assert {"sync", "gemini", "skills", "armory"} <= set(words)
    assert not {"rows", "src", "dst", "cur", "str", "kind"} & set(words)


def test_config_has_no_invented_title(tmp_path) -> None:
    s = extract_subject(classify(w(tmp_path / "c.toml", 'model = "x"\n[a]\nb = 1\n')))
    assert s.title == ""


def test_sort_read_depths_see_more_of_a_long_file(tmp_path) -> None:
    p = tmp_path / "notes.md"
    filler = "filler words here. " * 30000                    # ~570 KB
    p.write_text(f"# Notes\n\n{filler}\n\n## Zymurgy\n\nzymurgy zymurgy zymurgy brewing\n", encoding="utf-8")
    c = classify(p)

    def words(depth: str, keywords=None) -> set[str]:
        return {t.word for t in extract_subject(c, depth=depth, keywords=keywords).terms}

    assert "zymurgy" not in words("glance") and "zymurgy" not in words("standard")
    assert "zymurgy" in words("ends")                          # the section sits in the last quarter
    assert "zymurgy" in words("full", ["zymurgy"])
    got = extract_subject(c, depth="glance")
    assert got.title == "Notes" and got.read.startswith("glance: 4,096 of")
