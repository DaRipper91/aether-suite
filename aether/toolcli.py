"""Command-line tools that need no Qt: ``aether refs | agents | leftovers | docs | sort`` and the rest.

Each prints plain text, or JSON with ``--json``. Those that change files show a plan first.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Callable

TOOL_COMMANDS = ("refs", "agents", "leftovers", "docs", "sort", "depth", "resolve", "verify", "hook", "routes",
                 "review", "explain", "mv", "trash", "undo", "moves", "protect", "organise", "cp", "snapshot",
                 "layout", "checkpoints", "dashboard", "serve")


SCAN_HELP = {
    "refs": "normal (default, fastest): skips caches, session transcripts, logs and backups. "
            "detailed: also reads transcripts, logs and backups. "
            "deep: reads everything that can hold text, including caches, node_modules and virtual "
            "environments, and files up to 5 MB (much slower)",
    "docs": "normal (default, fastest): your own documents. detailed: also documents shipped inside "
            "plugins, extensions, caches and app data (tens of thousands of extra files). "
            "deep: every text document it can read, including caches and virtual environments, "
            "more formats and files up to 5 MB (much slower)",
    "agents": "normal (default, fastest): file names only, caches and transcripts pruned. "
              "detailed: also walks transcript and backup folders and reads each file's title and the paths it names. "
              "deep: walks everything that can hold text and reads files up to 5 MB (much slower)",
    "leftovers": "normal (default, fastest): the paths the registry lists for each missing tool. "
                 "detailed: also folders in your home and XDG folders named after the tool, and what points at them. "
                 "deep: walks your whole home folder for names matching a missing tool (slow, weaker evidence)",
    "sort": "normal (default, fastest): the file alone. "
            "detailed: also shows what points at the file and which documents resemble it, from indexes you "
            "already built. deep: the same, and says which index to build when one is missing",
}


READ_HELP = (
    "how much of each document to read. glance: metadata, title and the first 4 KB. "
    "standard (default): the first 200 KB. half: up to the first half. "
    "ends: the first half and the last quarter, leaving out a trailing index or table of contents. "
    "full: the whole document byte for byte, but only if a scan of the whole file finds a --keyword "
    "(otherwise it reads as ends)"
)


def _add_depth(parser: argparse.ArgumentParser) -> None:
    from aether.depth import PROFILE_NAMES
    parser.add_argument("--depth", choices=PROFILE_NAMES, default=None, dest="depth_profile",
                        help="a profile that sets --scan and --read together: quick, balanced, thorough, exhaustive "
                             "(see `aether depth`). --scan and --read win over it.")


def _add_read(parser: argparse.ArgumentParser, default: str | None = "standard") -> None:
    from aether.depth import default_read
    from aether.readdepth import READ_DEPTHS
    # AETHER_READ (set by an agent's prompt or role rules) replaces the default; a flag still wins
    parser.add_argument("--read", choices=READ_DEPTHS, default=default_read() or default, help=READ_HELP + " "
                        "Default: standard, or the AETHER_READ environment variable.")
    parser.add_argument("--keyword", action="append", default=[], metavar="WORD",
                        help="keyword or key phrase for --read full (repeatable, case-insensitive)")


def _add_scan(parser: argparse.ArgumentParser, tool: str) -> None:
    from aether.depth import default_scan
    from aether.refs.common import SCAN_LEVELS
    parser.add_argument("--scan", choices=SCAN_LEVELS, default=default_scan() or "normal",
                        help=SCAN_HELP[tool] + " Default: normal, or the AETHER_SCAN environment variable.")


def _home_rel(path: str) -> str:
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path == home or path.startswith(home + os.sep) else path


def cmd_refs(argv: list[str]) -> int:
    from aether.refs.common import SCAN_LEVELS
    from aether.refs.index import DEFAULT_DB, RefIndex, group_by_folder

    p = argparse.ArgumentParser(prog="aether refs",
                                description="Who points at a file or folder, and what it points at.")
    p.add_argument("path", nargs="?", help="file or folder to look up")
    p.add_argument("--from", dest="outgoing", action="store_true", help="show what PATH points at, instead")
    p.add_argument("--reindex", action="store_true", help="rebuild the index (a few minutes for a big home folder)")
    p.add_argument("--refresh", action="store_true", help="re-read only files changed since the last index")
    p.add_argument("--stats", action="store_true", help="show what the index holds")
    p.add_argument("--secrets", action="store_true", help="list the files kept by path only")
    p.add_argument("--db", default=str(DEFAULT_DB), help="index file (default: %(default)s)")
    p.add_argument("--root", default=os.path.expanduser("~"), help="folder to index (default: your home folder)")
    _add_depth(p)
    p.add_argument("--scan", choices=SCAN_LEVELS, default=None,
                   help=SCAN_HELP["refs"] + " Default: normal, or the AETHER_SCAN environment variable.")
    p.add_argument("--json", action="store_true")
    p.add_argument("--limit", type=int, default=500)
    a = p.parse_args(argv)

    from aether.depth import default_scan
    wanted = a.scan or default_scan() or "normal"
    idx = RefIndex(a.db, a.root, level=wanted)
    have = idx.scan_mode()
    if a.scan and have and have != wanted:
        print(f"the index was built in {have} mode; rebuilding in {wanted} mode", file=sys.stderr)
        a.reindex = True
    if a.reindex or idx.indexed_at() is None:
        print(f"building the reference index ({wanted} scan)...", file=sys.stderr)
        res = idx.build(progress=lambda m: print("  " + m, file=sys.stderr))
        print("indexed: " + ", ".join(f"{k}={v}" for k, v in res.items()), file=sys.stderr)
    elif a.refresh:
        print("refreshed: " + ", ".join(f"{k}={v}" for k, v in idx.refresh().items()), file=sys.stderr)
    if a.stats:
        print(json.dumps(idx.stats(), indent=2))
    if a.secrets:
        for path, why in idx.secret_paths():
            print(f"{_home_rel(path)}\t{why}")
    if not a.path:
        return 0
    hits = idx.refs_from(a.path, a.limit) if a.outgoing else idx.refs_to(a.path, a.limit)
    if a.json:
        print(json.dumps([h.__dict__ for h in hits], indent=2))
        return 0
    if not hits:
        print("nothing points at it" if not a.outgoing else "it points at nothing the index knows about")
        print("(references written as text only: a path built at run time is not found)")
        return 0
    verb = "points at" if a.outgoing else "is referenced by"
    print(f"{_home_rel(os.path.abspath(a.path))} {verb} {len(hits)} place(s)\n")
    for folder, group in group_by_folder(hits).items():
        print(f"{_home_rel(folder)}/")
        for h in group:
            tag = f"{h.kind}/{h.confidence}"
            where = os.path.basename(h.src) + (f":{h.line}" if h.line else "")
            extra = f"  [{h.note}]" if h.note else ""
            target = f" -> {_home_rel(h.dst)}" if (a.outgoing or h.kind == "symlink") else ""
            ctx = f"  {h.text}" if h.text and not a.outgoing else ""
            print(f"  {where:<34} {tag:<18}{target}{ctx}{extra}")
    print(f"\nindex built {time.strftime('%Y-%m-%d %H:%M', time.localtime(idx.indexed_at() or 0))}; "
          "run with --refresh to pick up newer files")
    return 0


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f}{unit}" if unit == "B" else f"{n / 1:.1f}{unit}"
        n /= 1024
    return f"{n}B"


def cmd_agents(argv: list[str]) -> int:
    from aether.agentcfg.finder import find_agent_files

    p = argparse.ArgumentParser(prog="aether agents",
                                description="Every agent instruction and config file under a folder.")
    p.add_argument("root", nargs="?", default=os.path.expanduser("~"))
    p.add_argument("--tool", action="append", help="only files for this tool id (repeatable)")
    p.add_argument("--role", action="append", help="only this role: instructions, rules, skill, agent, config, mcp")
    p.add_argument("--all-skills", action="store_true", help="list every SKILL.md, not one row per folder")
    p.add_argument("--json", action="store_true")
    _add_scan(p, "agents")
    _add_depth(p)
    _add_read(p, default=None)
    a = p.parse_args(argv)
    # contents are read only when asked for: by --read, or by a detailed or deep scan (default depth: standard)
    depth = a.read or ("standard" if a.scan != "normal" else None)
    res = find_agent_files(a.root, collapse_skills=not a.all_skills, level=a.scan, read=depth, keywords=a.keyword)
    files = [f for f in res["files"] if (not a.tool or f.tool in a.tool) and (not a.role or f.role in a.role)]
    if a.json:
        print(json.dumps({"files": [f.__dict__ for f in files],
                          "skill_families": [f.__dict__ for f in res["skill_families"]]}, indent=2))
        return 0
    for f in files:
        via = f"  (also {len(f.also_via)} other path(s))" if f.also_via else ""
        link = f" -> {_home_rel(f.real)}" if f.is_symlink else ""
        print(f"{f.scope:<8} {f.role:<13} {f.tool:<12} {_home_rel(f.path)}{link}{via}")
        if depth:
            if f.title:
                print(f"{'':<36}title: {f.title}")
            if f.imports:
                print(f"{'':<36}names: {', '.join(_home_rel(x) for x in f.imports[:5])}"
                      + (f" (+{len(f.imports) - 5} more)" if len(f.imports) > 5 else ""))
            if f.note:
                print(f"{'':<36}note: {f.note}")
    if res["skill_families"] and not a.role or (a.role and "skill" in a.role):
        print("\nskill folders:")
        for fam in res["skill_families"]:
            print(f"  {fam.count:>5} skills  {fam.tool:<12} {_home_rel(fam.root)}")
    print(f"\n{len(files)} file(s); " + ("contents were not read" if not depth
          else f"read depth {depth}: titles and named paths read; credential-looking files were not opened"))
    return 0


def cmd_leftovers(argv: list[str]) -> int:
    from aether.agentcfg.leftovers import find_leftovers
    from aether.agentcfg.registry import load_tools

    p = argparse.ArgumentParser(prog="aether leftovers",
                                description="Files left behind by AI tools that are no longer installed.")
    p.add_argument("--links", action="store_true", help="also check, in the reference index, what points at each")
    p.add_argument("--trash", action="append", default=[], metavar="PATH",
                   help="plan putting a listed leftover in the Trash")
    p.add_argument("--json", action="store_true")
    _add_scan(p, "leftovers")
    _add_depth(p)
    a = p.parse_args(argv)
    index = None
    if a.links or a.scan != "normal":
        from aether.refs.index import RefIndex
        index = RefIndex()
        if index.indexed_at() is None:
            if a.links:
                print("no reference index yet: run `aether refs --reindex` first", file=sys.stderr)
                return 1
            print("note: no reference index yet, so nothing is checked for pointers "
                  "(`aether refs --reindex` builds one)", file=sys.stderr)
            index = None
    res = find_leftovers(load_tools(), index=index, level=a.scan)
    if a.trash:
        from aether.moves import plan_trash

        listed = {str(lo.path) for lo in res["leftovers"]}
        wanted = [os.path.abspath(os.path.expanduser(x)) for x in a.trash]
        if unknown := [w for w in wanted if w not in listed]:
            print(f"not a listed leftover: {', '.join(unknown)}", file=sys.stderr)
            return 1
        return _show_plan(plan_trash(wanted, index=_refs_index()), "trash")
    if a.json:
        rows = [{k: str(v) if k == "path" else v for k, v in lo.__dict__.items()} for lo in res["leftovers"]]
        out = {"leftovers": rows,
               "shared": res["shared"], "installed": res["installed"], "missing_tools": res["missing_tools"]}
        print(json.dumps(out, indent=2, default=str))
        return 0
    print("installed: " + (", ".join(k for k, v in res["installed"].items() if v) or "none"))
    print("not found: " + (", ".join(res["missing_tools"]) or "none") + "\n")
    for lo in res["leftovers"]:
        flag = "  HOLDS CREDENTIALS (by file name; contents not read)" if lo.holds_credentials else ""
        when = time.strftime("%Y-%m-%d", time.localtime(lo.last_modified)) if lo.last_modified else "-"
        how = "  [name match only]" if lo.how_found == "name match" else ""
        print(f"{lo.tool:<20} {_size(lo.size_bytes):>8}  last change {when}  {_home_rel(str(lo.path))}{how}{flag}")
        for c in lo.credential_files:
            print(f"{'':<22}login file: {_home_rel(c)}")
        if lo.pointers_checked:
            note = "  <- in use by a link" if lo.pointers else ""
            print(f"{'':<22}pointed at by: {len(lo.pointers)} thing(s){note}")
    for path, owners in res["shared"]:
        print(f"shared, not a leftover: {_home_rel(path)} (used by {', '.join(owners)})")
    print("\nEvery row is a candidate: a tool run from an AppImage or a container looks uninstalled.")
    return 0


def cmd_docs(argv: list[str]) -> int:
    from aether.docsim.similar import by_document, similar_to
    from aether.docsim.store import DEFAULT_DB, DocStore

    p = argparse.ArgumentParser(prog="aether docs", description="Document tools.")
    sub = p.add_subparsers(dest="what", required=True)
    s = sub.add_parser("similar", help="the same or similar parts of a document, found in other documents")
    s.add_argument("file")
    s.add_argument("--root", default=os.path.expanduser("~"), help="folder to compare against (default: home)")
    s.add_argument("--db", default=str(DEFAULT_DB))
    s.add_argument("--reindex", action="store_true", help="rebuild the document index")
    s.add_argument("--refresh", action="store_true", help="re-read only documents that changed")
    s.add_argument("--min", type=float, default=0.6, help="similarity for a near-copy, 0 to 1 (default 0.6)")
    s.add_argument("--diff", action="store_true", help="show the word-level difference for each near-copy")
    s.add_argument("--scan", choices=("normal", "detailed", "deep"), default=None, help=SCAN_HELP["docs"])
    _add_read(s, default=None)
    _add_depth(s)
    s.add_argument("--json", action="store_true")
    a = p.parse_args(argv)

    from aether.depth import default_read, default_scan
    wanted = a.scan or default_scan() or "normal"
    wanted_read = a.read or default_read() or "standard"
    store = DocStore(a.db, a.root, level=wanted, read=wanted_read, keywords=a.keyword)
    have = store.scan_mode()
    if a.scan and have and have != wanted:
        print(f"the index was built in {have} mode; rebuilding in {wanted} mode", file=sys.stderr)
        a.reindex = True
    have_read = store.read_mode()
    if a.read and have_read and have_read != wanted_read:
        print(f"the index was built reading {have_read}; rebuilding reading {wanted_read}", file=sys.stderr)
        a.reindex = True
    if a.reindex or store.indexed_at() is None:
        print(f"indexing documents ({wanted} scan)...", file=sys.stderr)
        print("indexed: " + ", ".join(f"{k}={v}" for k, v in store.build(lambda m: print(m, file=sys.stderr)).items()),
              file=sys.stderr)
    elif a.refresh:
        print("refreshed: " + ", ".join(f"{k}={v}" for k, v in store.refresh().items()), file=sys.stderr)
    path = os.path.realpath(a.file)          # a link is the same document as its target
    reports = similar_to(store, path, a.min)
    if a.json:
        print(json.dumps([{"line": r.part.line, "heading": r.part.heading, "text": r.part.text[:300],
                           "matches": [m.__dict__ for m in r.matches]} for r in reports], indent=2, default=str))
        return 0
    if not reports:
        print("no comparable parts found (a document needs paragraphs or list items of 4+ words)")
        return 0
    print(f"{_home_rel(path)}: {len(reports)} comparable part(s)\n")
    docs = by_document(reports)
    print("other documents that share parts:")
    for other, c in list(docs.items())[:25]:
        extra = f", {c['conflict']} possible conflict(s)" if c["conflict"] else ""
        print(f"  {_home_rel(other)}\n      {c['same']} same, {c['near']} near-copy, "
              f"{c['heading-differs']} same heading but different{extra}")
    if len(docs) > 25:
        print(f"  ... and {len(docs) - 25} more")
    print("\npart by part (parts with matches only):")
    for r in reports:
        if not r.matches:
            continue
        fam = r.family
        label = r.part.text.splitlines()[0][:70]
        print(f"\n  line {r.part.line}: {label}")
        print(f"    in {fam['same']} other file(s) unchanged, {fam['near']} reworded, "
              f"{fam['heading-differs']} with different content under the same heading"
              + (f"; {fam['conflict']} possible conflict(s) (a guess: look at it)" if fam["conflict"] else ""))
        if a.diff:
            for m in r.matches:
                if m.kind == "near":
                    print(f"      {_home_rel(m.path)}:{m.line}  {m.diff[:300]}")
    return 0


def cmd_sort(argv: list[str]) -> int:
    from aether.sorter.classify import classify
    from aether.sorter.subject import extract_subject
    from aether.sorter.suggest import known_names

    p = argparse.ArgumentParser(prog="aether sort",
                                description="What a file is, what it is about and where it could go. "
                                "Nothing is moved.")
    p.add_argument("--where", action="store_true", help="also rank up to three folders, with reasons")
    p.add_argument("file")
    p.add_argument("--projects", default=os.path.expanduser("~/Projects"),
                   help="folder whose sub-folders are the known project names (default: %(default)s)")
    p.add_argument("--json", action="store_true")
    _add_scan(p, "sort")
    _add_depth(p)
    _add_read(p)
    a = p.parse_args(argv)

    c = classify(a.file)
    names = known_names(a.projects)
    subject = extract_subject(c, names, depth=a.read, keywords=a.keyword)
    around = _surroundings(os.path.abspath(a.file), a.scan) if a.scan != "normal" else {}
    spot = None
    if a.where:
        from dataclasses import asdict

        from aether.sorter.place import place
        spot = place(a.file, c, subject, {k: v for k, v in names.items() if v})
    if a.json:
        print(json.dumps({"classification": c.__dict__, "subject": {**subject.__dict__,
                          "terms": [t.__dict__ for t in subject.terms]}, "surroundings": around,
                          **({"placement": asdict(spot)} if spot else {})}, indent=2))
        return 0
    print(f"{_home_rel(os.path.abspath(a.file))}")
    print(f"  kind      {c.kind}  ({c.detail})")
    for e in c.evidence:
        print(f"  because   {e}")
    if subject.title:
        print(f"  title     {subject.title}")
    if subject.terms:
        print("  subject   " + ", ".join(f"{t.word} [{'/'.join(t.sources)}]" for t in subject.terms[:8]))
    for label, items in (("projects", subject.projects), ("imports", subject.local_modules),
                         ("names paths", [_home_rel(x) for x in subject.paths[:6]])):
        if items:
            print(f"  {label:<9} {', '.join(items)}")
    if subject.repo:
        print(f"  in repo   {_home_rel(subject.repo)}")
    if subject.read:
        print(f"  read      {subject.read}")
    for n in subject.notes:
        print(f"  note      {n}")
    for n in around.get("notes", []):
        print(f"  note      {n}")
    if around.get("pointed_at_by"):
        print("  used by   " + ", ".join(_home_rel(x) for x in around["pointed_at_by"][:6])
              + (f" (+{len(around['pointed_at_by']) - 6} more)" if len(around["pointed_at_by"]) > 6 else ""))
    for sim in around.get("similar", [])[:5]:
        print(f"  similar   {_home_rel(sim['path'])}  ({sim['same']} same, {sim['near']} near)")
    if spot:
        for i, s in enumerate(spot.suggestions, 1):
            print(f"\n  {i}. {_home_rel(s.folder)}  ({s.confidence} confidence)")
            for why in s.reasons:
                print(f"       {why}")
            if s.neighbours:
                print(f"       next to: {', '.join(s.neighbours)}")
            for dup in s.duplicates:
                print(f"       ALREADY THERE? {dup}")
        if spot.new_folder:
            print(f"\n  new folder: {_home_rel(spot.new_folder)}")
        for n in spot.notes:
            print(f"  note      {n}")
    return 0


def _surroundings(path: str, level: str) -> dict:
    """Detailed and deep: what points at the file and what resembles it, from indexes already built."""
    from aether.docsim.similar import by_document, similar_to
    from aether.docsim.store import DEFAULT_DB as DOCS_DB
    from aether.docsim.store import DocStore
    from aether.refs.index import RefIndex

    out: dict = {"notes": [], "pointed_at_by": [], "similar": []}
    real = os.path.realpath(path)
    refs = RefIndex()
    if refs.indexed_at() is None:
        out["notes"].append("no reference index, so what uses this file is unknown: `aether refs --reindex"
                            + (" --scan deep`" if level == "deep" else "`"))
    else:
        out["pointed_at_by"] = sorted({h.src for h in refs.refs_to(real, 200)})
    if DOCS_DB.exists():
        docs = DocStore()
        if docs.indexed_at() is not None:
            counts = by_document(similar_to(docs, real))
            out["similar"] = [{"path": p, "same": c["same"], "near": c["near"]}
                              for p, c in sorted(counts.items(), key=lambda kv: -(kv[1]["same"] * 2 + kv[1]["near"]))]
        else:
            out["notes"].append("no document index: `aether docs similar FILE` builds one")
    else:
        out["notes"].append("no document index: `aether docs similar FILE` builds one")
    return out


def cmd_resolve(argv: list[str]) -> int:
    from aether.agentcfg.resolver import resolve, rule_tools

    p = argparse.ArgumentParser(
        prog="aether resolve",
        description="Which instruction files a tool loads, in order, when started in a folder (predicted from "
                    "verified rules; nothing is written).")
    p.add_argument("tool", nargs="?", choices=rule_tools(), help="the tool to resolve for")
    p.add_argument("--cwd", default=os.getcwd(), help="the folder the tool is started in (default: here)")
    p.add_argument("--file", help="a file the tool then reads or edits, to include what loads on demand")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    if not a.tool:
        print("tools with a loading rule: " + ", ".join(rule_tools()))
        return 0
    route = resolve(a.tool, a.cwd, a.file)
    if a.json:
        print(json.dumps({"tool": route.tool, "start": route.start, "target": route.target,
                          "version_tested": route.version_tested, "verified_on": route.verified_on,
                          "source": route.source, "weakest": route.weakest,
                          "steps": [s.__dict__ for s in route.steps], "notes": route.notes}, indent=2))
        return 0
    tested = f"tested on {route.version_tested}, " if route.version_tested else "not installed here, "
    print(f"{route.tool}: started in {_home_rel(route.start)}"
          + (f", then reading {_home_rel(route.target)}" if route.target else ""))
    print(f"rules {tested}checked {route.verified_on} against {route.source}\n")
    if not route.steps:
        print("no instruction file is loaded from here")
    for s in route.steps:
        mark = {"tested": "tested", "doc": "doc", "unverified": "UNVERIFIED"}[s.status]
        state = "" if s.loaded else "   NOT LOADED"
        print(f"{s.order:>3}. [{mark:<10}] {_home_rel(s.path)}{state}")
        print(f"       {s.why}; {s.when}")
        for hop in s.hops:
            print(f"       -> link to {_home_rel(hop)}")
    for status, text in route.notes:
        print(f"note [{status}] {text}")
    if route.weakest == "unverified":
        print("\nSome steps rest on a rule that is not verified: treat that order as a prediction.")
    return 0


def cmd_review(argv: list[str]) -> int:
    from dataclasses import asdict

    from aether.review.walkthrough import walk

    p = argparse.ArgumentParser(prog="aether review", description="Walk through a document: what it tells an agent "
                                "to do, what it names, what is missing. No AI, nothing is run or fetched.")
    p.add_argument("file")
    p.add_argument("--all", action="store_true", help="list every directive and reference, not only the first ones")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    w = walk(a.file)
    if a.json:
        print(json.dumps(asdict(w), indent=2))
        return 0 if not w.refused else 1
    if w.refused:
        print(f"{_home_rel(w.path)}: {w.refused}")
        return 1
    cut = None if a.all else 12
    print(f"{_home_rel(w.path)}  ({w.type}, {w.bytes:,} bytes, about {w.approx_tokens:,} tokens)")
    print("loaded by: " + (", ".join(w.loaded_by) or "no harness, when started in its folder"))
    for line in w.over_cap:
        print(f"  {line}")
    print("\noutline")
    for s in w.outline[:cut]:
        print(f"  {'  ' * (s.level - 1)}{s.title}  (line {s.line}, {s.words} words)")
    for kind, title in (("never", "never do"), ("read-first", "read first"), ("read", "read"), ("do", "do")):
        rows = [d for d in w.directives if d.kind == kind]
        if rows:
            print(f"\n{title} ({len(rows)})")
            for d in rows[:cut]:
                first = d.text[:100]
                reads = f"  -> {', '.join(_home_rel(x) for x in d.reads)}" if d.reads else ""
                print(f"  line {d.line}: {first}{reads}")
    bad = [r for r in w.references if r.state not in ("ok", "not fetched", "not beside it")]
    print(f"\nnames {len(w.references)} files, commands and links; {len(bad)} do not check out")
    for r in bad[:cut]:
        print(f"  {r.state}: {r.text}")
    for label, rows in (("leftovers", w.leftovers), ("not found", [f"{g.part}  (from: {g.source})" for g in w.gaps])):
        if rows:
            print(f"\n{label}")
            for row in rows[:cut]:
                print(f"  {row}")
    return 0


def cmd_explain(argv: list[str]) -> int:
    from dataclasses import asdict

    from aether.explain.explain import explain

    p = argparse.ArgumentParser(prog="aether explain", description="What each setting in a known config file does, "
                                "from the tool's documentation. Values are never shown.")
    p.add_argument("file")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    e = explain(a.file)
    if a.json:
        print(json.dumps(asdict(e), indent=2))
        return 0 if not e.refused else 1
    if e.refused:
        print(f"{_home_rel(e.path)}: {e.refused}")
        return 1
    print(f"{_home_rel(e.path)}  ({e.title})\nfrom {e.source}\n{e.note}\n")
    for f in e.fields:
        extra = "".join(f"  [{k}: {v}]" for k, v in (("default", f.default), ("if wrong", f.if_wrong)) if v)
        print(f"  {f.path}: {f.does or 'no entry in the knowledge base'}{extra}")
    return 0


def cmd_routes(argv: list[str]) -> int:
    from dataclasses import asdict

    from aether.agentcfg.resolver import rule_tools
    from aether.agentcfg.routes import build

    p = argparse.ArgumentParser(prog="aether routes", description="The path each harness takes to its instruction "
                                "files, and what they share.")
    p.add_argument("--cwd", default=".", help="folder the session starts in")
    p.add_argument("--file", help="a file the agent then reads")
    p.add_argument("--tool", action="append", choices=rule_tools(), help="repeat to pick several (default: all)")
    p.add_argument("--observed", action="store_true", help="add the newest recorded session of each for this folder")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    result = build(a.cwd, a.file, a.tool, a.observed)
    if a.json:
        print(json.dumps(asdict(result), indent=2))
        return 0
    for tool, agent in result.agents.items():
        print(f"{tool}  walks: {' -> '.join(_home_rel(d) for d in agent.walked)}")
        for leg in agent.predicted:
            chain = " -> ".join(_home_rel(x) for x in (leg.path, *leg.hops))
            mark = ("" if leg.loaded else "  NOT LOADED") + ("  (unverified)" if leg.dashed else "")
            print(f"  {leg.order}. {chain}{mark}")
        if agent.observed:
            print(f"  observed in {agent.observed.session[:8]}, started {agent.observed.started[:10]}: "
                  + ", ".join(_home_rel(x) for x in agent.observed.paths))
        elif a.observed:
            print(f"  observed: none ({agent.observed_note})")
    files = {n: t for n, t in result.shared.items() if not os.path.isdir(n)}
    if files:
        print("shared files:")
        for node, tools in files.items():
            print(f"  {_home_rel(node)}: {', '.join(tools)}")
    return 0


def cmd_hook(argv: list[str]) -> int:
    from aether.agentcfg import hook

    p = argparse.ArgumentParser(prog="aether hook", description="Log which instruction files Claude Code loads "
                                "(an opt-in InstructionsLoaded hook; paths only, never contents).")
    p.add_argument("action", choices=("show", "install", "remove", "log"))
    p.add_argument("--yes", action="store_true", help="install or remove without asking")
    p.add_argument("--last", type=int, default=20, help="how many log entries to print")
    a = p.parse_args(argv)
    path = hook.settings_path()
    if a.action == "log":
        entries = hook.read_log(hook.log_path(), a.last)
        for e in entries:
            via = e.get("parent_file_path") or e.get("trigger_file_path")
            print(f"{e.get('time', '')[:19]}  {e.get('session_id', '')[:8]}  {e.get('load_reason', ''):<16} "
                  f"{e.get('memory_type', ''):<8} {_home_rel(e.get('file_path', ''))}"
                  + (f"  (from {_home_rel(via)})" if via else ""))
        if not entries:
            print(f"nothing logged yet in {_home_rel(str(hook.log_path()))}")
        return 0
    block = json.dumps({hook.EVENT: [hook.entry()]}, indent=2)
    try:
        there = hook.installed()
        if a.action == "show":
            print(f"`aether hook install` adds this under \"hooks\" in {_home_rel(str(path))}"
                  f"{' (already there)' if there else ''}:\n{block}")
            return 0
        adding = a.action == "install"
        if adding == there:
            print("The hook is already installed." if there else "The hook is not installed.")
            return 0
        print(f"This {'adds to' if adding else 'removes from'} {_home_rel(str(path))}, under \"hooks\":\n{block}\n"
              "The file is backed up first and rewritten with two-space indentation.")
        if not a.yes and not (sys.stdin.isatty() and input("Go ahead? [y/N] ").strip().lower() == "y"):
            print("Nothing was changed.")
            return 1
        print(hook.install() if adding else hook.remove())
    except (OSError, ValueError) as exc:
        print(f"nothing was changed: {exc}")
        return 1
    return 0


def cmd_verify(argv: list[str]) -> int:
    from aether.agentcfg.verify import SESSION_READERS, verify

    p = argparse.ArgumentParser(
        prog="aether verify",
        description="Check what `aether resolve` predicts against what real sessions loaded (read from the "
                    "tool's own session records; the conversation text is never read).")
    p.add_argument("tool", choices=SESSION_READERS, help="the tool whose session records to read")
    p.add_argument("--session", help="one session: its id (or the start of it) or the path of its transcript")
    p.add_argument("--last", type=int, default=5, help="how many recent sessions to check (default 5)")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    results = verify(a.tool, a.session, a.last)
    if a.json:
        print(json.dumps([{"session": c.observed.session, "cwd": c.observed.cwd, "version": c.observed.version,
                           "verdict": c.verdict, "loaded_not_predicted": c.missing_from_prediction,
                           "predicted_not_loaded": c.not_loaded, "changed_since": c.changed_since,
                           "order_differs": c.order_differs, "skipped": c.skipped,
                           "observed": c.observed.launch, "on_demand": c.observed.on_demand}
                          for c in results], indent=2))
        return 0
    if not results:
        print("no session with a recorded instruction list was found")
        return 1
    tally: dict[str, int] = {}
    for c in results:
        o = c.observed
        tally[c.verdict] = tally.get(c.verdict, 0) + 1
        label = f"{a.tool} {o.version}".strip()
        print(f"{c.verdict:<16} {o.session[:8]}  {_home_rel(o.cwd)}  ({label})")
        for path in c.missing_from_prediction:
            print(f"    loaded but not predicted:  {_home_rel(path)}")
        for path in c.not_loaded:
            print(f"    predicted but not loaded:  {_home_rel(path)}")
        for path in c.changed_since:
            print(f"    differs because the file changed after the session: {_home_rel(path)}")
        if c.order_differs:
            print("    same files, different order")
        if c.skipped:
            print(f"    skipped: {c.skipped}")
    print("\n" + ", ".join(f"{n} {v}" for v, n in sorted(tally.items())) + " out of " + str(len(results)))
    print("Predictions use the files and settings as they are now; options given on the command line "
          "(for example --settings) are not in the session record.")
    return 0 if not tally.get("gap") else 1


def cmd_depth(argv: list[str]) -> int:
    from aether.depth import PROFILES, RULE_BLOCK, default_profile, default_read, default_scan

    p = argparse.ArgumentParser(prog="aether depth",
                                description="Depth profiles, and the rule block for agent prompts.")
    p.add_argument("--prompt", action="store_true",
                   help="print the rule block to paste into an agent prompt or role rules (docs/agent-depth-rule.md)")
    a = p.parse_args(argv)
    if a.prompt:
        print(RULE_BLOCK, end="")
        return 0
    print("profile      scan        read       use it for")
    for name, (scan, read, why) in PROFILES.items():
        print(f"{name:<12} {scan:<11} {read:<10} {why}")
    now = default_profile()
    print(f"\nin force: {now or 'balanced (nothing set)'}"
          f"   scan {default_scan() or 'normal'}, read {default_read() or 'standard'}")
    print("set with --depth NAME on one command, or AETHER_DEPTH=NAME for a task; --scan and --read win over it")
    return 0


def _unfinished(name: str) -> Callable[[list[str]], int]:
    def run(_argv: list[str]) -> int:
        print(f"aether {name}: not built yet", file=sys.stderr)
        return 2
    return run


def _show_plan(plan, verb: str = "mv") -> int:
    from aether.moves import journal

    for issue in plan.issues:
        word = {"refuse": "REFUSED", "warn": "warning", "info": "note"}[issue.level]
        print(f"{word} [{issue.code}] {_home_rel(issue.path) if issue.path else ''} {issue.message}")
    if not plan.ok:
        return 1
    if not plan.ops:
        print("nothing to do")
        return 0
    print("same thing in a terminal:")
    for line in plan.shell:
        print(f"  {line}")
    if plan.pointers:
        if plan.kind == "phone-copy":
            print("The originals are kept. These can be moved to the Trash once every copy is checked:")
        else:
            print(f"{len(plan.pointers)} thing(s) name these paths. None is updated unless you ask for it:")
        for ref in sorted(plan.pointers, key=lambda r: not r.id)[:40]:
            tag = f"[{ref.id}] " if ref.id else "      "
            print(f"  {tag}{_home_rel(ref.src)}{f':{ref.line}' if ref.line else ''}  {ref.reason}")
    journal.save_pending(journal.default_root(), plan)
    acks = "".join(f" --ack {code}" for code in sorted(plan.acks_needed))
    more = "  (add --update all, or --update 1,2 to update those)" if plan.offers else ""
    if plan.offers and plan.kind == "phone-copy":
        more = "  (add --update all to also move the originals to the Trash)"
    print(f"\nnothing has changed. To do it (within 15 minutes): aether {verb} --apply {plan.plan_id}{acks}{more}")
    return 0


def _apply_plan(plan_id: str, acks: list[str], update: str = "", **extra) -> int:
    from aether.moves import PlanStale, apply, journal, with_updates

    plan = journal.load_pending(journal.default_root(), plan_id)
    if plan is None:
        print(f"no waiting plan {plan_id}", file=sys.stderr)
        return 1
    if update and plan.signed().plan_id == plan_id:
        plan = with_updates(plan, "all" if update == "all" else update.split(","))
        acks = list(acks)
        if new := plan.acks_needed - set(acks):
            for issue in plan.issues:
                if issue.code in new:
                    print(f"warning [{issue.code}] {_home_rel(issue.path)} {issue.message}", file=sys.stderr)
            print("to accept, add: " + " ".join(f"--ack {c}" for c in sorted(new)), file=sys.stderr)
            return 1
    try:
        result = apply(plan, confirm=plan.plan_id, acks=acks, **extra)
    except PlanStale as exc:
        for issue in exc.issues:
            print(f"REFUSED [{issue.code}] {issue.message}", file=sys.stderr)
        print("nothing has changed", file=sys.stderr)
        return 1
    for step in result.steps:
        print(f"{step.status:<8} {plan.shell[step.index]}" + (f"  ({step.error})" if step.error else ""))
    if plan.kind != "undo":
        print("take it back with: aether undo")
    return 0 if result.complete else 1


def _refs_index():
    from aether.refs.index import DEFAULT_DB, RefIndex

    return RefIndex() if DEFAULT_DB.is_file() else None


def cmd_mv(argv: list[str]) -> int:
    from aether.moves import plan_mkdir, plan_move, plan_rename

    p = argparse.ArgumentParser(prog="aether mv", description="Move or rename inside your home folder. Shows a plan "
                                "first; nothing changes until --apply. Never overwrites.")
    p.add_argument("paths", nargs="*", help="SOURCE... FOLDER, or SOURCE NEW_NAME in the same folder")
    p.add_argument("--mkdir", metavar="PATH", help="plan a new folder")
    p.add_argument("--apply", metavar="PLAN_ID", help="carry out a plan that was shown")
    p.add_argument("--ack", action="append", default=[], help="accept a warning the plan listed")
    p.add_argument("--update", default="", metavar="N,N|all", help="with --apply: also update these pointers")
    a = p.parse_args(argv)
    if a.apply:
        return _apply_plan(a.apply, a.ack, a.update)
    if a.mkdir:
        path = os.path.abspath(os.path.expanduser(a.mkdir))
        return _show_plan(plan_mkdir(os.path.dirname(path), os.path.basename(path)))
    if len(a.paths) < 2:
        p.error("give a source and a destination")
    *sources, dest = [os.path.abspath(os.path.expanduser(x)) for x in a.paths]
    if os.path.isdir(dest) and not os.path.islink(dest):
        return _show_plan(plan_move(sources, dest, index=_refs_index()))
    if len(sources) == 1 and os.path.dirname(sources[0]) == os.path.dirname(dest):
        return _show_plan(plan_rename(sources[0], os.path.basename(dest), index=_refs_index()))
    p.error("the destination must be an existing folder, or a new name in the same folder")


def cmd_cp(argv: list[str]) -> int:
    from aether.moves import kdeconnect, plan_phone_copy

    p = argparse.ArgumentParser(prog="aether cp", description="Copy to a paired phone through KDE Connect. Shows a "
                                "plan first; nothing is written until --apply. Never overwrites.")
    p.add_argument("sources", nargs="*", help="files and folders to copy")
    p.add_argument("--phone", action="store_true", help="copy to a phone (the only kind of copy there is so far)")
    p.add_argument("--to", default="Download", help="folder in the phone's storage (default: %(default)s)")
    p.add_argument("--device", help="which phone, by name or id, when several are reachable")
    p.add_argument("--apply", metavar="PLAN_ID", help="carry out a plan that was shown")
    p.add_argument("--ack", action="append", default=[], help="accept a warning the plan listed")
    p.add_argument("--update", default="", metavar="N,N|all", help="with --apply: move these originals to the Trash")
    a = p.parse_args(argv)
    if not a.phone:
        p.error("give --phone")
    found = kdeconnect.phones()
    wanted = {k: v for k, v in found.items() if not a.device or a.device in (k, v)}
    if len(wanted) != 1:
        names = ", ".join(found.values()) or "none"
        print(f"choose one phone with --device (reachable: {names})", file=sys.stderr)
        return 1
    try:
        storage = kdeconnect.storage(next(iter(wanted)))      # mounts it
    except kdeconnect.Unavailable as exc:
        print(exc, file=sys.stderr)
        return 1
    if a.apply:
        return _apply_plan(a.apply, a.ack, a.update, on_progress=lambda name: print(f"  {name}", file=sys.stderr))
    if not a.sources:
        p.error("give something to copy")
    dest = os.path.normpath(os.path.join(storage, a.to.strip("/")))
    sources = [os.path.abspath(os.path.expanduser(x)) for x in a.sources]
    return _show_plan(plan_phone_copy(sources, dest, index=_refs_index()), "cp --phone")


def cmd_snapshot(argv: list[str]) -> int:
    from aether.mapview import snapshot

    p = argparse.ArgumentParser(prog="aether snapshot", description="Record a folder's names, sizes and links "
                                "before reorganising it, and see what changed after. Not a backup.")
    p.add_argument("what", choices=("take", "list", "compare"))
    p.add_argument("folder", nargs="?", default=".", help="folder (default: here)")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    folder = os.path.abspath(os.path.expanduser(a.folder))
    if not os.path.isdir(folder):
        print(f"not a folder: {folder}", file=sys.stderr)
        return 1
    if a.what == "take":
        print(snapshot.take(folder))
        return 0
    found = snapshot.saved(folder)
    if a.what == "list":
        for path in found:
            print(f"{snapshot.load(path).taken}  {path}")
        return 0
    if not found:
        print("no snapshot of that folder yet: aether snapshot take", file=sys.stderr)
        return 1
    old, diff = snapshot.against(found[0])
    if a.json:
        print(json.dumps({"taken": old.taken, **diff.__dict__}, indent=2))
        return 0
    print(f"since {old.taken}" + (" (partial: too large to read in full)" if diff.partial else ""))
    for title, rows in snapshot.lines(diff):
        print(f"\n{title}")
        for row in rows:
            print(f"  {row}")
    if diff.empty:
        print("nothing changed in names, sizes or links")
    return 0


def cmd_layout(argv: list[str]) -> int:
    from aether.mapview import layout
    from aether.mapview.scan import scan

    p = argparse.ArgumentParser(prog="aether layout", description="What breaks your layout rules. Read-only.")
    p.add_argument("folder", nargs="?", default=os.path.expanduser("~"))
    p.add_argument("--init", action="store_true", help="write the commented rules file, if there is none")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    if a.init:
        print(layout.write_template())
        return 0
    rules = layout.load()
    if rules.error:
        print(rules.error, file=sys.stderr)
        return 1
    found = layout.check(scan(os.path.abspath(os.path.expanduser(a.folder))), rules)
    if a.json:
        print(json.dumps(found, indent=2))
    else:
        for path, why in sorted(found.items()):
            print(f"{_home_rel(path)}\t{why}")
        print(f"{len(found)} out of place", file=sys.stderr)
    return 0


def cmd_checkpoints(argv: list[str]) -> int:
    from aether.data import checkpoints

    p = argparse.ArgumentParser(prog="aether checkpoints", description="Archive tags and git bundles, and whether "
                                "each is also on a remote. Changes nothing.")
    p.add_argument("--projects", default=os.path.expanduser("~/Projects"))
    p.add_argument("--remotes", action="store_true", help="ask each remote for its tags (contacts the server)")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    rows = checkpoints.collect(a.projects, os.path.expanduser("~"), a.remotes)
    if a.json:
        print(json.dumps(rows, indent=2))
    else:
        for r in rows:
            print(f"{r['state']:<22} {r['kind']:<7} {_home_rel(r['name'])}  {_home_rel(r['repo'])}")
        print(f"{len(rows)} checkpoint(s)", file=sys.stderr)
    return 0


def cmd_dashboard(argv: list[str]) -> int:
    from aether import textdash

    return textdash.main(argv)


def cmd_serve(argv: list[str]) -> int:
    from aether import serve

    return serve.main(argv)


def cmd_trash(argv: list[str]) -> int:
    from aether.moves import plan_trash

    p = argparse.ArgumentParser(prog="aether trash", description="Put things in the Trash. Shows a plan first; "
                                "nothing changes until --apply. Nothing is ever deleted.")
    p.add_argument("paths", nargs="*")
    p.add_argument("--apply", metavar="PLAN_ID", help="carry out a plan that was shown")
    p.add_argument("--ack", action="append", default=[], help="accept a warning the plan listed")
    p.add_argument("--list", action="store_true", help="what is in the Trash")
    p.add_argument("--empty", action="store_true", help="show what would be deleted for good")
    p.add_argument("--older-than", type=int, metavar="DAYS", help="with --list or --empty (default: the kept days)")
    p.add_argument("--confirm", metavar="LIST_ID", help="with --empty: delete exactly the list that was shown")
    p.add_argument("--auto", choices=("on", "off"), help="delete what Aether trashed once it is older than --keep")
    p.add_argument("--keep", type=int, metavar="DAYS", help="how many days to keep (default 30)")
    a = p.parse_args(argv)
    if a.auto or a.keep is not None or a.list or a.empty:
        return _upkeep(a)
    if a.apply:
        return _apply_plan(a.apply, a.ack)
    if not a.paths:
        p.error("give something to put in the Trash")
    return _show_plan(plan_trash([os.path.abspath(os.path.expanduser(x)) for x in a.paths], index=_refs_index()),
                      "trash")


def _upkeep(a) -> int:
    from aether.moves import prefs, upkeep

    if a.keep is not None:
        if a.keep < 1:
            print("--keep must be at least 1 day", file=sys.stderr)
            return 2
        prefs.save(trash_days=a.keep)
    if a.auto:
        prefs.save(auto_empty=a.auto == "on")
    now = prefs.load()
    if a.auto or a.keep is not None:
        print(f"keeping {now['trash_days']} days; automatic emptying is {'on' if now['auto_empty'] else 'off'}")
    if not (a.list or a.empty):
        return 0
    days = a.older_than if a.older_than is not None else (now["trash_days"] if a.empty else None)
    found = upkeep.items() if days is None else upkeep.older_than(max(days, 0))
    for item in found:
        when = time.strftime("%Y-%m-%d", time.localtime(item.deleted)) if item.deleted else "no date"
        print(f"{when}  {item.size:>12,} B  {_home_rel(item.original)}{'  (Aether)' if item.by_aether else ''}")
    print(f"{len(found)} item(s), {sum(i.size for i in found):,} bytes")
    if not a.empty or not found:
        return 0
    if a.confirm:
        done, left = upkeep.purge(found, confirm=a.confirm)
        for line in left:
            print(f"left: {line}", file=sys.stderr)
        print(f"deleted {len(done)} item(s) for good")
        return 1 if left else 0
    extra = f" --older-than {a.older_than}" if a.older_than is not None else ""
    print(f"\nthis cannot be undone. To delete exactly these: aether trash --empty{extra} "
          f"--confirm {upkeep.plan_id(found)}")
    return 0


def cmd_protect(argv: list[str]) -> int:
    from aether.moves import prefs

    p = argparse.ArgumentParser(prog="aether protect", description="Folders that moves must ask about first.")
    p.add_argument("what", choices=("add", "remove", "list"))
    p.add_argument("folder", nargs="?")
    a = p.parse_args(argv)
    if a.what != "list" and not a.folder:
        p.error("name a folder")
    found = prefs.load()["protected"] if a.what == "list" else prefs.protect(a.folder, a.what == "add")
    print("\n".join(_home_rel(f) for f in found) or "no protected folders")
    return 0


def cmd_organise(argv: list[str]) -> int:
    from aether.moves import plan_organise

    p = argparse.ArgumentParser(prog="aether organise", description="Link each repo's duplicate CLAUDE.md, "
                                "GEMINI.md and .cursorrules to its AGENTS.md. Shows a plan first.")
    p.add_argument("folder", nargs="?", default=".")
    p.add_argument("--apply", metavar="PLAN_ID")
    p.add_argument("--ack", action="append", default=[])
    a = p.parse_args(argv)
    if a.apply:
        return _apply_plan(a.apply, a.ack)
    return _show_plan(plan_organise(os.path.abspath(os.path.expanduser(a.folder))), "organise")


def cmd_undo(argv: list[str]) -> int:
    from aether.moves import last_undoable, pending_recovery, plan_undo

    argparse.ArgumentParser(prog="aether undo", description="Plan taking back the newest batch.").parse_args(argv)
    if pending_recovery():
        print("a batch was interrupted; sort it out first: aether moves recover", file=sys.stderr)
        return 1
    batch = last_undoable()
    if batch is None:
        print("nothing to undo")
        return 0
    return _show_plan(plan_undo(batch))


def cmd_moves(argv: list[str]) -> int:
    from aether.moves import dismiss, pending_recovery, plan_recover

    p = argparse.ArgumentParser(prog="aether moves", description="Batches a crash interrupted.")
    p.add_argument("what", choices=("recover",))
    p.add_argument("batch", nargs="?")
    p.add_argument("action", nargs="?", choices=("finish", "rollback", "dismiss"))
    a = p.parse_args(argv)
    if a.batch and a.action == "dismiss":
        try:
            dismiss(a.batch)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
        return 0
    if a.batch and a.action:
        return _show_plan(plan_recover(a.batch, a.action))
    found = pending_recovery()
    for item in found:
        print(f"{item.batch_id}: {len(item.done)} done, {len(item.not_done)} not done, "
              f"{len(item.conflict)} need sorting out by hand")
    print("then: aether moves recover BATCH finish|rollback|dismiss" if found else "nothing was interrupted")
    return 0


COMMANDS: dict[str, Callable[[list[str]], int]] = {
    "refs": cmd_refs, "agents": cmd_agents, "leftovers": cmd_leftovers, "docs": cmd_docs, "sort": cmd_sort,
    "depth": cmd_depth, "resolve": cmd_resolve, "verify": cmd_verify, "hook": cmd_hook, "routes": cmd_routes,
    "review": cmd_review, "explain": cmd_explain,
    "mv": cmd_mv, "trash": cmd_trash, "protect": cmd_protect, "organise": cmd_organise,
    "undo": cmd_undo, "moves": cmd_moves, "cp": cmd_cp,
    "snapshot": cmd_snapshot, "layout": cmd_layout, "checkpoints": cmd_checkpoints, "dashboard": cmd_dashboard,
    "serve": cmd_serve,
}
for _name in TOOL_COMMANDS:
    COMMANDS.setdefault(_name, _unfinished(_name))


def _take_depth_flag(argv: list[str]) -> list[str]:
    """Find ``--depth NAME`` before the parsers are built, so every default they compute sees it."""
    from aether.depth import set_flag_profile
    out, i = list(argv), 0
    set_flag_profile(None)
    while i < len(out):
        if out[i] == "--depth" and i + 1 < len(out):
            set_flag_profile(out[i + 1])
        elif out[i].startswith("--depth="):
            set_flag_profile(out[i].split("=", 1)[1])
        i += 1
    return out


def run(argv: list[str]) -> int:
    return COMMANDS[argv[0]](_take_depth_flag(argv[1:]))
