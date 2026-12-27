"""Find, for one document, the same or similar parts in other documents, and say how they differ."""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from aether.docsim.parts import Part, jaccard, shingles
from aether.docsim.store import DocStore

NEAR = 0.6                      # word-shingle similarity at which two parts count as near-copies
OPPOSITES = (("always", "never"), ("must", "must not"), ("do", "do not"), ("allow", "forbid"), ("enable", "disable"))
NEGATION_RE = re.compile(r"\b(never|not|n't|no)\b")


@dataclass
class Match:
    path: str
    line: int
    heading: str
    kind: str           # same | near | heading-differs
    score: float
    their_text: str
    diff: str = ""      # word-level: [-removed-] {+added+}
    conflict: bool = False


@dataclass
class PartReport:
    part: Part
    matches: list[Match] = field(default_factory=list)       # what to show: capped
    all_matches: list[Match] = field(default_factory=list)   # everything found: used for counts

    @property
    def family(self) -> dict[str, int]:
        c = {"same": 0, "near": 0, "heading-differs": 0, "conflict": 0}
        for m in self.all_matches:
            c[m.kind] += 1
            c["conflict"] += m.conflict
        return c


def word_diff(mine: tuple[str, ...], theirs: tuple[str, ...]) -> str:
    """Words of ``theirs`` relative to ``mine``: [-dropped-] and {+added+}."""
    out: list[str] = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=mine, b=theirs, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(" ".join(mine[i1:i2]))
        else:
            if i2 > i1:
                out.append("[-" + " ".join(mine[i1:i2]) + "-]")
            if j2 > j1:
                out.append("{+" + " ".join(theirs[j1:j2]) + "+}")
    return " ".join(out)


def similarity(a: tuple[str, ...], b: tuple[str, ...]) -> float:
    """The higher of shingle overlap and word-sequence ratio. Shingles suit long parts; the sequence
    ratio rescues short rules where changing two words breaks most three-word shingles."""
    ratio = difflib.SequenceMatcher(a=a, b=b, autojunk=False).ratio()
    return max(jaccard(shingles(a), shingles(b)), ratio)


def _possible_conflict(a: str, b: str) -> bool:
    """A guess for a human to look at: near-identical text where one side negates and the other does not,
    or an always/never style flip."""
    la, lb = a.lower(), b.lower()
    if bool(NEGATION_RE.search(la)) != bool(NEGATION_RE.search(lb)):
        return True
    return any((x in la and y in lb and y not in la) or (y in la and x in lb and x not in la) for x, y in OPPOSITES)


def similar_to(store: DocStore, path: str, min_score: float = NEAR, per_part: int = 25) -> list[PartReport]:
    """For each part of ``path``: the same or near-copy parts elsewhere, and parts under the same heading
    that say something different."""
    mine = store.document_parts(path)
    cache: dict[str, list[Part]] = {}

    def theirs_of(p: str) -> list[Part]:
        if p not in cache:
            cache[p] = store.document_parts(p)
        return cache[p]

    reports: list[PartReport] = []
    matched_docs: set[str] = set()
    for part in mine:
        rep = PartReport(part)
        for other, idx in store.candidates(part, path):
            parts = theirs_of(other)
            if idx >= len(parts):
                continue  # the file changed since it was indexed
            t = parts[idx]
            if t.digest == part.digest and t.norm == part.norm:
                rep.matches.append(Match(other, t.line, t.heading, "same", 1.0, t.text))
                matched_docs.add(other)
                continue
            score = similarity(part.words, t.words)
            if score >= min_score:
                rep.matches.append(Match(other, t.line, t.heading, "near", round(score, 2), t.text,
                                         word_diff(part.words, t.words), _possible_conflict(part.norm, t.norm)))
                matched_docs.add(other)
        reports.append(rep)
    # Same heading, different content. For a part with no match at all in some other document, report the one
    # part of that document, under the same heading, that no part of this document matched and that is
    # closest to it. One per part and document: counting every pair would turn a six-paragraph section
    # into thirty "differences".
    taken = {(m.path, m.line) for rep in reports for m in rep.matches}
    for rep in reports:
        if not rep.part.heading:
            continue
        have = {m.path for m in rep.matches}
        for other in sorted(matched_docs - have):
            options = [t for t in theirs_of(other)
                       if t.heading == rep.part.heading and (other, t.line) not in taken and t.norm != rep.part.norm]
            if options:
                best = max(options, key=lambda t: similarity(rep.part.words, t.words))
                rep.matches.append(Match(other, best.line, best.heading, "heading-differs",
                                         round(similarity(rep.part.words, best.words), 2), best.text))
    for rep in reports:
        rep.matches.sort(key=lambda m: ({"same": 0, "near": 1, "heading-differs": 2}[m.kind], -m.score, m.path))
        rep.all_matches = list(rep.matches)          # counts come from the full list, display from the cap
        del rep.matches[per_part:]
    return reports


def by_document(reports: list[PartReport]) -> dict[str, dict[str, int]]:
    """Per other document: how many of this document's parts are the same, near, or differ."""
    out: dict[str, dict[str, int]] = {}
    for rep in reports:
        for m in rep.all_matches:
            row = out.setdefault(m.path, {"same": 0, "near": 0, "heading-differs": 0, "conflict": 0})
            row[m.kind] += 1
            row["conflict"] += m.conflict
    return dict(sorted(out.items(), key=lambda kv: -(kv[1]["same"] * 2 + kv[1]["near"])))
