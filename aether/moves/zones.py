"""What a path means for a move: refused outright, or risky enough that the user has to say yes."""
from __future__ import annotations

import importlib.util
import os
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from aether.agentcfg.registry import load_tools
from aether.moves import prefs
from aether.moves.types import Issue

REPO_FILES = {"AGENTS.md", "CLAUDE.md", "GEMINI.md", ".cursorrules"}
XDG_USER = ("Desktop", "Documents", "Downloads", "Music", "Pictures", "Public", "Templates", "Videos")


def under(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


DRIVES = ("/run/media", "/media", "/mnt")        # where other drives get mounted
KEYS = (".ssh", ".gnupg", ".pki", ".password-store", ".local/share/keyrings", ".local/share/kwalletd", ".aws",
        ".kube", ".docker/config.json", ".mozilla", ".thunderbird", ".netrc", ".git-credentials", ".config/gh",
        ".config/rclone", ".config/sops", ".config/age")


@dataclass
class Zones:
    home: str
    zones: dict[str, str] = field(default_factory=dict)        # path -> why; never approvable
    app: set[str] = field(default_factory=set)
    pinned: set[str] = field(default_factory=set)              # renaming these needs approval
    dictated: set[str] = field(default_factory=set)
    extra: set[str] = field(default_factory=set)               # the user's own; approvable
    drives: tuple[str, ...] = DRIVES

    def check(self, path: str, source: bool) -> list[Issue]:
        """One refusal, or every approval the path needs."""
        def no(code: str, why: str) -> list[Issue]:
            return [Issue("refuse", code, path, why)]

        def ask(code: str, why: str) -> Issue:
            return Issue("warn", code, path, why, True)

        if path == self.home:
            return no("is-home", "That is your home folder.")
        inside = under(path, self.home)
        if not inside and not any(under(path, d) and path != d for d in self.drives):
            return no("outside-home", "Aether only touches your home folder and mounted drives.")
        parts = path.strip("/").split("/")
        if ".git" in parts:
            return no("inside-git-dir", "That is inside a git folder.")
        if any(p.startswith(".Trash") for p in parts):
            return no("protected-zone", "That is a drive's Trash.")
        for root, why in self.zones.items():
            if under(path, root) or under(root, path):
                return no("protected-zone", f"{root} is protected: {why}.")
        for root in self.app:
            if under(path, root) or under(root, path):
                return no("app-file", f"Aether itself runs from {root}.")
        out = []
        if not inside:
            out.append(ask("other-drive", "That is on another drive."))
        else:
            top = path[len(self.home):].strip("/").split("/")[0]
            if top.startswith("."):
                out.append(ask("hidden-place", f"Tools expect to find ~/{top} where it is. They may stop "
                                               "seeing what you move."))
        if any(under(path, r) or under(r, path) for r in self.extra):
            out.append(ask("protected-folder", "You marked this folder as protected."))
        if source:
            if any(under(p, path) for p in self.pinned):          # it, or a folder holding it
                out.append(ask("pinned-root", "Programs expect this standard folder to stay where it is."))
            repo_file = parts[-1] in REPO_FILES and os.path.exists(os.path.join(os.path.dirname(path), ".git"))
            if repo_file or any(under(d, path) or under(path, d) for d in self.dictated):
                out.append(ask("tool-dictated", "A tool only looks for this file here."))
        return out


def app_paths(home: str) -> set[str]:
    """Where the running program and its editable installs live."""
    import aether

    found = {sys.prefix, sys.base_prefix, os.path.realpath(sys.executable),
             str(Path(aether.__file__).resolve().parents[1])}
    for guest in ("hexmind", "agentdeck"):
        spec = importlib.util.find_spec(guest)
        if spec and spec.origin:
            found.add(str(Path(spec.origin).resolve().parents[1]))
    skip = {home, os.getcwd()}                 # ``python -m`` puts the current folder on the path
    for entry in sys.path:
        if not entry or os.path.abspath(entry) in skip or not under(os.path.abspath(entry), home):
            continue
        found.add(os.path.abspath(entry))
        if os.path.basename(entry) == "site-packages":
            for pth in Path(entry).glob("*.pth"):
                for line in pth.read_text(errors="replace").splitlines():
                    if line.startswith("/") and os.path.isdir(line.strip()):
                        found.add(line.strip())
    return {os.path.realpath(p) for p in found} - skip


def default_zones(home: str | None = None, extra: Iterable[str] = ()) -> Zones:
    home = os.path.realpath(home or os.path.expanduser("~"))
    xdg = {name: os.environ.get(var) or os.path.join(home, rel) for name, var, rel in (
        ("data", "XDG_DATA_HOME", ".local/share"), ("state", "XDG_STATE_HOME", ".local/state"),
        ("cache", "XDG_CACHE_HOME", ".cache"), ("config", "XDG_CONFIG_HOME", ".config"))}
    moved = {".config/": xdg["config"], ".local/share/": xdg["data"]}
    keys = [os.path.join(home, k) for k in KEYS]
    keys += [os.path.join(moved[p], k[len(p):]) for k in KEYS for p in moved if k.startswith(p)]
    zones = {k: "it holds your keys or passwords" for k in keys}
    zones |= {os.path.join(xdg["data"], "Trash"): "the Trash", os.path.join(xdg["state"], "aether"): "the undo journal",
             os.path.join(xdg["cache"], "aether"): "Aether's indexes",
             os.path.join(xdg["config"], "aether"): "Aether's settings"}
    pinned = {os.path.join(home, n) for n in (*XDG_USER, "Projects")}
    try:
        for line in Path(xdg["config"], "user-dirs.dirs").read_text().splitlines():
            if line.startswith("XDG_") and '="' in line:
                pinned.add(line.split('="', 1)[1].rstrip('"').replace("$HOME", home).rstrip("/"))
    except OSError:
        pass
    pinned.discard(home)
    dictated = {str(p) for tool in load_tools(home=Path(home)) for p in tool.dictated}
    return Zones(home, zones, app_paths(home), pinned, dictated,
                 {os.path.abspath(os.path.expanduser(p)) for p in (*extra, *prefs.load(home)["protected"])
                  if isinstance(p, str)})
