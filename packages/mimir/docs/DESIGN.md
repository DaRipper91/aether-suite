# Mímir design system

How the panel looks and why, for anyone changing `mimir/static/` or embedding the panel in Huginn.
The full visual reference (tokens, components, previews in both themes) is the Mímir design-system
artifact; this file is the in-repo summary.

<picture>
  <source media="(prefers-color-scheme: light)" srcset="screenshot-light.png">
  <img src="screenshot.png" width="960" alt="Mímir with Write on: amber frame, armed preview box with a unified diff, Apply enabled">
</picture>

## Principles

1. **Safe vs. about to change something is never ambiguous.** Read-only is the default and looks calm
   (green lock, "Read-only"). Write mode turns the top band amber, frames the whole panel in `--mm-warn`,
   swaps the lock for a pen and the label for "WRITE". A preview box that Apply would really write gets a
   slow amber light round its border. Apply is the only control that writes.
2. **Never colour alone.** Every state also has a word or a glyph: diff lines keep `+` / `-` / `@@` and
   removed lines are struck through; flags lead with ✗ ⚠ ⓘ; badges always carry text; disabled
   controls go dashed.
3. **Legible first.** Nothing under 12px, 20px line height for code, every text token ≥ 4.5:1 on every
   surface in both themes, control borders ≥ 3:1. No decoration that costs readability.
4. **Scoped and token-driven.** Every rule sits under `.mm`; every value is a `--mm-*` custom property.
   A host re-themes by overriding variables, never selectors.
5. **Offline under a strict CSP.** `default-src 'self'; style-src 'self'; script-src 'self'`: system font
   stacks, no external assets, no inline styles or scripts, no webfonts. Icons are Unicode glyphs in CSS
   `content`, written `content: "⚠"; content: "⚠" / "";` so screen readers skip them where supported.

## Files and load order

| file | what | used by |
|---|---|---|
| `mimir-tokens.css` | every `--mm-*` token, dark and light; custom properties only | standalone and Huginn |
| `mimir.css` | all component styles, scoped under `.mm` | standalone and Huginn |
| `mimir.js` | the panel (`window.Mimir.mount`) | standalone and Huginn |
| `page.css`, `boot.js`, `index.html` | the standalone page around the panel | standalone only |

Always link `mimir-tokens.css` before `mimir.css`.

## Tokens

| group | tokens | notes |
|---|---|---|
| surfaces | `--mm-bg`, `--mm-surface-1` … `-3`, `--mm-code-bg` | four steps; planes are separated by surface and hairline, not shadow |
| lines | `--mm-line` (decorative), `--mm-line-strong` (control borders, ≥ 3:1 on every surface) | the `-line` tokens on accent, safe and danger also clear 3:1 against their fills; `--mm-warn-line` only outlines badges and chips, which aren't controls |
| text | `--mm-text`, `--mm-text-dim` | dim is ≥ 5.4:1 even on `--mm-surface-3` |
| accent | `--mm-accent`, `-bg`, `-line`, `--mm-focus`, `--mm-info` | ice: selection, focus, links, hunk headers. Never means "safe". |
| safe | `--mm-safe`, `-bg`, `-line` | read-only, hook on, Apply, success |
| warn | `--mm-warn`, `-bg`, `-line` | Write mode, standing orders, unsaved, running agents |
| danger | `--mm-danger`, `-bg`, `-line` | errors, conflicts, inspect-only, quarantine |
| diff | `--mm-diff-add-bg/-text`, `--mm-diff-del-bg/-text`, `--mm-diff-hunk` | |
| secret | `--mm-secret`, `-bg` | masked values: violet, hatched, ⦸ |
| type | `--mm-font-sans`, `--mm-font-mono` | system stacks. Scale: 15 / 14 / 13 / 12 sans; 15 / 13 / 12.5 mono |
| space | `--mm-space-1` … `-6` = 4 8 12 16 20 32 px | |
| radius | `--mm-radius-sm/md/lg/pill` = 4 8 12 999 px | |
| shadow | `--mm-shadow-1` (preview box), `--mm-shadow-2` (toast) | the only two |
| size | `--mm-target` 44px, `--mm-control` 32px, `--mm-focus-width` 2px, `--mm-frame-write` 2px | |
| motion | `--mm-dur-fast` 120ms, `--mm-dur-base` 200ms, `--mm-ease` | 0ms under `prefers-reduced-motion` |

Old short names (`--mm-panel`, `--mm-panel2`, `--mm-dim`, `--mm-ice`, `--mm-aurora`, `--mm-add`,
`--mm-del`, `--mm-mono`, `--mm-sans`) remain as aliases on `.mm`.

## Theming

- Dark is the default. With no `data-theme`, a light OS gets the light theme.
- `data-theme="dark"` or `"light"` on `<html>`, the host container, or `.mm` forces one.
- Standalone, the top bar's **Theme** button cycles Auto → Dark → Light and remembers the choice in
  `localStorage` (`mimir.theme`). It only sets `data-theme` on `.mm`.
- `color-scheme` (native controls, scrollbars) is set on `.mm`, never on the host document.
- Huginn: pass `theme: () => "auto" | "dark" | "light"` to `Mimir.mount` to hide the button and drive it,
  then call `refreshTheme()` when it changes. To match Huginn's palette, override tokens on the panel:

```css
#mimir-panel .mm { --mm-bg: var(--bg); --mm-surface-1: var(--panel); --mm-accent: var(--accent); }
```

## Components

Class names are what `mimir.js` renders; keep them when changing styles.

| component | classes | notes |
|---|---|---|
| Top bar | `.mm-top`, `.mm-rune`, `.mm-title`, `.mm-sub`, `.mm-chip(.warn)`, `.mm-spacer` | amber band in Write mode |
| Write toggle | `.mm-write` (label + checkbox) | lock + "Read-only" / pen + "WRITE"; hidden when Huginn drives write mode |
| Theme setting | `.mm-theme` | cycles Auto / Dark / Light |
| Buttons | `button`, `.mm-primary` (makes a preview), `.mm-apply` (writes), `.mm-danger` | Apply shows ✓ when live, 🔒 when disabled |
| Hold to quarantine | `.mm-hold`, `.mm-hold-ring` | 0.8s press-and-hold (mouse, touch, Enter/Space); a red ring traces it; an assistive-tech click opens the preview directly |
| Tabs | `.mm-tab(.on)`, `.n` | `aria-pressed`; one scrolling row on phones |
| Search | `.mm-search input[type=search]` | |
| List rows | `.mm-group`, `.mm-row(.sel)`, `.p`, `.p b`, `.m` | selected: accent fill, border, 3px inset edge |
| Badges | `.mm-badge` + `.o` `.ro` `.bad` `.on` `.off` `.secret` | always a word; glyph is extra |
| Flags | `.mm-flag.danger/.warn/.info/.secret`, `.t`, `.d` | buttons, so keyboard-reachable; ✗ ⚠ ⓘ ⦸ |
| Banners | `.mm-banner.danger/.warn/.info` | text stays `--mm-text`; danger has a 2px border |
| Key/value | `.mm-kv` (`dl`) | |
| Editor | `.mm-editor` (`[readonly]`, `[aria-invalid=true]`), `.mm-pre`, `.mm-secret-val` | read-only: dashed, dimmed, no caret |
| Diff | `.mm-diff` with rows `.a` `.d` `.h` `.f` | markers stay in the text |
| Preview box | `.mm-plan`, `h4`, `.mm-err`, `.mm-warnline`, `.mm-actions`, `.mm-hint` | the confirm surface: red with an error or conflict (`:has(.mm-err)`), armed amber in Write mode |
| Hook switch | `.mm-hookrow`, `.mm-switch(.on)` | indicator inside the row button; state also in the on/off badge |
| Toast | `.mm-toast(.show)(.bad)` | `role="status"`; ✓ or ✗ |

## States

Every control has: default · hover (`--mm-surface-3`, accent border) · **focus-visible** (2px
`--mm-focus` ring, 2px offset) · active (1px press) · disabled (dashed border, dim text) · read-only
(dashed + lock) · error (`--mm-danger` border + ✗).

## Accessibility checklist for changes

- Text ≥ 4.5:1 and control borders / icons ≥ 3:1 in **both** themes; check against `--mm-surface-3`.
- Anything clickable is a `<button>` (or a real link), so Tab, Enter and Space work.
- 44px minimum under `@media (pointer: coarse)`.
- Pair every colour with a word, glyph or shape.
- Motion only via the duration tokens, so reduced motion turns it off.
- No inline `style=` or `<script>`, no external URLs: the CSP blocks them.
