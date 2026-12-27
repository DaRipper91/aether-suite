"""Activity events for any CLI tool: run started / finished / failed.

Ported from Aether-legacy's ``aether.core.activity``. Events are append-only
JSONL under the agentdeck data directory so every front-end (Qt, web, TUI, APK)
can read the same timeline without a database.
"""

from __future__ import annotations

import contextlib
import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .model import data_dir


@dataclass
class ActivityEvent:
    event: str
    provider: str
    run_id: str = "external"
    project: str = ""
    detail: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> ActivityEvent:
        raw_data = payload.get("data", {})
        return cls(
            event=str(payload.get("event", "unknown")),
            provider=str(payload.get("provider", "unknown")),
            run_id=str(payload.get("run_id", "external")),
            project=str(payload.get("project", "")),
            detail=str(payload.get("detail", "")),
            data=raw_data if isinstance(raw_data, dict) else {},
            timestamp=str(payload.get("timestamp") or datetime.now(UTC).isoformat()),
        )


class ActivityStore:
    def __init__(self, path: Path | None = None) -> None:
        if path is None:
            path = data_dir() / "activity.jsonl"
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, event: ActivityEvent) -> None:
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(asdict(event), ensure_ascii=False) + "\n")

    def recent(self, limit: int = 150) -> list[ActivityEvent]:
        if not self.path.exists():
            return []
        result: list[ActivityEvent] = []
        for line in self.path.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]:
            try:
                result.append(ActivityEvent.from_payload(json.loads(line)))
            except (json.JSONDecodeError, TypeError, ValueError):
                continue
        return result

    def clear(self) -> None:
        with contextlib.suppress(FileNotFoundError):
            self.path.unlink()


def record_event(event: str, provider: str, **kwargs: Any) -> ActivityEvent:
    """Convenience helper used by CLI providers to emit an event."""
    ev = ActivityEvent(event=event, provider=provider, **kwargs)
    ActivityStore().append(ev)
    return ev
