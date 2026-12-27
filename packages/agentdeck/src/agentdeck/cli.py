"""agentdeck command line. Every command that changes anything shows a plan and asks first."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from . import activity as activitymod
from . import deck, health, scaffold, sync
from . import plan as planmod
from .model import Item, mask_secrets, short, state_file
from .providers import device

app = typer.Typer(add_completion=False,
                  help="Browse, prune, and sync your AI tools' skills, agents, commands, MCP servers, and plugins.")
out = Console()
err = Console(stderr=True)

Query = Annotated[str | None, typer.Option("--query", "-q", help="Select every item matching a search query.")]
Refs = Annotated[list[str] | None, typer.Argument(help="Item names or ids.", show_default=False)]
Yes = Annotated[bool, typer.Option("--yes", "-y", help="Don't ask for confirmation.")]
AsJson = Annotated[bool, typer.Option("--json", help="Machine-readable output.")]



@app.callback(invoke_without_command=True)
def main(ctx: typer.Context) -> None:
    """Run with no command to open the TUI."""
    if ctx.invoked_subcommand is None:
        tui()


@app.command()
def tui() -> None:
    """Open the interactive browser."""
    from .tui.app import run

    run()


@app.command()
def web(port: Annotated[int, typer.Option(help="Port to listen on.")] = 8765,
        host: Annotated[str, typer.Option(help="Bind address (127.0.0.1, 0.0.0.0, or a Tailscale IP).")] = "127.0.0.1",
        no_open: Annotated[bool, typer.Option("--no-open", help="Don't open a browser.")] = False) -> None:
    """Open the web UI. Defaults to localhost; pass --host for remote/Tailscale access. Needs the web extra."""
    try:
        from .web.app import serve
    except ImportError:
        err.print("[red]The web UI needs extra packages:[/] "
                  "uv tool install --reinstall 'agentdeck[web] @ ~/Projects/agentdeck'")
        raise typer.Exit(1) from None
    serve(port, not no_open, host=host)


@app.command()
def qt() -> None:
    """Open the Qt desktop window. Needs the qt extra: uv tool install 'agentdeck[qt]'."""
    try:
        from .qt.widget import run
    except ImportError:
        err.print("[red]The Qt window needs PySide6:[/] "
                  "uv tool install --reinstall 'agentdeck[qt] @ ~/Projects/agentdeck'")
        raise typer.Exit(1) from None
    run()


def _json(data) -> None:
    typer.echo(json.dumps(data, indent=2, ensure_ascii=False, default=str))


def _row_json(i: Item) -> dict:
    return {"id": i.id, **{k: v for k, v in asdict(i).items() if k != "extra"},
            "tags": i.extra.get("tags", []), "favorite": i.extra.get("favorite", False)}


def _table(items: list[Item]) -> None:
    t = Table(box=None, pad_edge=False, header_style="bold")
    for col in ("", "kind", "name", "scope", "description"):
        t.add_column(col, no_wrap=True, overflow="ellipsis")
    for i in items:
        mark = ("[red]✗[/]" if not i.enabled else "[yellow]★[/]" if i.extra.get("favorite")
                else "[yellow]⚠[/]" if i.warnings else "·")
        t.add_row(mark, str(i.kind), escape(i.name), escape(deck.scope_label(i)), escape(i.description))
    out.print(t)
    out.print(f"[dim]{len(items)} item(s)   ✗ disabled  ★ favorite  ⚠ has warnings[/]")
    if any(i.provider == "device" for i in items):
        out.print(f"[dim]{escape(device.footer())}[/]")


def _targets(items: list[Item], refs: list[str] | None, query: str | None) -> list[Item]:
    if not refs and not query:
        err.print("[red]Name some items, or select them with --query.[/]")
        raise typer.Exit(2)
    try:
        found = deck.resolve(items, refs or [])
    except LookupError as e:
        err.print(f"[red]{escape(str(e))}[/]")
        raise typer.Exit(1) from None
    return found + [i for i in deck.search(items, query) if i not in found] if query else found


def _describe(actions: list[dict]) -> None:
    """Print the user-visible actions; agentdeck's own bookkeeping in state.json is implied."""
    visible = [a for a in actions if a.get("file") != str(state_file())] or actions
    for a in visible:
        out.print(f"  {escape(planmod.describe(a))}")


def _run(p: planmod.Plan, yes: bool) -> None:
    for s in p.skipped:
        out.print(f"[yellow]skip[/]    {escape(s)}")
    if not p.actions:
        out.print("Nothing to do.")
        return
    out.print(f"[bold]Plan: {p.summary}[/]")
    _describe(p.actions)
    if not yes and not typer.confirm("Apply?", default=False):
        raise typer.Exit(1) from None
    try:
        planmod.apply(p)
    except planmod.ApplyError as e:
        err.print(f"[red]Nothing changed: {escape(str(e))}[/]")
        raise typer.Exit(1) from None
    out.print("[green]Done.[/] Reverse it with `agentdeck undo`.")


@app.command()
def ls(
    kind: Annotated[str | None, typer.Argument(help="skill | agent | command | mcp | plugin | chain | rules")] = None,
    query: Query = None,
    sort: Annotated[str, typer.Option("--sort", help="Sort by: name, kind, uses, provider.")] = "name",
    limit: Annotated[int | None, typer.Option("--limit", "-n", help="Limit number of rows.")] = None,
    as_json: AsJson = False,
) -> None:
    """List items, optionally of one kind and/or matching a query."""
    q = " ".join(x for x in (f"kind:{kind}" if kind else "", query or "") if x)
    items = deck.search(deck.load(), q) if q else list(deck.load())
    keymap = {
        "name": lambda i: (str(i.kind), i.name),
        "kind": lambda i: (str(i.kind), i.name),
        "uses": lambda i: (-i.extra.get("uses", 0), i.name),
        "provider": lambda i: (i.provider, i.name),
    }
    items.sort(key=keymap.get(sort, keymap["name"]))
    if limit is not None:
        items = items[:limit]
    _json([_row_json(i) for i in items]) if as_json else _table(items)


@app.command()
def search(query: Annotated[list[str], typer.Argument(help="Text and filters, e.g. `pdf kind:skill tag:a11y`.")],
           as_json: AsJson = False) -> None:
    """Search names and descriptions. Filters: kind: scope: tag: enabled: provider: warn: fav:"""
    items = deck.search(deck.load(), " ".join(query))
    _json([_row_json(i) for i in items]) if as_json else _table(items)


@app.command()
def show(ref: str, as_json: AsJson = False) -> None:
    """Show one item in full."""
    items = _targets(deck.load(), [ref], None)
    i = items[0]
    if as_json:
        _json({**_row_json(i), "extra": mask_secrets(i.extra)})
        return
    out.print(f"[bold]{escape(i.name)}[/]  [dim]{i.id}[/]")
    for k, v in (("kind", i.kind), ("scope", deck.scope_label(i)), ("path", short(i.path)),
                 ("used", deck.usage_text(i) or "-"),
                 ("enabled", i.enabled), ("read-only", i.readonly),
                 ("tags", ", ".join(i.extra.get("tags", [])) or "-"), ("description", i.description)):
        out.print(f"  [cyan]{k:12}[/]{escape(str(v))}")
    for w in i.warnings:
        out.print(f"  [yellow]⚠ {escape(w)}[/]")
    if cfg := i.extra.get("config"):
        out.print_json(data=mask_secrets(cfg))


@app.command()
def disable(refs: Refs = None, query: Query = None, yes: Yes = False) -> None:
    """Take items out of use. Files move to ~/.local/share/agentdeck/disabled; undoable."""
    items = deck.load()
    _run(deck.plan("disable", _targets(items, refs, query)), yes)


@app.command()
def enable(refs: Refs = None, query: Query = None, yes: Yes = False) -> None:
    """Restore disabled items."""
    items = deck.load()
    _run(deck.plan("enable", _targets(items, refs, query)), yes)


@app.command()
def delete(refs: Refs = None, query: Query = None, yes: Yes = False) -> None:
    """Remove items. Files go to ~/.local/share/agentdeck/trash; undoable."""
    items = deck.load()
    _run(deck.plan("delete", _targets(items, refs, query)), yes)


To = Annotated[str, typer.Option("--to", "-t", help="global, a project path, or another tool: codex.")]
Force = Annotated[bool, typer.Option("--force", help="Replace/overwrite even if the other side changed (backed up).")]


def _scope_arg(text: str) -> str:
    try:
        return sync.parse_scope(text)
    except ValueError as e:
        err.print(f"[red]{escape(str(e))}[/]")
        raise typer.Exit(2) from None


@app.command()
def copy(refs: Refs = None, to: To = "global", query: Query = None, force: Force = False, yes: Yes = False) -> None:
    """Copy items to another scope and track the copy (see `status` and `sync`)."""
    items = deck.load()
    _run(sync.plan_copy(items, _targets(items, refs, query), _scope_arg(to), force=force), yes)


@app.command()
def move(refs: Refs = None, to: To = "global", query: Query = None, force: Force = False, yes: Yes = False) -> None:
    """Move items to another scope (not tracked)."""
    items = deck.load()
    _run(sync.plan_copy(items, _targets(items, refs, query), _scope_arg(to), move=True, force=force), yes)


@app.command()
def status(as_json: AsJson = False,
           all_: Annotated[bool, typer.Option("--all", "-a", help="Include copies that are in sync.")] = False) -> None:
    """Show tracked copies and whether they have drifted from their source."""
    rows = [r for r in sync.status(deck.load()) if all_ or r[2] != "ok"]
    if as_json:
        _json([{"copy": tid, "source": rec["source"], "state": state} for tid, rec, state in rows])
        return
    for _, rec, state in rows:
        sym, meaning = sync.STATES[state]
        where = sync.target_label(rec)
        out.print(f"{sym} {escape(rec['name']):32} [dim]{rec['kind']:8}[/] → {escape(where):40} {meaning}")
    total = len(sync.records())
    out.print(f"[dim]{total} tracked copies{'' if all_ else ', in-sync ones hidden (-a shows them)'}[/]")


def _tracked(refs: list[str] | None) -> tuple[list[Item], list[Item]]:
    items = deck.load()
    if refs:
        return items, _targets(items, refs, None)
    return items, [i for i in items if i.extra.get("sync") in sync.ATTENTION]


@app.command("sync")
def sync_cmd(refs: Refs = None, force: Force = False, yes: Yes = False,
             pull: Annotated[bool, typer.Option("--pull", help="Copy the edited copy back over its source.")] = False,
             detach: Annotated[bool, typer.Option("--detach", help="Stop tracking; keep both as they are.")] = False,
             ) -> None:
    """Push source changes to tracked copies (default: every copy that needs it)."""
    items, targets = _tracked(refs)
    direction = "detach" if detach else "pull" if pull else "push"
    _run(sync.plan_sync(items, targets, direction, force), yes)


@app.command()
def track(source: Annotated[str, typer.Argument(help="The original (name or id).")],
          copies: Annotated[list[str], typer.Argument(help="Existing copies to link to it.")],
          yes: Yes = False) -> None:
    """Link copies that already exist to their original, without changing files (identical → ✓, diverged → ✎)."""
    items = deck.load()
    src = _targets(items, [source], None)[0]
    _run(sync.plan_track(src, _targets(items, copies, None)), yes)


@app.command()
def usage(unused: Annotated[bool, typer.Option("--unused", help="List what hasn't been used recently.")] = False,
          as_json: AsJson = False) -> None:
    """How often Claude Code used each skill, agent, MCP server, and command (from its transcripts)."""
    items = [i for i in deck.load() if "uses" in i.extra and (i.extra["uses"] == 0) == unused]
    items.sort(key=lambda i: (-i.extra["uses"], str(i.kind), i.name))
    if as_json:
        _json([{"id": i.id, "uses": i.extra["uses"], "last_used": i.extra["last_used"]} for i in items])
        return
    for i in items:
        out.print(f"{i.extra['uses']:4}×  {str(i.kind):8} {escape(i.name):40} [dim]{i.extra['last_used'][:10]}[/]")
    out.print(f"[dim]{len(items)} item(s). Transcripts are pruned after ~30 days, so this is recent use.[/]")


@app.command()
def prune(refs: Refs = None, query: Query = None,
          delete: Annotated[bool, typer.Option("--delete", help="Send to trash instead of disabling.")] = False,
          yes: Yes = False) -> None:
    """Disable what hasn't been used recently (undoable). Defaults to `used:no` items; --delete trashes instead."""
    items = deck.load()
    if refs or query:
        targets = _targets(items, refs, query)
    else:
        targets = [i for i in items if "uses" in i.extra and i.extra["uses"] == 0]
    _run(deck.plan("delete" if delete else "disable", targets), yes)


@app.command()
def diff(ref: str) -> None:
    """Show how a tracked copy differs from its source."""
    items = deck.load()
    target = _targets(items, [ref], None)[0]
    for line in sync.diff(items, target).splitlines():
        style = "green" if line.startswith("+") else "red" if line.startswith("-") else ""
        out.print(f"[{style}]{escape(line)}[/]" if style else escape(line), highlight=False)


@app.command()
def tag(refs: Refs = None, query: Query = None,
        add: Annotated[list[str] | None, typer.Option("--add", "-a")] = None,
        remove: Annotated[list[str] | None, typer.Option("--remove", "-r")] = None,
        yes: Yes = False) -> None:
    """Add or remove your own tags. Auto tags from name prefixes are always shown."""
    _run(deck.plan_tags(_targets(deck.load(), refs, query), add or [], remove or []), yes)


@app.command()
def tags() -> None:
    """List tags with item counts."""
    for t, n in sorted(deck.tag_counts(deck.load()).items(), key=lambda kv: (-kv[1], kv[0])):
        out.print(f"{n:5}  {t}")


@app.command()
def fav(refs: Refs = None, query: Query = None,
        off: Annotated[bool, typer.Option("--off", help="Remove from favorites.")] = False,
        yes: Yes = False) -> None:
    """Mark items as favorites (filter with fav:yes)."""
    _run(deck.plan_favorite(_targets(deck.load(), refs, query), not off), yes)


@app.command()
def undo(yes: Yes = False) -> None:
    """Reverse the most recent change."""
    entries = planmod.history()
    if not entries:
        out.print("Nothing to undo.")
        return
    last = entries[-1]
    out.print(f"[bold]Undo: {escape(last['summary'])}[/] [dim]({last['at']})[/]")
    _describe([planmod.invert(a) for a in reversed(last["actions"])])
    if not yes and not typer.confirm("Undo?", default=False):
        raise typer.Exit(1) from None
    try:
        planmod.undo()
    except planmod.ApplyError as e:
        err.print(f"[red]Nothing changed: {escape(str(e))}[/]")
        raise typer.Exit(1) from None
    out.print("[green]Undone.[/]")


@app.command()
def history() -> None:
    """Show applied changes, newest last."""
    for e in planmod.history():
        out.print(f"{e['at']}  {escape(e['summary'])}  [dim]({len(e['actions'])} actions)[/]")


@app.command()
def scan(
    device: Annotated[bool, typer.Option("--device", help="Walk $HOME for AI artifacts no tool claims.")] = False,
    as_json: AsJson = False,
) -> None:
    """Rebuild a scan snapshot. Only --device scans today; `deck.load()` reads the result."""
    if not device:
        err.print("Nothing to scan. Try `agentdeck scan --device`.")
        raise typer.Exit(2)
    from .providers import device as dev

    out.print("Walking $HOME for AI artifacts...")
    items, warns = dev.scan_snapshot()
    at = dev.write_snapshot(items, warns, Path.home())
    kinds = Counter(str(i.kind) for i in items)
    if as_json:
        _json({"scanned_at": dev.snapshot_meta().get("scanned_at"), "snapshot": str(at),
               "items": len(items), "by_kind": dict(kinds), "warnings": warns})
        return
    for kind, n in sorted(kinds.items(), key=lambda kv: -kv[1]):
        out.print(f"  {n:5}  {kind}")
    out.print(f"[green]{len(items)} item(s)[/] written to {short(str(at))}")
    for w in warns[:10]:
        out.print(f"[yellow]⚠ {escape(w)}[/]")
    if len(warns) > 10:
        out.print(f"[dim]… and {len(warns) - 10} more[/]")
    out.print("[dim]Browse them with `agentdeck ls provider:device`.[/]")


@app.command()
def doctor(probe: Annotated[bool, typer.Option("--probe", help="Start each MCP server, send initialize.")] = False,
           as_json: AsJson = False,
           verbose: Annotated[bool, typer.Option("--verbose", "-v", help="Show info findings too.")] = False) -> None:
    """Find broken MCP servers, weak descriptions, duplicates, and suspicious items."""
    findings = health.doctor(deck.load(), probe)
    if as_json:
        _json([{"level": f.level, "id": f.item.id if f.item else None,
                              "message": f.message} for f in findings])
        return
    colors = {"error": "red", "warn": "yellow", "info": "dim"}
    shown = [f for f in findings if verbose or f.level != "info"]
    for f in shown:
        who = f"{f.item.kind} {f.item.name}" if f.item else ""
        out.print(f"[{colors[f.level]}]{f.level:5}[/]  {escape(who):40}  {escape(f.message)}")
    counts = {lvl: sum(f.level == lvl for f in findings) for lvl in colors}
    hidden = "" if verbose else "  (-v to show info)"
    out.print(f"[dim]{counts['error']} errors, {counts['warn']} warnings, {counts['info']} info{hidden}[/]")
    if counts["error"]:
        raise typer.Exit(1) from None


@app.command()
def stats(as_json: AsJson = False) -> None:
    """Summary counts of the catalog: by kind, provider, and health."""
    items = deck.load()
    by_kind = Counter(str(i.kind) for i in items)
    by_provider = Counter(i.provider for i in items)
    data = {
        "total": len(items),
        "by_kind": dict(sorted(by_kind.items())),
        "by_provider": dict(sorted(by_provider.items())),
        "disabled": sum(not i.enabled for i in items),
        "favorites": sum(bool(i.extra.get("favorite")) for i in items),
        "with_warnings": sum(bool(i.warnings) for i in items),
        "tracked_copies": len(sync.records()),
    }
    if as_json:
        _json(data)
        return
    out.print(f"[bold]{data['total']} item(s)[/]  "
              f"disabled={data['disabled']}  favorites={data['favorites']}  warnings={data['with_warnings']}  "
              f"tracked={data['tracked_copies']}")
    out.print("[bold]By kind:[/]")
    for k, n in sorted(by_kind.items(), key=lambda kv: -kv[1]):
        out.print(f"  {n:5}  {k}")
    out.print("[bold]By provider:[/]")
    for p, n in sorted(by_provider.items(), key=lambda kv: -kv[1]):
        out.print(f"  {n:5}  {p}")


@app.command()
def chains(as_json: AsJson = False) -> None:
    """List chains and their stage counts."""
    items = [i for i in deck.load() if str(i.kind).lower().endswith("chain")]
    if as_json:
        _json([{"id": i.id, "name": i.name, "path": short(i.path)} for i in items])
        return
    if not items:
        out.print("No chains found.")
        return
    for i in sorted(items, key=lambda x: x.name):
        stages = 0
        try:
            import tomllib
            from pathlib import Path as _P
            p = _P(i.path) if i.path else None
            if p and p.exists():
                with p.open("rb") as fh:
                    data = tomllib.load(fh)
                stages = len(data.get("stages", []))
        except Exception:
            stages = -1
        out.print(f"{escape(i.name):40}  stages={stages}  [dim]{short(i.path)}[/]")


@app.command()
def activity(limit: Annotated[int, typer.Option("--limit", "-n", help="Number of events.")] = 20,
             as_json: AsJson = False) -> None:
    """Show recent activity events (run started/finished/failed)."""
    events = activitymod.ActivityStore().recent(limit=limit)
    if as_json:
        _json([{"event": e.event, "provider": e.provider, "run_id": e.run_id,
                "detail": e.detail, "timestamp": e.timestamp} for e in events])
        return
    if not events:
        out.print("No activity events recorded.")
        return
    for e in events:
        out.print(f"{e.timestamp[:19]}  {e.event:16}  {e.provider:10}  {escape(e.detail)}")


@app.command()
def config(show: Annotated[bool, typer.Option("--show", help="Print config file contents.")] = False) -> None:
    """Show agentdeck config and data paths."""
    from .model import config_file, data_dir, state_file

    out.print(f"data_dir:   {data_dir()}")
    out.print(f"config:     {config_file()}")
    out.print(f"state:      {state_file()}")
    if show and config_file().exists():
        out.print("---")
        out.print(config_file().read_text())


@app.command()
def export(
    out_path: Annotated[Path, typer.Option("--out", "-o", help="Write JSON to this file (default: stdout).")] = None,
           kind: Annotated[str | None, typer.Option("--kind", help="Filter by kind.")] = None) -> None:
    """Export the catalog (or one kind) to JSON."""
    items = deck.load()
    if kind:
        items = [i for i in items if str(i.kind) == kind]
    payload = [_row_json(i) for i in items]
    text = json.dumps(payload, indent=2, ensure_ascii=False, default=str)
    if out_path is None:
        typer.echo(text)
    else:
        out_path.write_text(text)
        out.print(f"[green]Wrote {len(payload)} item(s) to {out_path}[/]")


@app.command()
def create(kind: Annotated[str, typer.Argument(help="skill | agent | command | mcp | plugin | chain | rules")],
           provider: Annotated[str, typer.Argument(help="claude | codex | agy | opencode | kimi | global")],
           name: Annotated[str, typer.Argument(help="Item name (slug).")],
           description: Annotated[str, typer.Option("--description", "-d", help="Short description.")] = "",
           yes: Yes = False) -> None:
    """Create a new item from a template (plan-backed)."""
    from .model import Kind

    try:
        k = Kind(kind)
    except ValueError:
        err.print(f"[red]Unknown kind: {kind}[/]")
        raise typer.Exit(2) from None
    plan, target = scaffold.plan_create_item(k, provider, name, description)
    out.print(f"Target: {short(str(target))}")
    _run(plan, yes)


@app.command()
def edit(
    ref: str,
    content: Annotated[str | None, typer.Option("--content", help="New file content (replaces whole file).")] = None,
         from_file: Annotated[Path | None, typer.Option("--from-file", help="Read new content from a file.")] = None,
         yes: Yes = False) -> None:
    """Edit an item's file content via a plan (replaces the whole file)."""
    items = deck.load()
    target_item = _targets(items, [ref], None)[0]
    path = deck.editable_path(target_item)
    if path is None or not path.exists():
        err.print("[red]This item has no editable file path.[/]")
        raise typer.Exit(1) from None
    if content is None and from_file is None:
        out.print(f"Editable file: {path}")
        out.print("Pass --content or --from-file to apply a change.")
        return
    new_content = content if content is not None else from_file.read_text()
    old_content = path.read_text()
    plan = planmod.Plan(summary=f"edit {target_item.name}")
    plan.replace(path, old_content, new_content)
    _run(plan, yes)


@app.command()
def armory(kind: Annotated[str | None, typer.Argument(help="skill | agent | command | chain | all")] = None,
           as_json: AsJson = False) -> None:
    """Browse the ai-armory shared library (skills, agents, commands, chains)."""

    from .providers.peer import find_armory_dir

    root = find_armory_dir()
    if not root:
        err.print("[red]ai-armory not found. Set AI_ARMORY_PATH or place it at ~/ai-armory.[/]")
        raise typer.Exit(1) from None

    lib = root / "library"
    items: list[dict] = []

    def add(kind_name: str, path: Path) -> None:
        items.append({"kind": kind_name, "name": path.stem, "path": str(path)})

    if lib.is_dir():
        for sub, kname in [("skills", "skill"), ("agents", "agent"), ("commands", "command")]:
            d = lib / sub
            if d.is_dir():
                for pth in sorted(d.rglob("*")):
                    if pth.is_file() and pth.suffix in (".md", ".toml") and kind in (None, "all", kname):
                        add(kname, pth)
        # opencode commands
        oc = lib / "configs" / "opencode" / "commands"
        if oc.is_dir():
            for pth in sorted(oc.rglob("*.md")):
                if kind in (None, "all", "command"):
                    add("command", pth)
        # chains
        chains_dir = root / "chains"
        if chains_dir.is_dir():
            for pth in sorted(chains_dir.glob("*.toml")):
                if kind in (None, "all", "chain"):
                    add("chain", pth)

    if as_json:
        _json(items)
        return
    if not items:
        out.print("No library items found.")
        return
    from collections import Counter
    counts = Counter(i["kind"] for i in items)
    out.print(f"[bold]ai-armory library: {len(items)} item(s) at {short(str(root))}[/]")
    for k, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        out.print(f"  {n:5}  {k}")
    if kind and kind not in ("all", None):
        for i in items:
            out.print(f"  {escape(i['name']):40} [dim]{short(i['path'])}[/]")
