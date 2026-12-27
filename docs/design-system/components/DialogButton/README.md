# DialogButton

Pill buttons at the foot of a dialog.

Riced rendition of `QDialogButtonBox QPushButton`.

**The consumer provides** standard buttons (OK, Cancel, Apply).

- Mono, bold, 1px tracking, `radius-pill`, at least `button-min-width` wide.
- Idle: `fg-primary` on `bg-tertiary`. Hover: `accent-gold` border and text with `glow-soft`.
- The default button is filled `accent-gold` with `on-accent` text. Have one per dialog.
