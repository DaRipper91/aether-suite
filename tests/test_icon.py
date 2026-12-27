"""The desktop icon: shipped in the package, set on the app, installed by the packages."""
from __future__ import annotations

from pathlib import Path

from PIL import Image

from aether.app import DESKTOP_FILE_NAME, ICON_PATH

ROOT = Path(__file__).resolve().parents[1]
SIZES = (16, 24, 32, 48, 64, 128, 256, 512)


def test_app_icon_is_a_real_transparent_png():
    assert ICON_PATH.is_file()
    img = Image.open(ICON_PATH)
    assert img.size == (512, 512) and img.mode == "RGBA"
    # a rounded square on a transparent ground: corners clear, centre opaque
    assert img.getpixel((1, 1))[3] == 0 and img.getpixel((510, 510))[3] == 0
    assert img.getpixel((256, 256))[3] == 255


def test_hicolor_sizes_exist_with_the_right_dimensions():
    for size in SIZES:
        path = ROOT / "packaging/linux/icons/hicolor" / f"{size}x{size}/apps/{DESKTOP_FILE_NAME}.png"
        assert Image.open(path).size == (size, size), path


def test_desktop_entry_names_the_icon_and_window_class():
    text = (ROOT / "packaging/linux/io.github.daripper91.aether.desktop").read_text()
    assert f"Icon={DESKTOP_FILE_NAME}" in text and f"StartupWMClass={DESKTOP_FILE_NAME}" in text


def test_identity_sets_window_icon_and_desktop_file_name(qapp):
    from aether.app import apply_identity

    apply_identity(qapp)
    assert not qapp.windowIcon().isNull()
    assert qapp.desktopFileName() == DESKTOP_FILE_NAME
    assert qapp.applicationName() == "Aether"
