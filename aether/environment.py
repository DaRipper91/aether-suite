"""Where is Aether running, and what can it use? Qt-free until ``probe()`` is called.

``detect()`` classifies the host (Asahi, CachyOS, Termux or other) from ``/etc/os-release``,
the environment and the CPU architecture. ``probe()`` adds what is importable or reachable
(Qt, QtWebEngine, the guest packages, Mímir). Nothing here raises: a missing piece is a
``False`` in the report, which is what ``aether --check`` prints.
"""
from __future__ import annotations

import importlib
import os
import platform
import socket
from dataclasses import dataclass, field
from pathlib import Path

TARGETS = ("asahi", "cachyos", "termux", "other")


@dataclass(frozen=True)
class Host:
    target: str
    os_name: str
    arch: str
    session: str  # wayland | x11 | offscreen | android | none


@dataclass
class Capabilities:
    qt: str = ""  # PySide6 version, or "" if it cannot be imported
    qt_error: str = ""
    webengine: bool = False
    pyte: bool = False
    termux_gui: bool = False
    guests: dict[str, bool] = field(default_factory=dict)
    mimir_running: bool = False


def _read_os_release(text: str | None) -> dict[str, str]:
    if text is None:
        for candidate in ("/etc/os-release", "/usr/lib/os-release"):
            try:
                text = Path(candidate).read_text(encoding="utf-8")
                break
            except OSError:
                continue
        else:
            return {}
    out: dict[str, str] = {}
    for line in text.splitlines():
        if "=" in line and not line.startswith("#"):
            key, _, value = line.partition("=")
            out[key.strip()] = value.strip().strip('"')
    return out


def detect(os_release: str | None = None, env: dict[str, str] | None = None,
           machine: str | None = None) -> Host:
    """Classify the host. The arguments exist so tests can inject a fake system."""
    env = dict(os.environ) if env is None else env
    arch = machine if machine is not None else platform.machine()
    info = _read_os_release(os_release)
    blob = " ".join(info.get(k, "") for k in ("ID", "ID_LIKE", "NAME", "VARIANT", "PRETTY_NAME")).lower()

    if env.get("TERMUX_VERSION") or "com.termux" in env.get("PREFIX", ""):
        target, session = "termux", "android"
    else:
        if "cachyos" in blob:
            target = "cachyos"
        elif "asahi" in blob and arch in ("aarch64", "arm64"):
            target = "asahi"
        else:
            target = "other"
        qpa = env.get("QT_QPA_PLATFORM", "")
        if qpa == "offscreen":
            session = "offscreen"
        elif env.get("XDG_SESSION_TYPE") == "wayland" or env.get("WAYLAND_DISPLAY"):
            session = "wayland"
        elif env.get("DISPLAY"):
            session = "x11"
        else:
            session = "none"
    return Host(target=target, os_name=info.get("PRETTY_NAME") or info.get("NAME") or platform.system(),
                arch=arch, session=session)


def _try_import(name: str) -> tuple[bool, str]:
    try:
        importlib.import_module(name)
    except Exception as exc:  # noqa: BLE001 - any failure to load means "not usable here"
        return False, f"{type(exc).__name__}: {exc}"
    return True, ""


def mimir_port() -> int:
    try:
        return int(os.environ.get("MIMIR_PORT", 8766))
    except ValueError:
        return 8766


def probe() -> Capabilities:
    caps = Capabilities()
    ok, err = _try_import("PySide6.QtWidgets")
    if ok:
        import PySide6

        caps.qt = PySide6.__version__
    else:
        caps.qt_error = err
    caps.webengine = ok and _try_import("PySide6.QtWebEngineWidgets")[0]
    caps.pyte = _try_import("pyte")[0]
    caps.termux_gui = _try_import("termuxgui")[0]
    caps.guests = {"hexmind": _try_import("hexmind.qt")[0] if ok else False,
                   "agentdeck": _try_import("agentdeck.qt")[0] if ok else False}
    try:
        socket.create_connection(("127.0.0.1", mimir_port()), 0.3).close()
        caps.mimir_running = True
    except OSError:
        pass
    return caps


def format_report(host: Host, caps: Capabilities) -> str:
    def mark(flag: bool) -> str:
        return "yes" if flag else "no"

    lines = [
        f"target:      {host.target}  ({host.os_name}, {host.arch}, session: {host.session})",
        f"Qt:          {caps.qt or 'NOT AVAILABLE'}",
    ]
    if caps.qt_error:
        lines.append(f"             {caps.qt_error[:160]}")
    lines += [
        f"WebEngine:   {mark(caps.webengine)}  (the Mímir tab shows a card without it)",
        f"pyte:        {mark(caps.pyte)}  (Workspace terminal)",
        f"Room guest:  {mark(caps.guests.get('hexmind', False))}  (hexmind[qt])",
        f"Deck guest:  {mark(caps.guests.get('agentdeck', False))}  (agentdeck[qt])",
        f"Mímir:       {'running' if caps.mimir_running else 'not running'} on 127.0.0.1:{mimir_port()}",
    ]
    if host.target == "termux":
        lines.append(f"Termux:GUI:  {mark(caps.termux_gui)}")
        if not caps.qt:
            lines.append("note:        the Qt window cannot run on Termux; the Termux:GUI frontend is planned.")
    return "\n".join(lines)
