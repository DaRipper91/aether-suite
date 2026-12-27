"""Skills source: counts by kind, audit verification status, and rip-it-apart family sets."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from aether.data.source import Source


class SkillsSource(Source):
    name = "skills"

    def __init__(self, agentic_dir: str | Path) -> None:
        self._dir = Path(agentic_dir)

    def _fetch(self) -> dict[str, Any]:
        ledger_path = self._dir / "ledger.json"
        entries = json.loads(ledger_path.read_text(encoding="utf-8"))
        if not isinstance(entries, list):
            raise ValueError("ledger.json must be a JSON array")

        by_kind: Counter[str] = Counter()
        audit_totals: Counter[str] = Counter()
        enhanced = 0
        clean = 0

        for entry in entries:
            if not isinstance(entry, dict):
                continue
            by_kind[str(entry.get("kind", "?"))] += 1
            if entry.get("enhanced"):
                enhanced += 1
            audit = entry.get("audit") or {}
            if isinstance(audit, dict):
                err = int(audit.get("ERROR", 0) or 0)
                high = int(audit.get("HIGH", 0) or 0)
                med = int(audit.get("MED", 0) or 0)
                low = int(audit.get("LOW", 0) or 0)
                audit_totals["ERROR"] += err
                audit_totals["HIGH"] += high
                audit_totals["MED"] += med
                audit_totals["LOW"] += low
                if err == 0 and high == 0:
                    clean += 1

        family_dir = self._dir / "rip-it-apart-family"
        families = (
            sorted(p.name for p in family_dir.iterdir() if p.is_dir() and not p.name.startswith(".")
                   and not (p.name == "reviews" and not (p / "skills").is_dir()))
            if family_dir.is_dir()
            else []
        )

        # Counts and family names only; local paths and raw unit contents never leave this module.
        return {
            "total": sum(by_kind.values()),
            "by_kind": dict(by_kind),
            "enhanced": enhanced,
            "verified_clean": clean,
            "audit_totals": {k: audit_totals[k] for k in ("ERROR", "HIGH", "MED", "LOW")},
            "families": families,
        }
