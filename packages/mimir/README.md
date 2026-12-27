<div align="center">

<a href="https://github.com/DaRipper91/mimir">
  <img src="docs/assets/hero.svg" width="100%" alt="Mímir: review and safely edit the rules, memory, hooks, settings and skills your AI coding agents load">
</a>

<br/>

### Sovereign control plane and safety firewall for AI agent rules, memory, hooks, and configuration.

[![License: MIT](https://img.shields.io/badge/license-MIT-5fe3a1?style=flat-square&labelColor=0f141b)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-8fd3e8?style=flat-square&logo=python&logoColor=d6e2ea&labelColor=0f141b)](https://www.python.org/)
[![FastAPI Core](https://img.shields.io/badge/backend-FastAPI-5fe3a1?style=flat-square&logo=fastapi&logoColor=d6e2ea&labelColor=0f141b)](https://fastapi.tiangolo.com/)
[![Vanilla JS UI](https://img.shields.io/badge/UI-Vanilla%20JS-8fd3e8?style=flat-square&labelColor=0f141b)](#-the-control-deck)
[![Tests Passing](https://img.shields.io/badge/tests-52%2F52%20passing-5fe3a1?style=flat-square&logo=pytest&logoColor=d6e2ea&labelColor=0f141b)](#-verification--testing)
[![Target Runtimes](https://img.shields.io/badge/agents-Claude%20%C2%B7%20Codex%20%C2%B7%20agy%20%C2%B7%20opencode-e8b45f?style=flat-square&labelColor=0f141b)](#-supported-agent-runtimes)
[![Safety Invariant](https://img.shields.io/badge/safety-Zero--Unpreviewed--Writes-ef6b73?style=flat-square&labelColor=0f141b)](#-safety-model--invariants)
[![Integration](https://img.shields.io/badge/panel-Huginn%20Ready-8fd3e8?style=flat-square&labelColor=0f141b)](docs/HUGINN_INTEGRATION.md)
[![Installer](https://img.shields.io/badge/installer-Fedora%20Asahi%20%C2%B7%20CachyOS-5fe3a1?style=flat-square&labelColor=0f141b)](#-quickstart--installation)
[![Design System](https://img.shields.io/badge/design-tokens%20%C2%B7%20dark%20%2B%20light-c4b2f2?style=flat-square&labelColor=0f141b)](docs/DESIGN.md)
[![WCAG 2.2 AA](https://img.shields.io/badge/a11y-WCAG%202.2%20AA-5fe3a1?style=flat-square&labelColor=0f141b)](#-visual-language--accessibility)
[![Strict CSP](https://img.shields.io/badge/CSP-self%20only%20%C2%B7%20offline-8fd3e8?style=flat-square&labelColor=0f141b)](#-visual-language--accessibility)
[![No Build Step](https://img.shields.io/badge/build-none-e8b45f?style=flat-square&labelColor=0f141b)](mimir/static)
[![CI](https://github.com/DaRipper91/mimir/actions/workflows/tests.yml/badge.svg)](https://github.com/DaRipper91/mimir/actions/workflows/tests.yml)
[![Last commit](https://img.shields.io/github/last-commit/DaRipper91/mimir?style=flat-square&color=8fd3e8&labelColor=0f141b)](https://github.com/DaRipper91/mimir/commits/main)

<br/>

**[Why Mímir](#-why-mímir) · [See It Work](#-see-it-work) · [Control Deck](#-the-control-deck) · [Safety Model](#-safety-model--invariants) · [Visual Language](#-visual-language--accessibility) · [Quickstart](#-quickstart--installation) · [CLI](#-command-line-interface) · [Huginn Panel](#-huginn-panel-integration) · [Under the Hood](#-under-the-hood) · [Testing](#-verification--testing)**

<br/>

<img src="docs/assets/stats.svg" width="100%" alt="52 tests passing, 11 risk checks, 8 agent ecosystems, 2 runtime dependencies, 0 unpreviewed writes, 44px touch targets">

<br/>

<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/screenshot-light.png">
  <img src="docs/screenshot.png" width="960" alt="Mímir with Write on: amber frame, armed preview box with a unified diff, Apply enabled">
</picture>

<sub>Mímir running standalone on <code>http://127.0.0.1:8766</code>: running-agent detection, multi-agent symlink resolution, preview-before-write diff engine, and hold-to-quarantine. Dark and light themes; see <a href="docs/DESIGN.md">docs/DESIGN.md</a> for the design system.</sub>

</div>

<p align="center"><img src="docs/assets/divider-rune.svg" width="100%" alt=""></p>

## ❖ Why Mímir

Autonomous coding agents (**Claude Code**, **Codex**, **Antigravity / `agy`**, **opencode**, **Copilot CLI**, **Cursor**, **Kimi**, and **hcom**) write files, install plugins, record memories, configure hooks, and accumulate persistent instructions across your home directory.

Without a central control plane, this autonomy creates critical operational risks:
- **Invisible standing orders:** Stale or conflicting instructions scattered across `~/.claude/rules/`, `~/.codex/prompts/`, `~/.config/opencode/`, and workspace `AGENTS.md` files dictate agent behavior without your active awareness.
- **Uncontrolled auto-memory:** Agents write notes, habits, and assumptions into autonomous memory banks that persist across sessions and propagate hallucinations.
- **Hook proliferation:** Tools like `hcom` attach listeners across dozens of shell and tool lifecycle events, executing arbitrary scripts on every prompt or tool exit.
- **Elevated execution bypasses:** Forgotten permission approvals (like `sudo` in `~/.copilot/permissions-config.json`) leave root-level shell access pre-authorized.
- **Secret exposure:** Configuration files inadvertently capturing API tokens, `.env` fragments, or private keys.
- **Blind overwrites:** Agents editing customization files concurrently, clobbering manual developer configuration.

**Mímir** (named after the Norse guardian of wisdom and the memory well) solves this by placing a sovereign control plane and security firewall between you and your agent configurations. It scans, groups, audits, and exposes every rule, hook, memory store, skill, and setting behind a strict **preview-first, SHA-256 conflict-locked, zero-data-loss** interface.

### Without Mímir vs. with it

| | ✍️ Editing by hand | 🤖 Letting agents edit | ᛗ **Mímir** |
|---|:---:|:---:|:---:|
| See every rule, memory, hook and skill in one place | ❌ grep across `~` | ❌ | ✅ nine tabs |
| Spot risky settings (`sudo` pre-approvals, prompt bypass) | 🟡 if you know where | ❌ | ✅ 11 automatic checks |
| Diff before anything is written | 🟡 `git diff` if tracked | ❌ | ✅ always |
| Refuses to clobber a file an agent just changed | ❌ | ❌ | ✅ SHA-256 lock → `409` |
| Backup before every write | ❌ | ❌ | ✅ |
| Undo | 🟡 if tracked | ❌ | ✅ History tab |
| Deleting | `rm` | `rm` | 🔒 never · quarantine instead |
| Secrets | visible | visible | ⦸ masked, never opened |
| Works from your phone | ❌ | ❌ | ✅ 44px targets, one-handed |

<p align="center"><img src="docs/assets/divider-rune.svg" width="100%" alt=""></p>

## 🎬 See It Work

<div align="center">
  <img src="docs/assets/demo.gif" width="100%" alt="Demo: Look first flags, open master.md, switch Write on, edit, preview the diff, Apply, undo from History, switch theme, hold to quarantine">
</div>

| # | What you're watching | Why it matters |
|:--:|---|---|
| 1 | **Look first** flags: ✗ danger, ⚠ warn, ⓘ info | The scan found the risky stuff before you went looking |
| 2 | Open `~/.config/ai/master.md`, flip **Write** on | Amber frame + pen icon: the whole panel says "I can change things now" |
| 3 | Delete a hook-ping rule, add a new one, **Preview changes** | Unified diff with `+`/`−` markers; the box gets an amber light because Apply will really write |
| 4 | **Apply** → "Done. Backup saved." | Backup first, atomic replace, journaled |
| 5 | **History** → **Undo…** → Apply | Every change is one click from reversed |
| 6 | **Theme**: Auto → Dark → Light | Token-driven themes, remembered per browser |
| 7 | **Hold to quarantine** on `safety.md` | A red ring traces the button; letting go early cancels |

<details>
<summary><b>📸 Full-size screenshots (dark and light)</b></summary>
<br/>

| Dark | Light |
|:--:|:--:|
| <img src="docs/screenshot.png" width="480" alt="Mímir dark theme with Write on and an armed preview"> | <img src="docs/screenshot-light.png" width="480" alt="Mímir light theme with Write on and an armed preview"> |

</details>

<p align="center"><img src="docs/assets/divider-rune.svg" width="100%" alt=""></p>

## 🗂️ The Control Deck

Mímir organizes all discovered agent customizations into ten tabs (Look first, Rules, Memory, Hooks, Settings, Skills, Catalog, Commands, Quarantine, History), grouped below by purpose:

| View | Target Artifacts | Capabilities & Security Checks |
|---|---|---|
| **Look first** | High-risk & anomalous files across the system | Flags suspicious filenames (`malicious`, `inject`, `jailbreak`, `exfil`, `payload`, `backdoor`), risky Copilot pre-approvals (`sudo`, `rm`, `dd`, `mkfs`, `chmod`, `chown`, `curl`, `wget`), permission-prompt bypass settings, any program running on 5+ hooks (for example `hcom`), 10+ live opencode MCP servers, broken symlinks, duplicate installs, counts of agent-written memory files and standing-order lines, and a `master.md` that isn't under git. Click any flag to jump to the target file. |
| **Rules** | `master.md`, `CLAUDE.md`, `AGENTS.md`, `.cursorrules`, `GEMINI.md`, `OPENCODE.md`, `ROLE.md` | Maps every always-loaded rule file across all repos and scopes. Symlinks are grouped back to their canonical target: editing `master.md` updates the real file while keeping all 10+ consumer symlinks intact. Unified diff preview before applying. |
| **Memory** | Claude auto-memory, Codex memories, agy knowledge banks | Inspect what agents have recorded about your coding patterns, habits, and projects. Safely edit outdated entries or quarantine whole memory files. |
| **Hooks** | Lifecycle hooks, Codex `notify`, opencode plugins, `statusLine`, plugin hooks | Discovers every automatic command trigger. Pure functions toggle hooks **off and back on exactly** (round-trip tested). Codex `notify` is commented in place; JSON hook files keep their indent style but are re-serialised, which the diff shows. Files with comments (JSONC) are never re-serialised: toggle those as text. Plugin-provided hooks are locked as read-only. |
| **Settings** | `settings.json`, `hooks.json`, `opencode.json`/`opencode.jsonc`, `config.toml`, `permissions-config.json`, `.mcp.json` | Direct text editing with real-time JSON and TOML validation. Enforces parse checks before write; files with comments (JSONC) are edited as pure text without serializing away formatting. |
| **Skills / Commands** | Agent skills, slash commands, custom subagents, workflows | Discovers and deduplicates skills across `.claude/skills`, `.agents/skills`, `.config/opencode/skills`, and `.gemini/skills`. Validates `SKILL.md` frontmatter (`name`, `description`). Press and hold to move a whole skill directory into quarantine. |
| **Catalog** | Sovereign Skill Arsenal & Sets | Manages 2,000+ decoupled skills across 18 topic sets and the `rip-it-apart` family. View live status across Claude, Antigravity (`agy`), Codex, and Gemini; dry-run preview and apply atomic symlinks with conflict protection and journal logging. |
| **Quarantine / History** | Quarantined files, disabled hooks, and modification journal | Every edit is journaled in `~/huginn/mimir/journal.jsonl`. Restores moved files or reversed hook toggles with full fidelity. One-click Undo reverts past operations. |

<p align="center"><img src="docs/assets/divider-rune.svg" width="100%" alt=""></p>

## 🧭 Safety Model & Invariants

Mímir adheres to strict defensive invariants. It is designed to safely operate even in environments where active agents are executing:

<img src="docs/assets/pipeline.svg" width="100%" alt="Write pipeline: scan, preview diff, write on, SHA check, backup and atomic write, journal with undo; a changed file stops at a 409 conflict">

> [!IMPORTANT]
> Read-only is the default on every page load. Nothing changes until you **preview** a change, turn **Write** on, and press **Apply**.

<details>
<summary><b>🧩 The same road as a flowchart</b></summary>

```mermaid
flowchart TD
    A[Select Rule / Hook / Setting] --> B[Generate Diff Preview & Compute SHA-256]
    B --> C{Write Mode Enabled?}
    C -- No --> D[Action Blocked / Dry-Run Only]
    C -- Yes --> E[Submit Payload with Preview SHA-256 + Header]
    E --> I[Validate JSON / TOML Syntax]
    I --> F{File Modified on Disk?}
    F -- Yes: SHA Mismatch --> G[409 Conflict: Agent Edited in Background]
    F -- No: SHA Matches --> H[Create Backup in ~/huginn/mimir/backups/]
    H --> J[Atomic File Replace via os.replace]
    J --> K[Record Transaction in journal.jsonl]
    K --> L[Trigger Background Inventory Rescan]
```

</details>

<details>
<summary><b>🔁 Write mode as a state machine</b></summary>

```mermaid
stateDiagram-v2
    direction LR
    [*] --> ReadOnly: page load
    ReadOnly --> ReadOnly: Preview (dry run)
    ReadOnly --> Write: toggle Write on
    Write --> Armed: Preview with no errors
    Armed --> Write: Cancel
    Armed --> Applied: Apply (SHA matches)
    Armed --> Conflict: Apply (file changed)
    Conflict --> Write: Reload and preview again
    Applied --> Write: backup + journal entry
    Write --> ReadOnly: toggle Write off
    Applied --> Undone: History → Undo… → Apply
    Undone --> Write
```

</details>

<details>
<summary><b>⚔️ What happens when an agent edits the file while you review</b></summary>

```mermaid
sequenceDiagram
    autonumber
    actor You
    participant UI as Mímir panel
    participant API as /api/mimir
    participant FS as ~/.config/ai/master.md
    participant Agent as claude (running)
    You->>UI: edit + Preview changes
    UI->>API: POST save {dry_run: true}
    API->>FS: read + SHA-256
    API-->>UI: diff + base_sha
    Agent->>FS: writes its own change
    You->>UI: Apply (Write on)
    UI->>API: POST save {dry_run: false, base_sha} + X-Mimir-Write: 1
    API->>FS: re-hash
    API-->>UI: 409 Conflict (SHA mismatch)
    UI-->>You: ✗ toast: "The file changed since you previewed it (an agent may have edited it). Reload and try again."
    Note over FS,Agent: The agent's change survives. Nothing was overwritten.
```

</details>

### Safety Guarantees

- **Read-Only Baseline:** Mímir boots in read-only mode. Mutation endpoints require both explicit payload declaration (`"dry_run": false`) and an elevated HTTP header (`X-Mimir-Write: 1`). Plain GET or dry POST requests can never modify disk state.
- **SHA-256 Conflict Gating:** Saving a file requires passing the SHA-256 hash returned during the diff preview. If an autonomous agent modifies the file while you are reviewing the diff, Mímir halts with a `409 Conflict` rather than clobbering the agent's work.
- **Backup Before Every Write:** Before any file is modified, an exact copy is written to `~/huginn/mimir/backups/<YYYYMMDD-HHMMSS>-<item-id>-<4hex>/` preserving original POSIX file mode permissions.
- **Atomic Quarantine (Never `rm`):** "Removing" a rule, link, or skill folder moves the artifact to `~/huginn/quarantine/<timestamp>-<id>/` alongside a serialized `manifest.json`. Turned-off hooks are stored in the manifest, enabling flawless restoration.
- **Strict Secret Shield:** Credentials, tokens, private keys, and files matching `agent_audit.py` patterns (`.credentials.json`, `auth.json`, `.env`, `id_rsa`, `.pem`) are strictly excluded from edit endpoints and listed by name only. Strings resembling API tokens or secrets are masked (`[MASKED]`) and locked to read-only.
- **Untrusted File Sandboxing:** Files containing high-risk keywords (e.g. `malicious`, `exfil`, `jailbreak`) open exclusively in *inspect-only* mode. Content is strictly rendered as raw text—never HTML—to eliminate DOM injection vectors.
- **Symlink Preservation:** Edits applied through a symlink resolve directly to the canonical target (`real_path`). Symlinks remain intact and functional for all consuming agents.

<p align="center"><img src="docs/assets/divider-rune.svg" width="100%" alt=""></p>

## 🎨 Visual Language & Accessibility

The panel is built on a small design system: `--mm-*` tokens in [`mimir-tokens.css`](mimir/static/mimir-tokens.css), components in [`mimir.css`](mimir/static/mimir.css), full guide in **[docs/DESIGN.md](docs/DESIGN.md)**. Norse, dark, low-glare, and strict about legibility.

<img src="docs/assets/palette.svg" width="100%" alt="Colour tokens in dark and light themes with contrast ratios, all at least 4.5 to 1">

| State | Colour | Icon | You'll see it on |
|---|:--:|:--:|---|
| Safe / read-only | ![](https://img.shields.io/badge/-%20-5fe3a1?style=flat-square) aurora | 🔒 ✓ | Read-only pill, Apply, hook **on**, success toast |
| About to change something | ![](https://img.shields.io/badge/-%20-e8b45f?style=flat-square) amber | ✎ ⚠ | **WRITE** toggle, amber panel frame, armed preview box, unsaved, running agents |
| Danger / conflict | ![](https://img.shields.io/badge/-%20-f2848b?style=flat-square) red | ✗ | Inspect-only files, 409 conflicts, quarantine, error toast |
| Focus / selection / info | ![](https://img.shields.io/badge/-%20-8fd3e8?style=flat-square) ice | ⓘ | Focus ring, selected row, active tab, diff hunks |
| Secret | ![](https://img.shields.io/badge/-%20-c4b2f2?style=flat-square) violet | ⦸ | Masked values, skipped secret files |

| Accessibility | How |
|---|---|
| **Never colour alone** | Every state also has a word or glyph; diff lines keep `+`/`−`, removed lines are struck through |
| **Contrast** | All text ≥ 4.5:1 on every surface in both themes; control borders ≥ 3:1 |
| **Focus** | One 2px focus-visible ring on every control |
| **Keyboard** | Everything is a real `<button>`: Tab, Enter, Space. Hold Enter/Space to quarantine |
| **Screen readers** | Toasts are `role="status"`, tabs use `aria-pressed`, decorative icons have empty alt text |
| **Touch** | 44px targets under a coarse pointer; tabs scroll in one row on phones |
| **Motion** | One slow pilot light and a few fades, all off under `prefers-reduced-motion` |
| **Offline + strict CSP** | `default-src 'self'`; no webfonts, CDNs, inline styles or scripts |

> [!TIP]
> **Theme:** Auto follows your OS (dark by default). The top-bar **Theme** button cycles Auto → Dark → Light; Huginn can drive it with `theme: () => …`.

<p align="center"><img src="docs/assets/divider-rune.svg" width="100%" alt=""></p>

## 🤖 Supported Agent Runtimes

Mímir monitors processes and indexes configuration layouts across the following ecosystems:

| Agent / Runtime | Monitored Customization Paths | Process Detection |
|---|---|---|
| **Claude Code** | `~/.claude/` (rules, memory, settings.json, commands, skills, output-styles) | `claude` |
| **OpenCode** | `~/.config/opencode/` (`opencode.json`/`opencode.jsonc`, plugins, skills, agents, commands) | `opencode` |
| **Antigravity (`agy`) / Gemini** | `~/.gemini/` (skills, agents, commands, workflows, rules, memory) | `agy`, `gemini` |
| **Codex** | `~/.codex/` (`config.toml`, hooks, notify, prompts, skills, memory) | `codex` |
| **GitHub Copilot CLI** | `~/.copilot/` (`permissions-config.json`, skills, agents, instructions) | `copilot` |
| **Cursor & Windsurf** | `.cursorrules`, `.windsurfrules`, `.clinerules` across all project workspaces | `cursor-agent` |
| **hcom** | `~/.hcom/` (global and multi-event agent lifecycle hooks) | `hcom` |
| **Cross-Agent Standards** | `~/.config/ai/master.md`, `AGENTS.md`, `CLAUDE.md`, `.agents/skills/` | Continuous |

<p align="center"><img src="docs/assets/divider-rune.svg" width="100%" alt=""></p>

## 🚀 Quickstart & Installation

Mímir's installer supports **Fedora Linux Asahi Remix** (`aarch64` on Apple Silicon) and **CachyOS / Arch Linux** (x86_64). The test suite runs against a simulated home directory, so run `mimir scan` on your real machine and read the diffs before applying anything.

### 0. Install a package (recommended)

Download the latest package from **[Releases](https://github.com/DaRipper91/mimir/releases/latest)** and install it with your system's package manager. It pulls in `fastapi` and `uvicorn` from your distro, so there is no virtualenv.

| System | Command |
|---|---|
| **Fedora Asahi Remix** (aarch64), any Fedora 42+ | `sudo dnf install ./mimir-agents-*.noarch.rpm` |
| **CachyOS / Arch Linux** | `sudo pacman -U ./mimir-agents-*-any.pkg.tar.zst` |

Then open **Mímir** from your app drawer (it's under Development). The launcher starts the local server if it isn't running and opens the panel in your browser, already logged in through a one-time link that works once and expires after 60 seconds. The long-lived token never goes on a command line. Optional, to keep the server running in the background: `systemctl --user enable --now mimir.service`.

Every push to `main` that bumps the version in `mimir/__init__.py` builds both packages, installs each into a clean Arch, Fedora x86_64 and Fedora aarch64 container, smoke-tests them as a normal user, and publishes the release ([`.github/workflows/packages.yml`](.github/workflows/packages.yml)).

### 1. Installation from source

Run `install.sh`. It checks for Python 3.11+ (and prints the matching `dnf`/`pacman` hint if it is missing), creates an isolated virtual environment, installs the dependencies (`fastapi`, `uvicorn`), writes `~/.local/bin/mimir`, runs a read-only scan, and registers a `systemd` user service:

```fish
# Dry-run inspection (inspect every step without changing disk state)
./install.sh --dry-run

# Standard installation with systemd user service
./install.sh

# Or install standalone binary without systemd service
./install.sh --no-service
```

> [!TIP]
> If `mimir` is not immediately found on your path in fish shell, add it via:
> ```fish
> fish_add_path ~/.local/bin
> ```

### 2. Immediate Read-Only Scan

Perform a terminal reconnaissance scan or export a full audit report against your live environment:

<img src="docs/assets/terminal.svg" width="100%" alt="mimir scan on the test home: two danger flags, five warnings, three info flags, claude running">


```fish
# Instant one-screen summary in your terminal
mimir scan

# Generate complete audit report (byte-compatible with agent_audit.py)
mimir report --out ~/agent-audit-(hostname).md
```

### 3. Launching the Control Deck

Retrieve your authenticated session token and launch the web UI:

```fish
mimir token
```

Open the printed URL (`http://127.0.0.1:8766/?t=<token>`) in your browser. The token sets an HTTP-only strict session cookie for subsequent loads.

<p align="center"><img src="docs/assets/divider-rune.svg" width="100%" alt=""></p>

## 🧾 Command-Line Interface

The `mimir` executable wraps the core engine (`python -m mimir`) with zero overhead:

```text
Standalone Mímir server & Sovereign Agent Firewall:

  python -m mimir                 serve on http://127.0.0.1:8766 (token required)
  python -m mimir token           print the login URL
  python -m mimir open            start the server if needed and open the panel, logged in
  python -m mimir stop            stop the user service and any server `open` started
  python -m mimir report [--out]  write agent_audit.py's markdown report and exit
  python -m mimir scan            print a one-screen summary and exit (read-only)
  python -m mimir catalog status  show catalog vault status, targets, and sets
  python -m mimir catalog list    list all 18 topic skill sets in catalog
  python -m mimir catalog enable  <topic> [--targets ...] [--write]
  python -m mimir catalog disable <topic> [--targets ...] [--write]
  python -m mimir catalog sync-rip [--targets ...] [--write]

Listens on 127.0.0.1 only. To reach it from another device, use `tailscale serve`
and add that hostname with --allow-host.
```

### Environment Variables

| Variable | Default | Purpose |
|---|---|---|
| `MIMIR_PORT` | `8766` | Listening port for standalone HTTP server |
| `MIMIR_TOKEN` | (auto-generated in `~/.config/mimir/token`) | Bearer token for API / UI authorization |
| `MIMIR_HOME` | `~` | Override target home directory for scans & testing |
| `MIMIR_ALLOW_HOSTS` | (empty) | Comma-separated list of Host headers to accept (e.g. Tailscale hostname) |
| `MIMIR_SKILLS_VAULT` | `~/Projects/AI_Agentic` | Path to decoupled skill catalog vault directory |
| `MIMIR_TOKEN` | *Auto-generated* | Use this token instead of the stored one (never written to disk). Without it, a random token is created once in `~/.config/mimir/token` (mode 0600) |
| `XDG_CONFIG_HOME` | `~/.config` | Base folder for the token file (`$XDG_CONFIG_HOME/mimir/token`) |
| `MIMIR_HOME` | `Path.home()` | Override home directory root (enables isolated sandbox testing) |
| `MIMIR_ALLOW_HOSTS`| `""` | Comma-delimited list of extra allowed Host headers (e.g. Tailscale domain) |

### Remote Access via Tailscale

Mímir binds strictly to `127.0.0.1` by default. To securely administer your workstation's agent configurations from a secondary device (such as a phone or laptop over Tailscale):

```fish
# Serve port 8766 over Tailscale
tailscale serve --bg 8766

# Authorize your Tailnet machine name in systemd
systemctl --user edit mimir.service
```

Add your machine's tailnet domain:
```ini
[Service]
Environment=MIMIR_ALLOW_HOSTS=asahi.your-tailnet.ts.net
```

Restart the service and open from your client:
```fish
systemctl --user restart mimir.service
```

<p align="center"><img src="docs/assets/divider-rune.svg" width="100%" alt=""></p>

## 🦅 Huginn Panel Integration

Mímir is designed to function either as an independent daemon or embedded directly into **Huginn** as a native management panel.

### 1. Mount the API Router

In your FastAPI application factory, mount Mímir's router using Huginn's authentication dependency:

```python
from mimir.api import Engine, make_router

mimir_engine = Engine()
app.include_router(
    make_router(mimir_engine, auth=huginn_auth_dependency)
)
```

### 2. Mount the Frontend Component

Serve `mimir-tokens.css`, `mimir.css` and `mimir.js` from your static assets, link `mimir-tokens.css` before `mimir.css` (the tokens hold every colour, font and radius), load `mimir.js` with a plain `<script src="/static/mimir/mimir.js"></script>` tag (it defines a global `window.Mimir`; it is not an ES module), and mount the UI into your view container:

```javascript
const panel = Mimir.mount(document.getElementById("mimir-viewport"), {
  base: "/api/mimir",
  headers: () => ({ "Authorization": `Bearer ${huginnSession.token}` }),
  writeMode: () => huginnState.writeMode,  // Synchronized to Huginn's global Read-only / Write toggle
  theme: () => huginnState.theme           // optional: "auto" | "dark" | "light"; omit to show Mímir's own Theme button
});

// React to global elevation toggles (use whatever event bus Huginn has):
huginnEvents.on("writeModeChanged", () => panel.refreshWriteMode());
huginnEvents.on("themeChanged", () => panel.refreshTheme());
```

### 3. Theme Alignment

Every colour, font and radius is a `--mm-*` custom property from `mimir-tokens.css` (dark by default, light on a light OS or with `data-theme="light"` on the panel or any ancestor). Align Mímir to Huginn's Niflheim obsidian palette by overriding tokens on the panel:

```css
#mimir-viewport .mm {
  --mm-bg: var(--bg-obsidian);
  --mm-surface-1: var(--panel-base);
  --mm-accent: var(--accent-glacier);
  --mm-safe: var(--accent-aurora);
}
```

The older short names (`--mm-panel`, `--mm-ice`, `--mm-aurora`) still work as aliases.

<p align="center"><img src="docs/assets/divider-rune.svg" width="100%" alt=""></p>

## 🔬 Under the Hood

About 3,200 lines, no build step, two runtime dependencies.

```mermaid
pie showData title Lines of code by area
    "scan.py (inventory + 11 checks)" : 444
    "mimir.js (panel, vanilla)" : 506
    "edits.py (the only writer)" : 381
    "agent_audit.py (pinned, untouched)" : 383
    "hooks.py (exact on/off)" : 347
    "CSS (tokens + components)" : 409
    "api.py + __main__.py" : 284
    "tests + fake home" : 339
```

```mermaid
flowchart LR
    subgraph Browser["🖥 Browser (strict CSP)"]
      JS["mimir.js<br/>vanilla, no build"] --- CSS["mimir-tokens.css<br/>+ mimir.css"]
    end
    subgraph Server["🐍 FastAPI on 127.0.0.1"]
      API["api.py<br/>router + auth"] --> SCAN["scan.py<br/>read-only inventory"]
      API --> EDITS["edits.py<br/>diff · SHA lock · backup · journal"]
      SCAN --> HOOKS["hooks.py<br/>JSON / JSONC / TOML / plugins"]
      EDITS --> HOOKS
      SCAN --> AUDIT["agent_audit.py<br/>pinned by SHA-256"]
      EDITS --> AUDIT
    end
    subgraph Disk["💾 Your home"]
      CFG[".claude · .codex · .gemini<br/>.config/opencode · .copilot · .hcom"]
      HG["huginn/mimir · huginn/quarantine"]
    end
    JS -- "GET /scan · POST dry_run" --> API
    JS -- "POST + X-Mimir-Write: 1" --> API
    SCAN -. reads .-> CFG
    EDITS == "atomic writes" ==> CFG
    EDITS == "backups · journal · quarantine" ==> HG
```

<details>
<summary><b>🧱 Design-system changelog</b></summary>
<br/>

| PR | What landed |
|---|---|
| [#3](https://github.com/DaRipper91/mimir/pull/3) | `--mm-*` tokens, dark + light themes, the **Theme** setting |
| [#4](https://github.com/DaRipper91/mimir/pull/4) | Components on tokens: Write-mode frame, armed preview box, focus rings, 44px targets, icons on every state |
| [#5](https://github.com/DaRipper91/mimir/pull/5) | Look-first flags reachable by keyboard |
| [#6](https://github.com/DaRipper91/mimir/pull/6) · [#7](https://github.com/DaRipper91/mimir/pull/7) | Hold to quarantine, then focus-loss, key-repeat and screen-reader fixes |
| [#8](https://github.com/DaRipper91/mimir/pull/8) | `docs/DESIGN.md` and new screenshots |
| [#9](https://github.com/DaRipper91/mimir/pull/9) | This README, its animated assets, and control borders raised to 3:1 |
| [#10](https://github.com/DaRipper91/mimir/pull/10) | Non-UTF-8 safety, fsync'd atomic writes, keyboard focus kept in the top bar, CI |
| [#11](https://github.com/DaRipper91/mimir/pull/11) | Docs match the code; undo preview shows byte-level repairs |
| [#12](https://github.com/DaRipper91/mimir/pull/12) | [v0.2.0](https://github.com/DaRipper91/mimir/releases/tag/v0.2.0): native packages for Fedora Asahi and CachyOS, app-drawer launcher with one-time login, automatic GitHub Releases |
| [v0.2.1](https://github.com/DaRipper91/mimir/releases/tag/v0.2.1) | App icon SVG fixed (it wasn't well-formed XML, so GNOME's librsvg couldn't draw it) |
| next | v0.2.2: review fixes: quarantine guard, masked previews, wider secret patterns, safer launcher, malformed-config tolerance |

</details>

<p align="center"><img src="docs/assets/divider-rune.svg" width="100%" alt=""></p>

## 💾 Filesystem Layout & Impact

Mímir isolates all operational data under strict XDG and Huginn namespaces:

```text
~/.config/mimir/
└── token                                     # 0600 secure authentication token

~/huginn/mimir/
├── backups/                                  # Pre-write snapshots preserving POSIX modes
│   └── 20261106-152800-<item-id>-a1b2/
│       └── .config/ai/master.md
└── journal.jsonl                             # Append-only audit log of every applied change

~/huginn/quarantine/
├── manifest.json                             # Metadata mapping quarantined files and disabled hooks
└── 20261106-153000-e5f6g7h8i9/               # Quarantined artifacts, stored under their home-relative path
    └── .gemini/malicious-intent.agent.md
```

<p align="center"><img src="docs/assets/divider-rune.svg" width="100%" alt=""></p>

## 🧪 Verification & Testing

Mímir features a test suite that runs against a virtual home fixture ([`tests/fakehome.py`](tests/fakehome.py)). The fixture simulates full multi-agent environments (including `master.md` symlink trees, `hcom` hooks, ponytail plugins, Copilot permissions, and secret tokens) without touching live user files:

```fish
# Install development dependencies
pip install -r requirements-dev.txt

# Run pytest across the complete test matrix
pytest -v
```

<details>
<summary><b>✅ Test coverage highlights (52 tests, run by CI on Python 3.11–3.13)</b></summary>
<br/>


- `test_scan_groups_symlinks_and_flags`: Confirms symlink deduplication, secret masking, and anomaly detection.
- `test_save_previews_backs_up_and_writes_through_symlink`: Validates unified diff calculation, atomic backup creation, and write-through preservation of symlinks.
- `test_conflict_when_file_changed_after_preview`: Verifies `409 Conflict` aborts when an agent modifies a target file post-preview.
- `test_invalid_json_and_toml_rejected`: Enforces syntax validation on modified JSON/TOML settings.
- `test_json_hook_off_on_roundtrip_is_exact`: Verifies exact reversible hook disabling and enabling without format degradation.
- `test_quarantine_skill_moves_folder_and_undo_restores`: Ensures atomic skill directory isolation and restoration.
- `test_non_utf8_file_is_read_only_and_never_rewritten` / `test_undo_restores_exact_bytes`: Bytes Mímir can't round-trip are never written; undo is byte-exact.
- `test_undo_preview_shows_byte_repairs`: Undo's preview shows bytes that aren't UTF-8 as `\xNN`, so a byte-level repair is never hidden.
- `test_failed_write_leaves_no_temp_file`: A failed atomic write leaves the original intact and no temp file behind.
- `test_http_restore_and_undo_need_write_header`: Through the API, applying a restore or undo without `X-Mimir-Write: 1` is rejected with 403; previews (`dry_run` omitted or true) still work.
- `test_audit_script_untouched`: Cryptographically verifies the embedded `agent_audit.py` SHA-256 hash.

</details>

<p align="center"><img src="docs/assets/divider-rune.svg" width="100%" alt=""></p>

## 📄 License

Distributed under the **MIT License**. See [LICENSE](LICENSE) for details.
Part of the sovereign developer ecosystem alongside **[PolyGet](https://github.com/DaRipper91/PolyGet)** and **agentdeck**.

<br/>

<div align="center">
  <img src="docs/assets/divider-rune.svg" width="60%" alt=""><br/>
  <sub><b>ᛗ</b> · <i>Odin gave an eye to drink from Mímir's well. You only have to press Preview.</i></sub>
</div>
