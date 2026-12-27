"""Document similarity: part splitting, exact and near matches, diffs, conflicts, heading drift."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from aether.docsim.parts import jaccard, shingles, split_parts, words_of
from aether.docsim.similar import by_document, similar_to, word_diff
from aether.docsim.store import DocStore


def w(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


RULES = """\
---
name: demo
description: a demonstration skill that exists only for the tests
---
# Rules

Always run the full test suite before claiming a task is complete.

- Never use pkill against the opencode service or its background processes.
- Prefer small commits with a clear message that explains the reason for the change.

## Style

Keep documentation comments and licensing headers unless the user asks to change them.

```bash
git fetch origin && git rebase origin/main
```
"""


def test_split_parts_labels_headings_and_kinds() -> None:
    parts = split_parts(RULES)
    kinds = [(p.kind, p.heading) for p in parts]
    assert kinds[0] == ("frontmatter", "")
    assert ("paragraph", "rules") in kinds and ("item", "rules") in kinds and ("paragraph", "style") in kinds
    assert ("code", "style") in kinds
    assert sum(1 for p in parts if p.kind == "item") == 2          # each list item is its own part
    assert all(len(p.words) >= 4 for p in parts)                   # very short parts are dropped


def test_normalisation_ignores_case_markup_and_punctuation() -> None:
    a = words_of("**Always** run the `tests`, first!")
    b = words_of("always run the TESTS first")
    assert a == b


def test_jaccard_and_shingles() -> None:
    x, y = shingles(words_of("one two three four five six")), shingles(words_of("one two three four five seven"))
    assert 0 < jaccard(x, y) < 1 and jaccard(x, x) == 1.0 and jaccard(set(), x) == 0.0


def test_word_diff_marks_dropped_and_added_words() -> None:
    d = word_diff(("never", "use", "rm", "rf"), ("never", "use", "rm", "rf", "on", "home"))
    assert d == "never use rm rf {+on home+}"
    assert "[-always-] {+never+}" in word_diff(("always", "x"), ("never", "x"))


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "home"
    w(root / "a" / "AGENTS.md", RULES)
    w(root / "b" / "AGENTS.md", RULES)                                                      # identical copy
    w(root / "c" / "AGENTS.md", RULES.replace("Always run the full test suite",
                                              "Always run the complete test suite"))        # reworded one part
    w(root / "d" / "AGENTS.md", RULES.replace("Always run the full test suite before claiming a task is complete.",
                                              "Never run any test suite before claiming a task is complete."))
    w(root / "e" / "other.md", "# Rules\n\nThis paragraph shares nothing with the other documents in this tree.\n")
    w(root / "node_modules" / "x" / "AGENTS.md", RULES)                                     # noise: not indexed
    s = DocStore(tmp_path / "docs.sqlite3", root)
    s.build()
    return s, root


def test_identical_near_and_opposite_parts_are_found(store) -> None:
    s, root = store
    reports = similar_to(s, str(root / "a" / "AGENTS.md"))
    docs = {os.path.relpath(p, root): c for p, c in by_document(reports).items()}
    assert "node_modules/x/AGENTS.md" not in docs
    assert docs["b/AGENTS.md"]["same"] == len(reports) and docs["b/AGENTS.md"]["near"] == 0
    assert docs["c/AGENTS.md"]["near"] == 1 and docs["c/AGENTS.md"]["same"] == len(reports) - 1
    assert docs["d/AGENTS.md"]["conflict"] == 1                    # always vs never on the same sentence
    first = next(r for r in reports if r.part.text.startswith("Always run"))
    near = next(m for m in first.matches if m.path.endswith("c/AGENTS.md"))
    assert near.kind == "near" and "[-full-] {+complete+}" in near.diff and not near.conflict
    assert any(m.conflict for m in first.matches if m.path.endswith("d/AGENTS.md"))


def test_same_heading_different_content_is_reported(tmp_path) -> None:
    root = tmp_path / "h"
    w(root / "one.md", "# Install\n\nRun the installer script and then restart the whole service afterwards.\n\n"
                       "# Usage\n\nOpen the application and choose a project folder from the recent list.\n")
    w(root / "two.md", "# Install\n\nDownload the archive from the releases page and unpack it by hand.\n\n"
                       "# Usage\n\nOpen the application and choose a project folder from the recent list.\n")
    s = DocStore(tmp_path / "d.sqlite3", root)
    s.build()
    reports = similar_to(s, str(root / "one.md"))
    install = next(r for r in reports if r.part.heading == "install")
    assert [m.kind for m in install.matches] == ["heading-differs"]
    usage = next(r for r in reports if r.part.heading == "usage")
    assert usage.matches[0].kind == "same"


def test_refresh_picks_up_edits_and_removals(store) -> None:
    s, root = store
    import time
    time.sleep(0.05)
    (root / "b" / "AGENTS.md").unlink()
    w(root / "c" / "AGENTS.md", RULES)                                  # c becomes identical
    out = s.refresh()
    assert out["removed"] == 1 and out["changed"] >= 1
    docs = {os.path.relpath(p, root): c for p, c in by_document(similar_to(s, str(root / "a" / "AGENTS.md"))).items()}
    assert "b/AGENTS.md" not in docs and docs["c/AGENTS.md"]["near"] == 0


def test_secret_named_and_binary_files_are_not_indexed(tmp_path) -> None:
    root = tmp_path / "h"
    w(root / "token.md", "# Notes\n\nthis document has a secret looking file name so it is never read.\n")
    (root / "bin.md").write_bytes(b"\0\1\2 binary data pretending to be text in a markdown file here")
    w(root / "ok.md", "# Notes\n\nthis is an ordinary document with enough words to be a part.\n")
    s = DocStore(tmp_path / "d.sqlite3", root)
    assert s.build()["documents"] == 1


def test_bundled_documents_are_left_out_unless_asked_for(tmp_path) -> None:
    root = tmp_path / "h"
    text = "# Notes\n\nthis is an ordinary document with enough words to count as a part.\n"
    w(root / "mine" / "a.md", text)
    w(root / ".codex" / "plugins" / "cache" / "x" / "b.md", text)
    w(root / ".gemini" / "extensions" / "y" / "c.md", text)
    w(root / ".local" / "share" / "app" / "d.md", text)
    normal = DocStore(tmp_path / "1.sqlite3", root)
    assert normal.build()["documents"] == 1 and normal.scan_mode() == "normal"
    assert DocStore(tmp_path / "2.sqlite3", root, level="detailed").build()["documents"] == 4


def test_symlinks_are_not_counted_as_copies(tmp_path) -> None:
    root = tmp_path / "h"
    real = w(root / "master.md", "# Rules\n\nAlways verify the result before you say a task is done.\n")
    os.symlink(real, root / "AGENTS.md")
    w(root / "copy" / "AGENTS.md", real.read_text())                # a genuine second copy
    s = DocStore(tmp_path / "d.sqlite3", root)
    assert s.build()["documents"] == 2                              # the link is not a document of its own
    docs = by_document(similar_to(s, str(real)))
    assert list(docs) == [str(root / "copy" / "AGENTS.md")]


def test_document_counts_do_not_depend_on_the_display_cap(tmp_path) -> None:
    root = tmp_path / "h"
    text = "# Rules\n\nAlways verify the result before you say a task is done.\n"
    w(root / "me.md", text)
    for i in range(30):
        w(root / f"copy{i:02d}" / "AGENTS.md", text)
    s = DocStore(tmp_path / "d.sqlite3", root)
    s.build()
    reports = similar_to(s, str(root / "me.md"), per_part=5)
    assert len(reports[0].matches) == 5                              # only 5 are shown
    assert reports[0].family["same"] == 30                           # but all 30 are counted
    assert len(by_document(reports)) == 30 and all(c["same"] == 1 for c in by_document(reports).values())


def test_a_long_section_is_not_counted_as_many_differences(tmp_path) -> None:
    """Six paragraphs under one heading, five identical and one reworded: that is ONE difference, not 30."""
    root = tmp_path / "h"
    paras = ["Always run the complete unit test suite locally before opening any pull request for review.",
             "Keep every commit small and write a message that explains the reason for the change.",
             "Never store passwords, tokens or private keys inside the repository history at all.",
             "Document each public function with a docstring describing its inputs and its return value.",
             "Rebase your branch onto the main branch before merging so concurrent work is not lost.",
             "Review the generated manifest for drift whenever a file under the catalog folder changes."]
    w(root / "mine.md", "# Rules\n\n" + "\n\n".join(paras) + "\n")
    changed = list(paras)
    changed[2] = "Completely different guidance about releases: tag, sign and publish only from the main branch."
    w(root / "other.md", "# Rules\n\n" + "\n\n".join(changed) + "\n")
    s = DocStore(tmp_path / "d.sqlite3", root)
    s.build()
    counts = by_document(similar_to(s, str(root / "mine.md")))[str(root / "other.md")]
    assert counts["same"] == 5 and counts["heading-differs"] == 1


def test_deep_scan_reads_more_formats_and_dependency_folders(tmp_path) -> None:
    root = tmp_path / "h"
    text = "# Notes\n\nthis is an ordinary document with enough words to count as a part.\n"
    w(root / "mine" / "a.md", text)
    w(root / "mine" / "b.rst", text)                                   # a format only the deep scan reads
    w(root / "mine" / "node_modules" / "pkg" / "README.md", text)      # a folder only the deep scan enters
    w(root / ".local" / "share" / "Trash" / "files" / "gone.md", text)  # never read, at any level
    counts = {}
    for level in ("normal", "detailed", "deep"):
        st = DocStore(tmp_path / f"{level}.sqlite3", root, level=level)
        counts[level] = st.build()["documents"]
        assert st.scan_mode() == level
    assert counts == {"normal": 1, "detailed": 1, "deep": 3}


def test_unknown_scan_level_is_rejected(tmp_path) -> None:
    with pytest.raises(ValueError, match="scan level"):
        DocStore(tmp_path / "x.sqlite3", tmp_path, level="thorough")


def test_docs_read_depth_changes_what_is_indexed_and_is_remembered(tmp_path) -> None:
    root = tmp_path / "h"
    head = "# Rules\n\nAlways verify the result before you say a task is done.\n\n"
    filler = "\n\n".join(f"Filler paragraph number {i} talks about nothing in particular today." for i in range(3000))
    tail = "\n\n## Closing\n\nNever forget to rebase onto the main branch before opening a pull request.\n"
    w(root / "long.md", head + filler + tail)
    glance = DocStore(tmp_path / "g.sqlite3", root, read="glance")
    standard = DocStore(tmp_path / "s.sqlite3", root, read="standard")
    ends = DocStore(tmp_path / "e.sqlite3", root, read="ends")
    counts = {name: st.build()["parts"] for name, st in (("glance", glance), ("standard", standard), ("ends", ends))}
    assert counts["glance"] < counts["standard"] < counts["ends"]
    assert glance.read_mode() == "glance" and ends.read_mode() == "ends"
    with pytest.raises(ValueError, match="read depth"):
        DocStore(tmp_path / "x.sqlite3", root, read="everything")
