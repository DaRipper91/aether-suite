"""Asking KDE Connect for a paired phone's storage, over the session bus with ``busctl``. No Qt.

Listing phones only talks to the daemon on this computer. ``storage`` mounts the phone, so it is called
only when the user asks to copy something there."""
from __future__ import annotations

import json
import os
import subprocess

from aether.moves import phone

SERVICE = "org.kde.kdeconnect"
DAEMON = ("/modules/kdeconnect", "org.kde.kdeconnect.daemon")


class Unavailable(RuntimeError):
    pass


def _call(path: str, interface: str, method: str, *args: str, timeout: float = 5.0) -> list:
    try:
        done = subprocess.run(["busctl", "--user", "--json=short", "call", SERVICE, path, interface, method, *args],
                              capture_output=True, text=True, timeout=timeout, check=True)
        return json.loads(done.stdout)["data"] if done.stdout.strip() else []
    except (OSError, subprocess.SubprocessError, ValueError, KeyError) as exc:
        said = getattr(exc, "stderr", "") or str(exc)
        raise Unavailable(f"KDE Connect did not answer: {said.strip()}") from exc


def phones() -> dict[str, str]:
    """Paired devices that are reachable now: id -> name. Empty without KDE Connect."""
    try:
        found = _call(*DAEMON, "deviceNames", "bb", "true", "true")[0]
    except (Unavailable, IndexError):
        return {}
    return {k: v for k, v in found.items() if k.replace("_", "").replace("-", "").isalnum()}


def storage(device: str) -> str:
    """Mount the phone if need be and return its storage folder."""
    path, interface = f"{DAEMON[0]}/devices/{device}/sftp", f"{SERVICE}.device.sftp"
    if not _call(path, interface, "isMounted")[0] and not _call(path, interface, "mountAndWait", timeout=60)[0]:
        said = _call(path, interface, "getMountError")
        raise Unavailable(f"The phone's storage could not be mounted: {said[0] if said else 'no reason given'}")
    found = os.path.join(_call(path, interface, "mountPoint")[0].rstrip("/"), phone.STORAGE)
    if phone.storage_of(found) != found or not os.path.isdir(found):
        raise Unavailable("The phone mounted, but its storage is not where Android keeps it. Unlock the phone "
                          "and check KDE Connect's permission to read files.")
    return found
