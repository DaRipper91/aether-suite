"""Plan, check, apply, undo and recover. Nothing changes a file except ``apply`` on a confirmed plan."""
from __future__ import annotations

import os
import stat
import time
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import replace
from pathlib import Path

from aether.moves import checks, crossdrive, fsops, journal, organise, phone, pointers, rewrite, shell, trash
from aether.moves.types import (
    BatchResult,
    CopyOp,
    EditOp,
    Identity,
    Interrupted,
    Issue,
    LinkOp,
    MkdirOp,
    MoveOp,
    Op,
    PhoneCleanOp,
    PhoneCopyOp,
    Plan,
    PlanStale,
    Pointer,
    RelinkOp,
    RestoreOp,
    RmdirOp,
    StepResult,
    TrashOp,
    UnlinkOp,
    op_from_dict,
    op_to_dict,
)
from aether.moves.zones import Zones, default_zones
from aether.refs.index import RefIndex

PLAN_TTL = 15 * 60
PathLike = str | os.PathLike[str]


def _hook(stage: str, n: int) -> None:
    """Tests raise from here to stand in for a crash."""


def _abs(path: PathLike) -> str:
    return os.path.abspath(os.path.expanduser(os.fspath(path)))


def _move_op(src: str, dst: str, cls=MoveOp, **extra) -> MoveOp:
    return cls(src, dst, fsops.identity(src), fsops.identity(os.path.dirname(src)),
               fsops.identity(os.path.dirname(dst)), **extra)


def _move_or_copy(src: str, dst: str, zones: Zones, taken: set[str]) -> MoveOp:
    """A rename, or a copy when the destination is on another filesystem."""
    try:
        apart = trash.device(os.path.dirname(src)) != trash.device(os.path.dirname(dst))
        if apart and os.path.lexists(src):
            return _move_op(src, dst, CopyOp, trash=trash.reserve(src, zones.home, taken))
    except OSError:
        pass                                   # the checks say what is wrong
    return _move_op(src, dst)


def _build(kind: str, ops: list[Op], zones: Zones, busy: Iterable[str], index: RefIndex | None = None,
           origin: str = "", issues: Sequence[Issue] = (), check_pointers: bool = False) -> Plan:
    found = list(issues) + checks.check_batch(ops)
    for n, op in enumerate(ops):
        found += checks.check_op(op, zones, busy, undo=kind in ("undo", "recover"),
                                 freed=checks.freed_before(ops, n))
    refs, age, offers = [], None, []
    if check_pointers and not any(i.level == "refuse" for i in found):
        refs, warnings, age, offers = pointers.find([o for o in ops if isinstance(o, MoveOp)], index, zones)
        found += warnings
    unique = tuple(dict.fromkeys(found))
    return Plan(kind, tuple(ops), unique, tuple(refs), tuple(shell.line(o) for o in ops), age, time.time(),
                origin, offers=tuple(offers)).signed()


def with_updates(plan: Plan, ids: Collection[str] | str, *, zones: Zones | None = None,
                 busy: Iterable[str] = ()) -> Plan:
    """A new plan that also updates the chosen pointers (``"all"`` for every one offered)."""
    zones = zones or default_zones()
    wanted = {str(n) for n in range(1, len(plan.offers) + 1)} if ids == "all" else set(ids)
    chosen = [op for n, op in enumerate(plan.offers, 1) if str(n) in wanted]
    found = list(plan.issues)
    if unknown := wanted - {str(n) for n in range(1, len(plan.offers) + 1)}:
        found.append(Issue("refuse", "no-such-update", "", f"No update numbered {', '.join(sorted(unknown))}."))
    for op in chosen:
        found += checks.check_op(op, zones, busy)
    ops = plan.ops + tuple(chosen)
    return replace(plan, ops=ops, issues=tuple(dict.fromkeys(found)), shell=tuple(shell.line(o) for o in ops),
                   offers=(), plan_id="").signed()


def plan_move(sources: Sequence[PathLike], dest_dir: PathLike, *, index: RefIndex | None,
              zones: Zones | None = None, busy: Iterable[str] = ()) -> Plan:
    dest, zones, taken = _abs(dest_dir), zones or default_zones(), set()
    ops = [_move_or_copy(s, os.path.join(dest, os.path.basename(s)), zones, taken) for s in map(_abs, sources)]
    return _build("move", ops, zones, busy, index, check_pointers=True)


def plan_rename(source: PathLike, new_name: str, *, index: RefIndex | None, zones: Zones | None = None,
                busy: Iterable[str] = ()) -> Plan:
    src = _abs(source)
    bad = [Issue("refuse", "bad-name", new_name, "A name cannot hold a slash or be empty.")] \
        if "/" in new_name or "\0" in new_name or new_name in ("", ".", "..") else []
    ops = [] if bad else [_move_op(src, os.path.join(os.path.dirname(src), new_name))]
    return _build("rename", ops, zones or default_zones(), busy, index, issues=bad, check_pointers=True)


def plan_trash(sources: Sequence[PathLike], *, index: RefIndex | None, zones: Zones | None = None,
               busy: Iterable[str] = ()) -> Plan:
    zones, taken, ops, bad = zones or default_zones(), set(), [], []
    for src in map(_abs, sources):
        try:
            ops.append(_move_op(src, trash.reserve(src, zones.home, taken), TrashOp))
        except OSError as exc:
            bad.append(Issue("refuse", "source-missing", src, f"Cannot be read: {exc}"))
    return _build("trash", ops, zones, busy, index, issues=bad, check_pointers=True)


def plan_mkdir(parent: PathLike, name: str, *, zones: Zones | None = None) -> Plan:
    folder = _abs(parent)
    bad = [Issue("refuse", "bad-name", name, "A name cannot hold a slash or be empty.")] \
        if "/" in name or "\0" in name or name in ("", ".", "..") else []
    ops = [] if bad else [MkdirOp(os.path.join(folder, name), fsops.identity(folder))]
    return _build("mkdir", ops, zones or default_zones(), (), issues=bad)


def plan_phone_copy(sources: Sequence[PathLike], dest_dir: PathLike, *, index: RefIndex | None = None,
                    zones: Zones | None = None, busy: Iterable[str] = ()) -> Plan:
    """Copy to a folder on a mounted phone. Trashing each original afterwards is offered, never assumed."""
    dest, zones = _abs(dest_dir), zones or default_zones()
    srcs = [_abs(s) for s in sources]
    ops = [PhoneCopyOp(s, os.path.join(dest, os.path.basename(s)), fsops.identity(s)) for s in srcs]
    plan = _build("phone-copy", ops, zones, busy)
    if not plan.ok:
        return plan
    total = [phone.survey(s) for s in srcs]
    issues = list(plan.issues)
    if sum(t.bytes for t in total) > phone.MAX_BYTES or sum(t.entries for t in total) > phone.MAX_ENTRIES:
        issues.append(Issue("refuse", "phone-too-big", "", "Over 2 GiB or 20,000 files and folders in one go."))
    taken: set[str] = set()
    offers, rows = [], []
    for src in srcs:
        try:
            offers.append(_move_op(src, trash.reserve(src, zones.home, taken), TrashOp))
        except OSError:
            continue
        rows.append(Pointer(src, None, "trash-original", "", "after every copy has been checked", str(len(offers))))
    if offers:                                   # what would be left pointing at a trashed original
        rows += [replace(ref, id="") for ref in pointers.find(offers, index, zones)[0]]
    return replace(plan, issues=tuple(issues), pointers=tuple(rows), offers=tuple(offers), plan_id="").signed()


def plan_organise(folder: PathLike, *, zones: Zones | None = None, busy: Iterable[str] = ()) -> Plan:
    """Link each repo's duplicate instruction files to its ``AGENTS.md``. Differing files are left."""
    zones = zones or default_zones()
    found = organise.look(_abs(folder), zones)
    notes = [Issue("info", "differs", p, "It says something different from AGENTS.md, so it is left alone.")
             for p in found.differs]
    return _build("organise", found.ops, zones, busy, issues=notes)


def _moved_since(op: Op) -> list[Issue]:
    """The identities recorded in the plan still hold."""
    def stale(code: str, path: str) -> list[Issue]:
        return [Issue("refuse", code, path, "It changed after the plan was made.")]

    if isinstance(op, MoveOp):
        if not fsops.same(op.src_id, fsops.identity(op.src)):
            return stale("source-changed", op.src)
        parents = [(os.path.dirname(op.src), op.src_parent_id)]
        if not isinstance(op, TrashOp):         # the Trash folders may not exist yet
            parents.append((os.path.dirname(op.dst), op.dst_parent_id))
        for path, was in parents:
            if not fsops.same_node(was, fsops.identity(path)):
                return stale("parent-changed", path)
    elif isinstance(op, PhoneCopyOp):
        if not fsops.same(op.src_id, fsops.identity(op.src)):
            return stale("source-changed", op.src)
    elif not isinstance(op, RelinkOp | EditOp | PhoneCleanOp):   # those are compared by content
        if not fsops.same_node(op.parent_id, fsops.identity(os.path.dirname(op.path))):
            return stale("parent-changed", os.path.dirname(op.path))
        if isinstance(op, RmdirOp) and not fsops.same_node(op.path_id, fsops.identity(op.path)):
            return stale("source-changed", op.path)
    return []


def _new_warnings(found: list[Issue], acks: Collection[str]) -> list[Issue]:
    """Warnings that appeared since the plan was shown, so nobody has accepted them."""
    return [i for i in found if i.needs_ack and i.code not in acks]


def validate(plan: Plan, *, zones: Zones | None = None, busy: Iterable[str] = (),
             acks: Collection[str] | None = None) -> list[Issue]:
    """What stops the plan now. With ``acks``, a warning not among them stops it too."""
    zones = zones or default_zones()
    if time.time() - plan.created_at > PLAN_TTL:
        return [Issue("refuse", "plan-expired", "", "The plan is over 15 minutes old. Make it again.")]
    out = [i for i in plan.issues if i.level == "refuse"] + checks.check_batch(list(plan.ops))
    for n, op in enumerate(plan.ops):
        out += _moved_since(op) or checks.check_op(op, zones, busy, undo=plan.kind in ("undo", "recover"),
                                                   freed=checks.freed_before(plan.ops, n))
    return [i for i in out if i.level == "refuse"] + ([] if acks is None else _new_warnings(out, acks))


def _open_parent(path: str, was) -> int:
    fd = fsops.open_dir(path)
    if not fsops.same_node(was, fsops.identity_of(os.fstat(fd))):
        os.close(fd)
        raise OSError(f"{path} was swapped for another folder")
    return fd


def _rename(src: str, dst: str, src_parent_id: Identity, dst_parent_id: Identity | None, n: int) -> None:
    """One atomic change, on parent folders held open so they cannot be swapped under it."""
    fds: list[int] = []
    try:
        fds.append(_open_parent(os.path.dirname(src), src_parent_id))
        fds.append(_open_parent(os.path.dirname(dst), dst_parent_id) if dst_parent_id
                   else fsops.open_dir(os.path.dirname(dst)))
        _hook("before-syscall", n)
        fsops.rename_noreplace(fds[0], os.path.basename(src), fds[1], os.path.basename(dst))
        for fd in fds:
            os.fsync(fd)
    finally:
        for fd in fds:
            os.close(fd)


def _to_trash(src: str, dst: str, src_parent_id: Identity, n: int) -> None:
    trash.prepare(dst, src)
    try:
        _rename(src, dst, src_parent_id, None, n)
    except OSError:
        trash.forget(dst)
        raise


def _execute(op: Op, n: int, folder: Path, cancel: Callable[[], bool] = lambda: False,
             progress: Callable[[str], None] = lambda name: None,
             checked: dict[str, str] | None = None) -> None:
    if isinstance(op, PhoneCopyOp):
        def note(rel: str, kind: str) -> None:
            record = {"phase": "made"} if kind == "made" else {"phase": "entry", "kind": kind}
            journal.append(folder.parent, folder.name, {"n": n, "rel": rel, **record})

        _hook("before-syscall", n)
        digest = phone.copy(op, note, cancel, progress)
        _remember(folder.parent, folder.name, op.src, digest, checked)
    elif isinstance(op, PhoneCleanOp):
        _hook("before-syscall", n)
        phone.clean(op)
    elif isinstance(op, TrashOp):
        _to_trash(op.src, op.dst, op.src_parent_id, n)
    elif isinstance(op, CopyOp):
        trash.prepare(op.trash, op.src)               # before copying: fail while nothing has changed
        try:
            crossdrive.publish(op.src, op.dst, folder.name)
            _hook("copied", n)
            try:
                _rename(op.src, op.trash, op.src_parent_id, None, n)
            except OSError:
                if crossdrive.manifest(op.dst) == crossdrive.manifest(op.src):
                    crossdrive.discard(op.dst)            # our own copy; the original is untouched
                raise
        except OSError:
            trash.forget(op.trash)
            raise
    elif isinstance(op, MoveOp):
        _rename(op.src, op.dst, op.src_parent_id, op.dst_parent_id, n)
        if isinstance(op, RestoreOp):
            trash.forget(op.src)
    elif isinstance(op, RelinkOp):
        tmp = f"{op.link}.aether-link-{folder.name}"
        os.symlink(op.new, tmp)
        try:
            _hook("before-syscall", n)
            if os.readlink(op.link) != op.old:
                raise OSError(f"{op.link} changed")
            os.replace(tmp, op.link)
        finally:
            if os.path.islink(tmp):
                os.unlink(tmp)
        fsops.fsync_dir(os.path.dirname(op.link))
    elif isinstance(op, EditOp):
        _rewrite_file(op, n, folder)
    elif isinstance(op, LinkOp | UnlinkOp):
        fd = _open_parent(os.path.dirname(op.path), op.parent_id)
        try:
            _hook("before-syscall", n)
            name = os.path.basename(op.path)
            if isinstance(op, LinkOp):
                os.symlink(op.target, name, dir_fd=fd)          # fails if anything is there
            elif os.readlink(name, dir_fd=fd) == op.target:
                os.unlink(name, dir_fd=fd)
            else:
                raise OSError(f"{op.path} changed")
            os.fsync(fd)
        finally:
            os.close(fd)
    else:
        fd = _open_parent(os.path.dirname(op.path), op.parent_id)
        try:
            _hook("before-syscall", n)
            (os.mkdir if isinstance(op, MkdirOp) else os.rmdir)(os.path.basename(op.path), dir_fd=fd)
            os.fsync(fd)
        finally:
            os.close(fd)


def _remember(root: Path, batch: str, src: str, digest: str, checked: dict[str, str] | None) -> None:
    """What was verified on the phone, so a later Trash step can tell if the original changed since."""
    journal.append(root, batch, {"phase": "checked", "src": src, "sha": digest})
    if checked is not None:
        checked[src] = digest


def _changed_since_copy(op: Op, checked: dict[str, str]) -> list[Issue]:
    if not isinstance(op, TrashOp) or op.src not in checked:
        return []
    try:
        if phone.fingerprint(op.src) == checked[op.src]:
            return []
    except OSError:
        pass
    return [Issue("refuse", "source-changed", op.src, "It changed after it was copied, so it stays.")]


def _rewrite_file(op: EditOp, n: int, folder: Path) -> None:
    data = rewrite.read(op.file)
    new = rewrite.read(op.restore) if op.restore else rewrite.replaced(data, op.hunks)
    if rewrite.sha(data) != op.sha_before or rewrite.sha(new) != op.sha_after:
        raise OSError(f"{op.file} changed")
    (folder / "snap").mkdir(mode=0o700, exist_ok=True)
    fsops.atomic_write(str(folder / "snap" / str(n)), data)          # what undo puts back
    mode = stat.S_IMODE(os.lstat(op.file).st_mode)
    tmp = f"{op.file}.aether-tmp-{folder.name}"
    with open(tmp, "xb", opener=lambda p, f: os.open(p, f, 0o600)) as fh:
        fh.write(new)
        os.fchmod(fh.fileno(), mode)
        fh.flush()
        os.fsync(fh.fileno())
    try:
        _hook("before-syscall", n)
        os.replace(tmp, op.file)
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)
    fsops.fsync_dir(os.path.dirname(op.file))


def _result_path(op: Op) -> str:
    if isinstance(op, MoveOp | PhoneCopyOp | PhoneCleanOp):
        return op.dst
    if isinstance(op, RelinkOp):
        return op.link
    return op.file if isinstance(op, EditOp) else op.path


def apply(plan: Plan, *, confirm: str, acks: Collection[str] = (), journal_root: Path | None = None,
          on_step: Callable[[StepResult], None] = lambda r: None, zones: Zones | None = None,
          busy: Iterable[str] = (), cancel: Callable[[], bool] = lambda: False,
          on_progress: Callable[[str], None] = lambda name: None) -> BatchResult:
    root = journal_root or journal.default_root()
    zones, busy = zones or default_zones(), list(busy)
    if confirm != plan.plan_id or plan.signed().plan_id != plan.plan_id:
        raise PlanStale([Issue("refuse", "not-confirmed", "", "This is not the plan that was shown.")])
    if missing := plan.acks_needed - set(acks):
        left = ", ".join(sorted(missing))
        raise PlanStale([Issue("refuse", "not-acknowledged", "", f"Warnings not accepted: {left}")])
    with journal.locked(root) as mine:
        if not mine:
            raise PlanStale([Issue("refuse", "busy", "", "Another batch is running.")])
        if problems := validate(plan, zones=zones, busy=busy, acks=acks):
            raise PlanStale(problems)
        batch = journal.new_batch(root, plan)
        steps: list[StepResult] = []
        leftovers = False
        checked: dict[str, str] = {}
        if plan.origin:                             # copies verified before an interruption
            for r in journal.records(root, plan.origin):
                if r.get("phase") == "checked":
                    _remember(root, batch, r["src"], r["sha"], checked)
        for n, op in enumerate(plan.ops):
            # checked again right before this step: earlier steps and other programs may have changed things
            refused = _moved_since(op) or _changed_since_copy(op, checked)
            if not refused:
                again = checks.check_op(op, zones, busy, plan.kind in ("undo", "recover"))
                refused = [i for i in again if i.level == "refuse"] or _new_warnings(again, acks)
            if refused:
                journal.append(root, batch, {"n": n, "phase": "refused", "code": refused[0].code})
                steps.append(StepResult(n, op, "failed", refused[0].message))
                break
            journal.append(root, batch, {"n": n, "phase": "begin", "op": op_to_dict(op)})
            _hook("begun", n)
            try:
                _execute(op, n, root / batch, cancel, on_progress, checked)
            except phone.Leftovers as exc:          # no "failed" record: recovery has work to do
                if isinstance(op, PhoneCleanOp) and plan.origin:
                    pass                            # nothing new was written; the first batch stays open
                else:
                    leftovers = True
                    if plan.origin and plan.kind == "recover":
                        _settle(root, plan.origin, plan.kind)      # this batch takes over from it
                steps.append(StepResult(n, op, "failed", str(exc)))
                break
            except OSError as exc:
                journal.append(root, batch, {"n": n, "phase": "failed", "errno": exc.errno})
                steps.append(StepResult(n, op, "failed", str(exc)))
                break
            _hook("changed", n)
            journal.append(root, batch, {"n": n, "phase": "end", "post": vars(fsops.identity(_result_path(op)))})
            steps.append(StepResult(n, op, "done"))
            on_step(steps[-1])
        steps += [StepResult(n, op, "skipped") for n, op in enumerate(plan.ops) if n >= len(steps)]
        complete = all(s.status == "done" for s in steps)
        if not leftovers:
            journal.set_state(root, batch, "closed")
        # a batch with steps left to sort out by hand stays open until it is dismissed
        if complete and plan.origin and "reconcile-conflict" not in plan.acks_needed:
            _settle(root, plan.origin, plan.kind)
        journal.prune(root)
    return BatchResult(batch, tuple(steps), complete)


def _settle(root: Path, origin: str, kind: str) -> None:
    journal.set_state(root, origin, "closed" if kind == "recover" else "undone")
    earlier = journal.load_plan(root, origin)
    if earlier.kind == "undo" and earlier.origin:       # an interrupted undo, now finished
        journal.set_state(root, earlier.origin, "undone")


# --- after the fact ---------------------------------------------------------------------------
def _steps(root: Path, batch: str) -> tuple[dict[int, dict], set[int], set[int]]:
    """(op number -> begin record, numbers finished, numbers that failed)."""
    begun, ended, failed = {}, set(), set()
    for r in journal.records(root, batch):
        if r.get("phase") == "begin":
            begun[r["n"]] = r
        elif r.get("phase") == "end":
            ended.add(r["n"])
        elif r.get("phase") == "failed":
            failed.add(r["n"])
    return begun, ended, failed


def _verdict(op: Op) -> str:
    """For a step that began and never reported: what the disk says happened."""
    if isinstance(op, PhoneCopyOp | PhoneCleanOp):
        return "not done"                           # the phone is not looked at until a recovery is planned
    if isinstance(op, CopyOp):
        here, there = fsops.identity(op.src), os.path.lexists(op.dst)
        if fsops.same(op.src_id, here) and not there:
            return "not done"
        return "done" if there and not here.ino else "conflict"       # both present: the user decides
    if isinstance(op, LinkOp | UnlinkOp):
        ours = os.path.islink(op.path) and os.readlink(op.path) == op.target
        if ours:
            return "done" if isinstance(op, LinkOp) else "not done"
        if not os.path.lexists(op.path):
            return "not done" if isinstance(op, LinkOp) else "done"
        return "conflict"
    if isinstance(op, RelinkOp):
        target = os.readlink(op.link) if os.path.islink(op.link) else None
        return "done" if target == op.new else "not done" if target == op.old else "conflict"
    if isinstance(op, EditOp):
        try:
            found = rewrite.sha(rewrite.read(op.file))
        except OSError:
            return "conflict"
        return "done" if found == op.sha_after else "not done" if found == op.sha_before else "conflict"
    if isinstance(op, MoveOp):
        src, dst = fsops.identity(op.src), fsops.identity(op.dst)
        if fsops.same(op.src_id, src) and not dst.ino:
            return "not done"
        if fsops.same_node(op.src_id, dst) and not src.ino:
            return "done"
        return "conflict"
    there = os.path.lexists(op.path)
    if isinstance(op, MkdirOp):
        if not there:
            return "not done"
        return "done" if os.path.isdir(op.path) and not os.path.islink(op.path) and not os.listdir(op.path) \
            else "conflict"
    if not there:
        return "done"
    return "not done" if fsops.same_node(op.path_id, fsops.identity(op.path)) else "conflict"


def pending_recovery(journal_root: Path | None = None) -> list[Interrupted]:
    """Batches a crash left open. Records what the disk shows; changes none of the user's files."""
    root = journal_root or journal.default_root()
    out = []
    with journal.locked(root) as mine:
        if not mine:
            return []
        for batch in journal.batches(root):
            if journal.state(root, batch) != "open":
                continue
            plan = journal.load_plan(root, batch)
            begun, ended, failed = _steps(root, batch)
            done, not_done, conflict = [], [], []
            for n, op in enumerate(plan.ops):
                if n in ended:
                    done.append(n)
                elif n in begun and n not in failed:
                    step = op_from_dict(begun[n]["op"])
                    verdict = _verdict(step)
                    for kind, attr, tag in ((EditOp, "file", "tmp"), (RelinkOp, "link", "link")):
                        if isinstance(step, kind):                   # our own temporary file
                            crossdrive.discard(f"{getattr(step, attr)}.aether-{tag}-{batch}")
                    if isinstance(step, CopyOp):                     # our own half-made copy
                        crossdrive.discard(crossdrive.partial_path(step.dst, batch))
                        if verdict == "not done":
                            trash.forget(step.trash)
                    elif isinstance(step, TrashOp) and verdict == "not done":
                        trash.forget(step.dst)
                    elif isinstance(step, RestoreOp) and verdict == "done":
                        trash.forget(step.src)
                    if verdict == "done":
                        journal.append(root, batch, {"n": n, "phase": "end",
                                                     "post": vars(fsops.identity(_result_path(op)))})
                        done.append(n)
                    else:
                        (not_done if verdict == "not done" else conflict).append(n)
                else:
                    not_done.append(n)
            out.append(Interrupted(batch, tuple(done), tuple(not_done), tuple(conflict)))
    return out


def dismiss(batch_id: str, journal_root: Path | None = None) -> None:
    """The user sorted an interrupted batch out by hand. ValueError for an unknown batch."""
    journal.set_state(journal_root or journal.default_root(), batch_id, "closed")


def last_undoable(journal_root: Path | None = None) -> str | None:
    """The newest batch with something left to take back. Undos themselves are not undone."""
    root = journal_root or journal.default_root()
    for batch in reversed(journal.batches(root)):
        if journal.state(root, batch) in ("undone", "rolled-back"):
            continue
        plan, ended = journal.load_plan(root, batch), _steps(root, batch)[1]
        if plan.kind == "undo" or all(isinstance(plan.ops[n], PhoneCopyOp | PhoneCleanOp) for n in ended):
            continue                                # nothing ran, or nothing here to take back
        return batch
    return None


def plan_undo(batch_id: str, *, journal_root: Path | None = None, zones: Zones | None = None) -> Plan:
    root = journal_root or journal.default_root()
    zones = zones or default_zones()
    # an interrupted batch may hold a change with no "end" record, which a plain undo would leave behind
    if any(journal.state(root, b) == "open" for b in journal.batches(root)):
        why = "A batch was interrupted. Sort it out first: aether moves recover"
        return _build("undo", [], zones, (), issues=[Issue("refuse", "interrupted-use-recover", "", why)])
    return _reverse(batch_id, root, zones)


def _reverse(batch_id: str, root: Path, zones: Zones, issues: Sequence[Issue] = ()) -> Plan:
    def no(code: str, path: str, message: str) -> None:
        issues.append(Issue("refuse", code, path, message))

    def keep(path: str, message: str) -> None:       # the rest can still be undone, if that is accepted
        issues.append(Issue("warn", "edited-since", path, message, True))

    issues = list(issues)
    ops: list[Op] = []
    if batch_id != last_undoable(root):
        no("undo-not-latest", "", "Only the newest batch can be undone.")
        return _build("undo", ops, zones, (), issues=issues)
    plan = journal.load_plan(root, batch_id)
    posts = {r["n"]: r["post"] for r in journal.records(root, batch_id) if r.get("phase") == "end"}
    taken: set[str] = set()
    for n in sorted(posts, reverse=True):
        op, post = plan.ops[n], posts[n]
        freed = checks.freed_before(ops, len(ops))
        now = fsops.identity(_result_path(op))
        was = Identity(**post)
        ours = fsops.same_node(was, now)
        if ours and not was.btime_ns and not stat.S_ISDIR(was.mode):     # no creation time to tell them apart
            ours = (was.size, was.mtime_ns) == (now.size, now.mtime_ns)
        if isinstance(op, PhoneCopyOp):
            issues.append(Issue("warn", "phone-copy-stays", op.dst, "The copy on the phone is not removed.", True))
        elif isinstance(op, TrashOp):
            if not now.ino and fsops.same_node(op.src_id, fsops.identity(op.src)):
                continue
            if not ours or trash.original_of(op.dst) != op.src:
                no("undo-trash-gone", op.src, "It is no longer in the Trash.")
            elif os.path.lexists(op.src) and op.src not in freed:
                no("undo-blocked", op.src, "Something new is at the old place.")
            else:
                ops.append(_move_op(op.dst, op.src, RestoreOp))
        elif isinstance(op, MoveOp):
            if not isinstance(op, CopyOp) and not now.ino and fsops.same_node(op.src_id, fsops.identity(op.src)):
                continue                                                  # already back
            if not ours:
                no("undo-changed", op.dst, "What was moved is no longer there.")
            elif os.path.lexists(op.src) and op.src not in freed:
                no("undo-blocked", op.src, "Something new is at the old place.")
            elif not isinstance(op, CopyOp) and \
                    not fsops.same_node(op.src_parent_id, fsops.identity(os.path.dirname(op.src))):
                no("undo-parent-gone", os.path.dirname(op.src), "The old folder is gone.")
            else:
                ops.append(_move_or_copy(op.dst, op.src, zones, taken))
        elif isinstance(op, LinkOp):
            if not os.path.lexists(op.path):
                continue
            if os.path.islink(op.path) and os.readlink(op.path) == op.target:
                ops.append(UnlinkOp(op.path, op.target, fsops.identity(os.path.dirname(op.path))))
            else:
                no("undo-changed", op.path, "It is no longer the link that was made.")
        elif isinstance(op, RelinkOp):
            target = os.readlink(op.link) if os.path.islink(op.link) else None
            if target == op.new:
                ops.append(RelinkOp(op.link, op.link, op.new, op.old, fsops.identity(op.link)))
            elif target != op.old:
                keep(op.link, "The link was changed since; it is left as it is.")
        elif isinstance(op, EditOp):
            try:
                found = rewrite.sha(rewrite.read(op.file))
            except OSError:
                found = ""
            if found == op.sha_after:
                ops.append(EditOp(op.file, op.file, fsops.identity(op.file), op.sha_after,
                                  op.sha_before, (), str(root / batch_id / "snap" / str(n))))
            elif found != op.sha_before:
                keep(op.file, "The file was edited since; it is left as it is.")
        elif isinstance(op, MkdirOp):
            if not now.ino:
                continue
            if not ours:
                no("undo-changed", op.path, "It is no longer the folder that was made.")
            else:
                ops.append(RmdirOp(op.path, now, fsops.identity(os.path.dirname(op.path))))
    return _build("undo", ops, zones, (), origin=batch_id, issues=issues)


def plan_recover(batch_id: str, action: str, *, journal_root: Path | None = None,
                 zones: Zones | None = None) -> Plan:
    """``finish`` the steps an interrupted batch never ran, or ``rollback`` the ones it did."""
    root = journal_root or journal.default_root()
    zones = zones or default_zones()
    found = next((i for i in pending_recovery(root) if i.batch_id == batch_id), None)
    if found is None:
        return _build("recover", [], zones, (),
                      issues=[Issue("refuse", "not-interrupted", "", "That batch was not interrupted.")])
    by_hand = [Issue("warn", "reconcile-conflict", "", "Some steps need sorting out by hand.", True)] \
        if found.conflict else []
    plan = journal.load_plan(root, batch_id)
    half: dict[int, list[tuple[str, str]]] = {}      # step -> names a phone copy recorded before making them
    records = journal.records(root, batch_id)
    made = {(r["n"], r["rel"]) for r in records if r.get("phase") == "made"}
    for r in records:
        if r.get("phase") == "entry" and r["n"] in found.not_done:
            sure = "" if (r["n"], r["rel"]) in made else "?"
            half.setdefault(r["n"], []).append((r["rel"], r["kind"] + sure))
    cleans = {n: PhoneCleanOp(plan.ops[n].src, plan.ops[n].dst, tuple(entries)) for n, entries in half.items()}
    if action == "rollback":
        if cleans:                                   # trashing comes after every copy, so nothing else ran
            return _build("recover", list(cleans.values()), zones, (), origin=batch_id, issues=by_hand)
        return _reverse(batch_id, root, zones, by_hand)
    ops, issues = [], []
    for n in found.not_done:
        op = plan.ops[n]
        if isinstance(op, PhoneCopyOp):
            if not fsops.same(op.src_id, fsops.identity(op.src)):
                issues.append(Issue("refuse", "source-changed", op.src, "It changed since the batch was made."))
            if n in cleans:
                ops.append(cleans[n])
            ops.append(replace(op, src_id=fsops.identity(op.src)))
        elif isinstance(op, PhoneCleanOp):
            ops.append(op)
        elif isinstance(op, MoveOp):
            if not fsops.same(op.src_id, fsops.identity(op.src)):
                issues.append(Issue("refuse", "source-changed", op.src, "It changed since the batch was made."))
            extra = {"trash": op.trash} if isinstance(op, CopyOp) else {}
            ops.append(_move_op(op.src, op.dst, type(op), **extra))
        elif isinstance(op, RelinkOp | EditOp):
            ops.append(op)
        elif isinstance(op, LinkOp | UnlinkOp):
            ops.append(replace(op, parent_id=fsops.identity(os.path.dirname(op.path))))
        elif isinstance(op, MkdirOp):
            ops.append(MkdirOp(op.path, fsops.identity(os.path.dirname(op.path))))
        else:
            ops.append(RmdirOp(op.path, fsops.identity(op.path), fsops.identity(os.path.dirname(op.path))))
    # finishing an undo is still an undo, so it is not itself offered for undoing
    kind = "undo" if plan.kind == "undo" else "recover"
    return _build(kind, ops, zones, (), origin=batch_id, issues=issues + by_hand)
