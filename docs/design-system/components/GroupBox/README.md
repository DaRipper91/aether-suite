# GroupBox

A titled panel that groups settings in a dialog.

Riced rendition of `QGroupBox` in `aether/ui/settings_dialog.py`; one box per settings category.

**The consumer provides** the category title and its rows (label + Field).

- `bg-secondary`, a dashed `border` hairline, `radius-window`.
- The title is a pill on the top edge: `group-title` in `on-accent` on `accent-gold`, with `glow-soft`.
