"""`agentdeck doctor`: MCP health, description quality, duplicates, broken and suspicious items."""

from __future__ import annotations

import contextlib
import json
import os
import re
import select
import shutil
import signal
import subprocess
import time
import tomllib
import urllib.error
import urllib.request
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from .model import Item, Kind, config_file, disabled_records, short
from .providers import PROVIDERS

SUSPICIOUS = [
    (re.compile(r"(curl|wget)\b[^\n|]*\|\s*(sudo\s+)?(ba|z|fi)?sh\b"), "pipes a download into a shell"),
    (re.compile(r"base64\s+(-d|--decode)[^\n|]*\|\s*(ba|z)?sh\b"), "pipes decoded base64 into a shell"),
    (re.compile(r"rm\s+-rf\s+(~|\$HOME|/)(\s|$)"), "deletes a home or root directory"),
]
INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-06-18", "capabilities": {},
    "clientInfo": {"name": "agentdeck", "version": "0.1"}}}
_PROBE_OUTPUT_LIMIT = 1_000_000
_PROBE_TERMINATE_GRACE = 1


@dataclass
class Finding:
    level: str  # error | warn | info
    item: Item | None
    message: str


def _text(item: Item) -> str:
    p = Path(item.path)
    p = p / "SKILL.md" if p.is_dir() else p
    try:
        return p.read_text(errors="replace") if item.kind is not Kind.MCP else json.dumps(item.extra)
    except OSError:
        return ""


def suspicious(item: Item) -> str | None:
    if "malicious" in item.name.lower():
        return "name contains 'malicious'"
    text = _text(item)
    return next((why for rx, why in SUSPICIOUS if rx.search(text)), None)


def _stop_process_group(proc: subprocess.Popen) -> None:
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGTERM)
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=_PROBE_TERMINATE_GRACE)
    # Descendants can outlive the MCP server while keeping its pipes open.
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()


def _probe_stdio(cfg: dict, timeout: float) -> str | None:
    env = {**os.environ, **{k: str(v) for k, v in (cfg.get("env") or {}).items()}}
    try:
        proc = subprocess.Popen([cfg["command"], *map(str, cfg.get("args") or [])],
                                cwd=cfg.get("cwd") or None, env=env, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                start_new_session=True)
    except OSError as e:
        return f"failed to start: {e.strerror}"
    try:
        try:
            proc.stdin.write((json.dumps(INIT) + "\n").encode())
            proc.stdin.flush()
        except BrokenPipeError:  # it exited (or closed stdin) before we could say hello
            with contextlib.suppress(BrokenPipeError):
                proc.stdin.close()
            # Brief bounded wait so a fast-exiting process finishing kernel teardown reports its
            # exit code instead of racing poll(), without hanging a live server that only closed stdin.
            code = proc.poll()
            if code is None and hasattr(proc, "wait"):
                try:
                    code = proc.wait(timeout=min(timeout, 0.25))
                except subprocess.TimeoutExpired:
                    code = None
            return ("closed its input" if code is None else f"exited with code {code}") + " before reading initialize"
        deadline = time.monotonic() + timeout
        while (left := deadline - time.monotonic()) > 0:
            if not select.select([proc.stdout], [], [], left)[0]:
                break
            line = proc.stdout.readline(_PROBE_OUTPUT_LIMIT + 1)
            if not line:
                return f"exited with code {proc.wait()} before answering initialize"
            if b'"id"' in line and b'"result"' in line:
                return None
        return f"no initialize response within {timeout:g}s"
    finally:
        _stop_process_group(proc)


def _probe_http(url: str, timeout: float) -> str | None:
    req = urllib.request.Request(url, data=json.dumps(INIT).encode(), method="POST", headers={
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    try:
        urllib.request.urlopen(req, timeout=timeout).close()
    except urllib.error.HTTPError as e:
        return None if e.code in (401, 403) else f"HTTP {e.code}"  # auth-gated counts as alive
    except (urllib.error.URLError, OSError) as e:
        return f"unreachable: {getattr(e, 'reason', e)}"
    return None


def check_mcp(item: Item, probe: bool = False, timeout: float = 10) -> list[Finding]:
    # The neutral {command, args, env, cwd, url} shape, not item.extra["config"]: a provider's
    # native config (e.g. opencode's command+args packed into one list) isn't guaranteed to match.
    cfg = PROVIDERS[item.provider].mcp_content(item)
    url = cfg.get("url")
    if url:
        err = _probe_http(url, timeout) if probe else None
        return [Finding("error", item, err)] if err else []
    cmd = cfg.get("command")
    if not cmd:
        return [Finding("error", item, "no command or url configured")]
    if not shutil.which(cmd):
        return [Finding("error", item, f"command not found: {cmd}")]
    if cfg.get("cwd") and not Path(cfg["cwd"]).is_dir():
        return [Finding("error", item, f"working directory missing: {cfg['cwd']}")]
    err = _probe_stdio(cfg, timeout) if probe else None
    return [Finding("error", item, err)] if err else []


def doctor(items: list[Item], probe: bool = False) -> list[Finding]:
    out = [Finding("warn", None, warning) for warning in disabled_records()[1]]
    cfg = config_file()
    try:
        tomllib.loads(cfg.read_text())
    except FileNotFoundError:
        pass
    except (OSError, tomllib.TOMLDecodeError) as e:
        out.append(Finding("error", None,
                           f"config.toml is not valid TOML ({e}); project_roots defaults to ~/Projects"))
    live = [i for i in items if i.enabled]
    for i in items:
        for w in i.warnings:
            out.append(Finding("info" if "differs from folder" in w else "warn", i, w))
    for i in live:
        if i.kind is Kind.MCP:
            out += check_mcp(i, probe)
        if i.kind in (Kind.SKILL, Kind.AGENT) and not i.warnings:
            d = i.description
            if not d:
                out.append(Finding("warn", i, "no description; the AI can't tell when to use it"))
            elif len(d) < 40 or d.lower().replace(" ", "-") == i.name.lower():
                out.append(Finding("info", i, f"very short description ({len(d)} chars)"))
        if why := suspicious(i):
            out.append(Finding("warn", i, f"review before sharing: {why}"))

    seen: dict[tuple, list[Item]] = defaultdict(list)
    for i in live:
        if i.kind is not Kind.PLUGIN and not i.scope.startswith("plugin:"):  # plugin items are namespaced
            seen[(i.provider, i.kind, i.name)].append(i)  # same name in two tools is fine
    for (_, kind, name), group in seen.items():
        if len(group) > 1:
            where = ", ".join(sorted(short(g.scope.removeprefix("project:")) for g in group))
            out.append(Finding("warn", group[0], f"{kind} '{name}' defined {len(group)}×: {where}"))
    order = {"error": 0, "warn": 1, "info": 2}
    return sorted(out, key=lambda f: (order[f.level], f.item.name if f.item else ""))
