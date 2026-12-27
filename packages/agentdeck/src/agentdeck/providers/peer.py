"""Peer provider: Cross-device fleet matrix and capability ingestion.

Reads inventory snapshots from ai-armory/inventory/*.json across fleet nodes
(e.g., asahi, desktop, pixel, phone).

Read-only: exposes cross-device item presence, tool mappings, and hash parity
(differential matrix), and drives `ai-where --fetch` actions with confirmation.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from ..model import Item, Kind, config_file
from .base import StashProvider

ID = "peer"
DEFAULT_HOSTS = ("asahi", "desktop", "pixel", "phone")


def find_armory_dir(custom_path: Path | str | None = None) -> Path | None:
    """Resolve the root path of the ai-armory repository."""
    if custom_path:
        p = Path(custom_path).expanduser().resolve()
        if p.is_dir():
            return p

    env = os.environ.get("AI_ARMORY_PATH")
    if env:
        p = Path(env).expanduser().resolve()
        if p.is_dir():
            return p

    # Check config.toml [armory] path or [peer] armory_path
    cfg_path = config_file()
    if cfg_path.exists():
        try:
            import tomllib

            cfg = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
            val = (cfg.get("armory") or {}).get("path") or (cfg.get("peer") or {}).get("armory_path")
            if val:
                p = Path(val).expanduser().resolve()
                if p.is_dir():
                    return p
        except Exception:
            pass

    # Standard default locations
    for candidate in [Path.home() / "ai-armory", Path.home() / "Projects" / "ai-armory"]:
        if candidate.is_dir():
            return candidate

    return None


def find_inventory_dir(armory_dir: Path | None = None) -> Path | None:
    """Locate the inventory/ directory holding <host>.json snapshots."""
    root = armory_dir or find_armory_dir()
    if root and (root / "inventory").is_dir():
        return root / "inventory"
    return None


def find_ai_where_bin(armory_dir: Path | None = None) -> Path | None:
    """Find the ai-where executable."""
    root = armory_dir or find_armory_dir()
    if root and (root / "bin" / "ai-where").is_file():
        p = root / "bin" / "ai-where"
        if os.access(p, os.X_OK) or sys.platform != "win32":
            return p

    which = shutil.which("ai-where")
    if which:
        return Path(which)

    return None


def detect_local_host(armory_dir: Path | None = None) -> str:
    """Determine the canonical name of this host (e.g. asahi)."""
    root = armory_dir or find_armory_dir()
    registry_file = root / "hosts" / "registry.toml" if root else None
    registry: dict = {}
    if registry_file and registry_file.exists():
        try:
            import tomllib

            registry = tomllib.loads(registry_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    hostname = platform.node().lower().split(".")[0]

    for host_id, spec in registry.items():
        if hostname == host_id or hostname in spec.get("aliases", []):
            return host_id

    if "asahi" in hostname:
        return "asahi"
    if "hp" in hostname:
        return "desktop"

    return hostname or "asahi"


@dataclass
class PeerItemEntry:
    host: str
    tool: str
    path: str
    sha: str
    desc: str = ""
    library: str = ""
    sensitive: bool = False
    raw: dict = field(default_factory=dict)


@dataclass
class PeerMatrixRow:
    kind: str
    name: str
    description: str
    entries_by_host: dict[str, list[dict]]
    shas_by_host: dict[str, set[str]]
    status_by_host: dict[str, str]
    library: str
    is_differing: bool
    missing_on_local: bool
    hosts_present: list[str]

    @property
    def id(self) -> str:
        return f"peer:{self.kind}:{self.name}"


def load_inventory_snapshots(inventory_dir: Path | None) -> tuple[dict[str, dict], list[str]]:
    """Read all <host>.json snapshots from the inventory directory."""
    if not inventory_dir or not inventory_dir.is_dir():
        return {}, [f"Inventory directory not found: {inventory_dir}"]

    hosts: dict[str, dict] = {}
    warnings: list[str] = []

    for path in sorted(inventory_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                warnings.append(f"Invalid snapshot in {path.name}: not a JSON object")
                continue
            host_key = data.get("host") or path.stem
            hosts[host_key] = data
        except Exception as e:
            warnings.append(f"Could not load snapshot {path.name}: {e}")

    return hosts, warnings


def build_matrix(
    hosts: dict[str, dict],
    local_host: str = "asahi",
    ordered_hosts: list[str] | None = None,
) -> list[PeerMatrixRow]:
    """Index host snapshots into a cross-device capability matrix."""
    table: dict[tuple[str, str], dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))

    host_names = ordered_hosts or sorted(hosts.keys())
    # Ensure local_host is first if present
    if local_host in host_names:
        host_names = [local_host] + [h for h in host_names if h != local_host]

    for host, data in hosts.items():
        for item in data.get("items", []):
            if isinstance(item, dict) and "kind" in item and "name" in item:
                table[(item["kind"], item["name"])][host].append(item)
        for m in data.get("mcp", []):
            if isinstance(m, dict) and "name" in m:
                m_entry = dict(m)
                m_entry["kind"] = "mcp"
                m_entry["sha"] = f"{m.get('transport', 'stdio')}:{m.get('command', '')}"
                table[("mcp", m["name"].lower())][host].append(m_entry)

    rows: list[PeerMatrixRow] = []

    for (kind, name), entries_by_host in sorted(table.items(), key=lambda k: (k[0][0], k[0][1])):
        shas_by_host: dict[str, set[str]] = {}
        all_shas: set[str] = set()
        description = ""

        for h in host_names:
            entries = entries_by_host.get(h, [])
            host_shas = {e.get("sha") for e in entries if e.get("sha")}
            shas_by_host[h] = host_shas
            all_shas.update(host_shas)
            if not description:
                for e in entries:
                    if desc := (e.get("desc") or e.get("description")):
                        description = desc
                        break

        # Check library flag across entries
        lib_values = {e.get("library") for es in entries_by_host.values() for e in es if e.get("library")}
        if "same" in lib_values:
            library = "same"
        elif "differs" in lib_values:
            library = "differs"
        elif "device-only" in lib_values:
            library = "device-only"
        else:
            library = "—"

        is_differing = len(all_shas) > 1 or library == "differs"
        status_by_host: dict[str, str] = {}
        hosts_present: list[str] = []

        local_shas = shas_by_host.get(local_host, set())

        for h in host_names:
            entries = entries_by_host.get(h, [])
            if not entries:
                status_by_host[h] = "✗"
            else:
                hosts_present.append(h)
                tools = ",".join(sorted({e.get("tool", "") for e in entries if e.get("tool")}))
                tools_str = f" {tools}" if tools else ""

                if len(all_shas) > 1:
                    # Divergent hashes: check if this host differs from local or majority
                    h_shas = shas_by_host.get(h, set())
                    if (local_shas and h != local_host and h_shas != local_shas) or (
                        not local_shas and len(all_shas) > 1
                    ):
                        mark = "≠"
                    else:
                        mark = "✓"
                else:
                    mark = "✓"

                status_by_host[h] = f"{mark}{tools_str}"

        missing_on_local = local_host not in hosts_present

        rows.append(
            PeerMatrixRow(
                kind=kind,
                name=name,
                description=description,
                entries_by_host=dict(entries_by_host),
                shas_by_host=shas_by_host,
                status_by_host=status_by_host,
                library=library,
                is_differing=is_differing,
                missing_on_local=missing_on_local,
                hosts_present=hosts_present,
            )
        )

    return rows


class PeerProvider(StashProvider):
    """Provider for cross-device fleet matrix and peer synchronisation."""

    id = ID

    def __init__(
        self,
        armory_dir: Path | None = None,
        inventory_dir: Path | None = None,
        local_host: str | None = None,
    ) -> None:
        self.armory_dir = armory_dir or find_armory_dir()
        self.inventory_dir = inventory_dir or find_inventory_dir(self.armory_dir)
        self.local_host = local_host or detect_local_host(self.armory_dir)
        self.ai_where_bin = find_ai_where_bin(self.armory_dir)

    def scan(self) -> Iterable[Item]:
        """Peer provider does not populate local catalog items in deck.load().

        Peer items are cross-device differential records presented via the Devices view.
        """
        return []

    def destination(self, kind: Kind, name: str, scope: str) -> dict:
        raise ValueError("Peer provider items are read-only fleet matrix records.")

    def agent_content(self, item: Item) -> dict:
        raise NotImplementedError("Peer provider is read-only.")

    def render_agent(self, name: str, content: dict, base: Item | None) -> str:
        raise NotImplementedError("Peer provider is read-only.")

    def load_snapshots(self) -> tuple[dict[str, dict], list[str]]:
        """Load fresh host snapshots from the inventory directory."""
        return load_inventory_snapshots(self.inventory_dir)

    def host_names(self) -> list[str]:
        """List canonical host names present in inventory."""
        hosts, _ = self.load_snapshots()
        names = sorted(hosts.keys())
        if self.local_host in names:
            return [self.local_host] + [h for h in names if h != self.local_host]
        return names or list(DEFAULT_HOSTS)

    def hosts_metadata(self) -> list[dict]:
        """Summary metadata for each fleet host."""
        hosts, _ = self.load_snapshots()
        res = []
        for h in self.host_names():
            data = hosts.get(h, {})
            res.append(
                {
                    "host": h,
                    "generated": data.get("generated", "never"),
                    "items_count": len(data.get("items", [])),
                    "mcp_count": len(data.get("mcp", [])),
                    "sensitive_count": data.get("sensitive_count", 0),
                    "is_local": h == self.local_host,
                }
            )
        return res

    def matrix(
        self,
        query: str = "",
        kind: str = "",
        only_diff: bool = False,
        missing_local: bool = False,
        library_only: bool = False,
        host: str = "",
    ) -> list[PeerMatrixRow]:
        """Build and filter the fleet capability matrix."""
        hosts, _ = self.load_snapshots()
        ordered = self.host_names()
        rows = build_matrix(hosts, local_host=self.local_host, ordered_hosts=ordered)

        # Parse query filters: kind:xxx, status:diff, status:missing, host:xxx
        filters: list[tuple[str, str]] = []
        terms: list[str] = []
        for token in query.split():
            k, sep, v = token.partition(":")
            if sep and k.lower() in ("kind", "status", "host", "library", "diff", "missing"):
                filters.append((k.lower(), v.lower()))
            else:
                terms.append(token.lower())

        out = []
        for r in rows:
            if kind and r.kind != kind:
                continue
            if only_diff and not r.is_differing:
                continue
            if missing_local and not r.missing_on_local:
                continue
            if library_only and r.library in ("—", "device-only"):
                continue
            if host and host not in r.hosts_present:
                continue

            match_filters = True
            for k, v in filters:
                if k == "kind" and r.kind != v:
                    match_filters = False
                    break
                if k in ("status", "diff") and v in ("diff", "yes", "true", "1") and not r.is_differing:
                    match_filters = False
                    break
                if k in ("status", "missing") and v in ("missing", "yes", "true", "1") and not r.missing_on_local:
                    match_filters = False
                    break
                if k == "library":
                    in_lib = r.library not in ("—", "device-only")
                    want_lib = v in ("yes", "true", "1")
                    if (want_lib and not in_lib) or (not want_lib and r.library != v):
                        match_filters = False
                        break
                if k == "host" and v not in r.hosts_present:
                    match_filters = False
                    break

            if not match_filters:
                continue

            if terms:
                name_l = r.name.lower()
                desc_l = r.description.lower()
                if not all(t in name_l or t in desc_l for t in terms):
                    continue

            out.append(r)

        return out

    def plan_fetch(
        self,
        name: str,
        kind: str,
        from_host: str | None = None,
        to_tool: str | None = None,
        force: bool = False,
        here: str | None = None,
    ) -> tuple[int, str]:
        """Preview fetching an item onto this device via `ai-where --fetch --dry-run`."""
        ai_where = self.ai_where_bin
        if not ai_where or not ai_where.exists():
            return 1, "ai-where binary not found; verify ai-armory/bin/ai-where exists."

        cmd = [str(ai_where), "--fetch", name, "--kind", kind, "--dry-run"]
        if from_host:
            cmd.extend(["--from", from_host])
        if to_tool:
            cmd.extend(["--to", to_tool])
        if force:
            cmd.append("--force")
        if here or self.local_host:
            cmd.extend(["--here", here or self.local_host])

        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=12)
            out = proc.stdout + (("\n" + proc.stderr) if proc.stderr else "")
            return proc.returncode, out.strip()
        except Exception as e:
            return 1, f"Failed to execute ai-where dry-run: {e}"

    def execute_fetch(
        self,
        name: str,
        kind: str,
        from_host: str | None = None,
        to_tool: str | None = None,
        force: bool = False,
        here: str | None = None,
    ) -> tuple[int, str]:
        """Execute fetching an item onto this device via `ai-where --fetch --yes`."""
        ai_where = self.ai_where_bin
        if not ai_where or not ai_where.exists():
            return 1, "ai-where binary not found; verify ai-armory/bin/ai-where exists."

        cmd = [str(ai_where), "--fetch", name, "--kind", kind, "--yes"]
        if from_host:
            cmd.extend(["--from", from_host])
        if to_tool:
            cmd.extend(["--to", to_tool])
        if force:
            cmd.append("--force")
        if here or self.local_host:
            cmd.extend(["--here", here or self.local_host])

        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            out = proc.stdout + (("\n" + proc.stderr) if proc.stderr else "")
            return proc.returncode, out.strip()
        except Exception as e:
            return 1, f"Failed to execute ai-where fetch: {e}"


# Singleton instance
peer_provider = PeerProvider()
