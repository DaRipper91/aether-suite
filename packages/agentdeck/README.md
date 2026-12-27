<p align="center">
  <img src="docs/assets/banner.svg" alt="agentdeck — your whole agent toolkit, one deck" width="100%">
</p>

<p align="center">
  <img alt="version 0.2.0" src="https://img.shields.io/badge/version-0.2.0-10B981">
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white">
  <img alt="Tools" src="https://img.shields.io/badge/tools-Claude%20Code%20%C2%B7%20Codex%20%C2%B7%20agy%20%C2%B7%20OpenCode%20%C2%B7%20Kimi%20%C2%B7%20Copilot%20%C2%B7%20Cursor-orange">
  <img alt="Front-ends" src="https://img.shields.io/badge/front--ends-CLI%20%C2%B7%20TUI%20%C2%B7%20web%20%C2%B7%20Qt-5A4FCF">
  <img alt="License MIT" src="https://img.shields.io/badge/license-MIT-lightgrey">
</p>

# agentdeck

**Browse, prune, and sync your AI coding-agent toolkit: skills, agents, commands, MCP
servers and plugins, across Claude Code, Codex, Antigravity CLI (`agy`), OpenCode, Kimi Code,
Copilot CLI and Cursor.**

Installing skills and agents is easy, and they pile up fast: hundreds of skills, MCP servers
spread across `~/.claude.json`, `~/.mcp.json` and a dozen project folders, and separate
copies for each AI tool. agentdeck puts all of it in one deck.

<table>
<tr>
<td width="25%" valign="top"><b>🗂️ Catalog</b><br>Fuzzy search with filters (<code>kind:agent scope:global tag:azure</code>), tags, favorites, and a rendered preview.</td>
<td width="25%" valign="top"><b>🧹 Manage</b><br>Disable, enable, delete, tag and safely edit items, one at a time or in bulk.</td>
<td width="25%" valign="top"><b>🔁 Sync</b><br>Copy between scopes <i>and</i> between tools, then keep copies in step with diff, push, pull or detach.</td>
<td width="25%" valign="top"><b>🩺 Doctor</b><br>Finds broken MCP servers, weak descriptions, duplicates and unparseable files.</td>
</tr>
</table>

<p align="center"><img src="docs/assets/divider.svg" alt="" width="100%"></p>

## Contents

- [🧭 Principles](#-principles)
- [🚀 Install](#-install)
- [🪟 Four front-ends, one core](#-four-front-ends-one-core)
- [💻 CLI](#-cli)
- [🔁 Sync and cross-tool copies](#-sync-and-cross-tool-copies)
- [🧩 Embed it: `DeckWidget`](#-embed-it-deckwidget)
- [🧱 Architecture](#-architecture)
- [📍 Roadmap](#-roadmap)
- [🔧 Development](#-development)

<p align="center"><img src="docs/assets/divider.svg" alt="" width="100%"></p>

## 🧭 Principles

- **Files on disk stay the source of truth.** agentdeck keeps only a disposable index plus
  your tags and favorites.
- **Plan before write.** Disable, enable, delete, copy, move, sync and edit show you exactly
  what will change, and nothing touches disk until you confirm.
- **Reversible.** Disable moves the item aside, delete goes to agentdeck's trash (never
  `rm`), anything overwritten is backed up first, and `undo` reverses the last change.
- **One core, many front-ends.** CLI, TUI, web and Qt all build the same plans and run them
  through the same engine.

```mermaid
flowchart LR
    A[you pick items<br/>+ an action] --> P[plan<br/>move · copy · write · json_set]
    P --> C{confirm?}
    C -- no --> N([nothing changes])
    C -- yes --> X[apply<br/>backups first]
    X --> H[(history.jsonl)]
    H -- agentdeck undo --> R([reversed])
```

> [!NOTE]
> Tags and favorites only change agentdeck's own `state.json`. The web UI and TUI confirm
> them first. The CLI `tag`/`fav` commands and the Qt window currently apply them straight
> away (tracked as Task 14 in the fix plan).
> They can still be undone.

<p align="center"><img src="docs/assets/divider.svg" alt="" width="100%"></p>

## 🚀 Install

```sh
git clone https://github.com/DaRipper91/agentdeck && cd agentdeck
uv tool install .           # CLI + TUI
uv tool install '.[web]'    # plus the web UI (FastAPI, uvicorn, jinja2)
uv tool install '.[web,qt]' # plus the Qt desktop window (PySide6)
```

Then run `agentdeck` for the TUI, or `agentdeck --help` for everything else.

<p align="center"><img src="docs/assets/divider.svg" alt="" width="100%"></p>

## 🪟 Four front-ends, one core

| front-end | start it | good for |
|---|---|---|
| **CLI** | `agentdeck <command>` | scripting, `--json` output, quick one-offs |
| **TUI** (Textual) | `agentdeck` | keyboard-driven browsing and bulk work in a terminal |
| **Web UI** (FastAPI + htmx) | `agentdeck web` | a browser tab on `127.0.0.1:8765` |
| **Qt** (PySide6) | `agentdeck qt` | a desktop window, or a widget embedded in another app |

<details>
<summary><b>TUI keys</b></summary>

| Key | Action |
|---|---|
| `/` | Search (text plus filters like `kind:agent tag:azure`) |
| sidebar | Filter by kind, favorites, disabled, warnings, scope, or tag |
| `space` / `a` | Select one row / select all shown rows |
| `d` `e` `x` | Disable / enable / delete the selected rows (or the current row), after a confirm dialog |
| `c` / `m` | Copy / move to another scope (pick a project or type a path) |
| `s` | Sync a tracked copy. If the copy was edited, shows a diff with push / pull / detach |
| `t` / `f` | Tag (`daily -old` adds and removes) / toggle favorite |
| `o` | Open in `$VISUAL` / `$EDITOR` |
| `u` | Undo the last change |
| `D` / `H` | Doctor (Enter jumps to the item, `p` probes MCP servers) / change history |
| `r` | Rescan |
| `F7` | Cycle themes: dark → Deep Space → light (remembered) |
| `?` / `q` | Help / quit |
| `esc` | Clear the selection, then the search |

</details>

<details>
<summary><b>Web UI and its security model</b></summary>

`agentdeck web` serves on http://127.0.0.1:8765 and opens your browser (`--port`,
`--no-open`). It has the same catalog, search and filters, preview (with the diff for
tracked copies), bulk disable / enable / delete, tag, favorite, copy / move to a scope,
push / pull / detach, editing of regular file-backed items, undo, doctor and history. Every
change shows the plan first.

It is built to be safe on localhost:

- **Loopback only.** It listens on `127.0.0.1`, and requests with any other `Host` header
  are refused, which blocks DNS-rebinding attacks.
- **Per-run token.** Every POST (every change, and the MCP probe) needs a token generated
  when the server starts, which other websites can't read.
- **GETs are read-only.** Nothing a GET does can write a file or start an MCP server.
- **Cross-site requests are refused,** except top-level navigation.
- **Strict headers.** A strict Content-Security-Policy is set, htmx 2.0.4 is vendored (no
  CDN), and markdown from skill files is rendered with raw HTML turned off.

</details>

<details>
<summary><b>Qt window</b></summary>

`agentdeck qt` opens a desktop window with sidebar filters, search, multi-select, a
markdown preview and toolbar actions. Disable, enable, delete, copy and move go through a
confirm dialog that shows the plan. Double-click opens the file. See
[Embed it](#-embed-it-deckwidget) to put the same widget inside another app.

</details>

<p align="center"><img src="docs/assets/divider.svg" alt="" width="100%"></p>

## 💻 CLI

```sh
agentdeck ls                          # everything
agentdeck ls mcp                      # one kind: skill | agent | command | mcp | plugin
agentdeck search pdf access           # fuzzy search over names and descriptions
agentdeck search tag:azure enabled:yes kind:skill
agentdeck show rip-it-apart           # full details; MCP env and header values masked as <masked:hash>
                                      # (args stay visible on purpose: debugging paths and server flags
                                      #  needs them; equal secrets mask identically, so a rotated key
                                      #  still shows up as a change in `agentdeck diff`)
agentdeck disable -q tag:azure        # shows the plan, asks, then moves them aside
agentdeck enable azure-pricing
agentdeck delete old-skill            # goes to trash, not rm
agentdeck undo                        # reverse the last change
agentdeck doctor [--probe] [-v]       # broken MCP servers, missing descriptions, duplicates
agentdeck usage [--unused]            # how often Claude Code used each item (from its transcripts)
agentdeck prune                       # disable what hasn't been used recently (undoable; --delete trashes)
```

<details>
<summary><b>All commands</b></summary>

```sh
agentdeck copy my-skill --to ~/Projects/repohub   # copy to a project and track it
agentdeck copy codex:skill:global:niri-forge --to claude   # copy from Codex into Claude
agentdeck copy my-agent --to codex    # Claude agent → Codex .toml agent (converted)
agentdeck move old-agent --to global  # move (not tracked)
agentdeck status [-a]                 # tracked copies that drifted (-a: all)
agentdeck diff my-skill               # source vs copy
agentdeck sync                        # push source changes to every copy that needs it
agentdeck sync my-skill --pull        # the copy wins: write it back over the source
agentdeck sync my-skill --detach      # stop tracking, keep both
agentdeck track ORIGINAL COPY...      # link copies that already exist, without changing files
agentdeck history
agentdeck tag rip-it-apart -a audit   # your own tags; name-prefix tags are automatic
agentdeck tags
agentdeck fav rip-it-apart
agentdeck web [--port 8765]           # local web UI (needs the web extra)
agentdeck qt                          # desktop window (needs the qt extra)
```

Every command takes `--json` where it prints data.

</details>

<details>
<summary><b>Search filters</b></summary>

| filter | values |
|---|---|
| `kind:` | `skill` `agent` `command` `mcp` `plugin` |
| `scope:` | `global`, `synced`, `plugin`, `project`, or part of a path |
| `provider:` | `claude` `codex` `agy` `opencode` `kimi` `copilot` `cursor` `device` |
| `tag:` | any tag |
| `enabled:` / `warn:` / `fav:` | `yes` / `no` |
| `sync:` | `yes` `attention` `changed` `edited` `conflict` `orphaned` |
| `used:` | `yes` / `no` (Claude items, from transcripts, which Claude Code prunes after about 30 days) |

</details>

Items that belong to a plugin or come from claude.ai sync are read-only. To turn off a
plugin's skills, disable the plugin itself: `agentdeck disable name@marketplace`.

<p align="center"><img src="docs/assets/divider.svg" alt="" width="100%"></p>

## 🔁 Sync and cross-tool copies

Copy an item to a project, to global, or to **another AI tool**, and agentdeck tracks the
copy. When either side changes, it shows the diff and lets you push, pull or detach.

| state | meaning |
|---|---|
| `✓` | in sync |
| `↑` | source changed |
| `✎` | copy edited |
| `≠` | both changed |
| `∅` | source gone |
| `?` | copy gone |

`sync` never overwrites an edited copy (or an edited source, when pulling) without
`--force`, and anything it replaces is backed up first. Copies of plugin and
claude.ai-synced items are allowed and become normal, editable items. Moving them is not
allowed.

<details>
<summary><b>Codex</b> — <code>provider:codex</code></summary>

agentdeck lists Codex skills (`~/.codex/skills`), agents (`~/.codex/agents/*.toml`) and MCP
servers (`[mcp_servers.*]` in `~/.codex/config.toml`) next to Claude's.

- **Skills** are identical in both tools, so they're copied as-is.
- **Agents** are converted: a Claude `.md` body ↔ Codex `developer_instructions`, and names
  become snake_case in Codex. Each side keeps its own settings (Claude `tools`/`model`,
  Codex `model`/`model_reasoning_effort`) when synced.
- **MCP servers** are converted between JSON and TOML (`command`, `args`, `env`, `cwd`,
  `url`). `config.toml` is edited in place, so your comments and formatting are kept.
- **Commands and per-project folders** don't exist in Codex, so those are skipped with a
  reason.

</details>

<details>
<summary><b>Antigravity CLI (<code>agy</code>)</b> — <code>provider:agy</code></summary>

`agy` keeps its files under `~/.gemini`, but not in Gemini CLI's layout. agentdeck lists:

- **Skills** in `~/.gemini/config/skills/` and per-project `.agents/skills/`.
- **Agents** in `~/.gemini/agents/*.agent.md`, which use the same markdown and frontmatter as
  Claude. An agent with no frontmatter is flagged, because agy silently ignores it.
- **MCP servers** in `~/.gemini/config/mcp_config.json`, converting `serverUrl` ↔ `url`.
- **Plugins** in `~/.gemini/antigravity-cli/plugins/`, toggled through
  `~/.gemini/config/config.json`.

`--to agy` copies there, and `--to agy:~/Projects/x` puts a skill in that project's
`.agents/skills`. agy doesn't read Gemini CLI's own folders (`~/.gemini/skills`,
`settings.json`, `extensions/`), so agentdeck doesn't list them.

</details>

<p align="center"><img src="docs/assets/divider.svg" alt="" width="100%"></p>

## 🧩 Embed it: `DeckWidget`

The Qt front-end is a normal `QWidget`, so any PySide6 app can host the whole deck. This is
how the Aether workstation embeds agentdeck. agentdeck itself never imports its host, and it
works fully standalone.

```python
from agentdeck.qt import DeckWidget

deck = DeckWidget()
deck.openRequested.connect(editor.open_file)   # Enter / double-click → file path; the host decides how to open it
stack.addWidget(deck)
```

<p align="center"><img src="docs/assets/divider.svg" alt="" width="100%"></p>

## 🧱 Architecture

```mermaid
flowchart TB
    subgraph FE [front-ends]
        CLI[cli.py<br/>Typer] ~~~ TUI[tui/app.py<br/>Textual] ~~~ WEB[web/<br/>FastAPI + htmx] ~~~ QT[qt/widget.py<br/>PySide6]
    end
    FE --> DECK[deck.py<br/>load · search · build plans]
    FE --> SYNC[sync.py<br/>copy/move · tracked copies · diff]
    DECK --> PROV[providers/<br/>claude · codex · agy · opencode<br/>kimi · copilot · cursor]
    SYNC --> PROV
    DECK --> PLAN[plan.py<br/>apply · backups · undo]
    SYNC --> PLAN
    DECK --> HEALTH[health.py<br/>doctor · MCP probes]
```

<details>
<summary><b>Files, data and config</b></summary>

```
src/agentdeck/
  model.py       Item, Kind, paths, state.json
  providers/     one module per AI tool (claude, codex, agy, opencode, kimi, copilot, cursor, device; StashProvider in base.py)
  plan.py        plan → apply → undo engine (move / copy / write / json_set for JSON+TOML, backups)
  deck.py        load, search, resolve, build plans
  sync.py        copy/move between scopes, tracked-copy states, push/pull/detach, diff
  health.py      doctor checks and MCP probes
  usage.py       usage counts from Claude Code transcripts
  cli.py         Typer CLI
  tui/app.py     Textual app
  web/           FastAPI + htmx app, templates, vendored htmx 2.0.4
  qt/widget.py   PySide6 DeckWidget (standalone or embedded)
```

Data lives in `~/.local/share/agentdeck/`: `state.json` (disabled items, tags, favorites,
tracked copies), `history.jsonl` (undo), `disabled/`, `trash/` and `backups/`.

Project roots default to `~/Projects`. Change them in `~/.config/agentdeck/config.toml`:

```toml
project_roots = ["~/Projects", "~/work"]
```

Each AI tool is a **provider**: one file in `src/agentdeck/providers/` that implements
`scan / destination / plan_disable / plan_enable / plan_delete` (see `providers/base.py`).

</details>

<p align="center"><img src="docs/assets/divider.svg" alt="" width="100%"></p>

## 📍 Roadmap

- [x] **Core + CLI:** Claude provider, index and search, disable / enable / delete / undo, doctor
- [x] **TUI:** browse, search, preview, tags, bulk actions, Doctor screen
- [x] **Scope sync:** global ↔ project, sync states, conflict resolver
- [x] **Web UI:** FastAPI + htmx, loopback only, token authentication
- [x] **Qt desktop widget**, embeddable (`DeckWidget`, PySide6)
- [x] **Codex provider** with cross-tool format conversion
- [x] **Antigravity CLI (`agy`) provider**
- [x] **OpenCode & Kimi Code providers** (`opencode`, `kimi`)
- [x] **Copilot CLI & Cursor providers** (`copilot`, `cursor`) — Epic #15 closed for the two named tools
- [x] **Mobile Termux & Android Linux Terminal support** (`platform.py`, touch bar, breakpoints)
- [x] **Extended item kinds:** `chain` and `rules`
- [x] **Qt Friendly Foundation (Spec A):** Basic/Advanced toggle, selection basket, plain verbs (spec)
- [ ] **More providers:** Windsurf, Zed, … ([#21](../../issues/21))


<p align="center"><img src="docs/assets/divider.svg" alt="" width="100%"></p>

## 🔧 Development

```sh
uv sync
uv run pytest        # runs against a generated fake $HOME; never touches your real config
uv run ruff check src tests
```

> [!WARNING]
> agentdeck edits live config. When trying commands by hand, point `HOME`, `XDG_DATA_HOME`
> and `XDG_CONFIG_HOME` at temp dirs and pass absolute temp paths, never `~`.

**Stack:** Python 3.12+ · Textual · Typer · Rich · PyYAML · tomlkit · FastAPI + htmx and
PySide6 (optional) · pytest · ruff · hatchling

## License

MIT © 2026 DaRipper91
