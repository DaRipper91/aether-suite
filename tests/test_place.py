"""Where a file belongs: references, folder profiles, duplicates, and the honest fallback."""
from __future__ import annotations

from pathlib import Path

from aether.sorter.classify import classify
from aether.sorter.place import place
from aether.sorter.subject import extract_subject


def w(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def home_with_projects(tmp_path: Path) -> Path:
    for i, words in enumerate(("kernel bootloader flashing partition", "bootloader partition images fastboot",
                               "flashing kernel partition recovery")):
        w(tmp_path / "Projects" / "phone" / f"n{i}.md", f"# {words}\n\n{words} for the handset device\n")
        w(tmp_path / "Projects" / "cooking" / f"n{i}.md", "# sourdough starter\n\nflour water salt oven crumb\n")
    return tmp_path


def run(home: Path, file: Path, names: dict[str, str] | None = None):
    c = classify(file)
    return place(file, c, extract_subject(c, names or {}), names or {}, home=home, cache=home / "cache.json")


def test_a_note_goes_to_the_folder_whose_files_share_its_words(tmp_path: Path) -> None:
    home = home_with_projects(tmp_path)
    note = w(home / "Downloads" / "x.md", "# bootloader partition notes\n\nflashing the kernel with fastboot\n")
    got = run(home, note)
    assert got.suggestions[0].folder == str(home / "Projects" / "phone")
    assert "bootloader" in got.suggestions[0].reasons[-1] and got.suggestions[0].neighbours
    assert (home / "cache.json").exists() and note.exists()                  # nothing was moved


def test_an_import_beats_words_and_a_copy_is_reported(tmp_path: Path) -> None:
    home = home_with_projects(tmp_path)
    body = "# sourdough starter\n\nflour water salt oven crumb\n"
    got = run(home, w(home / "Downloads" / "copy.md", body))
    assert got.suggestions[0].duplicates
    script = w(home / "Downloads" / "s.py", "import phone\n# sourdough flour water salt oven crumb\n")
    got = run(home, script, {"phone": str(home / "Projects" / "phone")})
    assert got.suggestions[0].folder.endswith("phone") and "imports `phone`" in got.suggestions[0].reasons[0]


def test_no_match_suggests_a_new_folder_and_agent_files_are_left_alone(tmp_path: Path) -> None:
    home = home_with_projects(tmp_path)
    got = run(home, w(home / "Downloads" / "z.md", "# tax invoices\n\nreceipts mortgage accountant\n"))
    assert not got.suggestions and got.new_folder.startswith(str(home / "Documents"))
    got = run(home, w(home / "Downloads" / "AGENTS.md", "rules"))
    assert not got.suggestions and "organiser" in got.notes[0]


def test_credential_files_never_enter_a_profile(tmp_path: Path) -> None:
    home = home_with_projects(tmp_path)
    w(home / "Projects" / "phone" / "notes.md", "token = abcdefghijklmnopqrstuvwxyz123 zebrafish")
    run(home, w(home / "Downloads" / "x.md", "# a\n\nbootloader partition\n"))
    assert "zebrafish" not in (home / "cache.json").read_text()
