# Desktop

The whole host riced: a floating nav rail, tiled windows with gaps over the wallpaper, and a powerline bar.

This is a showcase page, not a widget. Use it as the target when restyling the main window.

- The window (`.ae-desktop`) is the wallpaper: `bg-primary` with a `border` dot grid and one `accent-glow` bloom in the top right.
- Every pane is a floating `.ae-window`: `radius-window`, `shadow-window`, `space-10` gaps between windows, `space-14` from the edge.
- Exactly one window is focused (`.is-focused`): a `stroke-indicator` `accent-gold` border plus `glow-focus`. Focus follows the pane with keyboard focus.
- Every window is glass (`bg-window-glass`, `blur-glass`, `glass-edge`); title bars and floating chrome use the thinner `bg-glass`. A slow aurora (`aurora-a`, `aurora-b`) drifts behind.
- On load the rail slides in, windows spring up one after another, then the bar rises. The focused window's glow breathes and the active pill shimmers. See Glass and motion in the brand book.
