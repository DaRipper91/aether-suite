"""Everything front-ends need: load, search, resolve, and build plans."""

from __future__ import annotations

import re
import shlex
from collections import Counter
from pathlib import Path

from . import catalog, sync, usage
from .model import Item, Kind, load_state, mask_secrets, short, state_file
from .plan import Plan
from .providers import CANONICAL_PROVIDERS, PROVIDERS, resolve_provider

NAV = [("", "All"), ("kind:skill", "Skills"), ("kind:agent", "Agents"), ("kind:command", "Commands"),
       ("kind:mcp", "MCP servers"), ("kind:plugin", "Plugins"), ("kind:chain", "Chains"),
       ("kind:rules", "Rules"), ("fav:yes", "★ Favorites"),
       ("enabled:no", "✗ Disabled"), ("warn:yes", "⚠ Warnings"), ("sync:yes", "⇄ Tracked copies"),
       ("sync:attention", "! Needs sync"), ("used:no", "Unused (recent)"),
       ("provider:claude", "Claude Code"), ("provider:codex", "Codex"),
       ("provider:agy", "Antigravity (agy)"), ("provider:opencode", "OpenCode"),
       ("provider:device", "Device scan"),
       ("scope:project", "Projects"), ("scope:plugin", "From plugins"), ("scope:synced", "claude.ai synced")]
FILTERS = ("kind", "scope", "tag", "enabled", "provider", "warn", "fav", "sync", "used")


def load() -> list[Item]:
    """Scan every provider and attach tags/favorites. Unchanged markdown files come from the saved catalog."""
    catalog.begin()
    seen_providers: set[str] = set()
    items: list[Item] = []
    for p in PROVIDERS.values():
        if p.id not in seen_providers:
            seen_providers.add(p.id)
            items.extend(p.scan())
    catalog.save()
    state = load_state()
    user_tags, favs = state.get("tags") or {}, state.get("favorites") or {}
    sync.annotate(items)
    usage.annotate(items)
    auto = _auto_tags(items)
    for i in items:
        i.extra["tags"] = sorted(set(user_tags.get(i.id, [])) | auto.get(i.id, set()))
        i.extra["favorite"] = bool(favs.get(i.id))
    return items


def _prefix(name: str) -> str:
    return re.split(r"[-_:]", name.lower(), maxsplit=1)[0]


def _auto_tags(items: list[Item]) -> dict[str, set[str]]:
    """Tag items by shared name prefix (azure-*, dotnet-*, ...) when 3+ items share it."""
    named = [i for i in items if i.kind in (Kind.SKILL, Kind.AGENT, Kind.COMMAND)]
    counts = Counter(_prefix(i.name) for i in named)
    return {i.id: {_prefix(i.name)} for i in named
            if counts[_prefix(i.name)] >= 3 and len(_prefix(i.name)) >= 3
            and _prefix(i.name) != i.name.lower()}


def tag_counts(items: list[Item]) -> Counter:
    return Counter(t for i in items for t in i.extra.get("tags", []))


def _yes(v: str) -> bool:
    return v.lower() in ("yes", "y", "true", "1", "on")


def _match(item: Item, key: str, val: str) -> bool:
    v = val.lower()
    if key == "kind":
        return str(item.kind).startswith(v.rstrip("s")) or str(item.kind) == v
    if key == "scope":
        return v in item.scope.lower() or v in short(item.scope.split(":", 1)[-1]).lower()
    if key == "tag":
        return v in item.extra.get("tags", [])
    if key == "enabled":
        return item.enabled == _yes(v)
    if key == "provider":
        return resolve_provider(item.provider) == resolve_provider(v)
    if key == "warn":
        return bool(item.warnings) == _yes(v)
    if key == "sync":  # yes | attention | ok | changed | edited | conflict | orphaned
        state = item.extra.get("sync")
        return (state is not None if v in ("yes", "any") else state in sync.ATTENTION if v == "attention"
                else state == v)
    if key == "used":  # Claude items only: other tools' transcripts aren't read
        return "uses" in item.extra and (item.extra["uses"] > 0) == _yes(v)
    if key == "fav":
        return item.extra.get("favorite", False) == _yes(v)
    return False


def _subseq(needle: str, hay: str) -> bool:
    it = iter(hay)
    return all(c in it for c in needle)


def search(items: list[Item], query: str) -> list[Item]:
    """`kind:skill scope:global tag:azure enabled:no fav:yes sync:attention pdf` — filters AND text terms.

    Text terms match name or description as substrings, or the name as a fuzzy
    subsequence. Results are ranked: exact name, name prefix, name substring,
    description, fuzzy.
    """
    try:
        tokens = shlex.split(query)
    except ValueError:
        tokens = query.split()
    filters, terms = [], []
    for t in tokens:
        k, sep, v = t.partition(":")
        (filters.append((k.lower(), v)) if sep and k.lower() in FILTERS else terms.append(t.lower()))

    ranked = []
    for i in items:
        if not all(_match(i, k, v) for k, v in filters):
            continue
        name, desc, score = i.name.lower(), i.description.lower(), 0
        for t in terms:
            s = (100 if name == t else 60 if name.startswith(t) else 40 if t in name
                 else 20 if t in desc else 5 if _subseq(t, name) else 0)
            if not s:
                break
            score += s
        else:
            ranked.append((-score, str(i.kind), name, i))
    return [r[-1] for r in sorted(ranked, key=lambda r: r[:3])]


def resolve(items: list[Item], refs: list[str]) -> list[Item]:
    """Exact id, or exact name when unambiguous. Raises LookupError explaining what matched."""
    out = []
    for ref in refs:
        canon_ref = ref
        if ":" in ref:
            head, rest = ref.split(":", 1)
            canon_ref = f"{resolve_provider(head)}:{rest}"
        hits = [i for i in items if i.id in (ref, canon_ref)] or [i for i in items if i.name == ref]
        if not hits:
            raise LookupError(f"no item named '{ref}' (try `agentdeck search {ref}`)")
        if len(hits) > 1:
            raise LookupError(f"'{ref}' is ambiguous; use one of these ids:\n  "
                              + "\n  ".join(h.id for h in hits))
        out.append(hits[0])
    return out


def plan(verb: str, targets: list[Item]) -> Plan:
    """verb is disable | enable | delete."""
    p = Plan(summary=f"{verb} {len(targets)} item(s)")
    for item in targets:
        getattr(PROVIDERS[item.provider], f"plan_{verb}")(item, p)
    return p


def plan_tags(targets: list[Item], add: list[str], remove: list[str]) -> Plan:
    p = Plan(summary=f"retag {len(targets)} item(s)")
    tags = load_state().get("tags") or {}
    for item in targets:
        cur = tags.get(item.id)
        new = sorted((set(cur or []) | set(add)) - set(remove))
        if new == sorted(cur or []):
            continue
        kw = {"old": cur} if cur is not None else {}
        if new:
            kw["new"] = new
        p.json_set(state_file(), ["tags", item.id], **kw)
    return p


def plan_favorite(targets: list[Item], on: bool) -> Plan:
    p = Plan(summary=f"{'favorite' if on else 'unfavorite'} {len(targets)} item(s)")
    favs = load_state().get("favorites") or {}
    for item in targets:
        if on and item.id not in favs:
            p.json_set(state_file(), ["favorites", item.id], new=True)
        elif not on and item.id in favs:
            p.json_set(state_file(), ["favorites", item.id], old=favs[item.id])
    return p


def scope_label(item: Item) -> str:
    """`global`, `project:~/x`, `plugin:…`, prefixed with the tool when it isn't Claude (`codex:global`)."""
    kind, _, rest = item.scope.partition(":")
    label = f"{kind}:{short(rest)}" if kind == "project" else item.scope
    return label if item.provider == "claude" else f"{item.provider}:{label}"


def destinations(items: list[Item]) -> list[str]:
    """Copy/move targets for pickers: global, known projects, then the other tools."""
    projects = sorted({i.scope for i in items if i.scope.startswith("project:") and i.provider == "claude"})
    return ["global", *projects, *(p for p in CANONICAL_PROVIDERS if p not in ("claude", "device"))]


def usage_text(item: Item) -> str:
    """'3× · last 2026-09-25' / 'not used recently' / '' when usage isn't known (non-Claude items)."""
    if "uses" not in item.extra:
        return ""
    n, last = item.extra["uses"], item.extra.get("last_used", "")
    return f"{n}× · last {last[:10]}" if n else "not used recently"


def state_text(item: Item) -> str:
    """What a front-end's state symbol means, in words (screen readers, tooltips)."""
    if not item.enabled:
        return "disabled"
    if state := item.extra.get("sync"):
        return f"tracked copy: {sync.STATES[state][1]}"
    return "favorite" if item.extra.get("favorite") else "has warnings" if item.warnings else ""


def preview(item: Item, limit: int = 30_000) -> str:
    """Markdown for a detail pane: the item's body, or its masked config for MCP servers."""
    import json
    from pathlib import Path

    from .providers.claude import read_frontmatter

    if item.kind is Kind.MCP:
        # The neutral {command, args, env, cwd, url} shape: a provider's native config may spell
        # its env map differently (opencode calls it "environment"), and masking must catch it.
        raw = item.extra.get("config") or item.extra.get("record", {}).get("config") or {}
        cfg = PROVIDERS[item.provider].mcp_content(Item(item.kind, item.name, item.provider, item.scope,
                                                        item.path, extra={"config": raw}))
        return f"```json\n{json.dumps(mask_secrets(cfg), indent=2)}\n```"
    if _inline_keys(item):
        # An item stored as one key inside a shared config (opencode's inline agents): show only
        # its own block, never the whole file — that file also holds every MCP server's secrets.
        raw = item.extra.get("config") or item.extra.get("record", {}).get("config") or {}
        return f"```json\n{json.dumps(_mask_secrets(raw), indent=2)}\n```"
    p = Path(item.path)
    if item.kind is Kind.PLUGIN:
        p = p / "README.md"
    elif p.is_dir():
        p = p / "SKILL.md"
    if not p.is_file():
        return item.description or "_Nothing to preview._"
    _, body, _ = read_frontmatter(p)
    return body[:limit] + ("\n\n_… truncated_" if len(body) > limit else "")


_SECRET_MAPS = {"env", "environment", "headers"}
_SECRET_WORDS = ("token", "secret", "password", "apikey", "api_key", "auth")


def _inline_keys(item: Item) -> list | None:
    """The key path of an item that lives inside a shared config file, or None for a file of its own."""
    return item.extra.get("keys") or item.extra.get("record", {}).get("keys")


def _mask_secrets(value, parent: str = ""):
    """A copy of a config block with env/header maps and secret-looking values replaced by fingerprints."""
    return mask_secrets(value, parent)


def editable_path(item: Item) -> Path | None:
    """Return a safe file for the raw editor, or None when a dedicated form is needed."""
    if item.readonly or item.kind is Kind.MCP or _inline_keys(item):
        return None
    path = Path(item.path)
    if path.is_dir():
        path = path / "SKILL.md"
    return path if path.is_file() and not path.is_symlink() else None


def prefs() -> dict:
    return load_state().get("prefs") or {}


def set_pref(key: str, value) -> None:
    """UI preferences (theme, …). Written directly: not worth an undo entry."""
    from .plan import _run

    cur = prefs()
    a = {"op": "json_set", "file": str(state_file()), "keys": ["prefs", key], "new": value}
    if key in cur:
        a["old"] = cur[key]
    _run(a, None)


def peer_hosts() -> list[dict]:
    """Summary of all fleet nodes and snapshots."""
    from .providers.peer import peer_provider

    return peer_provider.hosts_metadata()


def peer_matrix(
    query: str = "",
    kind: str = "",
    only_diff: bool = False,
    missing_local: bool = False,
    library_only: bool = False,
    host: str = "",
):
    """Retrieve filtered rows for the cross-device capability matrix."""
    from .providers.peer import peer_provider

    return peer_provider.matrix(
        query=query,
        kind=kind,
        only_diff=only_diff,
        missing_local=missing_local,
        library_only=library_only,
        host=host,
    )

