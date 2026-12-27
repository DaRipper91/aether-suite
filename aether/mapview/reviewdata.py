"""Everything the reviewer panel shows about one document. Reads the two indexes; never builds them."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from aether.docsim.similar import PartReport, by_document, similar_to
from aether.docsim.store import DEFAULT_DB as DOCS_DB
from aether.docsim.store import DocStore
from aether.mapview.whereused import where_used
from aether.refs.index import DEFAULT_DB, Hit
from aether.review.walkthrough import AGENT_NAMES, Walkthrough, walk

NO_DOCS = "No document index yet. Build it with: aether docs similar FILE --reindex"


@dataclass
class Review:
    walk: Walkthrough
    text: str = ""                                                  # empty when the file was refused
    reports: list[PartReport] = field(default_factory=list)
    documents: dict[str, dict[str, int]] = field(default_factory=dict)
    similar_note: str = ""
    used: dict[str, list[Hit]] = field(default_factory=dict)
    used_note: str = ""


def read_by_agents(path: str) -> bool:
    """A referrer an agent loads by itself, so what it mentions is read indirectly."""
    return os.path.basename(path).lower() in AGENT_NAMES | {"skill.md"}


def similar(path: str, db: Path | str = DOCS_DB) -> tuple[list[PartReport], str]:
    if not Path(db).is_file():
        return [], NO_DOCS
    store = DocStore(db)          # opened here: a SQLite connection belongs to the thread that made it
    try:
        if store.indexed_at() is None:
            return [], NO_DOCS
        store.read = store.read_mode() or store.read          # split the same way the index was built
        reports = [r for r in similar_to(store, os.path.realpath(path)) if r.all_matches]
    finally:
        store.close()
    return reports, "" if reports else "No other document in the index shares text with this one."


def review(path: str, refs_db: Path | str = DEFAULT_DB, docs_db: Path | str = DOCS_DB) -> Review:
    result = Review(walk(path))
    if result.walk.refused:
        return result
    result.text = Path(path).read_text(encoding="utf-8", errors="replace")
    result.reports, result.similar_note = similar(path, docs_db)
    result.documents = by_document(result.reports)
    result.used, result.used_note = where_used(os.path.realpath(path), refs_db)
    return result
