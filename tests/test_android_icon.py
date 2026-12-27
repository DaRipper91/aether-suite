"""The Android launcher icon: three layers, as SVG sources and as VectorDrawables."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image

ICON = Path(__file__).resolve().parents[1] / "packaging/android/icon"
LAYERS = ("ic_launcher_background", "ic_launcher_foreground", "ic_launcher_monochrome")
ANDROID = "{http://schemas.android.com/apk/res/android}"


def test_svg_layers_are_108_unit_squares_without_text_or_bitmaps() -> None:
    for name in (*LAYERS, "ic_launcher_preview"):
        root = ET.parse(ICON / f"{name}.svg").getroot()
        assert root.get("viewBox") == "0 0 108 108", name
        tags = {el.tag.split("}")[1] for el in root.iter()}
        assert not tags & {"text", "image", "filter", "script"}, (name, tags)


def test_monochrome_layer_is_one_flat_colour() -> None:
    text = (ICON / "ic_launcher_monochrome.svg").read_text()
    assert "Gradient" not in text and "url(#" not in text
    colours = {c for c in ("#000", "#fff") if c in text}
    assert colours == {"#000"}


def test_vector_drawables_match_the_layers_and_the_manifest_uses_all_three() -> None:
    for name in LAYERS:
        root = ET.parse(ICON / f"res/drawable/{name}.xml").getroot()
        assert root.get(f"{ANDROID}viewportWidth") == "108" and root.get(f"{ANDROID}viewportHeight") == "108"
        assert root.get(f"{ANDROID}width") == "108dp"
    for manifest in ("ic_launcher", "ic_launcher_round"):
        root = ET.parse(ICON / f"res/mipmap-anydpi-v26/{manifest}.xml").getroot()
        assert root.tag == "adaptive-icon"
        used = {child.tag: child.get(f"{ANDROID}drawable") for child in root}
        assert used == {"background": "@drawable/ic_launcher_background",
                        "foreground": "@drawable/ic_launcher_foreground",
                        "monochrome": "@drawable/ic_launcher_monochrome"}


def test_play_store_icon_is_a_full_bleed_512_square() -> None:
    img = Image.open(ICON / "play-store-512.png").convert("RGBA")
    assert img.size == (512, 512)
    assert all(img.getpixel(p)[3] == 255 for p in ((0, 0), (511, 0), (0, 511), (511, 511), (256, 256)))
