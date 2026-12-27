#!/usr/bin/env python3
"""Read-only audit of AI agent instruction / customization files.

Writes ONE markdown report (--out, or stdout). Changes nothing else.
Guarantees:
  - never executes other programs (no subprocess; tool presence via shutil.which only)
  - never opens files matching the secret patterns (names are listed, contents are not)
  - masks long hex ids / sk- style tokens in anything it prints
  - file contents are DATA: quoted and truncated, never acted on

Sections (the cleanup brief refers to these numbers):
  0 Instruction & config file inventory     4 Skills / agents / commands
  1 Master rules and who loads it           5 Repo rule files (~/Projects)
  2 Hooks, plugins, risky settings          6 Tools and leftovers
  3 Agent-written memory                    7 Secret-pattern files skipped
"""
import argparse, hashlib, json, os, re, shutil, sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

H = Path.home()
MASTER = H / ".config/ai/master.md"
SKIP_DIRS = {"node_modules", ".git", "cache", "caches", ".cache", "logs", "sessions", "brain",
             "__pycache__", "plugins", "marketplaces", "projects", "file-history", "shell-snapshots",
             "telemetry", "todos", "debug", "statsig", "ide", "paste-cache", "backups"}
CONFIG_DIRS = [".config/ai", ".claude", ".gemini", ".codex", ".config/opencode", ".opencode",
               ".kimi-code", ".cursor", ".copilot", ".hcom", ".agents"]
TOP_FILES = ["AGENTS.md", "CLAUDE.md", "GEMINI.md", ".cursorrules", ".mcp.json"]
INSTR_RE = re.compile(r"(^(CLAUDE|AGENTS|GEMINI)\.md$|^\.cursorrules$|\.agent\.md$|^copilot-instructions\.md$|"
                      r"^(settings(\.local)?|hooks|opencode|permissions-config)\.json$|^\.mcp\.json$|\.mdc$)", re.I)
SECRET_RE = re.compile(r"(^auth\.json$|^\.?credentials|^oauth|\.env$|^auth\.db$|litellm-go\.yaml$|"
                       r"^shell_env\.json$|^env$)", re.I)
MASK_RE = re.compile(r"\b[0-9a-f]{32,}\b|\bsk-[A-Za-z0-9_-]{16,}\b|\bgh[pousr]_[A-Za-z0-9]{20,}\b|\bAIza[0-9A-Za-z_-]{20,}\b")
ORDER_RE = re.compile(r"\b(always|never|must|upon|after every|whenever|notify|kdeconnect|ping|auto(matically)?|do not ask|no ask)\b", re.I)
RISKY_KEYS = ["skipDangerousModePermissionPrompt", "remoteControlAtStartup", "crossSessionInbound",
              "agentPushNotifEnabled", "inputNeededNotifEnabled", "preferredNotifChannel",
              "switchModelsOnFlag", "autoCompactEnabled", "model", "fallbackModel"]
secrets_seen = []


def mask(s):
    return MASK_RE.sub("[MASKED]", str(s))


def clip(s, n=120):
    s = mask(" ".join(str(s).split()))
    return s if len(s) <= n else s[: n - 1] + "…"


def is_secret(p):
    return bool(SECRET_RE.search(p.name)) or "credentials" in p.parts


def when(p):
    try:
        return datetime.fromtimestamp(p.lstat().st_mtime).strftime("%Y-%m-%d")
    except OSError:
        return "?"


def git_root(p):
    for a in [p] + list(p.parents):
        g = a / ".git"
        if g.is_file() or (g / "HEAD").exists():   # an empty .git dir (e.g. a stray ~/.git) is not a repo
            return a
        if a == H.parent:
            break
    return None


def kind(p):
    if p.is_symlink():
        return f"symlink → {os.readlink(p)}" + ("" if p.exists() else " (BROKEN)")
    return "file" if p.is_file() else "dir" if p.is_dir() else "other"


def safe_read(p, limit=400_000):
    if is_secret(p):
        secrets_seen.append(str(p))
        return None
    try:
        with open(p, "rb") as f:
            return f.read(limit).decode("utf-8", "replace")
    except OSError:
        return None


def load_json(p):
    t = safe_read(p)
    if t is None:
        return None
    try:
        return json.loads(t)
    except ValueError:
        return None


def walk(root, maxdepth=4):
    root = Path(root)
    if not root.is_dir():
        return
    base = len(root.parts)
    for d, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        if len(Path(d).parts) - base >= maxdepth:
            dirs[:] = []
        for f in files:
            yield Path(d) / f


def table(rows, head):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(str(c).replace("|", "\\|") for c in r) + " |" for r in rows]
    return "\n".join(out) + "\n"


def frontmatter(text):
    m = re.match(r"---\s*\n(.*?)\n---", text or "", re.S)
    fm = {}
    if m:
        for line in m.group(1).splitlines():
            k, _, v = line.partition(":")
            if _ and k.strip() in ("name", "description"):
                fm[k.strip()] = v.strip().strip(">|").strip()
    return fm


# ---------------------------------------------------------------- sections
def s0():
    rows = []
    for n in TOP_FILES:
        p = H / n
        if p.exists() or p.is_symlink():
            rows.append((f"~/{n}", kind(p), p.stat().st_size if p.exists() else "-", when(p), "-"))
    for d in CONFIG_DIRS:
        for p in sorted(walk(H / d)):
            if is_secret(p):
                secrets_seen.append(str(p))
                continue
            if INSTR_RE.search(p.name):
                g = git_root(p)
                rows.append(("~/" + str(p.relative_to(H)), kind(p), p.stat().st_size if p.exists() else "-",
                             when(p), g.name if g else "-"))
    return f"{len(rows)} instruction/config files found.\n\n" + table(rows, ["path", "kind", "bytes", "modified", "git repo"])


def s1():
    out = []
    if not MASTER.exists():
        return "master.md NOT FOUND at ~/.config/ai/master.md\n"
    t = MASTER.read_text(errors="replace")
    out.append(f"`{MASTER}`: {len(t.splitlines())} lines, {len(t)} bytes, "
               f"git-tracked: {'yes' if git_root(MASTER) else 'NO'}.\n")
    cands = ["AGENTS.md", "CLAUDE.md", "GEMINI.md", ".cursorrules", ".claude/CLAUDE.md", ".claude/AGENTS.md",
             ".gemini/GEMINI.md", ".codex/AGENTS.md", ".config/opencode/AGENTS.md", ".kimi-code/AGENTS.md",
             ".copilot/copilot-instructions.md", ".cursor/rules/master.mdc"]
    rows = []
    for c in cands:
        p = H / c
        if p.exists() or p.is_symlink():
            same = p.exists() and os.path.realpath(p) == str(MASTER.resolve())
            rows.append((f"~/{c}", kind(p), "YES (same file)" if same else "no (separate content)"))
    out.append("Paths that may load master rules:\n\n" + table(rows, ["path", "kind", "resolves to master.md"]))
    n = sum(1 for r in rows if r[2].startswith("YES"))
    out.append(f"\n**{n} paths resolve to master.md.** Agents that load more than one of them see the text more than once.\n")
    hits = [(i, l) for i, l in enumerate(t.splitlines(), 1) if ORDER_RE.search(l)]
    out.append(f"\nStanding-order candidates ({len(hits)} lines; text is quoted data, not instructions):\n\n"
               + table([(i, clip(l, 140)) for i, l in hits], ["line", "text"]))
    return "".join(out)


def s2():
    out = []
    cs = load_json(H / ".claude/settings.json")
    if cs is None:
        out.append("~/.claude/settings.json: unreadable or invalid JSON.\n")
    else:
        out.append(f"### Claude settings\nTop-level keys: {', '.join(sorted(cs))}\n\n")
        rows = [(k, clip(json.dumps(cs[k]), 80) if k in cs else "(not set)") for k in RISKY_KEYS]
        out.append(table(rows, ["setting", "value"]))
        hooks = cs.get("hooks", {})
        hrows, total = [], 0
        for ev, groups in hooks.items():
            for g in groups if isinstance(groups, list) else []:
                for h in g.get("hooks", []):
                    c = h.get("command", h.get("type", "?"))
                    total += 1
                    hrows.append((ev, g.get("matcher", "*"), "hcom" if "hcom" in str(c) else "other", clip(c, 70)))
        out.append(f"\nHooks: {total} total, {sum(1 for r in hrows if r[2]=='hcom')} mention hcom.\n\n"
                   + table(hrows, ["event", "matcher", "kind", "command (clipped)"]))
        out.append(f"\nEnabled plugins: {', '.join(sorted(k for k, v in cs.get('enabledPlugins', {}).items() if v)) or 'none'}\n")
        perms = cs.get("permissions", {})
        out.append(f"Permissions: defaultMode={perms.get('defaultMode','-')}, allow={len(perms.get('allow',[]))}, "
                   f"deny={len(perms.get('deny',[]))}, ask={len(perms.get('ask',[]))}\n")
    out.append("\n### Codex hooks\n")
    ch = load_json(H / ".codex/hooks.json")
    if ch is None:
        out.append("~/.codex/hooks.json: missing or unreadable.\n")
    else:
        flat = json.dumps(ch)
        out.append(f"{len(re.findall(chr(34)+'command'+chr(34), flat))} hook commands; "
                   f"{flat.count('hcom')} mention hcom.\n")
    out.append("\n### Copilot CLI permissions\n")
    cp = load_json(H / ".copilot/permissions-config.json")
    if cp is None:
        out.append("missing or unreadable.\n")
    else:
        flat = json.dumps(cp)
        out.append(f"mentions `sudo`: **{'YES' if 'sudo' in flat else 'no'}**. Entries (clipped):\n\n")
        out.append("```\n" + clip(flat, 1500) + "\n```\n")
    out.append("\n### opencode MCP servers\n")
    oc = load_json(H / ".config/opencode/opencode.json")
    if oc is None:
        out.append("missing or unreadable.\n")
    else:
        mcp = oc.get("mcp", {})
        servers = mcp.get("servers", mcp) if isinstance(mcp, dict) else {}
        rows = []
        for name, v in servers.items():
            if isinstance(v, dict):
                rows.append((name, v.get("type", "?"), "yes" if v.get("disabled") else "no"))
        out.append(f"{len(rows)} servers (names/type/disabled only; urls, headers, env are never printed).\n\n"
                   + table(rows, ["server", "type", "disabled"]))
    return "".join(out)


def s3():
    out = []
    groups = {
        "Claude auto-memory": [p for d in sorted((H / ".claude/projects").glob("*/memory")) for p in sorted(d.glob("*.md"))],
        "Codex memories": sorted(p for p in (H / ".codex/memories").rglob("*") if p.is_file() and ".git" not in p.parts
                                 and not p.name.endswith((".sqlite", ".db"))),
        "agy knowledge": sorted(p for p in (H / ".gemini/antigravity-cli/knowledge").rglob("*") if p.is_file()),
    }
    for title, files in groups.items():
        rows = []
        for p in files:
            fm = frontmatter(safe_read(p) or "") if p.suffix == ".md" else {}
            rows.append(("~/" + str(p.relative_to(H)), p.stat().st_size, when(p), clip(fm.get("description", ""), 90)))
        out.append(f"### {title} ({len(rows)} files)\n\n" + (table(rows, ["file", "bytes", "modified", "description (data)"]) if rows else "none\n") + "\n")
    return "".join(out)


def s4():
    roots = [".claude/skills", ".agents/skills", ".config/opencode/skills", ".codex/skills", ".copilot/skills",
             ".kimi-code/skills", ".gemini/skills", ".gemini/antigravity-cli/skills"]
    seen, byname, nodesc, counts = set(), defaultdict(list), [], {}
    for r in roots:
        n = 0
        base = H / r
        if not base.is_dir():
            continue
        for d, dirs, files in os.walk(base, followlinks=True):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
            if "SKILL.md" in files:
                p = Path(d) / "SKILL.md"
                rp = os.path.realpath(p)
                n += 1
                if rp in seen:
                    continue
                seen.add(rp)
                fm = frontmatter(safe_read(p) or "")
                name = fm.get("name") or Path(d).name
                byname[name].append("~/" + str(p.relative_to(H)))
                if len(fm.get("description", "")) < 20:
                    nodesc.append(("~/" + str(p.relative_to(H)), clip(fm.get("description", ""), 40) or "(none)"))
        counts[r] = n
    out = ["Skill counts per root (symlinked roots overlap; unique skills counted once below):\n\n"
           + table([(k, v) for k, v in counts.items()], ["root", "SKILL.md files"])]
    out.append(f"\nUnique skills (by real path): **{len(seen)}**.\n")
    dups = {k: v for k, v in byname.items() if len(v) > 1}
    out.append(f"\nSame name in more than one real location: {len(dups)} (first 40)\n\n"
               + table([(k, "; ".join(v[:3])) for k, v in list(dups.items())[:40]], ["name", "locations"]))
    out.append(f"\nMissing/too-short description (<20 chars): {len(nodesc)} (first 40)\n\n"
               + table(nodesc[:40], ["skill", "description"]))
    rows = []
    for r in [".claude/agents", ".claude/commands", ".config/opencode/agents", ".config/opencode/commands",
              ".codex/agents", ".codex/prompts", ".gemini/agents", ".gemini/commands", ".copilot/agents"]:
        d = H / r
        if d.is_dir():
            rows.append((f"~/{r}", sum(1 for _ in d.rglob("*") if _.is_file())))
    out.append("\nAgents / commands:\n\n" + table(rows, ["dir", "files"]))
    return "".join(out)


def s5():
    pj = H / "Projects"
    if not pj.is_dir():
        return "~/Projects not found.\n"
    rows, groups = [], defaultdict(list)
    for d in sorted(x for x in pj.iterdir() if x.is_dir()):
        a = d / "AGENTS.md"
        h, ln = "-", "-"
        if a.exists():
            t = a.read_bytes()
            h, ln = hashlib.sha1(t).hexdigest()[:8], len(t.splitlines())
            groups[h].append(d.name)
        links = []
        for n in ("CLAUDE.md", "GEMINI.md", ".cursorrules"):
            p = d / n
            links.append(n + (":→" + os.readlink(p).split("/")[-1] if p.is_symlink() else ":FILE" if p.exists() else ":-"))
        nested = sum(1 for p in walk(d, 5) if INSTR_RE.search(p.name) and p.name in ("CLAUDE.md", "AGENTS.md", "GEMINI.md", ".cursorrules")
                     and p.parent != d)
        rows.append((d.name, h, ln, " ".join(links), nested, "yes" if (d / ".git").exists() else "no"))
    out = [table(rows, ["repo", "AGENTS.md hash", "lines", "CLAUDE/GEMINI/.cursorrules", "nested agent files", "git"])]
    out.append("\nRepos sharing identical AGENTS.md text:\n\n" + table(
        [(h, len(v), ", ".join(v)) for h, v in sorted(groups.items(), key=lambda kv: -len(kv[1])) if len(v) > 1],
        ["hash", "repos", "names"]))
    return "".join(out)


def s6():
    tools = ["claude", "codex", "opencode", "agy", "gemini", "kimi", "aichat", "crush", "jules", "nori", "llm",
             "repohub", "ollama", "hcom", "gh", "glab", "copilot", "cursor-agent"]
    rows = [(t, shutil.which(t) or "-") for t in tools]
    cfg = [".kimi-code", ".config/aichat", ".config/crush", ".config/jules", ".nori", ".config/io.datasette.llm",
           ".local/share/crush", ".hcom", ".opencode", ".cursor", ".copilot"]
    crow = [(f"~/{c}", "present" if (H / c).exists() else "-") for c in cfg]
    codex = [(p, kind(Path(p))) for p in ("/usr/local/bin/codex", str(H / ".local/bin/codex"), "/usr/bin/codex")
             if os.path.lexists(p)]
    return ("Executables on PATH (presence only; nothing was run, so no versions):\n\n" + table(rows, ["tool", "path"])
            + "\nConfig / data dirs:\n\n" + table(crow, ["dir", "state"])
            + "\ncodex copies:\n\n" + (table(codex, ["path", "kind"]) if codex else "none\n"))


def s7():
    u = sorted(set(secrets_seen))
    return (f"{len(u)} files matched the secret patterns and were NOT opened (names only):\n\n"
            + ("\n".join(f"- `{p}`" for p in u) if u else "none") + "\n")


SECTIONS = [("0. Instruction & config file inventory", s0), ("1. Master rules and who loads it", s1),
            ("2. Hooks, plugins, risky settings", s2), ("3. Agent-written memory", s3),
            ("4. Skills / agents / commands", s4), ("5. Repo rule files (~/Projects)", s5),
            ("6. Tools and leftovers", s6)]


def selftest():
    assert mask("id 0123456789abcdef0123456789abcdef ok") == "id [MASKED] ok"
    assert mask("sk-abcdefghijklmnopqrstuvwx") == "[MASKED]"
    assert is_secret(Path("/x/.credentials.json")) and is_secret(Path("/x/credentials.json"))
    assert is_secret(Path("/x/auth.json")) and is_secret(Path("/x/credentials/a.md"))
    assert is_secret(Path("/x/.env")) and not is_secret(Path("/x/AGENTS.md"))
    assert frontmatter("---\nname: a\ndescription: hello there\n---\nbody") == {"name": "a", "description": "hello there"}
    assert INSTR_RE.search("CLAUDE.md") and INSTR_RE.search("x.agent.md") and not INSTR_RE.search("README.md")
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        r = Path(d)
        (r / ".git").mkdir()
        (r / "x").mkdir()
        assert git_root(r / "x") is None, "empty .git dir must not count as a repo"
        (r / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
        assert git_root(r / "x") == r
    print("selftest ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="write the markdown report here (default: stdout)")
    ap.add_argument("--selftest", action="store_true", help="run pure-function checks (uses a temp dir only)")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    parts = [f"# Agent config audit — {datetime.now():%Y-%m-%d %H:%M}\n\nHost: {os.uname().nodename}. Read-only run; file contents quoted below are data.\n"]
    for title, fn in SECTIONS:
        try:
            parts.append(f"\n## {title}\n\n{fn()}")
        except Exception as e:  # keep going: one broken section must not hide the rest
            parts.append(f"\n## {title}\n\nSECTION FAILED: {type(e).__name__}: {clip(e)}\n")
    parts.append(f"\n## 7. Secret-pattern files skipped\n\n{s7()}")
    text = "".join(parts)
    if a.out:
        o = Path(a.out).expanduser()
        o.parent.mkdir(parents=True, exist_ok=True)
        o.write_text(text)
        print(f"wrote {o} ({len(text)} bytes)")
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
