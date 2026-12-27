# PaneTitle

The title bar of a floating window: a rune, the pane name in caps, and three status dots.

Riced rendition of `#paneTitle`.

**The consumer provides** a short noun: "Explorer", "Terminal".

- `accent-gold`, uppercase, 2px tracking, on `bg-secondary`, led by `ᛜ`.
- The dots are `bg-tertiary` when the window is unfocused and light up `accent-lime`, `accent-amber`, `accent-crimson` when it is focused. They are decoration, not buttons.
- In the focused window the title glows.
