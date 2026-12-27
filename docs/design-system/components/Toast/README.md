# Toast

A notification card that slides into the top-right corner and hides after 2.5 seconds.

Riced rendition of `#toast`, sent through `SignalBus.show_toast(message, level)`.

**The consumer provides** one sentence and a level: `info` (default), `success` or `error`.

- Glass card (`bg-glass`, `blur-glass`, `glass-edge`), `radius-window`, `shadow-window`, led by a round rune badge.
- It springs in from the right (`motion-enter`, `ease-spring`). A 2px drain bar along the bottom empties over `motion-toast`, the 2.5s the app keeps it up.
- `info`: `ᛞ` on `accent-gold`. `success`: `ᛟ` on `accent-lime`, lime text and border. `error`: `ᚾ` on `accent-crimson`, crimson text and border. The rune means a level never relies on colour alone.
- Write what happened: "Theme applied: Aether Core". `accent-crimson` text is only 3.0–4.1:1, so keep error toasts short.
