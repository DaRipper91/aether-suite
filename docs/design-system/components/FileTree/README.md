# FileTree

The workspace's filesystem explorer, drawn with box-drawing guides.

Riced rendition of `#projectTree` (`aether/ui/workspace/tree.py`).

**The consumer provides** a root path (the `workspace_root` setting, `~/Projects` by default).

- Folders are `accent-gold`, Python files `accent-lime`, other files `fg-secondary`; guides (`▾ ▸ ├ └`) are `fg-muted`.
- A file with unsaved changes turns `accent-amber` **and** gets a trailing `●`, so the state never rests on colour alone.
- Rows are `radius-md` with a `bg-secondary` hover.
- The selected row is `bg-tertiary` with `fg-primary` text and an inset `stroke-indicator` `accent-crimson` mark on the left.
