<p align="center">
  <img src="docs/assets/banner.svg" alt="Aether: the host for your AI team" width="100%">
</p>

<p align="center">
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white">
  <img alt="PySide6 Qt 6" src="https://img.shields.io/badge/PySide6-Qt%206-38bdf8">
  <img alt="Platform: Linux" src="https://img.shields.io/badge/platform-Linux%20%7C%20Termux-0ea5e9">
  <img alt="MIT licence" src="https://img.shields.io/badge/licence-MIT-22c55e">
</p>

# Aether

**One window for your AI coding setup: your machines, your agent team, your toolkit, your config files and your code.**

![The Aether dashboard, showing sample data](docs/assets/dashboard.png)

## What you get

| View | What it does |
|---|---|
| **Dashboard** | Read-only cards: what needs your review (a pending plan, security flags, your open pull requests), machines, security, agents, skills, activity and repositories. A source that is down says so and the rest carry on. |
| **Room** | [Hexmind](packages/hexmind/): a lead model plans the work, other AI CLIs do it, and a peer audits it. |
| **Deck** | [agentdeck](packages/agentdeck/): browse, prune and sync skills, agents, commands and MCP servers. |
| **Mímir** | [Mímir](packages/mimir/): every change to agent rules, hooks and memory is previewed, backed up and undoable. |
| **Workspace** | A file tree, a code editor and a real terminal. |
| **Config** | Finds instruction files an agent loads more than once, and fixes them. |
| **Map** | Your folders as a treemap: what points at what, and plan-first moves with undo. |
| **MCP** | Every MCP server across your AI tools: probe it, or turn it off and on after seeing the file changes. Needs agentdeck. |

Every package in `packages/` also runs on its own and never imports Aether.

## Quick start

You need Linux, Python 3.12 or newer and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/DaRipper91/aether-suite
cd aether-suite
uv venv
uv pip install -e ".[all]"
uv run --no-sync python -m aether
```

Press `F1` for a guided tour and `Ctrl+P` for the command palette.

For the Mímir tab, start Mímir in a second terminal:

```bash
cd packages/mimir && uv run --no-sync python -m mimir serve
```

The Room needs at least one AI CLI installed, such as `claude`, `codex` or `opencode`.
See [its README](packages/hexmind/README.md).

## Without a window

| Command | What it does |
|---|---|
| `aether dashboard` | The dashboard as text, in any terminal, including [Termux](docs/TERMUX.md) |
| `aether serve` | The dashboard in a browser, read-only, for your phone ([setup](docs/SERVE.md)) |
| `aether --check` | What this machine has installed |
| `aether refs`, `agents`, `leftovers`, `sort`, `resolve` | Find what points at a file, which agents read it, and where it belongs |

Run them with `uv run --no-sync aether ...`.

## Your own data

The Fleet and Skills cards read two folders that you provide. Without them the cards say they are unavailable.

| Variable | Folder |
|---|---|
| `AETHER_ARMORY_DIR` | A device registry (`hosts/registry.toml`) and inventory snapshots |
| `AETHER_AGENTIC_ROOT` | A skills catalog with a `ledger.json` |

## Platforms

Linux (any distro with Python 3.12+ and PySide6). A Debian/Ubuntu `.deb` is in
[`packaging/debian/`](packaging/debian/debian); Fedora and Arch packages are in
`packaging/fedora/` and `packaging/arch/`. Each has a `build.sh` that builds, installs and
starts the window once in a clean container, run by CI alongside the pytest suite on that
distro's own Python/PySide6/pyte packages. PySide6 is split into per-module apt packages on
Debian/Ubuntu; `python3-pyside6.qtwebenginewidgets` is separate, so the Mímir tab shows its
fallback card until it is installed.

## Status

Early and built for one person's setup first. It has been run on Fedora Asahi, CachyOS and Termux.
Expect rough edges elsewhere.

<details>
<summary><b>Terms: what things are called</b></summary>
`F2` opens the list. The same table is below, kept in `aether/terms.py`, and a test fails if the two disagree.

| Term | Meaning | Examples |
|---|---|---|
| **harness** | The program that wraps a model: it gives the model tools, loads instruction files, asks permission and keeps the conversation. Also said: agent CLI. | claude (Claude Code), codex, opencode, agy (Antigravity), gemini |
| **session** | One running copy of a harness, from start to exit, in one folder. It has an id, a transcript and its own loaded instructions. | a Claude Code run started in ~/Projects/Aether |
| **model** | The language model a harness calls. A harness can usually switch models; a model knows nothing about files until a harness shows it. | Sonnet 5.5, Opus, Qwen 3.5, GPT |
| **agent** | A session with a name and a role in your setup. Use it for the working unit, not for the software. | cc-py (Claude Code, Python lead), ag-go (Antigravity, Go), oc-rd (OpenCode, research) |
| **subagent** | A helper a session starts for one job, with its own context. It ends when it reports back. | an Explore or Plan helper started from inside a Claude Code session |
| **instruction file** | A file a harness reads into the model's context at start or on demand to tell it how to behave: rules, preferences, project notes. | CLAUDE.md, AGENTS.md, GEMINI.md, .claude/rules/*.md |
| **master file** | The one real instruction file your setup keeps, with links from every place a harness looks. Edit one file, every harness sees the change. | ~/.config/ai/master.md |
| **link** | A symlink: a name that points at another file. A harness reads the target as if it were the file. | ~/.claude/CLAUDE.md -> ~/.config/ai/master.md |
| **loading order** | The ordered list of instruction files one harness puts into one session for one folder (aether resolve). Later files are read last and weigh most. | user file, then ~ , then the project, then its sub-folders |
| **load (double load)** | An instruction file entering the context. A file loaded twice is paid for twice and can contradict itself. | the master file via ~/.claude/CLAUDE.md and via ~/AGENTS.md |
| **rule status** | How far a loading rule can be trusted: tested (run on the installed harness), doc (the harness's own documentation) or unverified (a guess). | Claude Code's import depth of 4 is tested; Gemini's search boundary is unverified |
| **scan level / read depth** | Two separate dials. Scan level (normal, detailed, deep) decides which files a tool looks at. Read depth (glance to full) decides how much of each file it reads. | --scan detailed --read ends |

</details>

## Safety

The terminals run real shells and AI CLIs with full access to your machine. Use a git repository and read
diffs before you commit. `aether serve` is read-only, but it shows repository names and commit subjects, so
keep it on a network you control.

## Licence

MIT. See [`LICENSE`](LICENSE) here and in each package.
