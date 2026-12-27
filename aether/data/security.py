"""Security source: summary of Mímir's scan, quarantine and journal."""
from __future__ import annotations

from typing import Any

from aether.data.source import DEFAULT_TIMEOUT, Source, get_json


class MimirSource(Source):
    name = "mimir"

    def __init__(self, base_url: str = "http://127.0.0.1:8766", token: str = "",
                 timeout: float = DEFAULT_TIMEOUT) -> None:
        self._base = base_url.rstrip("/") + "/api/mimir"
        self._token = token
        self._timeout = timeout

    def _get(self, path: str) -> Any:
        return get_json(self._base + path, self._token, self._timeout, header="X-Mimir-Token")

    def _fetch(self) -> dict[str, Any]:
        scan = self._get("/scan")
        quarantine = self._get("/quarantine")
        journal = self._get("/journal")
        flags = scan.get("flags", [])
        return {
            "scanned_at": scan.get("scanned_at", ""),
            "counts": scan.get("counts", {}),
            "flag_count": len(flags),
            "flags": [_flag(f) for f in flags[:20]],
            "quarantined": len(quarantine.get("entries", [])),
            "journal_entries": len(journal.get("entries", [])),
            "running_agents": len(scan.get("running_agents", [])),
        }


def _flag(flag: Any) -> dict[str, str]:
    if isinstance(flag, dict):
        # Mímir sends {level, title, detail, item}; the older names are kept for other servers.
        keep = ("level", "title", "detail", "item", "kind", "msg", "message", "path", "name", "id")
        return {k: str(v)[:200] for k, v in flag.items() if k in keep}
    return {"msg": str(flag)[:200]}
