"""Moving to another drive: copy beside the destination, compare, publish. The caller trashes the original."""
from __future__ import annotations

import hashlib
import os
import shutil
import stat

from aether.moves import fsops


def _sha(path: str) -> str:
    with open(path, "rb", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW)) as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def entries(root: str):
    """Every path under ``root`` including itself, never through a link."""
    yield root
    if not os.path.islink(root) and os.path.isdir(root):
        with os.scandir(root) as found:
            names = sorted(e.name for e in found)
        for name in names:
            yield from entries(os.path.join(root, name))


def manifest(root: str) -> str:
    """Names, types, sizes, link targets and file contents: equal for a faithful copy."""
    out = hashlib.sha256()
    for path in entries(root):
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode):
            what = "l " + os.readlink(path)
        elif stat.S_ISDIR(st.st_mode):
            what = "d"
        elif stat.S_ISREG(st.st_mode):
            what = f"f {st.st_size} {_sha(path)}"
        else:
            raise OSError(f"{path} is not a file, folder or link")
        out.update(os.fsencode(f"{os.path.relpath(path, root)}\0{what}\0"))
    return out.hexdigest()


def sizes(root: str) -> tuple[int, str]:
    """(bytes to copy, a hard-linked file inside or "")."""
    total, linked = 0, ""
    for path in entries(root):
        st = os.lstat(path)
        if stat.S_ISREG(st.st_mode):
            total += st.st_size
            if st.st_nlink > 1:
                linked = path
    return total, linked


def discard(path: str) -> None:
    """Only for our own temporary copy."""
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path, ignore_errors=True)
    elif os.path.lexists(path):
        os.unlink(path)


def partial_path(dst: str, batch: str) -> str:
    return os.path.join(os.path.dirname(dst), f".aether-partial-{batch}-{os.path.basename(dst)}"[:200])


def publish(src: str, dst: str, batch: str) -> None:
    """Make ``dst`` a verified copy of ``src``; on any failure nothing is left behind."""
    part = partial_path(dst, batch)
    before = manifest(src)
    try:
        if os.path.islink(src):
            os.symlink(os.readlink(src), part)
        elif os.path.isdir(src):
            shutil.copytree(src, part, symlinks=True)
        else:
            with open(src, "rb") as source, open(part, "xb") as target:
                shutil.copyfileobj(source, target)
            shutil.copystat(src, part)
        for path in entries(part):
            if not os.path.islink(path):
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        if manifest(part) != before or manifest(src) != before:
            raise OSError("the copy does not match, or the original changed while copying")
        fd = fsops.open_dir(os.path.dirname(dst))
        try:
            fsops.rename_noreplace(fd, os.path.basename(part), fd, os.path.basename(dst))
            os.fsync(fd)
        finally:
            os.close(fd)
    except BaseException:
        discard(part)
        raise
