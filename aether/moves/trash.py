"""The freedesktop Trash: the home one, or ``.Trash-<uid>`` at the top of another drive."""
from __future__ import annotations

import contextlib
import os
import time
import urllib.parse
from pathlib import Path

MARK = "X-Aether=1"          # in an info file: Aether put this there


def _existing(path: str) -> str:
    while not os.path.lexists(path):
        path = os.path.dirname(path)
    return path


def device(path: str) -> int:
    """The device ``path`` is on, or would be made on."""
    return os.lstat(_existing(path)).st_dev


def folder_for(src: str, home: str) -> str:
    """The Trash on the same filesystem as ``src``."""
    data = os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    home_trash = os.path.join(data, "Trash")
    dev = device(os.path.dirname(src))
    if device(home_trash) == dev:
        return home_trash
    top = os.path.dirname(src)
    while top != "/" and device(os.path.dirname(top)) == dev:
        top = os.path.dirname(top)
    return os.path.join(top, f".Trash-{os.getuid()}")


def reserve(src: str, home: str, taken: set[str]) -> str:
    """A free name in files/ *and* info/, not already given to an earlier step of this plan."""
    root = folder_for(src, home)
    base = os.path.basename(src)
    stem, suffix = os.path.splitext(base)
    name, n = base, 1
    while True:
        dst = os.path.join(root, "files", name)
        if dst not in taken and not os.path.lexists(dst) and not os.path.lexists(info_path(dst)):
            taken.add(dst)
            return dst
        n += 1
        name = f"{stem}.{n}{suffix}"


def info_path(dst: str) -> str:
    files, name = os.path.split(dst)
    return os.path.join(os.path.dirname(files), "info", name + ".trashinfo")


def linked(dst: str) -> str:
    """A part of the Trash holding ``dst`` that cannot be trusted, or "".

    No part may be a link. A drive's ``.Trash-<uid>`` must also be ours and closed to others' writes,
    or whoever made it first could read or remove what goes in."""
    files = os.path.dirname(dst)
    root = os.path.dirname(files)
    shared = os.path.basename(root).startswith(".Trash-")
    for part in (root, files, os.path.dirname(info_path(dst))):
        if os.path.islink(part) or (os.path.lexists(part) and not os.path.isdir(part)):
            return part
        if shared and os.path.isdir(part):
            st = os.stat(part)
            if st.st_uid != os.getuid() or st.st_mode & 0o022:
                return part
    return ""


def writable(dst: str) -> bool:
    """Whether the Trash folders for ``dst`` can be written or made."""
    return all(os.access(_existing(os.path.dirname(p)), os.W_OK | os.X_OK) for p in (dst, info_path(dst)))


def prepare(dst: str, original: str) -> None:
    """Make the folders and claim the name by creating its info file. Never overwrites one."""
    if part := linked(dst):
        raise OSError(f"{part} is not a safe Trash folder")
    root = os.path.dirname(os.path.dirname(dst))
    Path(os.path.dirname(root)).mkdir(parents=True, exist_ok=True)
    for folder in (root, os.path.dirname(dst), os.path.dirname(info_path(dst))):
        Path(folder).mkdir(mode=0o700, parents=True, exist_ok=True)
    text = (f"[Trash Info]\nPath={urllib.parse.quote(original)}\n"
            f"DeletionDate={time.strftime('%Y-%m-%dT%H:%M:%S')}\n{MARK}\n")
    fd = os.open(info_path(dst), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, os.fsencode(text))
        os.fsync(fd)
    finally:
        os.close(fd)


def forget(dst: str) -> None:
    """Remove the info file of something that is no longer (or never got) in the Trash."""
    if not os.path.lexists(dst):
        with contextlib.suppress(FileNotFoundError):
            os.unlink(info_path(dst))


def original_of(dst: str) -> str:
    """The path the info file records, or ""."""
    try:
        for line in Path(info_path(dst)).read_text(errors="surrogateescape").splitlines():
            if line.startswith("Path="):
                return urllib.parse.unquote(line[5:])
    except OSError:
        pass
    return ""
