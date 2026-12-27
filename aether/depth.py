"""Depth settings as an agent sees them: profiles, environment defaults and the rule block for prompts.

Two settings exist on every Aether tool (see README, "Two settings"):

  --scan  normal | detailed | deep                       which files are looked at
  --read  glance | standard | half | ends | full         how much of each document is read

A *profile* names one pairing of the two, so an agent's role rules can say a single word:

  quick       normal   + glance     triage: what is this, where is it
  balanced    normal   + standard   the default
  thorough    detailed + ends       audits and "where is this used"
  exhaustive  deep     + full       last resort; slow; ``full`` also needs --keyword

Precedence, highest first: ``--scan`` / ``--read`` flags, ``--depth`` flag, ``AETHER_SCAN`` / ``AETHER_READ``,
``AETHER_DEPTH``, the built-in default (balanced).
"""
from __future__ import annotations

import os

from aether.readdepth import READ_DEPTHS
from aether.refs.common import SCAN_LEVELS

PROFILES: dict[str, tuple[str, str, str]] = {
    "quick": ("normal", "glance", "triage: what is this file, where is it"),
    "balanced": ("normal", "standard", "the default: your own files, the first 200 KB of each"),
    "thorough": ("detailed", "ends", "audits, where is this used: transcripts and backups too, both ends of a file"),
    "exhaustive": ("deep", "full", "last resort, slow: everything that can hold text, whole files with a keyword"),
}
PROFILE_NAMES = tuple(PROFILES)

_flag_profile: str | None = None      # set by ``--depth`` on the command line for this run


def set_flag_profile(name: str | None) -> None:
    global _flag_profile
    if name is not None and name not in PROFILES:
        raise SystemExit(f"--depth {name!r} is not one of: {', '.join(PROFILE_NAMES)}")
    _flag_profile = name


def _env(name: str, allowed: tuple[str, ...]) -> str | None:
    value = os.environ.get(name, "").strip().lower()
    if not value:
        return None
    if value not in allowed:
        raise SystemExit(f"{name}={value!r} is not one of: {', '.join(allowed)}")
    return value


def env_profile() -> str | None:
    """The profile named by AETHER_DEPTH, or None when it is not set."""
    return _env("AETHER_DEPTH", PROFILE_NAMES)


def default_profile() -> str | None:
    """The profile in force: the ``--depth`` flag, else AETHER_DEPTH."""
    return _flag_profile or env_profile()


def default_scan() -> str | None:
    """The scan level in force from a profile or AETHER_SCAN; None when nothing sets one."""
    if _flag_profile:
        return PROFILES[_flag_profile][0]
    explicit = _env("AETHER_SCAN", SCAN_LEVELS)
    if explicit:
        return explicit
    prof = env_profile()
    return PROFILES[prof][0] if prof else None


def default_read() -> str | None:
    """The read depth in force from a profile or AETHER_READ; None when nothing sets one."""
    if _flag_profile:
        return PROFILES[_flag_profile][1]
    explicit = _env("AETHER_READ", READ_DEPTHS)
    if explicit:
        return explicit
    prof = env_profile()
    return PROFILES[prof][1] if prof else None


RULE_BLOCK = """\
## Search and read depth

Aether's tools (`aether refs | agents | leftovers | docs | sort`) take a depth profile. Your role rules name your
default (`Depth profile: <name>`); a task may name another ("use thorough for this"). State which one you used
when you report what you found.

| profile | scan (which files) | read (how much of each) | use it for |
|---|---|---|---|
| `quick` | `normal` | `glance`: metadata, title, first 4 KB | triage: what is this, where is it |
| `balanced` | `normal` | `standard`: first 200 KB | the default |
| `thorough` | `detailed`: also transcripts, logs, backups, plugin copies | `ends`: first half and last quarter, minus a trailing index | audits, "where is this used" |
| `exhaustive` | `deep`: everything that can hold text; slow | `full`: whole file, only if it holds a `--keyword` | last resort |

Rules:
1. Use your default profile. Go one step deeper only when the result is missing something specific, and say what.
2. Never answer "nothing found" from a shallow profile without saying which one you used.
3. Triage many files with `quick`, then read the few that matter deeper.
4. `exhaustive` is for when `thorough` did not find what you were sure was there. `full` needs `--keyword`: name
   the words you are looking for, or it reads as `ends`.
5. A deeper profile never relaxes the credential rule: files that look like credentials are listed by path only
   and are never opened.

Set it with `--depth <profile>` on one command, or `export AETHER_DEPTH=<profile>` for a whole task. The two
settings can still be given alone and win over a profile: `--scan normal|detailed|deep` and
`--read glance|standard|half|ends|full` (or `AETHER_SCAN`, `AETHER_READ`).
"""  # noqa: E501 (markdown table rows cannot wrap)
