# CodeEditor

The workspace editor and terminal text: monospace on the window ground, with line numbers and fixed syntax colours.

Riced rendition of `#codeEditor` / `#terminalDisplay` and `AetherHighlighter` (`aether/ui/editor/highlighter.py`).

**The consumer provides** the text. Set it in `code` (`font-mono`, 14px by default, following the `font_size_mono` setting).

- Line numbers are `fg-muted`, right-aligned, outside the selectable text.
- Syntax colours do not change with the palette: `syntax-keyword` (bold), `syntax-string`, `syntax-comment` (italic), `syntax-function`, `syntax-class`, `syntax-number`, `md-header` (bold), `md-bold` (bold).
- In the terminal, the prompt is `accent-lime` user, `accent-cyan` path, `accent-gold` arrow, and a block cursor in `accent-gold` with `glow-soft`.
