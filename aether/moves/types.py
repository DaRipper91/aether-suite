"""The data a move plan is made of. No I/O."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, replace
from typing import Literal

Level = Literal["refuse", "warn", "info"]


@dataclass(frozen=True)
class Identity:
    """From ``lstat``. Files and links compare size and mtime too; a folder's change with its contents."""
    dev: int = 0
    ino: int = 0
    mode: int = 0
    uid: int = 0
    nlink: int = 0
    size: int = 0
    mtime_ns: int = 0
    btime_ns: int = 0        # creation time, 0 when unknown; tells a reused inode number apart


@dataclass(frozen=True)
class Issue:
    level: Level
    code: str
    path: str
    message: str
    needs_ack: bool = False


@dataclass(frozen=True)
class MoveOp:
    src: str
    dst: str
    src_id: Identity
    src_parent_id: Identity
    dst_parent_id: Identity


@dataclass(frozen=True)
class MkdirOp:
    path: str
    parent_id: Identity


@dataclass(frozen=True)
class RmdirOp:               # only ever the undo of a MkdirOp, on an empty folder
    path: str
    path_id: Identity
    parent_id: Identity


@dataclass(frozen=True)
class TrashOp(MoveOp):       # ``dst`` is the name reserved in a Trash's files/ folder
    pass


@dataclass(frozen=True)
class RestoreOp(MoveOp):     # only ever the undo of a TrashOp; ``src`` is in a Trash
    pass


@dataclass(frozen=True)
class CopyOp(MoveOp):        # to another drive: copy, verify, then the original goes to ``trash``
    trash: str = ""


@dataclass(frozen=True)
class RelinkOp:
    link: str                # where the link is when this step runs
    at: str                  # where it is when the plan is made
    old: str
    new: str
    link_id: Identity


@dataclass(frozen=True)
class Hunk:
    line: int
    old: str
    new: str


@dataclass(frozen=True)
class EditOp:
    file: str                # where the file is when this step runs
    at: str                  # where it is when the plan is made
    file_id: Identity
    sha_before: str
    sha_after: str
    hunks: tuple[Hunk, ...]
    restore: str = ""        # undo: the snapshot to put back


@dataclass(frozen=True)
class LinkOp:                # a new symlink; never over anything
    path: str
    target: str
    parent_id: Identity
    want: str = ""           # sha256 the target had when the plan was made


@dataclass(frozen=True)
class UnlinkOp:              # only ever the undo of a LinkOp, on a link that still says the same
    path: str
    target: str
    parent_id: Identity


@dataclass(frozen=True)
class PhoneCopyOp:           # to a mounted phone; the original stays where it is
    src: str
    dst: str
    src_id: Identity


@dataclass(frozen=True)
class PhoneCleanOp:          # recovery only: remove what an interrupted phone copy left half made
    src: str
    dst: str
    entries: tuple[tuple[str, str], ...]     # (name under dst, "d" or "f"), as journalled


Op = MoveOp | MkdirOp | RmdirOp | RelinkOp | EditOp | LinkOp | UnlinkOp | PhoneCopyOp | PhoneCleanOp
OPS = {cls.__name__: cls for cls in (MoveOp, TrashOp, RestoreOp, CopyOp, MkdirOp, RmdirOp, RelinkOp, EditOp,
                                 LinkOp, UnlinkOp, PhoneCopyOp, PhoneCleanOp)}


@dataclass(frozen=True)
class Pointer:
    """Something that names a path being moved. With an ``id`` it can be updated."""
    src: str
    line: int | None
    kind: str
    dst: str
    reason: str
    id: str = ""


def op_to_dict(op: Op) -> dict:
    return {"type": type(op).__name__, **asdict(op)}


def op_from_dict(data: dict) -> Op:
    fields = {k: Identity(**v) if isinstance(v, dict) else v for k, v in data.items() if k != "type"}
    if "hunks" in fields:
        fields["hunks"] = tuple(Hunk(**h) for h in fields["hunks"])
    if "entries" in fields:
        fields["entries"] = tuple((rel, kind) for rel, kind in fields["entries"])
    return OPS[data["type"]](**fields)


@dataclass(frozen=True)
class Plan:
    kind: str                            # move | rename | mkdir | trash | organise | undo | recover
    ops: tuple[Op, ...]
    issues: tuple[Issue, ...]
    pointers: tuple[Pointer, ...]
    shell: tuple[str, ...]
    index_age_s: float | None
    created_at: float
    origin: str = ""                     # the batch an undo or recovery acts on
    plan_id: str = ""
    offers: tuple[Op, ...] = ()          # rewrites nobody has chosen yet; offer N has pointer id N

    @property
    def ok(self) -> bool:
        return not any(i.level == "refuse" for i in self.issues)

    @property
    def acks_needed(self) -> set[str]:
        return {i.code for i in self.issues if i.needs_ack}

    def to_dict(self) -> dict:
        ops, offers = ([op_to_dict(o) for o in seq] for seq in (self.ops, self.offers))
        return {**asdict(self), "ops": ops, "offers": offers}

    def signed(self) -> Plan:
        body = self.to_dict()
        del body["plan_id"]
        text = json.dumps(body, sort_keys=True, separators=(",", ":"))
        return replace(self, plan_id=hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()[:16])

    @classmethod
    def from_dict(cls, data: dict) -> Plan:
        return cls(data["kind"], tuple(op_from_dict(o) for o in data["ops"]),
                   tuple(Issue(**i) for i in data["issues"]), tuple(Pointer(**p) for p in data["pointers"]),
                   tuple(data["shell"]), data["index_age_s"], data["created_at"], data["origin"], data["plan_id"],
                   tuple(op_from_dict(o) for o in data.get("offers", ())))


@dataclass(frozen=True)
class StepResult:
    index: int
    op: Op
    status: Literal["done", "failed", "skipped"]
    error: str = ""


@dataclass(frozen=True)
class BatchResult:
    batch_id: str
    steps: tuple[StepResult, ...]
    complete: bool


@dataclass(frozen=True)
class Interrupted:
    batch_id: str
    done: tuple[int, ...]
    not_done: tuple[int, ...]
    conflict: tuple[int, ...]


class PlanStale(Exception):
    """Apply changed nothing: the plan no longer matches the disk, or was not confirmed."""

    def __init__(self, issues: list[Issue]) -> None:
        super().__init__("; ".join(f"{i.code}: {i.message}" for i in issues))
        self.issues = issues
