# NavRail

A floating glass rail of workspace pills that switches between Aether's five views (Dashboard, Room, Deck, Mímir, Workspace).

Riced rendition of `#navToolbar`, `#navBrand` and `#settingsButton` in `aether/ui/main_window.py`.

**The consumer provides** one entry per view: rune, name and shortcut (`VIEW_META`). The rail always holds, in order: the brand, the five views, a dashed separator, Settings pinned to the bottom.

- Each item is a pill: a 28px round rune badge, the view name, and its `Alt` number on the right (`1`–`5`; Settings shows `^,`).
- Idle: `fg-muted` text, `bg-tertiary` badge. Hover: `bg-tertiary` pill with a `border` hairline.
- Active: `accent-gold` border and text, `glow-soft`, and the badge filled `accent-gold` with the rune in `on-accent`. Only one item is ever active.
- The brand glows (`text-shadow` in `accent-glow`).
