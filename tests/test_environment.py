"""Platform detection. Qt-free: every input is injected."""
from __future__ import annotations

from aether import cli, environment
from aether.environment import detect

ASAHI = 'NAME="Fedora Linux"\nID=fedora\nVARIANT="Asahi Remix"\nPRETTY_NAME="Fedora Linux Asahi Remix 42"\n'
CACHY = 'NAME="CachyOS Linux"\nID=cachyos\nID_LIKE=arch\nPRETTY_NAME="CachyOS"\n'


def test_asahi_needs_asahi_and_arm():
    assert detect(ASAHI, {}, "aarch64").target == "asahi"
    assert detect(ASAHI, {}, "x86_64").target == "other"  # a Fedora Asahi string on x86 is not Asahi


def test_cachyos():
    assert detect(CACHY, {}, "x86_64").target == "cachyos"


def test_termux_by_env():
    assert detect("", {"TERMUX_VERSION": "0.118"}, "aarch64").target == "termux"
    assert detect("", {"PREFIX": "/data/data/com.termux/files/usr"}, "aarch64").session == "android"


def test_session_detection():
    assert detect(CACHY, {"WAYLAND_DISPLAY": "wayland-0"}, "x86_64").session == "wayland"
    assert detect(CACHY, {"DISPLAY": ":0"}, "x86_64").session == "x11"
    assert detect(CACHY, {"QT_QPA_PLATFORM": "offscreen"}, "x86_64").session == "offscreen"
    assert detect(CACHY, {}, "x86_64").session == "none"


def test_unknown_system_is_other():
    assert detect("ID=debian\n", {}, "x86_64").target == "other"
    assert detect("", {}, "x86_64").target == "other"


def test_report_flags_missing_qt_on_termux():
    host = detect("", {"TERMUX_VERSION": "1"}, "aarch64")
    text = environment.format_report(host, environment.Capabilities())
    assert "NOT AVAILABLE" in text and "Termux:GUI" in text and "planned" in text


def test_check_flag_returns_0_with_qt(capsys):
    assert cli.main(["--check"]) == 0
    assert "target:" in capsys.readouterr().out


def test_check_flag_returns_1_without_qt(monkeypatch, capsys):
    monkeypatch.setattr(environment, "probe", lambda: environment.Capabilities(qt_error="ImportError: nope"))
    assert cli.main(["--check"]) == 1
    assert "NOT AVAILABLE" in capsys.readouterr().out


def test_environment_and_cli_import_no_qt():
    import pathlib
    for name in ("environment.py", "cli.py"):
        src = pathlib.Path("aether", name).read_text()
        assert "import PySide6" not in src.split("def probe")[0], name
        assert "from PySide6" not in src, name


def test_version_flag_prints_the_package_version(capsys):
    import pytest

    with pytest.raises(SystemExit) as exc:
        cli.main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.startswith("aether-suite ")
