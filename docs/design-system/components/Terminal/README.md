# Terminal

The workspace's pyte-backed terminal, riced with a coloured prompt and a glowing block cursor.

Riced rendition of `#terminalDisplay` (`aether/ui/workspace/terminal.py`).

**The consumer provides** the PTY output. The prompt colours here are a suggested shell theme, not something Aether draws.

- Prompt: `accent-lime` user, `accent-cyan` path, `accent-gold` `ᛞ❯`.
- Program output's 16 ANSI colours come from the `ansi-*` tokens (matched to the syntax set); 256-colour and true-colour output passes through as the program chose. The text sits directly on the glass: the terminal paints no background of its own.
- The cursor is a solid `accent-gold` block with `glow-soft`.
