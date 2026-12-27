"""Copy to a phone mounted over sshfs (docs/PHONE-COPY-PLAN.md). No Qt.

The phone's storage rejects ``renameat2`` and links, so a copy cannot be made under a temporary name and
published. Instead each name is journalled, then created with ``O_EXCL`` or ``mkdir`` (neither can
overwrite), written, and read back. Device and inode numbers are not stable there, so nothing relies on
them. The only files ever removed are ones this code wrote and can still match against the original."""
from __future__ import annotations

import contextlib
import errno
import hashlib
import os
import re
import stat
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from aether.moves import crossdrive
from aether.moves.types import Issue, PhoneCleanOp, PhoneCopyOp
from aether.moves.zones import Zones, under
from aether.refs.common import is_secret_path, looks_secret

STORAGE = "storage/emulated/0"
MAX_BYTES = 2 * 1024**3
MAX_ENTRIES = 20_000
MAX_SCANNED = 1_000_000             # files up to this size are also searched for credential-shaped text
BAD_CHARS = frozenset('"*:<>?\\|')
CHUNK = 1 << 20
LISTED = 50                         # paths named for each kind of problem; the rest are counted
# credential files whose names the reference index does not treat as secret
SECRET_HERE = re.compile(r"(^|/)(\.git-credentials|\.pgpass|\.config/gh/hosts\.yml|\.docker/config\.json|"
                         r"logins\.json|key4\.db|Login Data|Cookies)$")
MOUNTINFO = "/proc/self/mountinfo"

Note = Callable[[str, str], None]
Stop = Callable[[], bool]
Progress = Callable[[str], None]


class Cancelled(OSError):
    pass


class Leftovers(OSError):
    """The copy failed and could not be fully taken back. The batch stays open for recovery."""


def _hook(stage: str, n: int) -> None:
    """Tests raise from here to stand in for a failure."""


def mounts() -> list[str]:
    """Where sshfs filesystems are mounted."""
    try:
        lines = Path(MOUNTINFO).read_text(errors="surrogateescape").splitlines()
    except OSError:
        return []
    found = []
    for line in lines:
        left, _, right = line.partition(" - ")
        if right.split()[:1] == ["fuse.sshfs"]:
            found.append(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), left.split()[4]))
    return found


def storage_of(path: str) -> str:
    """The phone storage folder that holds ``path`` (or is it), or ""."""
    for mount in mounts():
        base = os.path.join(mount, STORAGE)
        if under(path, base):
            return base
    return ""


def _target(dst: str, rel: str) -> str:
    return dst if rel == "." else os.path.join(dst, rel)


# --- checks ---------------------------------------------------------------------------------------
def _gone(path: str) -> bool:
    """Known not to be there. A dead link answers every call with an error, which is not "gone"."""
    try:
        os.lstat(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return False


def _bad_name(name: str) -> bool:
    try:
        size = len(name.encode("utf-8"))
    except UnicodeEncodeError:
        return True
    return size > 255 or any(c in BAD_CHARS or unicodedata.category(c) == "Cc" for c in name)


def _fold(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


@dataclass
class Survey:
    bytes: int
    entries: int
    issues: list[Issue]


def survey(src: str) -> Survey:
    """Everything that would be copied, and what stops it or needs a yes."""
    found: dict[str, list[Issue]] = {}
    total = count = 0
    names: set[str] = set()

    def add(code: str, path: str, message: str, level: str = "refuse") -> None:
        found.setdefault(code, []).append(Issue(level, code, path, message, level == "warn"))

    for path in crossdrive.entries(src):
        count += 1
        if count > MAX_ENTRIES:
            add("phone-too-big", src, f"More than {MAX_ENTRIES:,} files and folders.")
            break
        name = os.path.basename(path)
        if _bad_name(name):
            add("phone-bad-name", path, "Android does not accept this name.")
        folded = os.path.join(os.path.dirname(path), _fold(name))
        if folded in names:
            add("phone-case-collision", path, "Two names here differ only in capitals or accents.")
        names.add(folded)
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode):
            add("phone-symlink", path, "The phone cannot hold links.")
        elif stat.S_ISDIR(st.st_mode):
            if name == ".git":
                add("phone-git-folder", path, "A git folder can hold credentials, and other apps on the phone "
                                              "can read it.", "warn")
        elif not stat.S_ISREG(st.st_mode):
            add("phone-special-file", path, "Sockets, pipes and devices are not copied.")
        else:
            total += st.st_size
            if st.st_mode & 0o111:
                add("phone-exec-lost", path, "The phone does not keep the executable bit.", "warn")
            if is_secret_path(path) or SECRET_HERE.search(path):
                add("phone-secret", path, "Its name says it holds credentials, and other apps on the phone "
                                          "could read it.")
            elif st.st_size <= MAX_SCANNED:
                with open(path, "rb") as fh:
                    if looks_secret(fh.read().decode("utf-8", "replace")):
                        add("phone-looks-secret", path, "Something in it looks like a password or key.", "warn")
        if total > MAX_BYTES:
            add("phone-too-big", src, "Over 2 GiB.")
            break
    issues = []
    for code, same in found.items():             # a yes covers only what was shown, so show each path
        issues += same[:LISTED]
        if len(same) > LISTED:
            issues.append(Issue(same[0].level, code, src, f"and {len(same) - LISTED} more like that",
                                same[0].needs_ack))
    return Survey(total, count, issues)


def _copy_issues(op: PhoneCopyOp, zones: Zones, freed: set[str]) -> list[Issue]:
    def no(code: str, path: str, message: str) -> list[Issue]:
        return [Issue("refuse", code, path, message)]

    base, parent = storage_of(op.dst), os.path.dirname(op.dst)
    if not base or op.dst == base:
        return no("phone-not-mounted", op.dst, "That is not in the storage of a mounted phone.")
    if refused := [i for i in zones.check(op.src, False) if i.level == "refuse"]:
        return refused
    if not os.path.lexists(op.src):
        return no("source-missing", op.src, "It is no longer there.")
    if os.path.realpath(parent) != parent or not os.path.isdir(parent):
        return no("dest-parent-missing", parent, "That folder is not on the phone.")
    name = os.path.basename(op.dst)
    try:
        there = {_fold(n) for n in os.listdir(parent)}
        if _fold(name) in there and op.dst not in freed:
            return no("dest-exists", op.dst, "Something with that name is already on the phone.")
        return survey(op.src).issues
    except OSError as exc:
        return no("unreadable-subtree", op.src, f"Cannot read all of it: {exc}")


def check(op: PhoneCopyOp | PhoneCleanOp, zones: Zones, freed: set[str]) -> list[Issue]:
    if isinstance(op, PhoneCopyOp):
        return _copy_issues(op, zones, freed)
    base = storage_of(op.dst)
    if not base or op.dst == base:
        return [Issue("refuse", "phone-not-mounted", op.dst, "Connect the phone first: that is where the "
                                                             "half-copied files are.")]
    if any(os.path.isabs(rel) or ".." in rel.split("/") for rel, _kind in op.entries):
        return [Issue("refuse", "bad-name", op.dst, "The record of this copy cannot be trusted.")]
    try:
        stays = kept(op)
    except OSError as exc:
        return [Issue("refuse", "phone-unreadable", op.dst, f"The phone cannot be read just now: {exc}")]
    if stays:
        more = f" and {len(stays) - 1} more" if len(stays) > 1 else ""
        return [Issue("warn", "phone-left", stays[0], f"Not what Aether was writing, so it stays{more}.", True)]
    return []


# --- copying --------------------------------------------------------------------------------------
def _stop(cancelled: Stop) -> None:
    if cancelled():
        raise Cancelled("cancelled")


def _snapshot(src: str, cancelled: Stop) -> list[tuple[str, str]]:
    """(relative name, "" for a folder or the file's sha256), parents before children."""
    out = []
    for path in crossdrive.entries(src):
        _stop(cancelled)
        mode = os.lstat(path).st_mode
        if stat.S_ISDIR(mode):
            digest = ""
        elif stat.S_ISREG(mode):
            digest = crossdrive._sha(path)
        else:
            raise OSError(f"{path} is not a file or folder")
        out.append((os.path.relpath(path, src), digest))
    return out


def _write(src: str, fd: int, cancelled: Stop) -> None:
    with open(fd, "wb") as out, open(src, "rb", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW)) as fh:
        while chunk := fh.read(CHUNK):
            _stop(cancelled)
            out.write(chunk)
        out.flush()
        os.fsync(out.fileno())
        # so reading it back asks the phone, not this computer's cache
        os.posix_fadvise(out.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)


def fingerprint(src: str) -> str:
    """Every name and file content under ``src``, to tell whether it is still what was copied."""
    return hashlib.sha256(repr(_snapshot(src, lambda: False)).encode("utf-8", "surrogateescape")).hexdigest()


def _remove(made: list[tuple[str, bool]]) -> list[str]:
    """Take back what this run created. Returns what could not be removed."""
    for path, folder in reversed(made):
        with contextlib.suppress(OSError):
            (os.rmdir if folder else os.unlink)(path)
    return [path for path, _folder in made if not _gone(path)]


def copy(op: PhoneCopyOp, note: Note, cancelled: Stop, progress: Progress) -> str:
    """Make ``op.dst`` a verified copy of ``op.src`` and return the original's ``fingerprint``.
    On failure, take back what was made."""
    made: list[tuple[str, bool]] = []
    pending = ""
    try:
        before = _snapshot(op.src, cancelled)
        for n, (rel, digest) in enumerate(before):
            _stop(cancelled)
            source, target = _target(op.src, rel), _target(op.dst, rel)
            note(rel, "f" if digest else "d")             # recorded before the name exists
            pending = target
            progress(os.path.basename(target))
            if not digest:
                os.mkdir(target)
                made.append((target, True))
                note(rel, "made")
            else:
                fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o660)
                made.append((target, False))
                _hook("created", n)
                note(rel, "made")                         # only now is the name known to be ours
                _write(source, fd, cancelled)
                st = os.lstat(source)
                with contextlib.suppress(OSError):
                    os.utime(target, ns=(st.st_atime_ns, st.st_mtime_ns))
            pending = ""
            _hook("wrote", n)
        for rel, digest in before:
            _stop(cancelled)
            if digest and crossdrive._sha(_target(op.dst, rel)) != digest:
                raise OSError(f"{_target(op.dst, rel)} does not read back as the original")
        if _snapshot(op.src, cancelled) != before:
            raise OSError("the original changed while it was being copied")
        if not storage_of(op.dst):
            raise OSError("the phone was disconnected")
        return hashlib.sha256(repr(before).encode("utf-8", "surrogateescape")).hexdigest()
    except OSError as exc:
        stuck = _remove(made)
        unsure = pending and exc.errno != errno.EEXIST and pending not in dict(made) and not _gone(pending)
        if stuck or unsure or ((made or pending) and not storage_of(op.dst)):
            raise Leftovers(f"{exc}. Half-copied files may be on the phone: use Interrupted… or "
                            "`aether moves recover`") from exc
        raise


# --- clearing up after an interrupted copy --------------------------------------------------------
def _ours(target: str, source: str, confirmed: bool) -> bool:
    """``target`` holds nothing but the start of ``source``, so removing it loses no bytes. A name that
    was recorded but never confirmed as made is only ours while it is empty. Raises when the phone
    cannot be read."""
    st = os.lstat(target)
    if not stat.S_ISREG(st.st_mode) or (st.st_size and not confirmed):
        return False
    try:
        if not stat.S_ISREG(os.lstat(source).st_mode):
            return False
    except FileNotFoundError:
        return False
    with open(target, "rb") as here, open(source, "rb") as there:
        while chunk := here.read(CHUNK):
            if there.read(len(chunk)) != chunk:
                return False
    return True


def _listed(folder: str) -> list[str]:
    try:
        return [os.path.join(folder, n) for n in os.listdir(folder)]
    except FileNotFoundError:
        return []


def kept(op: PhoneCleanOp) -> list[str]:
    """Which of the recorded names would be left on the phone. ``kind`` is "d" or "f", with "?" when
    the name was never confirmed as made."""
    ours = {_target(op.dst, rel) for rel, _kind in op.entries}
    stays: list[str] = []
    for rel, kind in op.entries:
        target = _target(op.dst, rel)
        if _gone(target):
            continue
        if kind[0] == "f":
            if not _ours(target, _target(op.src, rel), kind == "f"):
                stays.append(target)
        else:
            stays += [p for p in _listed(target) if p not in ours]
    return stays


def clean(op: PhoneCleanOp) -> None:
    """Remove what ``kept`` does not list. Anything that cannot be checked or removed raises, so the
    record of it is not thrown away."""
    try:
        for rel, kind in reversed(op.entries):
            target = _target(op.dst, rel)
            if _gone(target):
                continue
            if kind[0] == "d":
                try:
                    os.rmdir(target)                    # only an empty folder goes
                except OSError as exc:
                    if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST, errno.ENOTDIR):
                        raise
            elif _ours(target, _target(op.src, rel), kind == "f"):
                os.unlink(target)
    except OSError as exc:
        raise Leftovers(f"could not clear up on the phone: {exc}") from exc
    if not storage_of(op.dst):
        raise Leftovers("the phone was disconnected while clearing up")
