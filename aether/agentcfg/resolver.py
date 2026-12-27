"""Loading-order resolver (Phase 2): which instruction files an agent loads, and in what order.

Given a tool, a start folder and optionally a file the agent reads or edits, ``resolve`` lists every
file the tool would put into its context: the global file, the files of each folder it walks, the
files an import pulls in, and the sub-folder files that load on demand. Each step says why it is
there, when it loads (at launch or on demand), the symlink hops it went through, and how far the
rule behind it can be trusted: ``tested`` (run on the installed tool), ``doc`` (the tool's own
documentation) or ``unverified``.

The rules are data (``aether/agentcfg/rules/<tool>.toml``). This module only applies them. It reads
the instruction files themselves (to follow imports) and a tool's config file where a rule says to;
it never opens a credential-looking file and writes nothing.
"""
from __future__ import annotations

import fnmatch
import glob
import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from aether.refs.common import HOME, is_secret_path

RULES_DIR = Path(__file__).parent / "rules"
IMPORT_RE = re.compile(r"(?<![\w/@.])@(~?[\w./\-]+)")
HARD_IMPORT_LIMIT = 10             # where an import chain is cut when a tool's own limit is unknown
STATUS_ORDER = {"tested": 0, "doc": 1, "unverified": 2}


@dataclass
class Step:
    order: int
    path: str
    real: str
    hops: list[str]                # symlink chain from path to real, empty when it is not a link
    why: str
    when: str                      # "launch" or "on demand: <what triggers it>"
    status: str                    # tested | doc | unverified
    via: str = ""                  # the importing file, for an import
    loaded: bool = True            # False for a file that exists but is cut off (depth limit, byte cap)
    size: int = 0


@dataclass
class Route:
    tool: str
    start: str
    target: str
    steps: list[Step] = field(default_factory=list)
    notes: list[tuple[str, str]] = field(default_factory=list)      # (status, text)
    version_tested: str = ""
    verified_on: str = ""
    source: str = ""

    @property
    def weakest(self) -> str:
        """The least certain status among the steps, or 'doc' when there are none."""
        return max((s.status for s in self.steps), key=lambda x: STATUS_ORDER[x], default="doc")


def load_rules(tool: str, rules_dir: Path = RULES_DIR) -> dict:
    path = rules_dir / f"{tool}.toml"
    if not path.exists():
        raise KeyError(f"no loading rule for {tool!r} (rules exist for: {', '.join(rule_tools(rules_dir))})")
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def rule_tools(rules_dir: Path = RULES_DIR) -> list[str]:
    return sorted(p.stem for p in rules_dir.glob("*.toml"))


def _expand(text: str, home: Path, env: dict[str, str]) -> Path:
    """Expand ``{VAR|default}`` and ``~``."""
    def sub(m: re.Match) -> str:
        return env.get(m.group(1)) or m.group(2)
    text = re.sub(r"\{(\w+)\|([^}]*)\}", sub, text)
    if text.startswith("~"):
        text = str(home) + text[1:]
    return Path(text)


def _hops(path: Path) -> tuple[str, list[str]]:
    """The real path and the chain of symlinks followed to reach it."""
    chain: list[str] = []
    cur = path
    seen = 0
    while cur.is_symlink() and seen < 16:
        target = os.readlink(cur)
        cur = Path(os.path.normpath(cur.parent / target)) if not os.path.isabs(target) else Path(target)
        chain.append(str(cur))
        seen += 1
    return str(os.path.realpath(path)), chain


def _git_root(start: Path, stop: Path | None = None) -> Path | None:
    for d in [start, *start.parents]:
        if (d / ".git").exists():
            return d
        if stop is not None and d == stop:
            break
    return None


def _walk_dirs(cwd: Path, bound: str, home: Path) -> list[Path]:
    """Directories from the working directory up to the bound, nearest first."""
    root = None
    if bound in ("git_root", "git_or_home"):
        root = _git_root(cwd)
    dirs: list[Path] = []
    for d in [cwd, *cwd.parents]:
        if d == Path(d.anchor):
            break
        dirs.append(d)
        if root is not None and d == root:
            break
    if bound == "git_root" and root is None:
        return [cwd]                       # without a project root only the working directory is checked
    return dirs


def _imports_in(text: str) -> list[str]:
    """``@path`` mentions outside fenced code blocks and code spans."""
    out: list[str] = []
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced:
            continue
        line = re.sub(r"`[^`]*`", "", line)
        out += [m.rstrip(".,;:") for m in IMPORT_RE.findall(line)]
    return out


def _rule_applies(path: Path, trigger: str) -> bool:
    """For a tool that loads a rule file only on request: AGENTS.md and GEMINI.md always count."""
    if path.name in ("AGENTS.md", "GEMINI.md"):
        return True
    try:
        head = re.match(r"^---\n(.*?)\n---\n", path.read_text(encoding="utf-8", errors="replace"), re.S)
    except OSError:
        return False
    return bool(head and re.search(rf"^trigger\s*:\s*{re.escape(trigger)}\s*$", head.group(1), re.M))


def _frontmatter_paths(text: str) -> list[str] | None:
    """The ``paths`` list of a rules file's YAML front matter, or None when it has none."""
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return None
    paths: list[str] = []
    grab = False
    for line in m.group(1).splitlines():
        if re.match(r"^paths\s*:", line):
            grab = True
            inline = line.split(":", 1)[1].strip()
            if inline.startswith("["):
                return [p.strip().strip("'\"") for p in inline.strip("[]").split(",") if p.strip()]
            continue
        if grab:
            item = re.match(r"^\s*-\s*(.+)$", line)
            if item:
                paths.append(item.group(1).strip().strip("'\""))
            elif line.strip():
                break
    return paths or None


class _Builder:
    def __init__(self, route: Route, rules: dict, home: Path, env: dict[str, str]) -> None:
        self.route, self.rules, self.home, self.env = route, rules, home, env
        self.seen: set[str] = set()
        self.hidden: frozenset[str] = frozenset()      # paths to treat as absent, for "what if this link were gone"
        self.cap = int(rules.get("project", {}).get("byte_cap", 0))
        self.used = 0
        self.capped = False

    def add(self, path: Path, why: str, when: str, status: str, via: str = "", depth: int = 0,
            count_cap: bool = False, stack: tuple[str, ...] = ()) -> bool:
        if str(path) in self.hidden or not path.is_file() or is_secret_path(path):
            return False
        real, chain = _hops(path)
        # one entry per path as written: two links to the same file are two loads, but an import
        # chain that comes back to a file it is already inside is a cycle and stops there
        if str(path) in self.seen or real in stack:
            return False
        self.seen.add(str(path))
        size = os.path.getsize(real)
        loaded = True
        if count_cap and self.cap:
            if self.used >= self.cap:
                loaded = False
            self.used += size
            if self.used > self.cap:
                self.capped = True
        self.route.steps.append(Step(len(self.route.steps) + 1, str(path), real, chain, why, when, status,
                                     via, loaded, size))
        if loaded and self.rules.get("imports", {}).get("syntax") == "@path":
            self.follow_imports(Path(real), path, status, depth, (*stack, real))
        return True

    def follow_imports(self, real: Path, shown: Path, status: str, depth: int, stack: tuple[str, ...]) -> None:
        imp = self.rules["imports"]
        limit = int(imp.get("max_depth", 0))
        try:
            text = real.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        base = shown.parent if imp.get("relative_to") == "importing_file" else Path(self.route.start)
        for name in _imports_in(text):
            target = _expand(name, self.home, self.env)
            target = target if target.is_absolute() else Path(os.path.normpath(base / target))
            if imp.get("md_only") and target.suffix.lower() != ".md":
                continue
            if not target.is_file():                          # also drops @mentions that are not files
                continue
            hop = depth + 1
            istatus = _weaker(status, imp.get("status", "unverified"))
            cap = limit or HARD_IMPORT_LIMIT
            if hop > cap:
                real_t, chain = _hops(target)
                if str(target) not in self.seen:
                    self.seen.add(str(target))
                    self.route.steps.append(Step(len(self.route.steps) + 1, str(target), real_t, chain,
                                                 f"import, hop {hop}: past the {cap}-hop limit, not loaded",
                                                 "launch", istatus, str(shown), False, os.path.getsize(real_t)))
                continue
            self.add(target, f"import, hop {hop}, of {_short(shown, self.home)}", "launch", istatus,
                     str(shown), hop, stack=stack)


def _weaker(a: str, b: str) -> str:
    return a if STATUS_ORDER[a] >= STATUS_ORDER[b] else b


def _short(p: Path | str, home: Path) -> str:
    s = str(p)
    return "~" + s[len(str(home)):] if s.startswith(str(home)) else s


def _read_toml(path: Path) -> dict:
    try:
        with open(path, "rb") as fh:
            return tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def _read_json(path: Path) -> dict:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    try:
        return json.loads(text)
    except ValueError:
        stripped = re.sub(r"^\s*//.*$", "", text, flags=re.M)         # a config with whole-line comments
        try:
            return json.loads(stripped)
        except ValueError:
            return {}


def resolve(tool: str, start: str | os.PathLike[str], target: str | os.PathLike[str] | None = None,
            home: Path = HOME, env: dict[str, str] | None = None, rules_dir: Path = RULES_DIR,
            claude_mode: str | None = None, hidden: frozenset[str] = frozenset()) -> Route:
    """The files ``tool`` loads when started in ``start``, and, if ``target`` is given, when it reads it."""
    rules = load_rules(tool, rules_dir)
    env = dict(os.environ) if env is None else env
    cwd = Path(os.path.abspath(start))
    tgt = Path(os.path.abspath(target)) if target else None
    route = Route(tool, str(cwd), str(tgt or ""), version_tested=rules.get("version_tested", ""),
                  verified_on=rules.get("verified_on", ""), source=rules.get("source", ""))
    b = _Builder(route, rules, home, env)
    b.hidden = hidden
    g, p, lz = rules.get("global", {}), rules.get("project", {}), rules.get("lazy", {})

    mode = (claude_mode or _instruction_files_mode(p, cwd, home)) if p.get("instruction_files_key") else ""
    if mode == "managed-only":
        route.notes.append(("tested", "the setting 'managed-only' is on: Claude Code records no user or project "
                                      "instruction files at all (run on 2.1.352)"))
        return route

    # 1. global files
    gfiles = [_expand(f, home, env) for f in g.get("files", [])]
    found_global = False
    user_real: set[str] = set()
    for f in gfiles:
        if f.is_file() and f.stat().st_size > 0:
            found_global = b.add(f, "global instructions", "launch", g.get("status", "unverified")) or found_global
            user_real.add(os.path.realpath(f))
            if g.get("mode") == "first":
                break
    if not found_global:
        for f in g.get("fallback_files", []):
            if b.add(_expand(f, home, env), "global fallback (no global file of the tool's own)", "launch",
                     g.get("status", "unverified")):
                break

    if g.get("plugin_rules"):
        for f in sorted(glob.glob(str(_expand(g["plugin_rules"], home, env)))):
            if _rule_applies(Path(f), "always_on"):
                b.add(Path(f), "plugin rule", "launch", g.get("status", "unverified"))

    # 2. the folders walked from the working directory
    pstatus = p.get("status", "unverified")
    names = list(p.get("names", []))
    cfg = _read_toml(_expand(p["config_file"], home, env)) if p.get("config_file") else {}
    if p.get("names_from_config") and isinstance(cfg.get(p["names_from_config"]), list):
        names += [str(n) for n in cfg[p["names_from_config"]]]
    if p.get("byte_cap_from_config") and isinstance(cfg.get(p["byte_cap_from_config"]), int):
        b.cap = int(cfg[p["byte_cap_from_config"]])
    dirs = _walk_dirs(cwd, p.get("bound", "filesystem"), home)
    ordered = list(reversed(dirs)) if p.get("order") == "general_first" else dirs
    per_dir_first = p.get("per_directory") == "first"
    any_claude_md = False
    claude_dedupe = p.get("dedupe") == "claude"
    project_real: set[str] = set()
    trigger = p.get("rules_dir_trigger", "")
    late_rules: list[tuple[Path, Path]] = []                  # agy lists rule-folder files after all others
    for d in ordered:
        picked = False
        for n in names:
            cand = d / n
            if str(cand) in hidden:
                continue
            if claude_dedupe and mode == "managed-only":
                break
            if claude_dedupe and cand.is_file() and os.path.realpath(cand) in (user_real | project_real):
                _skipped(b, cand, home, "the same file as one already loaded, so Claude Code drops it")
                any_claude_md = True
                continue
            if p.get("dedupe") == "realpath" and cand.is_file() and os.path.realpath(cand) in project_real:
                continue
            if b.add(cand, f"{n} in {_short(d, home)}", "launch", pstatus, count_cap=True):
                picked = any_claude_md = True
                project_real.add(os.path.realpath(cand))
                if per_dir_first:
                    break
        if mode == "claude-md-and-agents-md":
            cand = d / "AGENTS.md"
            if not cand.is_file() or str(cand) in hidden:
                cand = d / ".claude" / "AGENTS.md"      # stands in for a folder without its own (seen on 2.1.352)
            if str(cand) in hidden:
                pass
            elif cand.is_file() and os.path.realpath(cand) in project_real:
                _skipped(b, cand, home, "the same file as a CLAUDE.md already loaded, so Claude Code drops it")
            elif b.add(cand, f"{cand.relative_to(d)} in {_short(d, home)} (setting: {mode})", "launch", pstatus):
                project_real.add(os.path.realpath(cand))
        if not picked and p.get("names_alt"):
            for n in p["names_alt"]:
                if b.add(d / n, f"{n} read in place of a missing AGENTS.md in {_short(d, home)}", "launch",
                         p.get("names_alt_status", pstatus)):
                    break
        if p.get("rules_dir") and trigger:
            late_rules += [(d, rf) for rf in sorted((d / p["rules_dir"]).rglob("*.md"))]
        elif p.get("rules_dir"):
            for rf in sorted((d / p["rules_dir"]).rglob("*.md")) if (d / p["rules_dir"]).is_dir() else []:
                try:
                    scoped = _frontmatter_paths(rf.read_text(encoding="utf-8", errors="replace"))
                except OSError:
                    scoped = None
                if scoped is None:
                    b.add(rf, f"rule file in {_short(d, home)}", "launch", pstatus)
                elif tgt is not None and any(
                        fnmatch.fnmatch(os.path.relpath(tgt, d), pat) for pat in scoped):
                    b.add(rf, f"path-scoped rule file ({', '.join(scoped)})", f"on demand: using {_short(tgt, home)}",
                          pstatus)
    for d, rf in late_rules:
        if _rule_applies(rf, trigger):
            b.add(rf, f"rule file in {_short(d, home)} (trigger: {trigger})", "launch", pstatus)
    cut = int(p.get("file_cap", 0))
    for s in route.steps:
        if cut and s.loaded and s.size > cut:
            route.notes.append(("tested", f"{_short(s.path, home)} is over {cut:,} characters: the rest is cut off"))
    if mode == "claude-md-or-agents-md" and not any_claude_md:
        for d in ordered:
            b.add(d / "AGENTS.md", "AGENTS.md read because no CLAUDE.md exists at or above the working directory",
                  "launch", "tested")
    if p.get("auto_memory"):
        slug = re.sub(r"[^A-Za-z0-9]", "-", str(cwd))
        b.add(_expand(p["auto_memory"].replace("{slug}", slug), home, env), "auto memory for this folder",
              "launch", "tested")
    if b.capped:
        route.notes.append(("doc", f"the byte cap of {b.cap:,} bytes is reached: later files are listed, not loaded"))

    # 3. instructions listed in the tool's own config (OpenCode)
    for entry in p.get("instructions_config", []):
        cfgfile = _expand(entry, home, env) if entry.startswith(("~", "/")) else None
        files = [cfgfile] if cfgfile else [d / entry for d in ordered]
        for cf in files:
            data = _read_json(cf) if cf and cf.is_file() else {}
            for item in data.get("instructions", []) or []:
                _add_instruction_entry(b, str(item), cf, ordered, home, env)

    # 4. files that load on demand
    if tgt is not None and lz.get("mode") in ("below_cwd", "ancestors_of_target"):
        tdir = tgt if tgt.is_dir() else tgt.parent
        lstatus = lz.get("status", "unverified")
        if lz["mode"] == "below_cwd":
            try:
                rel = tdir.relative_to(cwd)
                chain = [cwd / Path(*rel.parts[:i + 1]) for i in range(len(rel.parts))]
            except ValueError:
                chain = []
            lazy_dirs = chain if p.get("order") != "nearest_first" else list(reversed(chain))
        else:
            walk = _walk_dirs(tdir, p.get("bound", "git_root"), home)
            lazy_dirs = list(reversed(walk))
        for d in lazy_dirs:
            for n in names:
                if b.add(d / n, f"{n} in {_short(d, home)}", f"on demand: reading {_short(tgt, home)}",
                         lstatus) and per_dir_first:
                    break
    by_real: dict[str, list[Step]] = {}
    for s in route.steps:
        if s.loaded:
            by_real.setdefault(s.real, []).append(s)
    for real, group in by_real.items():
        if len(group) > 1:
            where = ", ".join(_short(s.path, home) for s in group)
            route.notes.append(("doc", f"{_short(real, home)} is loaded {len(group)} times: {where}"))
    for n in rules.get("note", []):
        route.notes.append((n.get("status", "unverified"), n["text"]))
    return route


def _skipped(b: _Builder, path: Path, home: Path, why: str) -> None:
    """List a file that exists but is not loaded, with the reason."""
    if not path.is_file() or is_secret_path(path) or str(path) in b.seen:
        return
    b.seen.add(str(path))
    real, chain = _hops(path)
    b.route.steps.append(Step(len(b.route.steps) + 1, str(path), real, chain, f"{_short(path, home)}: {why}",
                              "launch", "tested", "", False, os.path.getsize(real)))


def _instruction_files_mode(p: dict, cwd: Path, home: Path) -> str:
    """The "Project instructions" setting: user settings, then project, then local; the last one found wins."""
    mode = p.get("instruction_files_default", "claude-md-or-agents-md")
    for f in (home / ".claude" / "settings.json", cwd / ".claude" / "settings.json",
              cwd / ".claude" / "settings.local.json"):
        node: object = _read_json(f) if f.is_file() else {}
        for key in p["instruction_files_key"]:
            node = node.get(key) if isinstance(node, dict) else None
        if isinstance(node, str) and node:
            mode = node
    return mode


def _add_instruction_entry(b: _Builder, item: str, cfgfile: Path, ordered: list[Path], home: Path,
                           env: dict[str, str]) -> None:
    if item.startswith(("http://", "https://")):
        b.route.notes.append(("doc", f"remote instruction {item} (fetched by the tool, not by Aether)"))
        return
    # project config files were run on 2.6.4; the global one was not
    status = "unverified" if cfgfile.parent == home / ".config" / "opencode" else "tested"
    if item.startswith(("~", "/")):
        base = _expand(item, home, env)
        hits = sorted(Path(base.anchor).glob(str(base.relative_to(base.anchor)))) if any(c in item for c in "*?[") \
            else [base]
    else:
        hits = []
        for d in ordered:
            hits += sorted(d.glob(item)) if any(c in item for c in "*?[") else [d / item]
    for h in hits:
        b.add(h, f"instructions entry {item!r} from {_short(cfgfile, home)}", "launch", status)
