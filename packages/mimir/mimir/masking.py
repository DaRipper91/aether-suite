"""Extra secret masking on top of agent_audit's MASK_RE (which is pinned and can't change).

Everything that shows file text to the browser (file view, diffs, hook commands, journal) goes
through `mask_text`; everything that decides "does this contain a secret?" uses `has_secret`.
Both apply agent_audit's pattern AND the broader one here.
"""
from __future__ import annotations

import re

from . import agent_audit as AA

_TOKENS = (
    r"glpat-[A-Za-z0-9_-]{20,}",
    r"github_pat_[A-Za-z0-9_]{20,}",
    r"xox[abprs]-[A-Za-z0-9-]{10,}",
    r"\bAKIA[0-9A-Z]{16}\b",
    r"\beyJ[A-Za-z0-9_-]{5,}\.eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}",
    r"\bhf_[A-Za-z0-9]{20,}",
    r"\btskey-[A-Za-z0-9-]{16,}",
    r"\bnpm_[A-Za-z0-9]{30,}",
    r"\btvly-[A-Za-z0-9_-]{16,}",
    r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b",
    r"sk-[A-Za-z0-9_-]{16,}",                       # no leading \b: catches ctx7sk-…
)
# "api_key": "…", access_token = '…', Authorization: "…" — quoted value of 20+ chars, no spaces.
_KV = r"""(?P<pre>["']?[\w.-]*(?i:key|token|secret|password|authorization)["']?\s*[:=]\s*["'])[^"'\s]{20,}(?=["'])"""

# KEY=value / key: value with no quotes (.env, YAML, shell exports): 20+ chars, no spaces, at least one digit so plain
# prose and kebab-case words don't match, and not an env reference like $FOO, ${FOO} or <placeholder>.
_KV_BARE = (r"(?P<pre2>[\w.-]*(?i:key|token|secret|passw(?:or)?d|authorization)[\"']?[ \t]*[:=][ \t]*)"
            r"(?![\"'$<{])(?=[^\s\"',;]*\d)[^\s\"',;]{20,}")
# Authorization: Bearer <token>
_BEARER = r"(?P<pre3>\b(?i:bearer)[ \t]+)[A-Za-z0-9._~+/-]{20,}=*"

EXTRA_MASK_RE = re.compile("|".join(_TOKENS) + "|" + _KV + "|" + _KV_BARE + "|" + _BEARER)

MASK = "[MASKED]"


def has_secret(text: str) -> bool:
    return bool(AA.MASK_RE.search(text) or EXTRA_MASK_RE.search(text))


def mask_text(text) -> str:
    s = AA.mask(text)
    return EXTRA_MASK_RE.sub(lambda m: next((g for g in m.group("pre", "pre2", "pre3") if g), "") + MASK, s)


def clip(s, n=120) -> str:
    """AA.clip, but with the wider masking."""
    s = mask_text(" ".join(str(s).split()))
    return s if len(s) <= n else s[: n - 1] + "…"
