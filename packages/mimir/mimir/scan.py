"""Structured inventory of agent customization files.

Reuses the detection rules from agent_audit.py (secret patterns, masking, standing-order
regex, config dirs) so the panel and the markdown report agree on what counts.

Nothing here writes anything. Secret-pattern files are listed by name only and never opened.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path

from . import agent_audit as AA
from . import hooks as HK
from .masking import clip as _clip

MAX_EDIT_BYTES = 400_000
RULE_NAMES = {"CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "AGENTS.override.md", "GEMINI.md", ".cursorrules",
              ".windsurfrules", ".clinerules", "copilot-instructions.md", "OPENCODE.md", "ROLE.md", ".goosehints"}
SETTINGS_RE = re.compile(r"^(settings(\.local)?\.json|hooks\.json|opencode\.jsonc?|permissions-config\.json|"
                         r"mcp_config\.json|\.mcp\.json|config\.toml|ocx\.jsonc?)$", re.I)
SUSPICIOUS_RE = re.compile(r"malicious|inject|jailbreak|exfil|payload|backdoor", re.I)
# Hardened prune rules from opencode-crawl: immune to Electron/browser caches & heavy build trees
PRUNE_DIR_NAMES = frozenset({
    "node_modules", ".pnpm-store", ".npm", ".yarn", ".cargo", ".rustup", "target", "dist", "build",
    ".gradle", ".m2", "vendor", ".venv", "venv", "env", ".env", "__pycache__", ".pytest_cache",
    ".ruff_cache", ".mypy_cache", ".tox", ".nox", ".eggs", "site-packages", ".git", ".hg", ".svn",
    "Trash", ".Trash", "Downloads", "Pictures", "Videos", "Music", ".cache", ".mozilla", ".thunderbird",
    ".tor-browser", "chromium", "chromium-headless", "google-chrome", "google-chrome-beta",
    "google-chrome-unstable", "BraveSoftware", "Brave-Browser", "microsoft-edge", "microsoft-edge-dev",
    "slack", "discord", "Electron", "libreoffice", "DankMaterialShell", "teams", "skype", "spotify",
    "GPUCache", "Code Cache", "DawnCache", "ShaderCache", "blob_storage", "Session Storage", "IndexedDB",
})
PROJECT_SKIP = AA.SKIP_DIRS | PRUNE_DIR_NAMES | {".next"}
SKILL_ROOTS = [".claude/skills", ".agents/skills", ".config/opencode/skills", ".codex/skills", ".copilot/skills",
               ".kimi-code/skills", ".gemini/skills", ".gemini/antigravity-cli/skills"]
COMMAND_DIRS = [".claude/agents", ".claude/commands", ".claude/output-styles", ".config/opencode/agents",
                ".config/opencode/agent", ".config/opencode/commands", ".config/opencode/command",
                ".codex/agents", ".codex/prompts", ".gemini/agents", ".gemini/commands",
                ".gemini/antigravity-cli/workflows", ".copilot/agents", ".agents/agents"]
AGENT_PROCS = {"claude", "opencode", "agy", "codex", "gemini", "crush", "kimi", "hcom", "aider", "goose",
               "copilot", "cursor-agent", "qwen", "amp"}


@dataclass
class Item:
    id: str
    cat: str                 # rules | memory | settings | hookfile | skill | command
    path: str                # primary display path (~/…)
    abs: str                 # primary absolute path (may be a symlink)
    real: str                # resolved target
    agent: str
    scope: str
    size: int = 0
    mtime: str = "?"
    mode: str = "edit"       # edit | readonly | inspect
    reason: str = ""
    orders: int = 0          # standing-order lines
    links: list = field(default_factory=list)   # every display path that resolves to `real`
    is_dir_target: bool = False                 # skills: quarantine moves the folder
    name: str = ""
    desc: str = ""
    broken: bool = False
    quarantine_block: str = ""                  # non-empty: why Quarantine is unavailable (the UI hides the button)


def tilde(p, home: Path) -> str:
    s = str(p)
    h = str(home)
    return "~" + s[len(h):] if s == h or s.startswith(h + os.sep) else s


def sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def file_sha(p: Path) -> str | None:
    try:
        return sha_bytes(Path(p).read_bytes())
    except OSError:
        return None


def _mtime(p: Path) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(p.lstat().st_mtime))
    except OSError:
        return "?"


EXTRA_SECRET_RE = re.compile(r"(^\.?credentials|^auth\.json$|token|\.pem$|\.key$|^id_(rsa|ed25519|ecdsa)|"
                             r"^\.env(\..*)?$|^\.netrc$|secret)", re.I)


def is_secret(p: Path) -> bool:
    """agent_audit's secret patterns, plus a few it misses (e.g. Claude's ~/.claude/.credentials.json)."""
    p = Path(p)
    return AA.is_secret(p) or bool(EXTRA_SECRET_RE.search(p.name))


def agents_for(p: Path, home: Path) -> list[str]:
    s = tilde(p, home)
    if s.startswith("~/.config/ai/"):
        return ["master rules"]
    a = agent_for(p, home)
    return [x.strip() for x in re.split(r" / |, ", a.replace(" (+ opencode fallback)", ", opencode (fallback)"))]


def agent_for(p: Path, home: Path) -> str:
    s = tilde(p, home)
    n = p.name
    for frag, name in (("/.claude/", "Claude Code"), ("/.codex/", "Codex"), ("/.gemini/", "agy"),
                       ("/.config/opencode/", "opencode"), ("/.opencode/", "opencode"), ("/.copilot/", "Copilot"),
                       ("/.github/", "Copilot"), ("/.kimi-code/", "Kimi Code"), ("/.cursor/", "Cursor"),
                       ("/.hcom/", "hcom"), ("/.agents/", "shared (.agents)"), ("/.config/ai/", "all (master rules)"),
                       ("/.config/ocx/", "OCX")):
        if frag in s + ("/" if p.is_dir() else ""):
            return name
    return {"CLAUDE.md": "Claude Code (+ opencode fallback)", "CLAUDE.local.md": "Claude Code",
            "AGENTS.md": "opencode / agy / Codex", "AGENTS.override.md": "Codex", "GEMINI.md": "agy",
            ".cursorrules": "Cursor", ".mcp.json": "Claude Code", ".windsurfrules": "Windsurf",
            ".clinerules": "Cline", ".goosehints": "goose"}.get(n, "?")


class Scanner:
    def __init__(self, home: Path | None = None, projects: list[Path] | None = None, proc_root: str = "/proc"):
        self.home = Path(home or Path.home()).resolve()
        self.projects = [Path(p).expanduser() for p in (projects or [self.home / "Projects"])]
        self.proc_root = proc_root

    # ------------------------------------------------------------------ helpers
    def _secret(self, p: Path) -> bool:
        return is_secret(p) or is_secret(Path(os.path.realpath(p)))

    def _add(self, out: dict, p: Path, cat: str, scope: str, **kw):
        """Group every path by its resolved target so a symlinked file shows once."""
        if not (p.exists() or p.is_symlink()):
            return
        if self._secret(p):
            self.secrets.add(tilde(p, self.home))
            return
        real = os.path.realpath(p)
        broken = p.is_symlink() and not p.exists()
        key = real if not broken else str(p)
        disp = tilde(p, self.home)
        if key in out:
            it = out[key]
            if disp not in it.links:
                it.links.append(disp)
                if not kw.get("agent"):
                    it.agent = ", ".join(dict.fromkeys(it.agent.split(", ") + agents_for(p, self.home)))
            # prefer the real file (or the shortest home-level path) as the primary path
            if not p.is_symlink() and Path(it.abs).is_symlink():
                it.path, it.abs = disp, str(p)
            return
        iid = hashlib.sha1(key.encode()).hexdigest()[:12]
        it = Item(id=iid, cat=cat, path=disp, abs=str(p), real=real,
                  agent=kw.pop("agent", None) or ", ".join(agents_for(p, self.home)),
                  scope=scope, links=[disp], broken=broken, **kw)
        rp = Path(real)
        try:
            st = rp.stat() if not broken else p.lstat()
            it.size = st.st_size if rp.is_file() else 0
        except OSError:
            pass
        it.mtime = _mtime(rp if not broken else p)
        self._mode(it)
        out[key] = it

    def _mode(self, it: Item):
        rp = Path(it.real)
        hp = str(self.home)
        if it.broken:
            it.mode, it.reason = "readonly", "Broken symlink: its target is missing. Quarantine the link or fix it in a terminal."
        elif SUSPICIOUS_RE.search(Path(it.abs).name) or SUSPICIOUS_RE.search(rp.name):
            it.mode, it.reason = "inspect", ("Suspicious file name. Shown as plain text only; never hand it to an agent. "
                                             "Read it, then quarantine it if you didn't put it there.")
        elif not (it.real == hp or it.real.startswith(hp + os.sep)):
            it.mode, it.reason = "readonly", "Resolves outside your home folder; Mímir only edits files under ~."
        elif ".git" in rp.parts:
            it.mode, it.reason = "readonly", "Inside a .git folder."
        elif rp.name == ".claude.json" and rp.parent == self.home:
            it.mode, it.reason = "readonly", ("Claude Code rewrites this file constantly and it holds account state. "
                                              "Use `claude mcp` to change MCP servers.")
        elif it.is_dir_target:
            it.mode = "edit"
        elif rp.is_file() and it.size > MAX_EDIT_BYTES:
            it.mode, it.reason = "readonly", f"Larger than {MAX_EDIT_BYTES // 1000} KB; edit it in Kate."
        elif rp.suffix in (".sqlite", ".db", ".sqlite3"):
            it.mode, it.reason = "readonly", "Database file."

    def _quarantine_block(self, it: Item):
        """Mirror of the refusals in edits.Store.quarantine that don't depend on which link is picked."""
        if it.mode == "readonly" and not it.broken:
            it.quarantine_block = it.reason or "This file is read-only in Mímir."
        elif it.is_dir_target and str(Path(it.abs).parent) in {str(self.home / r) for r in SKILL_ROOTS}:
            it.quarantine_block = "This SKILL.md sits directly in a skills folder; quarantining it would move every skill."

    def _orders(self, it: Item):
        rp = Path(it.real)
        if it.broken or it.mode == "inspect" or not rp.is_file() or it.size > MAX_EDIT_BYTES:
            return
        t = AA.safe_read(rp) or ""
        it.orders = sum(1 for l in t.splitlines() if AA.ORDER_RE.search(l))

    # ------------------------------------------------------------------ finders
    def _walk(self, root: Path, depth: int, skip=None):
        skip = skip or AA.SKIP_DIRS
        if not root.is_dir():
            return
        base = len(root.parts)
        for d, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = [x for x in dirs if x not in skip]
            if len(Path(d).parts) - base >= depth:
                dirs[:] = []
            for f in files:
                yield Path(d) / f
            # symlinked directories aren't walked, but symlinked *files* are listed as files above

    def rules_and_settings(self):
        H = self.home
        rules, settings = {}, {}
        for n in AA.TOP_FILES:
            p = H / n
            (self._add(settings, p, "settings", "global (home)") if n == ".mcp.json"
             else self._add(rules, p, "rules", "global (home)"))
        for p in sorted((H / ".config/ai").glob("*.md")) if (H / ".config/ai").is_dir() else []:
            self._add(rules, p, "rules", "master rules")
        for d in AA.CONFIG_DIRS:
            for p in sorted(self._walk(H / d, 4)):
                if self._secret(p):
                    self.secrets.add(tilde(p, H))
                    continue
                if "/skills/" in str(p) or p.name == "SKILL.md":
                    continue
                n = p.name
                if n in RULE_NAMES or n.endswith((".mdc", ".agent.md")) or (p.parent.name == "rules" and n.endswith(".md")):
                    self._add(rules, p, "rules", "global")
                elif SETTINGS_RE.match(n):
                    self._add(settings, p, "settings", "global")
        cj = H / ".claude.json"
        if cj.exists():
            self._add(settings, cj, "settings", "global", agent="Claude Code")
        for root in self.projects:
            for p in sorted(self._walk(root, 6, PROJECT_SKIP)):
                n = p.name
                rel = p.relative_to(root)
                repo = rel.parts[0] if len(rel.parts) > 1 else root.name
                scope = f"project: {repo}"
                in_agent_dir = any(x in (".claude", ".agents", ".gemini", ".codex", ".opencode", ".cursor", ".github")
                                   for x in rel.parts[:-1])
                if n in RULE_NAMES or n.endswith(".mdc") or (p.parent.name == "rules" and n.endswith(".md") and in_agent_dir):
                    self._add(rules, p, "rules", scope)
                elif SETTINGS_RE.match(n) and (in_agent_dir or n in (".mcp.json", "opencode.json", "opencode.jsonc")):
                    if n == "config.toml" and ".codex" not in rel.parts:
                        continue
                    self._add(settings, p, "settings", scope)
        return rules, settings

    def memory(self):
        H, out = self.home, {}
        for d in sorted((H / ".claude/projects").glob("*/memory")):
            for p in sorted(d.rglob("*.md")):
                self._add(out, p, "memory", f"Claude auto memory: {d.parent.name}", agent="Claude Code")
        cm = H / ".codex/memories"
        if cm.is_dir():
            for p in sorted(cm.rglob("*")):
                if p.is_file() and ".git" not in p.relative_to(cm).parts:
                    self._add(out, p, "memory", "Codex memories", agent="Codex")
        ak = H / ".gemini/antigravity-cli/knowledge"
        if ak.is_dir():
            for p in sorted(ak.rglob("*")):
                if p.is_file():
                    self._add(out, p, "memory", "agy knowledge", agent="agy")
        return out

    def skills(self):
        H, out = self.home, {}
        for r in SKILL_ROOTS:
            base = H / r
            if not base.is_dir():
                continue
            for d, dirs, files in os.walk(base, followlinks=True):
                dirs[:] = [x for x in dirs if x not in AA.SKIP_DIRS]
                if len(Path(d).parts) - len(base.parts) > 4:
                    dirs[:] = []
                if "SKILL.md" in files:
                    p = Path(d) / "SKILL.md"
                    if self._secret(p):
                        continue
                    real = os.path.realpath(p)
                    if real in out:
                        disp = tilde(p, H)
                        if disp not in out[real].links:
                            out[real].links.append(disp)
                        continue
                    fm = AA.frontmatter(AA.safe_read(Path(real)) or "")
                    self._add(out, p, "skill", f"skills: ~/{r}", name=fm.get("name") or Path(d).name,
                              desc=_clip(fm.get("description", ""), 140))
        return out

    def commands(self):
        H, out = self.home, {}
        for r in COMMAND_DIRS:
            d = H / r
            if d.is_dir():
                for p in sorted(d.rglob("*")):
                    if p.is_file() and p.suffix in (".md", ".toml", ".json", ".yaml", ".yml"):
                        fm = AA.frontmatter(AA.safe_read(p) or "") if p.suffix == ".md" else {}
                        self._add(out, p, "command", f"~/{r}", name=fm.get("name") or p.stem,
                                  desc=_clip(fm.get("description", ""), 120))
        return out

    def running_agents(self):
        found, me = [], os.getpid()
        try:
            pids = [x for x in os.listdir(self.proc_root) if x.isdigit()]
        except OSError:
            return found
        for pid in pids:
            if int(pid) == me:
                continue
            try:
                raw = Path(self.proc_root, pid, "cmdline").read_bytes().split(b"\0")
            except OSError:
                continue
            argv = [a.decode(errors="replace") for a in raw if a][:3]
            if not argv:
                continue
            names = [os.path.basename(a) for a in argv[:2]]
            hit = next((n for n in names if n in AGENT_PROCS), None)
            if hit and not (len(argv) > 1 and "mimir" in " ".join(argv)):
                found.append({"pid": int(pid), "agent": hit})
        agg = {}
        for f in found:
            agg[f["agent"]] = agg.get(f["agent"], 0) + 1
        return [{"agent": k, "count": v} for k, v in sorted(agg.items())]

    # ------------------------------------------------------------------ flags
    def flags(self, items: list[Item], hooks: list[dict]) -> list[dict]:
        H, fl = self.home, []

        def add(level, title, detail, item=None):
            fl.append({"level": level, "title": title, "detail": detail, "item": item})

        for it in items:
            if it.mode == "inspect":
                add("danger", f"Suspicious file: {it.path}", "Read it here as plain text. Don't open it through an agent. "
                    "Quarantine it if you didn't create it.", it.id)
        cp = H / ".copilot/permissions-config.json"
        cpd = AA.load_json(cp) if cp.exists() else None
        if cpd is not None:
            bad = sorted(set(re.findall(r"\b(sudo|rm|dd|mkfs|chmod|chown|curl|wget)\b", json.dumps(cpd))))
            if bad:
                add("danger", "Copilot CLI has risky commands pre-approved",
                    f"{', '.join(bad)} in ~/.copilot/permissions-config.json run without asking.",
                    next((i.id for i in items if i.real == os.path.realpath(cp)), None))
        cs = AA.load_json(H / ".claude/settings.json") or {}
        if isinstance(cs, dict):
            perms = cs.get("permissions")
            mode = perms.get("defaultMode") if isinstance(perms, dict) else None
            if cs.get("skipDangerousModePermissionPrompt") or mode == "bypassPermissions":
                add("warn", "Claude Code can skip permission prompts",
                    f"skipDangerousModePermissionPrompt={json.dumps(cs.get('skipDangerousModePermissionPrompt'))}, defaultMode={mode}.",
                    next((i.id for i in items if i.real == os.path.realpath(H / ".claude/settings.json")), None))
            if cs.get("disableAllHooks"):
                add("info", "Claude Code hooks are switched off globally", "disableAllHooks is true in ~/.claude/settings.json.")
        progs = {}
        for h in hooks:
            if h["state"] == "on":
                progs[h["program"]] = progs.get(h["program"], 0) + 1
        for prog, n in sorted(progs.items(), key=lambda kv: -kv[1]):
            if n >= 5:
                add("warn", f"{prog} runs on {n} hooks", "It fires on every matching event, whatever your rules say. "
                    "See the Hooks tab, filtered by program.")
        oc = None
        for name in ("opencode.json", "opencode.jsonc"):
            if (H / ".config/opencode" / name).exists():
                oc = HK.load_jsonc(H / ".config/opencode" / name)
                break
        if isinstance(oc, dict):
            mcp = oc.get("mcp", {})
            servers = mcp.get("servers", mcp) if isinstance(mcp, dict) else {}
            if not isinstance(servers, dict):
                servers = {}
            live = [k for k, v in servers.items() if isinstance(v, dict) and not v.get("disabled") and v.get("enabled", True)]
            if len(live) >= 10:
                add("warn", f"opencode loads {len(live)} MCP servers", "Each one adds its tool definitions to every request.")
        broken = [i for i in items if i.broken]
        if broken:
            add("warn", f"{len(broken)} broken symlink(s)", ", ".join(i.path for i in broken[:6]))
        dup = {}
        for d in os.environ.get("PATH", "").split(os.pathsep) + ["/usr/local/bin", str(H / ".local/bin"),
                                                               str(H / ".npm-global/bin")]:
            for t in ("codex", "claude", "opencode", "agy", "crush", "kimi"):
                p = Path(d) / t
                if os.path.lexists(p):
                    dup.setdefault(t, set()).add(os.path.realpath(p) if p.exists() else str(p) + " (broken)")
        for t, ps in dup.items():
            if len(ps) > 1:
                add("info", f"{t} is installed more than once", "Which one runs depends on PATH order: " + "; ".join(sorted(ps)))
        mem = [i for i in items if i.cat == "memory"]
        if mem:
            add("info", f"{len(mem)} agent-written memory files", "master.md doesn't control these. If an old habit survives "
                "cleaning the rules, look here.")
        m = H / ".config/ai/master.md"
        if m.exists() and not AA.git_root(m):
            add("info", "master.md isn't under git", "Every agent loads it. `git init ~/.config/ai` gives it history.")
        total = sum(i.orders for i in items if i.cat in ("rules", "memory"))
        if total:
            add("info", f"{total} standing-order lines", "Lines with always / never / after every / notify… in rules and memory. "
                "Rules tab shows the count per file.")
        return fl

    # ------------------------------------------------------------------ main
    def scan(self, quarantine_off: list[dict] | None = None) -> dict:
        t0 = time.time()
        self.secrets = set()
        rules, settings = self.rules_and_settings()
        memory = self.memory()
        skills = self.skills()
        commands = self.commands()
        # opencode local plugin code files act as hooks
        hookfiles = {}
        H = self.home
        plug_dirs = [H / ".config/opencode/plugins", H / ".config/opencode/plugin", H / ".opencode/plugins"]
        plug_dirs += [p for root in self.projects if root.is_dir() for p in root.glob("*/.opencode/plugins")]
        for d in plug_dirs:
            for p in sorted(d.glob("*")) if d.is_dir() else []:
                if p.suffix in (".ts", ".js", ".mjs", ".cjs"):
                    scope = "global" if str(d).startswith(str(H / ".config")) or d.parent == H / ".opencode" else \
                        f"project: {d.parent.parent.name}"
                    self._add(hookfiles, p, "hookfile", scope, agent="opencode")
        items = []
        for grp in (rules, memory, settings, hookfiles, skills, commands):
            items += list(grp.values())
        for it in items:
            ag = list(dict.fromkeys(a for a in it.agent.split(", ") if a and a != "?")) or ["?"]
            if "opencode" in ag and "opencode (fallback)" in ag:
                ag.remove("opencode (fallback)")
            if "master rules" in ag:
                ag.remove("master rules")
                ag.insert(0, "master rules")
            it.agent = ", ".join(ag)
            if it.cat in ("rules", "memory"):
                self._orders(it)
            if it.cat == "skill":
                it.is_dir_target = True
            self._quarantine_block(it)
        hooks = HK.collect(self.home, [i for i in items if i.cat in ("settings", "hookfile")], quarantine_off or [])
        flags = self.flags(items, hooks)
        counts = {}
        for it in items:
            counts[it.cat] = counts.get(it.cat, 0) + 1
        counts["hooks"] = len(hooks)
        return {
            "host": socket.gethostname(), "home": str(self.home), "scanned_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "seconds": round(time.time() - t0, 2), "counts": counts, "flags": flags,
            "items": [asdict(i) for i in items], "hooks": hooks, "secrets_skipped": sorted(self.secrets),
            "running_agents": self.running_agents(),
        }
