# Tabs

Pill tabs across the top of the editor window.

Riced rendition of `QTabWidget::pane` and `QTabBar::tab`.

**The consumer provides** the tab labels (file names, set in mono) and the pane content.

- Idle tabs are outlined pills in `fg-muted`; hover fills `bg-tertiary`.
- The selected tab is filled `accent-gold` with `on-accent` text and `glow-soft`; a highlight sweeps across it every `motion-shimmer`.
- Closable tabs end in a round close button drawn in the tab's ink: `on-accent` on the selected tab, `fg-muted` (hover `fg-primary` on a `bg-tertiary` disc) on idle ones. Never Qt's stock icon.
