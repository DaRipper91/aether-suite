# Fetch

A fetch-style system card for the terminal (or an empty workspace): the rune mark beside host facts and a palette strip.

An addition for the riced look. Aether doesn't draw it today. It is the card people screenshot.

**The consumer provides** the facts: host, Aether version, views, palette, font, terminal.

- Keys are `fetch-label` in `accent-gold`; values are `code` in `fg-primary`.
- The mark is a 64px `ᛞ` in `accent-gold` with an `accent-glow` halo.
- The strip shows the six palette slots above the window ground, then the fixed accents (`accent-crimson`, `accent-amber`, `accent-lime`, `accent-cyan`, `accent-purple`). It always reflects the live theme.
