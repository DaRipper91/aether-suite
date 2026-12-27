"""Every change Mímir makes goes through Store.

Guarantees:
  - preview first: each change has a dry run that returns the diff and the file's current sha256;
    applying needs that same sha, so if an agent changed the file in between you get a conflict
    instead of overwriting its edit
  - backup before every write (~/huginn/mimir/backups/…), atomic replace, permissions kept
  - edits to a symlink go to the real file; the links stay as they are
  - nothing is deleted: "remove" moves the file into ~/huginn/quarantine/ with a manifest entry
  - JSON / TOML must still parse after the change
  - every applied change is journaled and can be undone
  - only files from the latest scan, in `edit` mode, under your home folder; never secret-pattern files
"""
from __future__ import annotations

import difflib
import json
import os
import shutil
import threading
import time
import tomllib
import uuid
from pathlib import Path

from . import agent_audit as AA
from . import hooks as HK
from .masking import clip, has_secret, mask_text
from .scan import MAX_EDIT_BYTES, SKILL_ROOTS, is_secret, sha_bytes, tilde


class EditError(Exception):
    def __init__(self, msg, code=400):
        super().__init__(msg)
        self.code = code


class Conflict(EditError):
    def __init__(self, msg="The file changed since you previewed it (an agent may have edited it). Reload and try again."):
        super().__init__(msg, 409)


NOT_UTF8 = ("Not valid UTF-8, so saving here would silently change some bytes. "
            "It's shown read-only; edit it in Kate.")


def decode_strict(b: bytes) -> str:
    """Text for editing. Raises EditError rather than replacing bytes that aren't UTF-8."""
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        raise EditError(NOT_UTF8)


def _is_utf8(b: bytes) -> bool:
    try:
        b.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def unified(old: str, new: str, path: str) -> str:
    """Unified diff, masked: a preview must never be a way to read a key or token."""
    return mask_text("".join(difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True),
                                                  fromfile=f"a/{path}", tofile=f"b/{path}", n=3)))


def validate(path: Path, text: str) -> tuple[list[str], list[str]]:
    errs, warns = [], []
    n = path.name
    if n.endswith(".json") or n.endswith(".jsonc"):
        try:
            HK.parse_json_text(text, allow_comments=n.endswith(".jsonc") or n.startswith("opencode"))
        except ValueError as e:
            errs.append(f"Not valid JSON: {e}")
    elif n.endswith(".toml"):
        try:
            tomllib.loads(text)
        except tomllib.TOMLDecodeError as e:
            errs.append(f"Not valid TOML: {e}")
    if n == "SKILL.md":
        fm = AA.frontmatter(text)
        if not fm.get("name") or not fm.get("description"):
            warns.append("SKILL.md frontmatter has no name or description; agents may stop finding this skill.")
    if has_secret(text):
        warns.append("The new text contains something that looks like a key or token.")
    return errs, warns


class Store:
    def __init__(self, home: Path, data_dir: Path | None = None, quarantine_dir: Path | None = None):
        self.home = Path(home).resolve()
        self.data = Path(data_dir or self.home / "huginn" / "mimir")
        self.qdir = Path(quarantine_dir or self.home / "huginn" / "quarantine")
        self.backups = self.data / "backups"
        self.journal_path = self.data / "journal.jsonl"
        self.manifest_path = self.qdir / "manifest.json"
        self._lock = threading.RLock()

    # ---------------------------------------------------------------- state files
    def manifest(self) -> list[dict]:
        try:
            return json.loads(self.manifest_path.read_text())
        except (OSError, ValueError):
            return []

    def _save_manifest(self, m):
        self.qdir.mkdir(parents=True, exist_ok=True)
        tmp = self.manifest_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(m, indent=2))
        os.replace(tmp, self.manifest_path)

    def journal(self) -> list[dict]:
        out = []
        try:
            for line in self.journal_path.read_text().splitlines():
                if line.strip():
                    out.append(json.loads(line))
        except (OSError, ValueError):
            pass
        return out

    def _log(self, entry: dict) -> dict:
        self.data.mkdir(parents=True, exist_ok=True)
        entry = {"id": uuid.uuid4().hex[:10], "ts": time.strftime("%Y-%m-%d %H:%M:%S"), **entry}
        with open(self.journal_path, "a") as f:
            f.write(json.dumps(entry) + "\n")
        return entry

    def _mark_undone(self, jid: str, by: str):
        rows = self.journal()
        for r in rows:
            if r["id"] == jid:
                r["undone_by"] = by
        tmp = self.journal_path.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(r) + "\n" for r in rows))
        os.replace(tmp, self.journal_path)

    # ---------------------------------------------------------------- guards
    def _abs(self, disp: str) -> str:
        return str(self.home / disp[2:]) if disp.startswith("~/") else disp

    def _in_home(self, p: str) -> bool:
        h = str(self.home)
        return p == h or p.startswith(h + os.sep)

    def _check_target(self, real: str, extra: str | None = None, moving_link=False):
        """The path rules every change obeys: in home, not a secret file, not in .git, not Mímir's own state."""
        if not moving_link and not self._in_home(real):
            raise EditError("Outside your home folder.")
        if is_secret(Path(real)) or (extra is not None and is_secret(Path(extra))):
            raise EditError("Secret-pattern files are never opened or changed.")
        if ".git" in Path(real).parts:
            raise EditError("Inside a .git folder.")
        for p in (self.data, self.qdir):
            if real.startswith(str(p) + os.sep):
                raise EditError("That's one of Mímir's own files.")

    def _within(self, p: str, root: Path) -> bool:
        """True if `p` is lexically under `root` and its parent folder really resolves under `root` (no symlink hop out)."""
        ap, rr = os.path.abspath(p), os.path.realpath(root)
        parent = os.path.realpath(os.path.dirname(ap))
        return ap.startswith(os.path.abspath(root) + os.sep) and (parent == rr or parent.startswith(rr + os.sep))

    def guard(self, item: dict, need_edit=True, moving_link=False) -> Path:
        real = os.path.realpath(item["abs"])
        if real != item["real"]:
            raise Conflict("Where this path points changed since the scan. Rescan.")
        self._check_target(real, item["abs"], moving_link)
        if need_edit and item["mode"] != "edit":
            raise EditError(item.get("reason") or "This file is read-only in Mímir.")
        return Path(real)

    # ---------------------------------------------------------------- read
    def read(self, item: dict) -> dict:
        real = Path(item["real"])
        if is_secret(real) or is_secret(Path(item["abs"])):
            raise EditError("Secret-pattern files are never opened.")
        if item.get("broken") or not real.is_file():
            return {"text": "", "sha": None, "editable": False, "masked": False,
                    "reason": item.get("reason") or "Not a regular file."}
        b = real.read_bytes()[:MAX_EDIT_BYTES + 1]
        if b"\0" in b[:8000]:
            return {"text": "", "sha": sha_bytes(real.read_bytes()), "editable": False, "masked": False,
                    "reason": "Binary file."}
        editable, reason, masked = item["mode"] == "edit", item.get("reason", ""), False
        try:
            text = b.decode("utf-8")
        except UnicodeDecodeError:
            text, editable, reason = b.decode("utf-8", "replace"), False, NOT_UTF8
        if has_secret(text):
            text, masked, editable = mask_text(text), True, False
            reason = ("Contains something that looks like a key or token, so it's shown masked and can't be edited "
                      "here (saving would write the mask back). Edit it in Kate.")
        if len(b) > MAX_EDIT_BYTES:
            editable = False
        orders = [{"line": i, "text": clip(l, 160)} for i, l in enumerate(text.splitlines(), 1) if AA.ORDER_RE.search(l)] \
            if item["cat"] in ("rules", "memory", "skill", "command") else []
        return {"text": text, "sha": sha_bytes(real.read_bytes()), "editable": editable, "masked": masked,
                "reason": reason, "orders": orders}

    # ---------------------------------------------------------------- low-level write
    def _backup(self, real: Path, tag: str) -> str:
        dest = self.backups / f"{time.strftime('%Y%m%d-%H%M%S')}-{tag}-{uuid.uuid4().hex[:4]}" / \
            Path(tilde(real, self.home).lstrip("~/"))
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(real, dest)
        return str(dest)

    def _atomic_write(self, real: Path, data: str | bytes):
        """Write next to the file, fsync, keep its mode, then rename over it. No temp file is left on failure."""
        b = data.encode("utf-8") if isinstance(data, str) else data
        tmp = real.with_name(f".{real.name}.mimir-tmp-{os.getpid()}-{uuid.uuid4().hex[:6]}")
        try:
            with open(tmp, "wb") as f:
                f.write(b)
                f.flush()
                os.fsync(f.fileno())
            shutil.copymode(real, tmp)
            os.replace(tmp, real)
        except BaseException:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
        try:                                   # make the rename itself durable
            dfd = os.open(real.parent, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except OSError:
            pass

    def _check_sha(self, real: Path, base_sha: str | None):
        cur = sha_bytes(real.read_bytes())
        if not base_sha or cur != base_sha:
            raise Conflict()
        return cur

    def _write_change(self, item: dict, real: Path, old: str, new: str, base_sha: str, op: str, extra: dict) -> dict:
        errs, _ = validate(real, new)
        if errs:
            raise EditError("; ".join(errs))
        with self._lock:
            self._check_sha(real, base_sha)
            bk = self._backup(real, item["id"])
            self._atomic_write(real, new)
            after = sha_bytes(real.read_bytes())
        return self._log({"op": op, "item_id": item["id"], "path": item["path"], "real": str(real), "backup": bk,
                          "before_sha": base_sha, "after_sha": after, "diff_lines": new.count("\n") - old.count("\n"),
                          **extra})

    # ---------------------------------------------------------------- edit text
    def save(self, item: dict, new_text: str, base_sha: str, dry_run: bool = True) -> dict:
        real = self.guard(item)
        old_b = real.read_bytes()
        if len(old_b) > MAX_EDIT_BYTES or len(new_text.encode("utf-8")) > MAX_EDIT_BYTES:
            raise EditError(f"Larger than {MAX_EDIT_BYTES // 1000} KB; edit it in Kate.")
        old = decode_strict(old_b)
        if has_secret(old):
            raise EditError("This file contains a key or token; edit it in Kate.")
        errs, warns = validate(real, new_text)
        diff = unified(old, new_text, item["path"])
        cur = sha_bytes(old_b)
        plan = {"diff": diff, "errors": errs, "warnings": warns, "base_sha": cur, "changed": old != new_text,
                "conflict": bool(base_sha) and base_sha != cur, "links": item.get("links", [])}
        if dry_run:
            return plan
        if errs:
            raise EditError("; ".join(errs))
        if old == new_text:
            raise EditError("Nothing changed.")
        return {**plan, "applied": self._write_change(item, real, old, new_text, base_sha, "save", {})}

    # ---------------------------------------------------------------- hooks
    def hook_toggle(self, hook: dict, file_item: dict | None, on: bool, base_sha: str | None, dry_run=True) -> dict:
        t = hook.get("toggle")
        if t == "quarantine-file":
            if on:
                return self.restore(hook["qid"], dry_run=dry_run)
            if file_item is None:
                raise EditError("That plugin file isn't in the latest scan. Rescan.", 404)
            return self.quarantine(file_item, file_item["abs"], dry_run=dry_run, reason="hook off")
        if file_item is None:
            raise EditError(hook.get("note") or "This hook can't be switched from Mímir.")
        real = self.guard(file_item)
        old_b = real.read_bytes()
        old = decode_strict(old_b)
        cur = sha_bytes(old_b)
        allow_c = real.name.endswith(".jsonc")
        if t == "json" and not on:
            if hook["state"] != "on":
                raise EditError("Already off.")
            new, rec = HK.disable_json_hook(old, allow_c, hook["event"], hook["gi"], hook["hi"], hook["raw"])
        elif t == "json" and on:
            q = next((q for q in self.manifest() if q["id"] == hook.get("qid")), None)
            if not q or q.get("status") != "off":
                raise EditError("No record of this hook being turned off.")
            rec = q["record"]
            new = HK.enable_json_hook(old, allow_c, rec)
        elif t == "toml-notify":
            new, rec = HK.toggle_notify(old, on), None
        else:
            raise EditError(hook.get("note") or "This hook can't be switched from Mímir.")
        if has_secret(old) or has_secret(new):
            raise EditError("This file contains a key or token, so Mímir won't rewrite it or preview the change; "
                            "edit it in Kate.")
        plan = {"diff": unified(old, new, file_item["path"]), "base_sha": cur, "errors": [], "warnings": [],
                "changed": old != new, "conflict": bool(base_sha) and base_sha != cur}
        if dry_run:
            return plan
        qid = None
        if t == "json" and not on:
            qid = uuid.uuid4().hex[:10]
        entry = self._write_change(file_item, real, old, new, base_sha, "hook-on" if on else "hook-off",
                                   {"hook": clip(hook["command"], 120), "event": hook["event"], "qid": qid or hook.get("qid")})
        with self._lock:
            m = self.manifest()
            if t == "json" and not on:
                m.append({"id": qid, "kind": "hook", "status": "off", "ts": entry["ts"], "origin": str(real),
                          "origin_display": file_item["path"], "item_id": file_item["id"], "agent": hook["agent"],
                          "scope": hook["scope"], "record": rec, "journal": entry["id"]})
            elif t == "json" and on:
                for q in m:
                    if q["id"] == hook["qid"]:
                        q["status"], q["restored_ts"] = "restored", entry["ts"]
            self._save_manifest(m)
        return {**plan, "applied": entry}

    # ---------------------------------------------------------------- quarantine
    def quarantine(self, item: dict, path: str, dry_run=True, reason="") -> dict:
        """Move `path` (the real file, one of its links, or a skill folder) into quarantine."""
        allowed = {item["abs"], item["real"]} | {self._abs(l) for l in item.get("links", [])}
        p = Path(self._abs(path))
        if str(p) not in allowed:
            raise EditError("That path isn't part of this item.")
        if item.get("is_dir_target"):
            p = p.parent                       # skills: move the whole skill folder
        if not os.path.lexists(p):
            raise Conflict("It's already gone. Rescan.")
        sp = str(p)
        is_link = p.is_symlink()
        # Same checks as every other change (real path in home, secrets, .git, Mímir's own files), minus the
        # edit-mode requirement; moving just a link is allowed even when its target is outside home.
        self.guard(item, need_edit=False, moving_link=is_link)
        if item["mode"] == "readonly" and not item.get("broken"):
            raise EditError(item.get("reason") or "This file is read-only in Mímir.")
        if not is_link and not self._in_home(os.path.realpath(p)):
            raise EditError("That resolves outside your home folder.")
        if is_secret(p) or is_secret(Path(os.path.realpath(p))):
            raise EditError("Can't quarantine that.")
        ap = os.path.abspath(sp)
        if ap == str(self.home) or ap in {str(self.home / r) for r in SKILL_ROOTS}:
            raise EditError("That's a whole skills (or home) folder, not a single skill. Quarantine the SKILL.md "
                            "from inside a skill folder instead.")
        if not is_link:
            rp = os.path.realpath(p)
            for own in (self.data, self.qdir):
                if str(own) == rp or str(own).startswith(rp + os.sep) or rp.startswith(str(own) + os.sep):
                    raise EditError("That's one of Mímir's own files.")
        links_broken = []
        if not is_link:
            # anything else in the scan that points at this real target will break
            links_broken = [l for l in item.get("links", []) if l != tilde(p, self.home)]
        plan = {"move": tilde(p, self.home), "is_link": is_link, "is_dir": p.is_dir() and not is_link,
                "target": mask_text(os.readlink(p)) if is_link else None, "breaks_links": links_broken,
                "to": tilde(self.qdir, self.home) + "/…", "diff": "", "errors": [], "warnings": []}
        if links_broken:
            plan["warnings"].append(f"{len(links_broken)} other path(s) link to this file and will break until you restore it.")
        if dry_run:
            return plan
        with self._lock:
            qid = uuid.uuid4().hex[:10]
            dest = self.qdir / f"{time.strftime('%Y%m%d-%H%M%S')}-{qid}" / tilde(p, self.home).lstrip("~/")
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(sp, dest)
            entry = self._log({"op": "quarantine", "item_id": item["id"], "path": tilde(p, self.home), "qid": qid,
                               "stored": str(dest), "reason": reason})
            m = self.manifest()
            m.append({"id": qid, "kind": "file", "status": "off", "ts": entry["ts"], "origin": sp,
                      "origin_display": tilde(p, self.home), "stored": str(dest), "is_link": is_link,
                      "target": plan["target"], "cat": item["cat"], "scope": item["scope"], "agent": item["agent"],
                      "reason": reason, "journal": entry["id"]})
            self._save_manifest(m)
        return {**plan, "applied": entry}

    def restore(self, qid: str, dry_run=True) -> dict:
        q = next((x for x in self.manifest() if x["id"] == qid), None)
        if not q:
            raise EditError("Not in quarantine.", 404)
        if q.get("status") != "off":
            raise EditError("Already restored.")
        if q["kind"] == "hook":
            raise EditError("Turn hooks back on from the Hooks tab.")
        # The manifest sits in a folder agents can write to, so its paths are untrusted: re-check them like any other change.
        stored = str(q.get("stored", ""))
        if not self._within(stored, self.qdir):
            raise EditError("The manifest points outside Mímir's quarantine folder, so it won't be restored. "
                            "The entry may have been tampered with.")
        origin = Path(os.path.abspath(q["origin"]))
        self._check_target(str(origin))
        if not self._in_home(os.path.realpath(origin.parent)):
            raise EditError("The original location resolves outside your home folder, so it won't be restored.")
        plan = {"restore": q["origin_display"], "from": tilde(q["stored"], self.home), "diff": "", "errors": [], "warnings": []}
        if os.path.lexists(origin):
            plan["errors"].append("Something already exists at the original path. Move it away first.")
        if not os.path.lexists(q["stored"]):
            plan["errors"].append("The quarantined copy is missing.")
        if dry_run or plan["errors"]:
            if plan["errors"] and not dry_run:
                raise Conflict(plan["errors"][0])
            return plan
        with self._lock:
            origin.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(q["stored"], origin)
            entry = self._log({"op": "restore", "path": q["origin_display"], "qid": qid})
            m = self.manifest()
            for x in m:
                if x["id"] == qid:
                    x["status"], x["restored_ts"] = "restored", entry["ts"]
            self._save_manifest(m)
        return {**plan, "applied": entry}

    def clear_quarantine(self, dry_run=True) -> dict:
        """Permanently delete every active quarantined file inside qdir and mark those entries purged."""
        m = self.manifest()
        active = [x for x in m if x.get("kind") == "file" and x.get("status") == "off"]
        would_delete: list[str] = []
        errors: list[str] = []
        safe_active: list[dict] = []
        for x in active:
            stored = str(x.get("stored", ""))
            if not stored or not self._within(stored, self.qdir):
                errors.append(
                    f"Refused to purge {x.get('id', '?')}: manifest path points outside Mímir's quarantine folder."
                )
                continue
            safe_active.append(x)
            would_delete.append(tilde(stored, self.home))

        plan = {
            "count": len(safe_active),
            "would_delete": would_delete,
            "deleted": [],
            "errors": errors,
            "warnings": [],
        }
        if dry_run:
            return plan

        with self._lock:
            m = self.manifest()
            purged_ids: set[str] = set()
            for x in m:
                if x.get("kind") != "file" or x.get("status") != "off":
                    continue
                stored = str(x.get("stored", ""))
                if not stored or not self._within(stored, self.qdir):
                    continue
                if os.path.lexists(stored):
                    try:
                        p = Path(stored)
                        if p.is_dir() and not p.is_symlink():
                            shutil.rmtree(p)
                        else:
                            p.unlink()
                        plan["deleted"].append(tilde(stored, self.home))
                        purged_ids.add(x["id"])
                    except OSError as e:
                        plan["errors"].append(f"{tilde(stored, self.home)}: {e}")
                else:
                    purged_ids.add(x["id"])

            entry = self._log({"op": "clear-quarantine", "count": len(plan["deleted"])})
            for x in m:
                if x.get("id") in purged_ids:
                    x["status"] = "purged"
                    x["purged_ts"] = entry["ts"]
            self._save_manifest(m)
            plan["removed"] = len(plan["deleted"])
            plan["applied"] = entry
        return plan

    # ---------------------------------------------------------------- undo
    def undo(self, jid: str, dry_run=True) -> dict:
        e = next((x for x in self.journal() if x["id"] == jid), None)
        if not e:
            raise EditError("No such change.", 404)
        if e.get("undone_by"):
            raise EditError("Already undone.")
        if e["op"] == "quarantine":
            r = self.restore(e["qid"], dry_run=dry_run)
            if not dry_run:
                self._mark_undone(jid, r["applied"]["id"])
            return r
        if e["op"] == "restore":
            raise EditError("To undo a restore, quarantine the file again.")
        if e["op"] not in ("save", "hook-off", "hook-on", "undo"):
            raise EditError("This change can't be undone automatically.")
        # The journal sits in a folder agents can write to, so its paths are untrusted: re-check them like any other change.
        real = Path(os.path.realpath(e["real"]))
        self._check_target(str(real))
        if not self._within(str(e["backup"]), self.backups):
            raise EditError("The journal's backup path is outside Mímir's backup folder, so it won't be applied. "
                            "The entry may have been tampered with.")
        cur = sha_bytes(real.read_bytes()) if real.is_file() else None
        if cur != e["after_sha"]:
            raise Conflict("The file has changed since then, so undoing would lose those changes. Edit it by hand "
                           f"(the backup is at {tilde(e['backup'], self.home)}).")
        back_b = Path(e["backup"]).read_bytes()          # restore the exact bytes, whatever the encoding
        cur_b = real.read_bytes()
        if has_secret(cur_b.decode("utf-8", "backslashreplace")) or has_secret(back_b.decode("utf-8", "backslashreplace")):
            raise EditError("This file contains a key or token, so Mímir won't preview or apply the undo; "
                            f"restore it by hand from the backup at {tilde(e['backup'], self.home)}.")
        # backslashreplace is lossless: a byte that isn't UTF-8 shows as \xNN instead of collapsing into U+FFFD,
        # so the preview never hides a byte-level change (valid UTF-8 renders exactly as before).
        plan = {"diff": unified(cur_b.decode("utf-8", "backslashreplace"), back_b.decode("utf-8", "backslashreplace"),
                                e["path"]), "errors": [], "warnings": [], "base_sha": cur}
        if not (_is_utf8(cur_b) and _is_utf8(back_b)):
            plan["warnings"].append("Not valid UTF-8: bytes that aren't text are shown as \\xNN; undo restores them exactly.")
        if cur_b != back_b and not plan["diff"]:
            plan["warnings"].append("The text looks the same but the bytes differ; undo restores the backup's exact bytes.")
        if dry_run:
            return plan
        with self._lock:
            self._check_sha(real, cur)
            bk = self._backup(real, "undo")
            self._atomic_write(real, back_b)
            entry = self._log({"op": "undo", "of": jid, "item_id": e.get("item_id"), "path": e["path"], "real": str(real),
                               "backup": bk, "before_sha": cur, "after_sha": sha_bytes(real.read_bytes())})
            self._mark_undone(jid, entry["id"])
            if e["op"] in ("hook-off", "hook-on") and e.get("qid"):
                m = self.manifest()
                for q in m:
                    if q["id"] == e["qid"]:
                        q["status"] = "restored" if e["op"] == "hook-off" else "off"
                self._save_manifest(m)
        return {**plan, "applied": entry}
