from pathlib import Path

import pytest

from aether.theme.contrast import check, contrast, grade, hex_to_rgb, load_legacy_palettes, luminance, report

LEGACY = Path.home() / "Projects/Aether-legacy/aether/config/themes.py"


def test_wcag_reference_values():
    assert luminance("#000000") == 0 and luminance("#ffffff") == pytest.approx(1)
    assert contrast("#000000", "#ffffff") == pytest.approx(21)
    assert contrast("#ffffff", "#000000") == contrast("#000000", "#ffffff")  # order doesn't matter
    assert contrast("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)  # the classic "just fails AA" grey
    assert hex_to_rgb("#abc") == (0xaa, 0xbb, 0xcc)
    with pytest.raises(ValueError):
        hex_to_rgb("#12345")


def test_grades():
    assert [grade(r) for r in (21, 7, 6.99, 4.5, 4.49, 3, 2.99)] == \
        ["AAA", "AAA", "AA", "AA", "AA-large", "AA-large", "fail"]


def test_check_reads_slot0_as_text_and_slot6_as_background():
    r = check(["#ffffff", "#cccccc", "#999999", "#333333", "#222222", "#111111", "#000000"])
    assert r["passes_aa"] and r["light_to_dark"] and r["primary"] == pytest.approx(21)
    r = check(["#000000", "#111111", "#222222", "#333333", "#999999", "#cccccc", "#ffffff"])
    assert not r["light_to_dark"]  # reversed order is flagged


def test_loader_reads_without_executing(tmp_path):
    f = tmp_path / "themes.py"
    f.write_text('raise SystemExit("must not run")\n'
                 'AETHER_THEMES: dict = {"G": {"Mono": ["#ffffff", "#000", "#000", "#000", "#000", "#000", "#000"]}}\n')
    assert load_legacy_palettes(f) == {"Mono": ["#ffffff"] + ["#000"] * 6}
    assert "**1 of 1 palettes pass AA" in report(load_legacy_palettes(f))


@pytest.mark.skipif(not LEGACY.is_file(), reason="Aether-legacy checkout not present")
def test_legacy_report_covers_all_21_palettes():
    palettes = load_legacy_palettes(LEGACY)
    assert len(palettes) == 21
    text = report(palettes)
    assert text.count("\n| ") == 22  # header + 21 rows
    assert "Gunmetal Void" in text
