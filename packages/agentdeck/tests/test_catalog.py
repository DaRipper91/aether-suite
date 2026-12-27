import os

from agentdeck import catalog, deck
from agentdeck.providers import claude


def _count_reads(monkeypatch) -> list:
    reads: list = []
    real = claude.read_frontmatter
    monkeypatch.setattr(claude, "read_frontmatter", lambda path: reads.append(path) or real(path))
    return reads


def _rows(items) -> list:
    return [(i.id, i.name, i.description, i.warnings) for i in items]


def test_a_second_load_reads_only_changed_files(home, monkeypatch) -> None:
    reads = _count_reads(monkeypatch)
    first = deck.load()
    assert reads and catalog.path().is_file()
    reads.clear()
    assert _rows(deck.load()) == _rows(first) and reads == []

    skill = next(p for p in (home / ".claude" / "skills").glob("*/SKILL.md"))
    skill.write_text("---\nname: changed\ndescription: a new description\n---\nbody\n")
    os.utime(skill, ns=(1, 1))  # an old modification time still counts as a change
    items = deck.load()
    assert reads == [skill]
    assert any(i.description == "a new description" for i in items)


def test_a_broken_catalog_is_rebuilt(home) -> None:
    first = deck.load()
    catalog.path().write_text("not json")
    assert _rows(deck.load()) == _rows(first)


def test_values_json_cannot_hold_are_not_cached(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    md = tmp_path / "SKILL.md"
    md.write_text("---\nupdated: 2026-01-02\n---\nbody\n")
    reads = _count_reads(monkeypatch)
    catalog.begin()
    assert claude.scan_frontmatter(md)[0] == claude.scan_frontmatter(md)[0]
    assert len(reads) == 2
