"""The few system calls the engine makes. Never a copy, never an overwrite of the user's files."""
from __future__ import annotations

import ctypes
import errno
import os
import sys
from dataclasses import replace

from aether.moves.types import Identity

RENAME_NOREPLACE = 1
_libc = ctypes.CDLL(None, use_errno=True)


class NoReplaceUnsupported(OSError):
    pass


def rename_noreplace(src_fd: int, name: str, dst_fd: int, new_name: str) -> None:
    """``renameat2`` that fails when the destination exists. There is no fallback to a plain rename."""
    if _libc.renameat2(src_fd, os.fsencode(name), dst_fd, os.fsencode(new_name), RENAME_NOREPLACE) == 0:
        return
    err = ctypes.get_errno()
    cls = NoReplaceUnsupported if err in (errno.EINVAL, errno.ENOSYS) else OSError
    raise cls(err, os.strerror(err), new_name)


def open_dir(path: str) -> int:
    return os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)


def fsync_dir(path: str) -> None:
    fd = open_dir(path)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_write(path: str, data: bytes) -> None:
    """For the engine's own journal files only."""
    tmp = f"{path}.tmp-{os.getpid()}"
    with open(tmp, "wb", opener=lambda p, f: os.open(p, f, 0o600)) as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    fsync_dir(os.path.dirname(path))


def birth_time(path: str) -> int:
    """Creation time in nanoseconds from ``statx`` (a rename keeps it), or 0 where it is not recorded."""
    buf = ctypes.create_string_buffer(256)
    # AT_FDCWD, AT_SYMLINK_NOFOLLOW, STATX_BTIME; stx_btime sits at byte 80
    if _libc.statx(-100, os.fsencode(path), 0x100, 0x800, buf) != 0:
        return 0
    if not int.from_bytes(buf.raw[0:4], sys.byteorder) & 0x800:
        return 0
    return int.from_bytes(buf.raw[80:88], sys.byteorder, signed=True) * 10**9 + \
        int.from_bytes(buf.raw[88:92], sys.byteorder)


def identity_of(st: os.stat_result) -> Identity:
    return Identity(st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_nlink, st.st_size, st.st_mtime_ns)


def identity(path: str) -> Identity:
    """All zeros when there is nothing there."""
    try:
        found = identity_of(os.lstat(path))
    except OSError:
        return Identity()
    return replace(found, btime_ns=birth_time(path))


def same(a: Identity, b: Identity) -> bool:
    keys = ("dev", "ino", "mode", "uid") if a.mode & 0o170000 == 0o040000 else \
        ("dev", "ino", "mode", "uid", "size", "mtime_ns")
    if a.btime_ns and b.btime_ns and a.btime_ns != b.btime_ns:
        return False
    return bool(a.ino) and all(getattr(a, k) == getattr(b, k) for k in keys)


def same_node(a: Identity, b: Identity) -> bool:
    if a.btime_ns and b.btime_ns and a.btime_ns != b.btime_ns:
        return False                       # same number, different file
    return bool(a.ino) and (a.dev, a.ino) == (b.dev, b.ino)
