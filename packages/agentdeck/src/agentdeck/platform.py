"""Platform, terminal detection, and mobile capability helpers.

Handles Termux, Android Linux Terminal (Pixel Debian VM), and desktop terminals:
- Breakpoints and responsive dimensions
- ASCII and color mode fallbacks with environment overrides
- Universal clipboard (OSC 52 + termux-api + Linux toolchains)
- Universal URL opener (termux-open-url, xdg-open)
- Filesystem/path isolation (Termux $PREFIX, $TMPDIR)
"""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
from pathlib import Path

# Breakpoints (columns and rows)
BREAKPOINT_NARROW = 80       # Switch from side-by-side to stacked/tabbed layout
BREAKPOINT_COMPACT = 55      # Phone portrait width (collapse secondary columns)
BREAKPOINT_TINY = 45         # Minimal phone portrait width (name only)
BREAKPOINT_SHORT = 18        # Keyboard active in portrait (collapse preview)
BREAKPOINT_EXTREME_SHORT = 10  # Keyboard active in landscape


def is_termux() -> bool:
    """Return True if running inside Termux on Android."""
    return (
        "TERMUX_VERSION" in os.environ
        or "/data/data/com.termux" in os.environ.get("PREFIX", "")
        or "/data/data/com.termux" in os.environ.get("HOME", "")
        or Path("/data/data/com.termux/files/usr").exists()
    )


def is_android() -> bool:
    """Return True if running on Android (Termux or native)."""
    return (
        is_termux()
        or os.path.exists("/system/build.prop")
        or "ANDROID_ROOT" in os.environ
        or "ANDROID_DATA" in os.environ
    )


def is_pixel_terminal() -> bool:
    """Return True if running in Android Linux Terminal (Pixel Debian VM via AVF)."""
    if os.environ.get("AGENTDECK_ENV") in ("pixel", "debian_vm"):
        return True
    # Pixel Debian VM runs as a managed crosvm / AVF guest with vsock
    if Path("/dev/vsock").exists() and not is_termux() and sys.platform.startswith("linux"):
        # Check for Debian / VM hints
        try:
            issue = Path("/etc/issue").read_text().lower()
            if "debian" in issue:
                return True
        except OSError:
            pass
    return False


def is_mobile() -> bool:
    """Return True if running on a mobile environment or explicitly requested."""
    val = os.environ.get("AGENTDECK_MOBILE", "").lower()
    if val in ("1", "true", "yes", "on"):
        return True
    if val in ("0", "false", "no", "off"):
        return False
    return is_termux() or is_android() or is_pixel_terminal()


def get_terminal_size(fallback: tuple[int, int] = (80, 24)) -> tuple[int, int]:
    """Return current terminal dimensions (columns, rows)."""
    size = shutil.get_terminal_size(fallback=fallback)
    return size.columns, size.lines


def is_narrow(cols: int | None = None) -> bool:
    """Return True if column count is below the narrow breakpoint (< 80)."""
    if cols is None:
        cols, _ = get_terminal_size()
    return cols < BREAKPOINT_NARROW


def is_compact(cols: int | None = None) -> bool:
    """Return True if column count is below the compact breakpoint (< 55)."""
    if cols is None:
        cols, _ = get_terminal_size()
    return cols < BREAKPOINT_COMPACT


def is_tiny(cols: int | None = None) -> bool:
    """Return True if column count is below the tiny breakpoint (< 45)."""
    if cols is None:
        cols, _ = get_terminal_size()
    return cols < BREAKPOINT_TINY


def is_short(rows: int | None = None) -> bool:
    """Return True if row count is below the short breakpoint (< 18)."""
    if rows is None:
        _, rows = get_terminal_size()
    return rows < BREAKPOINT_SHORT


# ----------------------------------------------------------------------
# Color and ASCII Fallbacks & Overrides
# ----------------------------------------------------------------------

SYMBOLS_UNICODE: dict[str, str] = {
    "disabled": "✗",
    "favorite": "★",
    "warning": "⚠",
    "selected": "●",
    "dot": "·",
    "sync_ok": "✓",
    "sync_changed": "⇄",
    "sync_edited": "→",
    "sync_conflict": "⚠",
    "sync_orphaned": "∅",
    "sync_attention": "!",
}

SYMBOLS_ASCII: dict[str, str] = {
    "disabled": "x",
    "favorite": "*",
    "warning": "!",
    "selected": "*",
    "dot": ".",
    "sync_ok": "ok",
    "sync_changed": "<>",
    "sync_edited": "->",
    "sync_conflict": "!",
    "sync_orphaned": "x",
    "sync_attention": "!",
}


def is_ascii_mode() -> bool:
    """Determine whether ASCII fallback mode is active.

    Can be explicitly controlled via AGENTDECK_ASCII or FORCE_ASCII.
    Defaults to auto-detecting dumb/linux terminals or non-UTF-8 encodings.
    """
    for env in ("AGENTDECK_ASCII", "FORCE_ASCII"):
        if env in os.environ:
            v = os.environ[env].lower()
            return v in ("1", "true", "yes", "on")

    # If output encoding does not support utf-8, fallback to ASCII
    encoding = getattr(sys.stdout, "encoding", "") or ""
    if encoding and "utf" not in encoding.lower():
        return True

    term = os.environ.get("TERM", "").lower()
    return term in ("linux", "ascii", "vt100", "vt102", "vt220")


def get_symbol(name: str) -> str:
    """Return the display symbol according to current ASCII / Unicode mode."""
    table = SYMBOLS_ASCII if is_ascii_mode() else SYMBOLS_UNICODE
    return table.get(name, "?")


def get_color_mode() -> str:
    """Return the color capability mode: 'mono', '16', '256', or 'truecolor'."""
    override = os.environ.get("AGENTDECK_COLOR_MODE", "").lower()
    if override in ("mono", "16", "256", "truecolor"):
        return override

    if "NO_COLOR" in os.environ and os.environ["NO_COLOR"].strip() != "":
        return "mono"

    colorterm = os.environ.get("COLORTERM", "").lower()
    if colorterm in ("truecolor", "24bit"):
        return "truecolor"

    term = os.environ.get("TERM", "").lower()
    if "256color" in term:
        return "256"
    if term in ("dumb", "unknown"):
        return "mono"
    return "16"


# ----------------------------------------------------------------------
# Universal Clipboard Helpers
# ----------------------------------------------------------------------

def copy_to_clipboard(text: str, osc52: bool = True) -> bool:
    """Copy text to clipboard using OSC 52, termux-clipboard-set, or Linux tools.

    Pass osc52=False from inside a Textual app: it owns stdout and sends OSC 52 itself (App.copy_to_clipboard).
    """
    success = False

    # 1. OSC 52 ANSI escape sequence (works over SSH, tmux, Termux, Pixel Debian VM)
    try:
        b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
        is_atty = getattr(sys.stdout, "isatty", lambda: False)()
        if osc52 and is_atty:
            sys.stdout.write(f"\033]52;c;{b64}\007")
            sys.stdout.flush()
            success = True
    except Exception:
        pass

    # 2. Termux-api fallback
    if shutil.which("termux-clipboard-set"):
        try:
            subprocess.run(
                ["termux-clipboard-set"],
                input=text.encode("utf-8"),
                check=True,
                timeout=2,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except Exception:
            pass

    # 3. Standard Linux desktop/VM clipboard tools
    for tool, args in [
        ("wl-copy", []),
        ("xclip", ["-selection", "clipboard"]),
        ("xsel", ["--clipboard", "--input"]),
    ]:
        if shutil.which(tool):
            try:
                subprocess.run(
                    [tool, *args],
                    input=text.encode("utf-8"),
                    check=True,
                    timeout=2,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
            except Exception:
                continue

    return success


def get_clipboard() -> str:
    """Retrieve text from the clipboard."""
    if shutil.which("termux-clipboard-get"):
        try:
            return subprocess.check_output(
                ["termux-clipboard-get"], timeout=2
            ).decode("utf-8")
        except Exception:
            pass

    for tool, args in [
        ("wl-paste", ["--no-newline"]),
        ("xclip", ["-selection", "clipboard", "-o"]),
        ("xsel", ["--clipboard", "--output"]),
    ]:
        if shutil.which(tool):
            try:
                return subprocess.check_output([tool, *args], timeout=2).decode("utf-8")
            except Exception:
                continue

    return ""


# ----------------------------------------------------------------------
# Universal URL Opener
# ----------------------------------------------------------------------

def open_url(url: str) -> bool:
    """Open a URL in the default browser across Termux, Debian VM, and desktop."""
    for cmd in ["termux-open-url", "termux-open", "xdg-open"]:
        if shutil.which(cmd):
            try:
                subprocess.Popen(
                    [cmd, url],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
            except Exception:
                continue
    return False


# ----------------------------------------------------------------------
# Filesystem / Directory Helpers
# ----------------------------------------------------------------------

def get_prefix() -> Path:
    """Return the system prefix (e.g. $PREFIX on Termux, /usr on standard Linux)."""
    if "PREFIX" in os.environ:
        return Path(os.environ["PREFIX"])
    if is_termux():
        return Path("/data/data/com.termux/files/usr")
    return Path("/usr")


def get_tmp_dir() -> Path:
    """Return a safe writable temporary directory."""
    if "TMPDIR" in os.environ:
        p = Path(os.environ["TMPDIR"])
        if p.exists() and os.access(p, os.W_OK):
            return p
    if is_termux():
        termux_tmp = Path("/data/data/com.termux/files/usr/tmp")
        if termux_tmp.exists() and os.access(termux_tmp, os.W_OK):
            return termux_tmp
    import tempfile
    return Path(tempfile.gettempdir())
