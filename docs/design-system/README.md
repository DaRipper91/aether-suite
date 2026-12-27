# Aether design system

![The riced Aether desktop: floating glass nav rail, tiled windows with a glowing focused editor, a fetch card in the terminal and a powerline bar](desktop-preview.png)

Tokens, brand book and component references for Aether, extracted from `aether/theme/tokens.py`, `aether/config/palettes.py` and `aether/config/settings.py`. `tokens.json` (and `tokens.css`) hold every token; `palettes.md` lists all 21 palettes. `components/bundle.css` styles the HTML previews in `components/*/preview.html`. The Qt implementation is in `aether/ui/glass.py`, `chrome.py` and `motion.py`.

Aether is a dark, dense desktop host for an AI engineering setup: one PySide6 window with a vertical nav rail, five views (Dashboard, Room, Deck, Mímir, Workspace) and a status bar. The look is riced: a tiling-desktop window where every pane floats over a dotted wallpaper with gaps between, chrome is frosted glass, the status bar is powerline, and the palette's lightest colour glows on whatever is focused, selected or titled.

## Principles

- **Tokens, never hex.** Every colour in a widget comes from a token. In the app that means `Theme.qcolor("bg_primary")` or `$bg_primary` in the QSS template (`aether/theme/tokens.py`); here, `var(--bg-primary)`. Token names match the code with `_` written as `-`, with one exception: this system's `border` is `border_color` (and `border_default`) in code.
- **Stock widgets too.** The app sets a `QPalette` from the tokens and styles menus, checkboxes, spin boxes and dropdowns, with their check and arrow icons generated in token colours (`aether/theme/icons.py`). A widget Qt draws for you is still on-brand.
- **The palette is the theme.** A user picks one of 21 seven-slot palettes; it reskins the whole host live. Design against slots, not against one palette's look. The themes on this page are eight of those palettes. All of them are dark.
- **One accent at a time.** `accent-gold` (slot 0, the same value as `fg-primary`) is the only colour that says "active". Use it for the checked nav item, the selected tab, pane and group titles, focus and hover borders, and the selection fill. Don't add a second highlight colour.
- **Riced, not noisy.** Panes are floating windows (`radius-window`, `shadow-window`) with `space-10` gaps over the wallpaper. Exactly one window is focused and only it glows (`glow-focus`). Everything floating is glass: windows on `bg-window-glass`, chrome (nav rail, bar, toasts, tooltips, title bars) on `bg-glass`, all behind `blur-glass` with a lit `glass-edge`. A slow aurora drifts behind the glass. Glow marks focus and the active item only.
- **Alive, not busy.** Things move when they change state, plus three ambient loops: the aurora drift, the focused window's breathing glow, and the shimmer on the active pill. Nothing else animates while idle.
- **Fill the active thing.** The active workspace badge, selected tab, default button, group titles and bar segments are filled pills in `accent-gold` (or `accent-cyan` / `accent-lime` in the bar) with `on-accent` text.
- **Guests keep their own look.** Room and Deck embed widgets from other packages. Aether never passes them its theme or settings, so don't restyle guest content.

## Colour

Seven palette slots, light to dark:

| token | slot | use |
|---|---|---|
| `fg-primary` | 0 | Primary text; also the accent (`accent-gold`, `accent-primary`, `border-active` all alias it) |
| `fg-secondary` | 1 | Secondary text, status labels (`accent-secondary` aliases it) |
| `fg-muted` | 2 | Idle nav items and tabs, the root chip |
| `border` | 3 | Every 1px hairline |
| `bg-tertiary` | 4 | Hover, selected and input surfaces |
| `bg-secondary` | 5 | Panels: nav rail, pane titles, status bar, tooltips, toasts |
| `bg-primary` | 6 | Window, editor, terminal, tree, dialogs |

Fixed tokens, the same in every palette: `shadow-color` (pane shadows), the 16 `ansi-*` terminal colours, and the accents: `accent-crimson` (errors, tree selection mark), `accent-lime` (success, host chip), `accent-cyan` (active-view chip), `accent-amber` (warnings), `accent-purple` (the brand's second hue, art only). Editor syntax colours are fixed too: `syntax-keyword`, `syntax-string`, `syntax-comment`, `syntax-function`, `syntax-class`, `syntax-number`, `md-header`, `md-bold`.

Rules:

- Put body text in `fg-primary` on `bg-primary` or `bg-secondary`. Every theme here passes AA for that pair; Aether Core gives 8.12:1.
- `fg-muted` is below 4.5:1 on `bg-primary` in most palettes (Aether Core 3.72:1). Use it only for idle labels that turn `fg-primary` on hover, never for content.
- `fg-secondary` drops under AA in Midnight Steel, Moss & Rust and Solar Ember. Keep it to short labels.
- `accent-crimson` text is 3.0–4.1:1 on dark grounds. It works for bold toasts and 2px marks; don't use it for small body text.
- `border` is decorative (often under 3:1). A control also needs its fill (`bg-tertiary`) or its label to read as a control.
- Text on any accent fill is `on-accent` (an alias of `bg-primary`): at least 7.25:1 on `accent-gold` in every theme here, more on `accent-cyan` and `accent-lime`. Don't set `on-accent` text on `accent-purple` or `accent-crimson`.
- `bg-glass` reads as `bg-secondary` for contrast. `accent-glow` is decoration only, never a text colour.
- Selected text is `on-accent` on `accent-gold`.
- Check any new palette with `python -m aether.theme.contrast` before adding it. The Palettes section lists all 21 with their ratios. Gunmetal Void fails (1.95:1) and is not a theme here.

## Type

Two families, both user-settable in Settings → Appearance:

- `font-sans`: Inter, preferring the Nerd Font build so runes and glyphs render. All chrome.
- `font-mono`: JetBrains Mono, Nerd Font build first. Editor, terminal and file tree, at the `font_size_mono` setting (`code`, 14px by default).

Chrome sizes are small and set in px: 13px for nav items and toasts, 12px for controls and the wordmark, 11px for titles and the status bar. Mono carries the riced parts: the powerline bar (`bar`), tabs, fields, buttons, the tree and the fetch card (`fetch-label`). Titles (`pane-title`, `group-title`) are bold, uppercase and tracked 1–2px, in `accent-gold`. There is no display size in the app; large type appears only in the banner art.

## Spacing, radius and strokes

- Paddings are exact, not on a grid. Controls are `space-6` × `space-10`, tabs `space-6` × `space-14`, nav buttons `space-10` all round, toasts `space-10` × `space-18`. Keep the odd steps (`space-5`, `space-9`) where the source uses them.
- Windows, the nav rail, the bar, toasts, group boxes and placeholder cards take `radius-window` (10px). Nav items, tabs, buttons and badges are pills (`radius-pill`; in Qt, half their own height, or `radius-button` in the stylesheet). Fields, tooltips, menu items and command blocks use `radius-lg`; `radius-md` is for scroll handles, tree rows and checkboxes; `radius-sm` for key caps.
- Gaps are the layout: `space-10` between windows, `space-14` from the window edge. The splitter is the gap itself.
- Strokes carry state: `stroke-hairline` (1px) for unfocused windows and every other border, `stroke-indicator` (2px) for the focused window, the focus outline, the tree mark and the splitter grip. Dashed hairlines divide sections inside glass (nav rail, group boxes).

## Glass and motion

Glass:

- Window bodies use `bg-window-glass` (80%): dense enough that editor and terminal text keeps its `bg-primary` contrast. Title bars, tab strips and floating chrome use `bg-glass` (65%), which reads as `bg-secondary`.
- Every glass surface gets `blur-glass` with `saturate(160%)`, plus `glass-edge` for the lit top edge.
- The wallpaper is `bg-primary` with a `border` dot grid and two blooms (`aurora-a`, `aurora-b`) blurred by `blur-aurora`. Glass is only interesting with colour behind it, so never remove the blooms on their own.
- Under `prefers-reduced-transparency`, windows go solid `bg-primary`, chrome goes `bg-secondary`, and the aurora is hidden.

Motion (`duration` and `easing` tokens):

| what | how |
|---|---|
| Hover, press | `motion-fast` · `ease-out`. Pills and buttons lift 1px and press to 98%. The nav badge tilts on hover. |
| Focus, selection | `motion-base` · `ease-out`. Glows and borders fade in; a field's ring grows from nothing. |
| Windows, nav, bar entering | `motion-enter` · `ease-spring`, rising 10px from 97%, staggered 60ms. |
| Toasts | Spring in from the right (`motion-enter`); a 2px drain bar in the toast's colour runs `motion-toast` (2.5s), the app's timeout. |
| Focused window | Its glow breathes, `motion-breathe` · `ease-ambient`. The gold border itself stays solid. |
| Active pill, selected tab, default button, gold bar segment | A `glass-highlight` shimmer sweeps across every `motion-shimmer`. |
| Wallpaper | The aurora drifts over `motion-ambient` (26s), alternating. |
| Terminal cursor | Blinks at 1.1s, stepped. |

- Under `prefers-reduced-motion` all animation and transitions stop. The focused glow holds at full strength, so focus is never shown only by movement.
- Never animate layout, text or content size. Motion is for opacity, transform, colour and glow.

## Focus and states

- Hover: lift the surface to `bg-tertiary` and the text to `fg-primary`. Buttons, fields, scroll handles and the splitter turn `accent-gold` and pick up `glow-soft`.
- Focus: the focused window gets an `accent-gold` `stroke-indicator` border and `glow-focus`; a focused control gets a 2px `accent-gold` outline offset 2px plus `glow-soft` (`*:focus-visible`). Never remove it.
- Selected or active: a filled `accent-gold` pill with `on-accent` text.

## Writing

- Short and literal. Views are nouns: Dashboard, Room, Deck, Mímir, Workspace. Settings is "Settings".
- Each nav label leads with its Elder Futhark rune and two spaces: `ᚨ  Dashboard`, `ᚱ  Room`, `ᛞ  Deck`, `ᛗ  Mímir`, `ᚹ  Workspace`. The wordmark is `ᛞ · AETHER`.
- Tooltips name the thing and its shortcut: "Code Editor & POSIX Terminal (Alt+5)".
- Toasts say what happened in one sentence: "Theme applied: Aether Core".
- A missing guest view shows a card with the exact install line (`pip install -e …`), never a stack trace. Never write `pip install aether`: that PyPI name belongs to an unrelated package.
- Title case for view names and palette names; sentence case elsewhere.

## Iconography

Aether has no icon set. It uses two kinds of glyph:

- **Runes** (Unicode Runic block) as view marks in the nav rail and wordmark. They need a font with Runic coverage, which is why the stacks prefer Nerd Font builds.
- **More runes** as riced glyphs: `ᛜ` before window titles and the theme segment, `ᛝ` for Settings, and `ᛞ` / `ᛟ` / `ᚾ` as the info / success / error badges on toasts. Box-drawing characters (`▾ ▸ ├ └ ─`) draw the file tree and the fetch rule.
- **No emoji.** The app's current status chips use 🖥️ 🎨 📁; the riced bar replaces them with runes. Nerd Font private-use icons are avoided so every glyph renders without a patched font.

The Brand group holds the README banner and section divider. They are document art with fixed gold and purple; the app doesn't use them.

## Components

The components are static HTML references, one per QSS selector family plus the riced additions (Desktop, Terminal, Fetch), styled by `components/bundle.css` (`.ae-*` classes, every value a token). Start from **Desktop**: it is the whole host riced and the target for the app. There is no web component library.

In the Qt app: `aether/ui/glass.py` paints the wallpaper, aurora, shadows, glass, borders and focus glow underneath every widget tagged as a pane (`mark_pane`). `aether/ui/chrome.py` paints the nav pills, powerline bar and toasts. Every ambient animation reads `aether/ui/motion.py`'s shared clock, and the `glass` and `animations` settings switch them off. `PillTabBar` adds the selected tab's shimmer and round close buttons drawn in the tab's own ink (`on-accent` on the gold tab, `fg-muted` on idle ones). Qt can't blur what's behind a pane, so the aurora is pre-softened instead. The rail's pills lift and press; other widgets don't lift on hover. `aether/ui/entrance.py` plays the entrance from pictures of the finished window. Glows and window shadows need `QGraphicsDropShadowEffect` in `accent-glow`; glass needs a translucent window (`WA_TranslucentBackground`) or a solid `bg-secondary` fallback; powerline chevrons need a painted `QWidget`. Radii, pills, fills, dashed borders and gaps map straight onto the existing QSS template.
