# Changelog

## Unreleased

- New: a Debian/Ubuntu package (`packaging/debian/`), built and tested in both distros by CI alongside the existing Fedora and Arch packages.
- New: an **MCP** view (Alt+8) listing every MCP server across your AI tools, with **Probe** and a plan-first **Turn off** / **Turn on**. Needs agentdeck.
- New: `aether serve` shows the dashboard in a browser at `/`, so a phone needs no app.

- New: `aether serve`, the dashboard's data as read-only JSON for the planned Android app: token, host check, GET only, rate limit, no absolute paths. See `docs/SERVE.md`. Skill sets now carry a per-place `summary`.

- New: `aether-termux`, the dashboard as an Android screen through Termux:GUI (read only: pull down to refresh, reloads every minute). Tried on a Pixel 10 Pro: all seven cards render. See `docs/TERMUX.md`. A native Android app is planned in `docs/ANDROID-APP-PLAN.md`.

- New: `aether dashboard`, the dashboard as read-only text for Termux and any terminal, with no Qt needed. See `docs/TERMUX.md`.

- New: an opening animation (the rail slides in, windows spring up, the bar rises) and a lift on the rail's pills. The **Ambient animations** setting turns both off.

- Testing and packaging: CI runs the test suite on Fedora's own Python and PySide6 (`packaging/fedora/test.sh`). The Arch package builds, installs and starts (`packaging/arch/build.sh`, also run by CI), and lists the programs it can use.

- Packaging: the Fedora package now builds, installs and starts (`packaging/fedora/build.sh`, also run by CI). It recommends `git-core` and `ripgrep`.

- New: names on the Dashboard are links. A repository opens in the Map, a device in the Deck's device list, a skill set in its list, and flags and tasks open Mímir or the Room.

- New: two Dashboard panels, both read-only. **Skill sets** shows how much of each rip-it-apart set every tool and device has, and which copies differ. **Activity** lists recent Aether moves, repository commits and Mímir journal entries.

- New: **Find in files** (command palette; uses `rg`); **Checkpoints** (archive tags and bundles, and whether each is on a remote; `aether checkpoints`); and two watches, both off until set in Settings: an **inbox folder** whose new files are offered a home, and **stray agent files** left in your home folder, Desktop or Downloads. Completes Phase 6 of the Map plan.

- New: a **Layout rules** overlay on the Map and `aether layout` (repositories under `~/Projects`, worktrees beside their repository, your own name rules); **Snapshot** and compare before and after reorganising (`aether snapshot`); and a **Repos** board on the Dashboard with branch, uncommitted, ahead and behind, plus CI state when you press **Check CI**. First part of Phase 6 of the Map plan.

- New: **Copy to phone…** on the Map and `aether cp --phone`, through KDE Connect. Shown as a plan first, never replaces a file on the phone, reads every copy back, keeps the original unless you tick it, and can be cancelled. Not yet tried on a real phone (docs/PHONE-COPY-PLAN.md).

- Fixed: how a change went (including why it stopped) was overwritten by the Map's rescan.

- Fixed: the terminal no longer reports its thread finished while it is still running, and a closed file tree takes its model and background thread with it. Related to an intermittent crash in CI whose cause is not proven.

- New: short, one-off Map animations (boxes glide, a folder zooms open, changed items pulse), with their own **Action animations** setting.

- Fixed: dropping a file from a file manager onto the Map was cancelled while the pointer moved over it; the Map now accepts the drag, shows the folder it would drop into, and offers to move it there or into a folder inside it (through a plan), or to suggest a place.

- Fixed, from hand-testing the Map's moves: small folders are listed as named, scrolling rows instead of boxes too small to label; shell history and programs' own data are no longer offered for pointer updates; the reason **Apply** is off is shown beside it; pressing OK in Settings without a change no longer restyles the whole app. New: a drag shows what is held and where it would go (Esc lets go), protected files and folders carry a padlock, `T` trashes on keyboards with no forward Delete, and the folder picker lists mounted drives.

- New: **Protect** a folder so moves ask first; **Organise** a repo's duplicate instruction files into links to `AGENTS.md`; **Move it here** on the file sorter's suggestions; trash a leftover of a removed tool from the Map or `aether leftovers --trash`; and **Clean up Trash** (`aether trash --empty`), which deletes old items only after showing them, with opt-in automatic emptying of what Aether trashed.

- New: move, rename, new folder, **Trash** and **Undo**, from the Map (R, M, N, T, Ctrl+Z, or drag onto a folder) and from `aether mv`, `aether trash`, `aether undo` and `aether moves recover`. Everything is shown as a plan first. Never overwrites or deletes; risky paths (hidden folders, other drives, another user's files, standard folders) need a ticked approval; keys, the Trash, Aether's own files and anything in use stay refused. Files and links that name an old path are listed and updated only if chosen. A journal survives a crash (docs/PHASE5-SPEC.md).

- New: the **Map** tab (Alt+7): a folder as a treemap with breadcrumb zoom, an inspector with preview (never for secret files) and a terminal that follows the selection only while it is idle. **Where used** lists what points at the selection; **Associated folders** lists the folders tied to the open one. Overlays for git changes and age, and palette entries to open a folder or show where something is used. A **Diagram** of what points at the selection, with a depth control. A **Chain** view of how the master instruction files are built and read, flagging drift. Drop a file on the Map for ranked suggestions of where it belongs. An **Agent files** list shows which agents use each file, and on request what recorded sessions really read. **Paths** draws the folders and files each agent goes through, predicted or observed. **Review** walks through one document, shows where its text also lives and who points at it. Overlays for identical files and reference loops, and a ranked list beside the diagram. Phase 4 of the Map plan.

- New: `aether review` (document walk-through), `aether explain` (config fields, from the tools' documentation) and `aether sort --where` (ranked folders with reasons).

- New: `aether routes`, the route data for the agent path map (predicted and observed, with shared files).

- New: `aether hook show|install|remove|log`, an opt-in Claude Code `InstructionsLoaded` hook that logs which instruction files load and why.

- Fixed: the Claude Code rule now reads `.claude/AGENTS.md` in a folder that has no `AGENTS.md`; without it the resolver missed a second load of a shared file.

- OpenCode's `instructions` entries are tested on 2.6.4 (relative, glob and absolute paths) and are now also read from `.opencode/opencode.json`; `aether verify` no longer labels other harnesses "Claude Code".

- New: loading rules for Antigravity (`agy`), checked against the rule list agy 1.5.32 saves with each conversation, and `aether verify antigravity`.

- Fixed: `aether verify codex` reported "predicted but not loaded" for sessions that had only the global file, because Codex then writes the header without ` for <folder>`.
- A session that cannot be compared with today's files is now `not comparable` rather than `match`.
- OpenCode's `CLAUDE.md` fallback (read when `AGENTS.md` is missing) is marked tested: a 2.6.4 session in the home folder recorded it.

- `aether verify codex` and `aether verify opencode`: session readers for the other two harnesses. Codex records one combined text block, so each predicted file is found in it by content (copies counted, order and leftover bytes checked); OpenCode v2 records a JSON list of paths in its database (only the three instruction tables are read, read-only, never the credential tables). A difference caused by an instruction file that was moved to the Trash after the session is reported as that, not as a gap. The Config tab's verify button now works for all three.
- Fixes are now measured by running the prediction again with the link hidden (`resolve(..., hidden=...)`), not by subtracting it: on the development machine OpenCode falls back to `~/CLAUDE.md` when `~/AGENTS.md` is gone, so removing one link does not end its repeat. The Config tab also stopped counting a project as "losing its instructions" when only the repeated home link or auto-memory file would go (13 reported, 2 real).

- **Config tab** (Alt+6, rune ᚲ): pick a harness and a folder to see the instruction files a session there would load, in order, each marked tested, doc or unverified; a problems list for every harness (a file loaded more than once, a broken link) with fixes that are shown in full, measured over your project folders, confirmed first and undoable (a link goes to the Trash, a settings file is copied first). A button checks the prediction against real Claude Code sessions. New Qt-free engine `aether/agentcfg/doctor.py`.
- **Terms** (`F2`, also in the command palette): what a harness, session, model, agent and subagent are, plus instruction file, master file, link, loading order and rule status. One table in `aether/terms.py`, mirrored in the README and checked by a test.
- Tour: four new steps (Config, Problems and fixes, Check against my sessions, Terms); `Alt+1 … Alt+6`.

- `aether verify claude-code`: compares the resolver with what real Claude Code sessions recorded as loaded (38 sessions on the development machine: 34 match, 1 differs in order, 3 are test runs started with command-line settings that the record does not keep). Claude Code's "Project instructions" setting (`pluginConfigs` / `instructionFiles`, found with `--settings` runs on 2.1.352) is now read, and a `CLAUDE.md` that is the same real file as one already loaded is shown as dropped.
- `aether resolve TOOL`: the loading-order resolver (Map plan, phase 2, first part) with rules as data in `aether/agentcfg/rules/*.toml` for Claude Code, Codex, Gemini CLI and OpenCode, each step marked tested, doc or unverified. Claude Code's import depth (4 hops) and its `AGENTS.md` fallback were run on the installed tool; the design doc's rule rows were corrected against the current documentation.

## 0.4.0

The Map plan's first phase (read-only command-line tools), the guided tour and command palette, and the docs brought in line with the code (PRs #14 to #22).

**Command-line tools (phase 1 of the Map plan, no UI)**
- `aether refs`: reference index (SQLite) of paths, symlinks, editable installs and Python imports; credential-shaped files are path-only; transcripts, logs and backups are skipped.
- `aether agents`: finder for agent instruction and config files with scope `global`, `project`, `nested` or `bundled`; skills collapsed per folder.
- `aether leftovers`: files left by uninstalled AI tools, with a tool registry (`aether/agentcfg/tools/*.toml`) that records what was verified against documentation and what was only observed.
- `aether docs similar`: part-level document similarity with word diffs and a possible-conflict flag.
- `aether sort`: file kind by content and subject terms with their sources.
- Every tool takes `--scan normal|detailed|deep` (which files: the fast way, plus transcripts and bundled copies, plus everything that can hold text), and the document-reading tools (`sort`, `agents`, `docs`) take `--read glance|standard|half|ends|full` with `--keyword` (how much of each document is read; `full` reads a whole file only when a keyword is found in it). Indexes remember the settings they were built with.
- Depth profiles `quick`, `balanced`, `thorough`, `exhaustive` (`--depth NAME` or `AETHER_DEPTH`) set scan and read together; `AETHER_SCAN` and `AETHER_READ` set the depth for every tool an agent runs; `aether depth --prompt` prints a rule block (`docs/agent-depth-rule.md`) for agent prompts and role rules.

**Window**
- Guided tour of every view and control (`F1`, or the Help pill), opened at the view you are in.
- Command palette (`Ctrl+P`): views, Settings, tour sections and workspace files by name.
- Terminal passes the control keys and Home, End, Delete, Insert and Page Up/Down; `Ctrl+S` saves the focused editor; the Explorer follows the workspace root setting and expands `~`.
- Dashboard shows Mímir flags as `[level] title`.

**Docs**
- Removed `docs/VARIANTS-CONSOLIDATION.md` (a pointer to the copy in `hexmind`) and `docs/archive/` (superseded agent reports); both remain in git history.
- `docs/IMPROVEMENT-PLAN.md` refreshed against the code: every fix in section 1 marked done, the Skills panel, CI as it is, resolved questions, and a section on the Map plan phases.
- README brought in line with the code: four Dashboard cards, the `tour_seen` setting, shortcuts, the command-line tools and depth settings, 19 design-system components, derived syntax tokens, the real test count (306), the project layout and a roadmap that includes the six Map phases.
- Design for the Map view and the agent-config tools: `docs/MAP-AND-AGENT-CONFIG-DESIGN.md`.

## 0.3.0

Suite hardening, canonical arsenal verification, palette-derived tokens, and safer editor lifecycle (PRs #5–#12).

**Dashboard & Arsenal**
- **Canonical subtrees (TOPO-3):** Declared `armory/` and `agentic/` canonical in `README.md` and `AGENTS.md` with standalone repos archived/frozen.
- **Verifiable manifest (TOPO-4):** Added stdlib `agentic/tools/manifest.py` (`--generate`, `--verify`, `--check-ledger`, `--json`), wired `write_manifest()` into `build_repo.py`, committed `agentic/manifest.json` (9,955 files), and enforced zero-drift verification in CI.
- **Skills dashboard card:** Added Qt-free `SkillsSource` (`aether/data/skills.py`) and wired `render_skills` into `DashboardView`, honoring `AETHER_AGENTIC_ROOT` (with `AETHER_AGENTIC_DIR` fallback).

**Look & UX**
- **Palette-derived tokens (IMP-5):** Derived semantic accents, syntax highlighting, and markdown tokens from each active palette with WCAG contrast clamping (≥4.5:1 AA, ≥3.0:1 comments) and `fg_primary` fallback in `Theme.hex()`.
- **Dirty-buffer close guard (IMP-4):** Replaced silent auto-save on tab close with a Save/Discard/Cancel prompt on both tab close and window close, deferring multi-tab discards so cancelling a later tab never clears an earlier tab's dirty state.

**Platform & Reliability**
- **Optional `mimir` extra (IMP-3):** Added `aether-suite[mimir]` (`PySide6-Addons>=6.5`) and included it in `aether-suite[all]`.
- **Clean shutdown (IMP-7):** Reap full PTY child process groups via `os.killpg()`, made `AetherMainWindow.shutdown()` idempotent, hooked `closeEvent()`, and added explicit shutdown tests.

## 0.2.0

Aether as an AI dashboard. This follows the early `v0.1.0` rebuild (three views, package name `aether`) and renames the distribution to `aether-suite`.

**Views**
- **Dashboard:** read-only Fleet, Security (Mímir) and Agents (Hexmind) cards over a Qt-free data layer. A source that is down degrades only its own card, with Retry.
- **Room** and **Deck:** embed Hexmind's and agentdeck's widgets when installed, otherwise a card with the install line.
- **Mímir:** probes the port first and embeds the control deck only when it answers. The login token travels as an in-memory cookie, never in a URL.
- **Workspace:** Explorer, Editor and Terminal panes. File tree, pill-tab editor, `pyte` VT100 terminal.

**Look**
- Glass panes over a dotted wallpaper with a drifting aurora, a breathing focus glow, a pill nav rail, a powerline status bar, toasts and pill tabs, from the design system in `docs/design-system/`.
- Settings `glass` and `animations` turn the glass and the motion off.
- 21 palettes, contrast-checked.

**Platform**
- `aether --check` reports the host (Asahi, CachyOS, Termux or other) and what Aether can use. `aether --version` prints the version.
- App and window icon.
- Draft Arch `PKGBUILD` and Fedora spec in `packaging/` (untested).

**Not included**
- Entrance animations and the hover lift from the design system.
- The Termux:GUI frontend. The Qt window cannot run on Termux.
- Skills and Skill sets dashboard cards.

See `docs/IMPROVEMENT-PLAN.md` for what is next.
