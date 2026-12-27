"""Agents source: summary of a running Hexmind headless server."""
from __future__ import annotations

from typing import Any

from aether.data.source import DEFAULT_TIMEOUT, Source, get_json


class HexmindSource(Source):
    name = "hexmind"

    def __init__(self, base_url: str = "http://127.0.0.1:8765", token: str = "",
                 timeout: float = DEFAULT_TIMEOUT) -> None:
        self._url = base_url.rstrip("/") + "/api/status"
        self._token = token
        self._timeout = timeout

    def _fetch(self) -> dict[str, Any]:
        st = get_json(self._url, self._token, self._timeout)
        pending = st.get("pending_plan")
        return {
            "lead": st.get("lead") or "",
            "members": list(st.get("members", [])),
            "busy": bool(st.get("is_busy")),
            "backend": st.get("backend", ""),
            "audit": bool(st.get("audit")),
            "active_tasks": len(st.get("active_tasks", []) or []),
            "pending_plan_tasks": len(pending["tasks"]) if pending else 0,
        }
