# Mobile & Touch Terminal Design Specification: agentdeck

> **Target Platform:** Google Pixel 10 Pro running Termux (native Android userspace) or Android Linux Terminal (Debian VM via AVF / crosvm / xterm.js).  
> **Target Viewports:**  
> - Mobile Portrait: 40–60 columns × 36–48 rows (keyboard closed), 40–60 columns × 12–18 rows (keyboard open).  
> - Mobile Landscape: 90–120 columns × 18–24 rows (keyboard closed), 90–120 columns × 4–8 rows (keyboard open).  
> - Absolute Minimum Supported Viewport: **40 columns × 15 rows**.  
> **Framework:** Python 3.12+ with [Textual](https://textual.textualize.io/) (`textual>=1.0`).

---

## 1. Audit of Current Layout, Widgets, Keybindings & Touch Support

agentdeck's TUI implementation is centered in `src/agentdeck/tui/app.py`. The interface was designed around a wide desktop workspace (typically 120+ columns). On mobile phones in portrait orientation or when the soft keyboard is open, critical components break or clip offscreen.

### 1.1 Layout & Widget Sizing Issues

1. **Hardcoded Navigation Sidebar Width (`#nav { width: 30; }`)**
   - **Location:** [`src/agentdeck/tui/app.py:305`](file:///data/data/com.termux/files/home/Projects/agentdeck/src/agentdeck/tui/app.py#L305), [`src/agentdeck/tui/app.py:346-348`](file:///data/data/com.termux/files/home/Projects/agentdeck/src/agentdeck/tui/app.py#L346-L348)
   - **Problem:** `#nav` is assigned a fixed CSS width of 30 columns. In a 48-column portrait terminal, `#nav` claims 30 columns plus 1 border column (65% of the total screen). The right pane (which houses Search, DataTable, and Preview) is crushed into just 17 columns.
   - At 40 columns (the minimum portrait width), only 9 columns remain for the entire right pane, causing complete UI layout breakdown.

2. **DataTable Column Width Overload & Overflow**
   - **Location:** [`src/agentdeck/tui/app.py:362-363`](file:///data/data/com.termux/files/home/Projects/agentdeck/src/agentdeck/tui/app.py#L362-L363), [`src/agentdeck/tui/app.py:367-375`](file:///data/data/com.termux/files/home/Projects/agentdeck/src/agentdeck/tui/app.py#L367-L375)
   - **Problem:** The item table defines 6 fixed or semi-fixed columns:
     ```python
     for label, width in ((" ", 1), (" ", 1), ("kind", 7), ("name", 34), ("scope", 28), ("description", 40)):
         table.add_column(label, width=width)
     ```
     `_fit_columns` allocates `cols[5].width = max(20, table.scrollable_content_region.width - used)`.
     The first 5 columns alone require `1 + 1 + 7 + 34 + 28 = 71` characters, plus cell padding (12 characters minimum). Adding 20 characters for description requires **at least 103 columns**.
   - On a 40–60 column screen, the table overflows horizontally by 50+ columns. Users cannot see item status, scope, or description without awkward horizontal scrolling.

3. **Search Placeholder Overflow**
   - **Location:** [`src/agentdeck/tui/app.py:349`](file:///data/data/com.termux/files/home/Projects/agentdeck/src/agentdeck/tui/app.py#L349)
   - **Problem:** `placeholder="/ search  ·  filters: kind: scope: tag: enabled: warn: fav:"` is 61 characters long. In portrait viewports (40–60 columns), this placeholder is truncated mid-word or pushes text off the visible edge.

4. **Fixed Percentage Preview Pane Squashing Vertical Height**
   - **Location:** [`src/agentdeck/tui/app.py:308`](file:///data/data/com.termux/files/home/Projects/agentdeck/src/agentdeck/tui/app.py#L308)
   - **Problem:** `#preview { height: 40%; border-top: solid $panel; padding: 0 1; }`.
   - When the soft keyboard opens in portrait mode (leaving 12–16 rows total):
     - Header: 1 row
     - Search Input: 3 rows (standard border)
     - Footer: 1 row
     - Preview (40%): ~4 rows
     - The `#table` is left with only 3–5 rows, displaying barely 1–2 item rows between column headers and margins.
   - In landscape mode with keyboard (4–8 rows), the layout cannot fit Header + Input + Table + Preview + Footer, resulting in vertical overflow and hidden input fields.

5. **Hardcoded Modal Screen Dimensions**
   - Several modal dialogs use fixed column widths exceeding phone viewports:
     - `TagPrompt`: [`src/agentdeck/tui/app.py:74`](file:///data/data/com.termux/files/home/Projects/agentdeck/src/agentdeck/tui/app.py#L74) specifies `width: 70;`. On a 40–60 column display, this modal is clipped off the right edge.
     - `ScopePicker`: [`src/agentdeck/tui/app.py:170`](file:///data/data/com.termux/files/home/Projects/agentdeck/src/agentdeck/tui/app.py#L170) specifies `width: 80;`. On a 40–60 column display, 20–40 columns are cut off.
     - `HelpScreen`: [`src/agentdeck/tui/app.py:132`](file:///data/data/com.termux/files/home/Projects/agentdeck/src/agentdeck/tui/app.py#L132) specifies `width: 80;`. Truncates help content horizontally.
     - `ConfirmPlan`: [`src/agentdeck/tui/app.py:47`](file:///data/data/com.termux/files/home/Projects/agentdeck/src/agentdeck/tui/app.py#L47) specifies `max-height: 30;`. Exceeds vertical space when the keyboard is open.

---

### 1.2 Keybindings & Soft Keyboard Friction

1. **Unreachable Function Keys (`F7`)**
   - **Location:** [`src/agentdeck/tui/app.py:329`](file:///data/data/com.termux/files/home/Projects/agentdeck/src/agentdeck/tui/app.py#L329)
     ```python
     Binding("f7", "cycle_theme", "Theme", show=False)
     ```
   - **Problem:** Mobile keyboards (Gboard, Samsung Keyboard, iOS) do not provide function keys (`F1–F12`). Even Termux's default extra-keys row does not include `F7`. Theme cycling is impossible on mobile without an external physical keyboard.

2. **Uppercase / Shift-Dependent Shortcuts**
   - **Location:** [`src/agentdeck/tui/app.py:326-327`](file:///data/data/com.termux/files/home/Projects/agentdeck/src/agentdeck/tui/app.py#L326-L327)
     ```python
     Binding("D", "doctor", "Doctor"),
     Binding("H", "history", "History"),
     ```
   - **Problem:** `D` (Shift+D) and `H` (Shift+H) require typing uppercase. On mobile soft keyboards, typing uppercase requires tapping the Shift arrow before the letter, making quick navigation cumbersome.

3. **Multi-Key Chord for Saving Edits (`Ctrl+S`)**
   - **Location:** [`src/agentdeck/tui/app.py:97`](file:///data/data/com.termux/files/home/Projects/agentdeck/src/agentdeck/tui/app.py#L97)
     ```python
     Binding("ctrl+s", "save", "Review save")
     ```
   - **Problem:** In `EditScreen`, saving requires `Ctrl+S`. Soft keyboards have no `Ctrl` key, trapping users in the editor unless they use the Termux virtual toolbar or cancel via `Esc`.

4. **Symbol Shortcuts (`/` for Search)**
   - **Location:** [`src/agentdeck/tui/app.py:312`](file:///data/data/com.termux/files/home/Projects/agentdeck/src/agentdeck/tui/app.py#L312)
   - **Problem:** `slash` (`/`) requires switching keyboard layers on Gboard to the symbols page. Having a dedicated search icon/button or single-character letter fallback improves speed.

---

### 1.3 Touch, Mouse & Tap Target Deficiencies

1. **No Touch Action Bar for Primary Operations**
   - Primary item actions (`Disable`, `Enable`, `Delete`, `Copy`, `Move`, `Sync`, `Tag`, `Fav`, `Edit`, `Doctor`) rely purely on keyboard shortcuts.
   - On a phone held with one hand, users should be able to tap an action bar instead of opening the on-screen keyboard for every command.

2. **Footer Tap Target Sizing**
   - Textual's standard footer renders a single row of tightly packed text keys. With high screen DPI (440+ dpi), tapping a specific 3-character footer item with a finger is prone to mis-clicks. Minimum tap targets should be 1–3 rows tall with ample horizontal padding.

3. **No Clipboard Integration via Touch**
   - Mobile users frequently need to copy an item path or command to another app. Long-press text selection in terminal emulators triggers native Android context menus rather than app actions. An explicit `[Copy Path]` tap target using OSC 52 is missing.

---

## 2. Concrete Mobile Changes & Priorities

### Priority 1: High (Must Have for Usability)

#### P1.1: Responsive Breakpoints & View Modes (< 80 columns)
- **Wide Mode (>= 80 cols):** Retain exact desktop layout: `#nav` sidebar (width: 30) on left, content pane (`#search`, `#table`, `#preview`) on right.
- **Narrow Mode (< 80 cols):** Switch from multi-column horizontal split to a **single-column tabbed view** with a persistent tab bar:
  - `[ Items ]`: Shows search bar and `#table` (full width).
  - `[ Filters ]`: Shows `#nav` OptionList (full width, easy to scroll and tap).
  - `[ Detail ]`: Shows `#preview` (metadata + full markdown description).
- **Tab Switching:**
  - Tappable tabs via Textual `Tabs` widget or touch buttons at top (`height: 2`).
  - Single-key shortcuts: `v` cycles through views (`items` -> `filters` -> `detail`), `b` toggles between `items` and `filters`, and keys `1`, `2`, `3` jump directly.
  - Selecting an option in `#nav` under narrow mode automatically applies the filter and switches back to the `Items` tab.

#### P1.2: Responsive DataTable Columns (< 80, < 55, < 45 columns)
Dynamically adjust table column widths in `_fit_columns` based on viewport width:
- **Wide (>= 80 cols):** `[Sel:1] [Mark:1] [Kind:7] [Name:34] [Scope:28] [Description:rest]` (Desktop default).
- **Narrow (55–79 cols):** `[Sel:1] [Mark:1] [Kind:6] [Name:20] [Scope:14] [Description:rest]`.
- **Compact (45–54 cols):** `[Sel:1] [Mark:1] [Kind:5] [Name:rest]`. Hide `Scope` and `Description`.
- **Tiny (< 45 cols):** `[Sel:1] [Mark:1] [Name:rest]`. Hide `Kind`, `Scope`, and `Description`.
- Name and Scope cells must use `overflow="ellipsis"` to prevent wrapping into unintended multi-row heights.

#### P1.3: Responsive Modal Screens
Update all modal screens to use percentage widths with safe pixel/column maximums:
- `TagPrompt`: `width: 95%; max-width: 70; height: auto;`
- `ScopePicker`: `width: 95%; max-width: 80; height: auto; max-height: 85%;`
- `HelpScreen`: `width: 95%; max-width: 80; height: auto; max-height: 90%;`
- `ConfirmPlan`: `width: 95%; max-width: 90; max-height: 85%;`
- `EditScreen`: `width: 95%; height: 92%;` with visible `[Save]` and `[Cancel]` buttons at bottom (no `Ctrl+S` required).

#### P1.4: Mobile Keybindings & Single-Key Alternatives
- Add single-key aliases that require no modifier keys or uppercase:
  - `T`: Theme cycle alias for `F7`.
  - `v`: Cycle view (`items` -> `filters` -> `detail`).
  - `b`: Toggle filter sidebar.
  - `1`, `2`, `3`: Jump to tab 1 (Items), 2 (Filters), 3 (Detail).
  - `y`: Copy current item path/ID to clipboard via OSC 52.
  - `Escape`: Clear search filter; if in Filters or Detail view, switch back to Items view.
- Retain all existing desktop keybindings for wide terminals.

---

### Priority 2: Medium (Touch & Keyboard Ergonomics)

#### P2.1: Tappable Action Bar / Mobile Action Bar
- On narrow viewports, display a 2-row touch action bar at the bottom or below tabs:
  ```
  [Sel] [Tag] [Fav] [Sync] [Edit] [Doc] [More▾]
  ```
- Each button has minimum 1–2 row height and generous touch padding. Tapping triggers the corresponding action immediately without opening the keyboard.

#### P2.2: Soft Keyboard Height Adaptation (< 18 rows)
- When terminal rows drop below 18:
  - In `Items` view: Hide `#preview` completely, granting all remaining rows to `#table` so at least 6–8 rows of items remain visible.
  - In `Detail` view: `#preview` expands to fill the entire screen height.
  - Search placeholder shortens to `"/ search"` or `"Search…"`.

#### P2.3: OSC 52 Clipboard & Terminal URL Handling
- Centralize clipboard copy in `src/agentdeck/platform.py`:
  - Primary: OSC 52 ANSI escape sequence (`\033]52;c;<base64>\007`) — supported by Termux and Pixel Debian VM (`xterm.js`).
  - Secondary fallback: `termux-clipboard-set`.
- Provide URL opener using `termux-open-url` / `termux-open` / `xdg-open`.

---

### Priority 3: Low (Terminal Polish & Fallbacks)

#### P3.1: ASCII & Monochrome Fallback Support
- Support `AGENTDECK_ASCII=1` or `NO_COLOR=1`:
  - Selection dot: `*` instead of `●`.
  - Status indicators: `x`, `*`, `!`, `·`, `+`, `-` instead of Unicode symbols.
- Enables clear legibility in high-glare outdoor environments and monochrome terminals.

---

## 3. Files Touched & Implementation Plan

| Component / Task | Files Touched | Description of Changes |
|---|---|---|
| **Platform Module** | `src/agentdeck/platform.py` *(new/enhanced)* | Detection of Termux, Pixel VM, terminal dimensions (`is_narrow`, `is_compact`, `is_short`), OSC 52 clipboard helper, URL opener, and ASCII symbol fallbacks. |
| **Responsive TUI Core** | `src/agentdeck/tui/app.py` | Add `Tabs` widget (`#mobile-tabs`); implement `on_resize` responsive class toggling (`narrow`, `compact`, `short`); adjust `_fit_columns` dynamically. |
| **Modal Screens** | `src/agentdeck/tui/app.py` | Update `TagPrompt`, `ScopePicker`, `HelpScreen`, `ConfirmPlan`, and `EditScreen` CSS to responsive percentages (`width: 95%`). Add tap buttons to `EditScreen`. |
| **Touch Action Bar & Keys** | `src/agentdeck/tui/app.py` | Add mobile action bar buttons; bind single-key shortcuts (`T`, `v`, `b`, `1-3`, `y`); enable touch mode. |
| **Test Hardening** | `tests/test_mobile.py` *(new)* | Comprehensive test suite for mobile breakpoints, column resizing, tab switching, and platform helpers. |

---

## 4. Acceptance Criteria & Test Matrix

### 4.1 Test Matrix Dimensions

| Profile | Dimensions | Mode / Expected Layout |
|---|---|---|
| **Ultra-compact (Portrait + Keyboard)** | **40 cols × 20 rows** | Single column; `#mobile-tabs` visible; `#nav` hidden in Items view; `#preview` hidden in Items view; 3-column table (`[Sel] [Mark] [Name]`); all dialogs fit within 38 columns. |
| **Standard Mobile Portrait** | **60 cols × 30 rows** | Single column; `#mobile-tabs` visible; 4-column table (`[Sel] [Mark] [Kind] [Name]`); tapping tabs or pressing `1-3` switches smoothly between Items, Filters, and Detail. |
| **Mobile Landscape / Desktop Wide** | **120 cols × 40 rows** | Dual-pane layout (`#nav` 30 cols + right content pane); `#mobile-tabs` hidden; full 6-column table; full desktop keybindings active. |

### 4.2 Verifiable Acceptance Criteria

1. **40 × 20 (Ultra-Compact Mobile Portrait):**
   - [ ] App launches cleanly without layout errors or widget overlap.
   - [ ] `#nav` is not rendered side-by-side with `#table`; screen operates in single-column mode.
   - [ ] Table columns do not overflow horizontally; `Name` column flexes to fill available width.
   - [ ] Opening `TagPrompt`, `ScopePicker`, `ConfirmPlan`, or `HelpScreen` does not clip offscreen; modals fit within 38 columns (`width: 95%`).
   - [ ] Pressing `T` cycles themes without needing `F7`.
   - [ ] Pressing `y` copies current item path via OSC 52.

2. **60 × 30 (Standard Mobile Portrait):**
   - [ ] Tapping `[ Filters ]` tab shows `#nav` full-width; selecting a filter applies it and returns focus to `[ Items ]`.
   - [ ] Tapping `[ Detail ]` tab displays full item metadata and formatted markdown preview.
   - [ ] Search input placeholder fits within viewport without clipping.
   - [ ] Action buttons have at least 1–2 rows height and respond to touch taps.

3. **120 × 40 (Standard Desktop / Landscape):**
   - [ ] Layout matches desktop default 100%: `#nav` (width: 30) on left, `#table` and `#preview` (height: 40%) on right.
   - [ ] `#mobile-tabs` is hidden.
   - [ ] Table shows all 6 columns (`Sel`, `Mark`, `kind`, `name`, `scope`, `description`).
   - [ ] All existing desktop shortcuts (`slash`, `space`, `a`, `d`, `e`, `x`, `c`, `m`, `s`, `t`, `f`, `o`, `u`, `D`, `H`, `f7`, `?`, `q`) function normally.
   - [ ] Resizing dynamically between 120 and 40 columns adapts smoothly without restarting the application.
