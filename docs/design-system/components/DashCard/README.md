# DashCard

A summary card on the Dashboard: one data source, rendered as a few lines of mono text, in a glass window.

Added after the original export; it has no `preview.html` yet. The reference is the Qt code in `aether/ui/views/dashboard.py`.

**The consumer provides** a window title ("Fleet", "Security · Mímir", "Agents · Hexmind"), the text to show, and optionally the view to open.

- It is a normal glass window: a `PaneTitle` bar, `bg-window-glass` body, `radius-window`. The dashboard never gives a card focus, so cards stay unfocused unless one of their buttons is used.
- Body text is `fg-primary` in mono at the `code` size. It is a summary: counts and one short line per item, never a full list.
- A card whose source is down shows `unavailable` in `accent-crimson` bold, the short error in the body, and a **Retry** pill button. Other cards are unaffected.
- **Open** is a pill button that switches to the full view (Mímir, Room). Fleet has none.
- Buttons are `bg-tertiary` pills with a `border` hairline; hover turns the border `accent-gold`.
- Never show secrets, paths or MCP `env` values. Cards show counts and names only.
