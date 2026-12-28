"""MCP servers across your AI tools, through agentdeck's engine. Qt-free; agentdeck is imported lazily.

What leaves this module is safe to put on screen: no ``env`` values, no headers, and tokens in commands
and URLs are masked. Switching a server is planned first (``plan_toggle``) and written by ``apply``,
which refuses if the file changed in between.
"""
from __future__ import annotations

import importlib.util
import re
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

PROBE_SECONDS = 20
HIDDEN = "***"
_SECRET_WORD = re.compile(r"token|secret|key|passw|auth|bearer|cred|header", re.I)
_PREFIXED = re.compile(r"^(sk|pk|ghp|gho|github_pat|xox[abp]|AIza|ya29)[-_A-Za-z0-9]{8,}")
_OPAQUE = re.compile(r"^(?=.*\d)(?=.*[A-Za-z])[A-Za-z0-9_\-+=.]{24,}$")


class ApplyError(Exception):
    """A change could not be planned or written; the message is fit to show."""


@dataclass(frozen=True)
class Server:
    id: str
    name: str
    tool: str
    scope: str
    kind: str       # local | remote | unknown
    target: str     # masked command line or URL
    enabled: bool


def available() -> bool:
    return importlib.util.find_spec("agentdeck") is not None


def _opaque(word: str) -> bool:
    return bool(_PREFIXED.match(word) or _OPAQUE.match(word))


def _safe_url(url: str) -> str:
    """Scheme, host and path only: no user:password, query or fragment, and no key-like path segment."""
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.port:
            host += f":{parts.port}"
    except ValueError:
        return HIDDEN
    path = "/".join(HIDDEN if _opaque(s) else s for s in parts.path.split("/"))
    return urlunsplit((parts.scheme, host, path, "", ""))


def _safe_words(words: list[str]) -> list[str]:
    out: list[str] = []
    hide_next = False
    for word in words:
        flag, eq, value = word.partition("=")
        if hide_next:
            out.append(HIDDEN)
        elif "://" in word:
            prefix = f"{flag}=" if eq and "://" not in flag else ""
            out.append(prefix + _safe_url(value if prefix else word))
        elif eq and _SECRET_WORD.search(flag):
            out.append(f"{flag}={HIDDEN}")
        elif " " in word and _SECRET_WORD.search(word):
            out.append(HIDDEN)               # "Authorization: Bearer ..." passed as one argument
        else:
            out.append(HIDDEN if _opaque(value if eq else word) else word)
        hide_next = not hide_next and not eq and word.startswith("-") and bool(_SECRET_WORD.search(word))
    return out


def safe_target(cfg: dict) -> str:
    """One line describing what a server runs or connects to. ``cfg`` is agentdeck's neutral shape."""
    if cfg.get("url"):
        return _safe_url(str(cfg["url"]))
    words = [str(cfg.get("command") or ""), *map(str, cfg.get("args") or [])]
    return " ".join(w.replace("\n", " ") for w in _safe_words(words))[:200].strip()


def _items() -> dict:
    from agentdeck import deck
    from agentdeck.model import Kind

    return {i.id: i for i in deck.load() if i.kind is Kind.MCP}


def _content(item) -> dict:
    from agentdeck.providers import PROVIDERS

    try:
        return PROVIDERS[item.provider].mcp_content(item)
    except Exception:  # noqa: BLE001 - one odd entry must not hide the rest
        return {}


def servers() -> list[Server]:
    out = []
    for item in _items().values():
        cfg = _content(item)
        kind = "remote" if cfg.get("url") else "local" if cfg.get("command") else "unknown"
        out.append(Server(item.id, item.name, item.provider, item.scope, kind, safe_target(cfg), item.enabled))
    return sorted(out, key=lambda s: (s.name.lower(), s.tool, s.scope))


def _item(server_id: str):
    item = _items().get(server_id)
    if item is None:
        raise ApplyError("That server is no longer in its config file. Refresh the list.")
    return item


@dataclass
class Toggle:
    plan: object
    lines: list[str]    # what will change, without any config values


def plan_toggle(server_id: str) -> Toggle:
    """Plan turning a server off, or back on. Nothing is written."""
    from agentdeck import deck
    from agentdeck.plan import Plan, describe

    item = _item(server_id)
    cfg = item.extra.get("config")
    flagged = isinstance(cfg, dict) and (cfg.get("disabled") or cfg.get("enabled") is False)
    if not item.enabled and "record" not in item.extra and flagged:
        # Switched off by a flag in the tool's own file; agentdeck has no record to restore it from.
        on = {k: v for k, v in cfg.items() if k != "disabled"}
        if on.get("enabled") is False:
            on["enabled"] = True
        plan = Plan(summary=f"enable {item.name}")
        plan.json_set(item.path, item.extra["keys"], old=cfg, new=on)
    else:
        plan = deck.plan("disable" if item.enabled else "enable", [item])
    if not plan.actions:
        raise ApplyError("; ".join(plan.skipped) or "There is nothing to change.")
    return Toggle(plan, [describe(a) for a in plan.actions])


def apply(toggle: Toggle) -> None:
    from agentdeck import plan

    try:
        plan.apply(toggle.plan)
    except plan.ApplyError as exc:
        raise ApplyError(str(exc)) from exc


def probe(server_id: str) -> str:
    """Start (or call) the server and say ``ok`` or why not. A local server's command really runs."""
    from agentdeck import health

    findings = health.check_mcp(_item(server_id), probe=True, timeout=PROBE_SECONDS)
    return findings[0].message if findings else "ok"
