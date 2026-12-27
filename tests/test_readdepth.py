"""Read depth: how much of a document is read (glance, standard, half, ends, full)."""
from __future__ import annotations

import pytest

from aether import readdepth
from aether.readdepth import find_keywords, read_text


def make(tmp_path, n: int = 20000, middle_word: str = "", back_matter: bool = False):
    """A document of numbered lines (~40 bytes each, ~800 KB); a marker word sits 60% of the way in."""
    lines = [f"line {i:06d} ordinary filler text goes right here" for i in range(n)]
    if middle_word:
        lines[int(n * 0.6)] += f" {middle_word}"
    body = "# Big document\n\n" + "\n".join(lines) + "\n"
    if back_matter:
        body += "\n## Index\n\nzebra, 12\nyak, 40\n"
    p = tmp_path / "big.md"
    p.write_text(body, encoding="utf-8")
    return p, n


def test_each_depth_reads_more_than_the_one_before(tmp_path) -> None:
    p, n = make(tmp_path)
    sizes = {d: read_text(p, d, ["nothing-here"]).bytes_read for d in ("glance", "standard", "half", "ends")}
    total = p.stat().st_size
    assert sizes["glance"] == 4096 and sizes["standard"] == 200_000
    assert abs(sizes["half"] - total // 2) < 100
    assert sizes["ends"] > sizes["half"] and sizes["ends"] < total


def test_ends_reads_the_first_half_and_last_quarter_but_not_the_middle(tmp_path) -> None:
    p, n = make(tmp_path)
    text = read_text(p, "ends").text
    assert f"line {0:06d}" in text and f"line {int(n * 0.45):06d}" in text      # inside the first half
    assert f"line {int(n * 0.6):06d}" not in text                                # the quarter between is skipped
    assert f"line {n - 1:06d}" in text and f"line {int(n * 0.9):06d}" in text    # the tail


def test_ends_leaves_out_a_trailing_index(tmp_path) -> None:
    p, n = make(tmp_path, back_matter=True)
    text = read_text(p, "ends").text
    assert f"line {n - 1:06d}" in text and "zebra" not in text and "## Index" not in text
    # the standard read of a short document is not trimmed: it is not an "ends" read
    short = tmp_path / "s.md"
    short.write_text("# Short\n\nbody\n\n## Index\n\nzebra\n", encoding="utf-8")
    assert "zebra" in read_text(short, "ends").text


def test_full_reads_everything_only_when_a_keyword_is_found(tmp_path) -> None:
    p, n = make(tmp_path, middle_word="Zymurgy")
    hit = read_text(p, "full", ["zymurgy"])                       # case-insensitive, found by a whole-file scan
    assert hit.depth == "full" and hit.bytes_read == p.stat().st_size and "keyword found: zymurgy" in hit.note
    assert hit.text == p.read_text(encoding="utf-8")              # byte for byte
    miss = read_text(p, "full", ["not-in-the-file"])
    assert miss.depth == "ends" and "none of the keywords" in miss.note
    assert "Zymurgy" not in miss.text                             # the marker sits in the skipped middle band
    none = read_text(p, "full")
    assert none.depth == "ends" and "--keyword" in none.note


def test_keyword_scan_finds_a_phrase_split_across_chunks(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(readdepth, "SCAN_CHUNK", 7)
    p = tmp_path / "x.txt"
    p.write_text("aaaa the quick brown fox bbbb", encoding="utf-8")
    assert find_keywords(str(p), ["quick brown", "absent phrase"]) == ["quick brown"]


def test_binary_and_unreadable_files_return_none_and_bad_depth_is_rejected(tmp_path) -> None:
    b = tmp_path / "b.bin"
    b.write_bytes(b"\x00\x01\x02" * 100)
    assert read_text(b) is None and read_text(tmp_path / "missing.md") is None
    with pytest.raises(ValueError, match="read depth"):
        read_text(b, "everything")


def test_truncated_reads_say_how_much_was_read(tmp_path) -> None:
    p, _ = make(tmp_path)
    got = read_text(p, "glance")
    assert f"read 4,096 of {p.stat().st_size:,} bytes" in got.note
