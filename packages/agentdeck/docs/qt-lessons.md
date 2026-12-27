# Qt Engineering Lessons & Jules Mandates

> **Source:** Synthesized from Jules' notes in Aether (`.jules/bolt.md`, `.jules/sentinel.md`, `.jules/palette.md`)
> and applied across `agentdeck`'s PySide6 architecture.

---

## 1. Paint Loops & Rendering Performance

### ⚡ Avoid `QColor` Parsing & Allocation in Paint Events
- **The Pitfall:** Constructing `QColor("#hex")` strings or allocating pens/brushes inside `paintEvent` or `QStyledItemDelegate.paint()` causes severe memory allocation churn and frame drops under 30–60 FPS rendering.
- **The Rule:** Always pre-parse colors into cached `QColor` objects during initialization (`__init__`) or theme changes (`set_theme()`). Hoist unchanged `painter.setPen()` and `painter.setBrush()` calls outside loops.

### ⚡ Pre-allocate Dynamic Gradients & Geometry
- **The Pitfall:** Creating new `QRadialGradient` or `QLinearGradient` objects per frame generates high garbage collection pressure.
- **The Rule:** Pre-allocate gradient objects on widget instances and update only geometric coordinates (`setCenter()`, `setRadius()`) during paint updates.

---

## 2. Accessibility & Screen Reader Integration

### ♿ Accessible Roles and Friendly Names
- **The Pitfall:** Relying solely on visual icon buttons or custom painted glyphs renders controls invisible to screen readers (Orca, Narrator, NVDA).
- **The Rule:**
  - Set explicit accessible names on every interactive widget: `widget.setAccessibleName("...")`.
  - For table cells with symbolic status indicators (e.g. `✓`, `≠`, `✗`, `★`), always store human-readable spoken words in `Qt.ItemDataRole.AccessibleTextRole` and `Qt.ItemDataRole.ToolTipRole`.
  - Set accessible descriptions on toolbars, tab bars, and splitters.

---

## 3. Security & Filesystem Boundaries

### 🛡️ Strict Name Sanitization & Path Traversal Prevention
- **The Pitfall:** Formatting file paths using arbitrary user input (even with `.lower().replace(" ", "-")`) permits directory traversal (`../../etc/evil`) that escapes root directories.
- **The Rule:**
  - Enforce strict character allowlists: `^[a-zA-Z0-9][a-zA-Z0-9_-]*$`.
  - Check path containment using `target.resolve().is_relative_to(root.resolve())`. Fail fast with `ValueError` on any violation.

### 🛡️ Secrets Masking in Previews & Shared Config Protection
- **The Pitfall:** Shared configuration files (e.g. `opencode.json` containing API tokens and headers) leak secrets if opened in whole-file editors or raw previews.
- **The Rule:**
  - Always mask environment variables, API tokens, and authorization headers in previews.
  - Refuse raw text editing for items stored inside shared configuration files.

### 🛡️ Plan-Backed Persistence
- **The Pitfall:** Saving directly to disk on keystrokes or UI events leads to corrupted state and lacks undo.
- **The Rule:**
  - Every write or deletion must produce a `Plan` (`write`, `replace`, `move`, `trash`).
  - Require explicit user confirmation, verify file integrity (`raw == old`), back up originals to `~/.local/share/agentdeck/trash/`, and provide reversible undo.
