"""The terms table: complete, consistent with the docs, and reachable with F2."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QShortcut

from aether.terms import TERMS, render_text
from aether.ui.terms_dialog import TermsDialog, render_terms

ROOT = Path(__file__).resolve().parents[1]


def test_every_term_says_what_it_is_and_gives_an_example() -> None:
    names = [t.name for t in TERMS]
    assert len(names) == len(set(names))
    for t in TERMS:
        assert t.meaning.strip() and t.examples.strip(), t.name
    for core in ("harness", "session", "model", "agent", "subagent"):
        assert core in names


def test_harness_session_model_agent_are_kept_apart() -> None:
    by = {t.name: t for t in TERMS}
    assert "agy" in by["harness"].examples and "claude" in by["harness"].examples
    assert "cc-py" in by["agent"].examples and "not the harness" in by["agent"].not_this.lower()
    assert "Sonnet" in by["model"].examples


def test_readme_lists_every_term() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for t in TERMS:
        assert f"**{t.name}**" in readme, f"README has no entry for the term {t.name!r}"


def test_plain_text_rendering_contains_every_name() -> None:
    text = render_text()
    assert all(t.name in text for t in TERMS)


def test_dialog_shows_the_terms_and_f2_opens_it(qapp, settings, tmp_path) -> None:
    from aether.core.bus import SignalBus
    from aether.theme.tokens import Theme
    from aether.ui.main_window import AetherMainWindow

    theme = Theme(settings)
    html = render_terms(theme.hex)
    assert "harness" in html and "subagent" in html
    assert TermsDialog(theme).windowTitle().startswith("Terms")
    settings.set("general", "workspace_root", str(tmp_path))
    settings.set("general", "tour_seen", True)
    window = AetherMainWindow(settings, theme, SignalBus())
    try:
        assert "F2" in {sc.key().toString() for sc in window.findChildren(QShortcut)}
        assert any(c.label.startswith("Terms") and c.hint == "F2" for c in window._commands())
    finally:
        window.shutdown()
