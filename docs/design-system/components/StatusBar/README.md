# StatusBar

A floating powerline bar along the bottom: the active view and branch on the left, root, theme and host on the right.

Riced rendition of `#statusBar` and the `#statusChip*` labels.

**The consumer provides** the view id, git branch (optional), workspace root, palette name and host.

- Filled segments joined by chevrons, in mono at 11px bold (`bar`): view in `accent-gold`, theme in `accent-cyan` (a button that opens Settings), host in `accent-lime`. All of them put `on-accent` text on the fill.
- The branch segment is `bg-tertiary` with `fg-primary` text. The root sits plain on the glass in `fg-secondary`.
- Runes replace the emoji: `ᚹ` for the view, `ᛜ` for the theme.
