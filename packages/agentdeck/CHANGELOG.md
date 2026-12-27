# Changelog

All notable changes to agentdeck. Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow the `vX.Y.Z` git tags. Entries are summarised from the commit history.

## [Unreleased]

### Fixed
- MCP stdio probe: check `poll()` first and guard `wait()`, avoiding a race after `BrokenPipeError`.

### Changed
- README matches 0.2.0 and the registered providers; roadmap links are relative.
- Dependency bump: certifi 2026.10.19.

## [0.2.0] - 2026-11-16

### Added
- **Providers:** Copilot CLI and Cursor (closes the named part of epic #15), OpenCode and Kimi Code,
  a `device` provider ported from capdeck's crawler, and the `antigravity` alias for `agy`.
- **CLI:** `armory`, `create`, `edit`, `stats`, `chains`, `activity`, `config`, `export` commands,
  `--sort` and `--limit`, and `prune` (disables unused items; undoable).
- **Item kinds and filters:** `chain` and `rules` kinds, `chain` / `rules` / `device` scan filters.
- **Qt:** Devices tab with fleet capability matrix, Chains tab and graph view, in-app code editor
  with templates (Ctrl+F find, Ctrl+G go-to-line), History and Doctor dialogs, async deck reload,
  and the Basic/Advanced "Friendly Foundation" (Spec A) with the widget split into
  `dialogs` / `settings` / `themes` / `worker` modules.
- **Web:** JSON API, persisted pairing token, optional Tailscale bind, activity event log.
- **Mobile:** Termux and Android Linux Terminal support (`platform.py`), touch action bar,
  responsive TUI layout and acceptance tests.
- **Accessibility:** WCAG 2.2 AA pass: accessible names, visible focus rings, stronger focus
  policies and tab shortcuts, semantic theme roles.
- Guided editing and onboarding.

### Changed
- Qt visual refresh: banner theme from the SVG palette, role-based state colours, card polish,
  deck layout and new app icon.
- Plan engine: `ApplyError` base class with wrapped apply/undo; sha256 secret fingerprinting in `show`.

### Fixed
- Web: MCP probing requires the token. Inline-agent secret leak in the Qt preview (B1).
- MCP health: report a stdio server that exits before the handshake; kill the probe's whole
  process group on timeout.
- OpenCode: respect `disabled: true` and nested `mcp` server blocks.
- Copilot: flat skill scan takes direct children only (no double listing of bundle `SKILL.md`).
- Plan-first preferences, web-editor lifecycle cleanup and disabled-state validation.

## [0.1.0] - 2026-09-25

First tagged release: Claude Code, Codex and Antigravity CLI providers; CLI, TUI, web and Qt
front-ends; tracked copies with diff, push, pull and detach; doctor; undo.
