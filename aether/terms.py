"""What things are called: the vocabulary Aether, its docs and its tour use.

One table, so the Terms dialog (F2), the command palette, the README and the tests all agree. Each entry
says what the word means and what it is easily confused with, because the confusion is the reason
the table exists: ``claude``, a session running it, the model behind it and a helper it spawns are four
different things that are all casually called "an agent".
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Term:
    name: str
    meaning: str
    examples: str
    not_this: str = ""


TERMS: tuple[Term, ...] = (
    Term("harness", "The program that wraps a model: it gives the model tools, loads instruction files, asks "
                    "permission and keeps the conversation. Also said: agent CLI.",
         "claude (Claude Code), codex, opencode, agy (Antigravity), gemini",
         "Not the model, and not one running copy of it."),
    Term("session", "One running copy of a harness, from start to exit, in one folder. It has an id, a "
                    "transcript and its own loaded instructions.",
         "a Claude Code run started in ~/Projects/Aether",
         "Not the harness itself: the same harness has many sessions."),
    Term("model", "The language model a harness calls. A harness can usually switch models; a model knows "
                  "nothing about files until a harness shows it.",
         "Sonnet 5.5, Opus, Qwen 3.5, GPT",
         "Not the program you type commands into."),
    Term("agent", "A session with a name and a role in your setup. Use it for the working unit, not for the "
                  "software.",
         "cc-py (Claude Code, Python lead), ag-go (Antigravity, Go), oc-rd (OpenCode, research)",
         "Not the harness (cc-py is not 'claude') and not the model."),
    Term("subagent", "A helper a session starts for one job, with its own context. It ends when it reports "
                     "back.",
         "an Explore or Plan helper started from inside a Claude Code session",
         "Not a second session you opened yourself."),
    Term("instruction file", "A file a harness reads into the model's context at start or on demand to tell "
                             "it how to behave: rules, preferences, project notes.",
         "CLAUDE.md, AGENTS.md, GEMINI.md, .claude/rules/*.md",
         "Not code, and not a skill."),
    Term("master file", "The one real instruction file your setup keeps, with links from every place a "
                        "harness looks. Edit one file, every harness sees the change.",
         "~/.config/ai/master.md",
         "A link to it is not a copy: it costs nothing to keep, but it loads once per link that is read."),
    Term("link", "A symlink: a name that points at another file. A harness reads the target as if it were "
                 "the file.",
         "~/.claude/CLAUDE.md -> ~/.config/ai/master.md",
         "Several links to one file are several loads, unless the harness drops the repeat."),
    Term("loading order", "The ordered list of instruction files one harness puts into one session for one "
                          "folder (aether resolve). Later files are read last and weigh most.",
         "user file, then ~ , then the project, then its sub-folders",
         "Not the same for every harness: each has its own rule."),
    Term("load (double load)", "An instruction file entering the context. A file loaded twice is paid for "
                               "twice and can contradict itself.",
         "the master file via ~/.claude/CLAUDE.md and via ~/AGENTS.md",
         ""),
    Term("rule status", "How far a loading rule can be trusted: tested (run on the installed harness), doc "
                         "(the harness's own documentation) or unverified (a guess).",
         "Claude Code's import depth of 4 is tested; Gemini's search boundary is unverified",
         ""),
    Term("scan level / read depth", "Two separate dials. Scan level (normal, detailed, deep) decides which "
                                    "files a tool looks at. Read depth (glance to full) decides how much of "
                                    "each file it reads.",
         "--scan detailed --read ends",
         "A depth profile (quick, balanced, thorough, exhaustive) sets both at once."),
)


def render_text(terms: tuple[Term, ...] = TERMS) -> str:
    """The table as plain text, for the terminal and for tests."""
    out = []
    for t in terms:
        out.append(f"{t.name}\n  {t.meaning}\n  e.g. {t.examples}" + (f"\n  not: {t.not_this}" if t.not_this else ""))
    return "\n\n".join(out)
