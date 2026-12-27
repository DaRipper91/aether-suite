"""Fleet source: hosts from the armory registry plus the latest inventory snapshot per host."""
from __future__ import annotations

import json
import tomllib
from collections import Counter
from pathlib import Path
from typing import Any

from aether.data.source import Source


class FleetSource(Source):
    name = "fleet"

    def __init__(self, armory_dir: str | Path) -> None:
        self._dir = Path(armory_dir)

    def _fetch(self) -> dict[str, Any]:
        registry = self._dir / "hosts" / "registry.toml"
        with registry.open("rb") as fh:
            hosts = tomllib.load(fh)
        out: dict[str, Any] = {}
        for host_id, meta in hosts.items():
            if not isinstance(meta, dict):
                continue
            out[host_id] = {
                "kind": meta.get("kind", ""),
                "arch": meta.get("arch", ""),
                "pkg": meta.get("pkg", ""),
                "aliases": list(meta.get("aliases", [])),
                "snapshot": self._snapshot(host_id),
            }
        return {"hosts": out}

    def _snapshot(self, host_id: str) -> dict[str, Any] | None:
        path = self._dir / "inventory" / f"{host_id}.json"
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        items = doc.get("items", [])
        return {
            "generated": doc.get("generated", ""),
            "total": len(items),
            "by_kind": dict(Counter(i.get("kind", "?") for i in items)),
            "mcp_servers": len(doc.get("mcp", [])),
            # Names and counts only. Item bodies, paths and MCP env values never leave this module.
        }
