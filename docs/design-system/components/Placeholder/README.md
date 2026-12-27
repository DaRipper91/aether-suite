# Placeholder

The card a view shows when its guest isn't installed or isn't running.

`aether/ui/views/placeholder.py` (`PlaceholderCard`), used by Room, Deck and Mímir.

**The consumer provides** the view's rune, a title that names what's missing, one or two sentences on why it matters in this tab, the exact command that fixes it, and optionally an action (Retry) for states that can fix themselves.

- Centred, at most 560px wide: `bg-secondary`, dashed `border` hairline, `radius-window`.
- The rune is large `accent-gold`; the title `accent-gold` bold; the body `fg-primary`.
- The command is a selectable monospace block on `bg-tertiary`, never a sentence with the command buried in it.
- Mímir probes its port first and shows this card (with Retry) when the service isn't running, when a load fails after the probe, and when QtWebEngine is missing, so the pane never holds a browser error page.
