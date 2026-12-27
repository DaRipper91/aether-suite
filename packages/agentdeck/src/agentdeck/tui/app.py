"""agentdeck TUI: sidebar of kinds/tags, searchable table, preview, bulk actions."""

from __future__ import annotations

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.events import Resize
from textual.screen import ModalScreen, Screen
from textual.theme import Theme
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    Markdown,
    OptionList,
    Static,
    Tab,
    Tabs,
    TextArea,
)
from textual.widgets.option_list import Option

from .. import deck, health, platform, sync
from .. import plan as planmod
from ..model import Item, short, state_file

DEEP_SPACE = Theme(  # purple/gold "Deep Space" palette
    name="deep-space", primary="#D4AF37", secondary="#9B7FD4", accent="#D4AF37",
    foreground="#EDE6F7", background="#140C24", surface="#1E1236", panel="#2D1B4E",
    warning="#F0B429", error="#E5534B", success="#57AB5A", dark=True,
)
THEMES = ["textual-dark", "deep-space", "textual-light"]


def _mark(item: Item) -> Text:
    use_ascii = platform.is_ascii_mode()
    is_mono = platform.get_color_mode() == "mono"

    if not item.enabled:
        sym = "x" if use_ascii else "✗"
        return Text(sym, "default" if is_mono else "red")
    if state := item.extra.get("sync"):
        if use_ascii:
            sym = {"ok": "ok", "changed": "^", "edited": "*", "conflict": "!", "orphaned": "x"}.get(state, "?")
        else:
            sym = sync.STATES[state][0]
        color = "default" if is_mono else ("green" if state == "ok" else "bold magenta")
        return Text(sym, color)
    if item.extra.get("favorite"):
        sym = "*" if use_ascii else "★"
        return Text(sym, "default" if is_mono else "yellow")
    if item.warnings:
        sym = "!" if use_ascii else "⚠"
        return Text(sym, "default" if is_mono else "yellow")
    sym = "." if use_ascii else "·"
    return Text(sym, "default" if is_mono else "dim")


def _visible(actions: list[dict]) -> list[dict]:
    return [a for a in actions if a.get("file") != str(state_file())] or actions


class ConfirmPlan(ModalScreen[bool]):
    BINDINGS = [Binding("y", "answer(True)", "Apply"), Binding("n,escape", "answer(False)", "Cancel")]
    DEFAULT_CSS = """
    ConfirmPlan { align: center middle; }
    ConfirmPlan > Vertical { width: 90%; max-width: 120; height: auto; max-height: 85%;
        border: thick $primary; background: $surface; padding: 1 2; }
    ConfirmPlan VerticalScroll { height: auto; max-height: 30; }
    ConfirmPlan .title { text-style: bold; margin-bottom: 1; }
    ConfirmPlan .hint { color: $text-muted; margin-top: 1; }
    """

    def __init__(self, title: str, lines: list[str], skipped: list[str]) -> None:
        super().__init__()
        self.title_text, self.lines, self.skipped = title, lines, skipped

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(self.title_text, classes="title", markup=False)
            with VerticalScroll():
                for s in self.skipped:
                    yield Static(Text(f"skip  {s}", "yellow"))
                for ln in self.lines:
                    yield Static(Text(ln))
            yield Label("y apply · n cancel", classes="hint")

    def action_answer(self, ok: bool) -> None:
        self.dismiss(ok)


class TagPrompt(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    TagPrompt { align: center middle; }
    TagPrompt > Vertical { width: 95%; max-width: 70; height: auto;
        border: thick $primary; background: $surface; padding: 1 2; }
    """

    def __init__(self, count: int, current: list[str]) -> None:
        super().__init__()
        self.count, self.current = count, current

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(f"Tags for {self.count} item(s). Current: {', '.join(self.current) or '-'}", markup=False)
            yield Input(placeholder="audit daily -old   (prefix with - to remove)")

    @on(Input.Submitted)
    def submit(self, event: Input.Submitted) -> None:
        self.dismiss(event.value)

    def action_cancel(self) -> None:
        self.dismiss(None)


class EditScreen(ModalScreen[str | None]):
    """Edit one regular file in-app; saving still goes through a plan and Undo."""

    BINDINGS = [Binding("ctrl+s", "save", "Review save"), Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    EditScreen { align: center middle; }
    EditScreen > Vertical {
        width: 95%; max-width: 120; height: 92%; border: thick $primary; background: $surface; padding: 1 2;
    }
    EditScreen TextArea { height: 1fr; margin: 1 0; }
    EditScreen .hint { color: $text-muted; }
    EditScreen .buttons { height: auto; width: 100%; align: right middle; margin-top: 1; }
    EditScreen .buttons Button { margin-left: 1; min-width: 8; height: 1; padding: 0 1; }
    """

    def __init__(self, item: Item, text: str) -> None:
        super().__init__()
        self.item, self.text = item, text

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(f"Edit {self.item.name} · Ctrl+S reviews the save · Esc cancels", markup=False)
            try:
                yield TextArea(self.text, language="markdown", id="editor")
            except Exception:
                yield TextArea(self.text, id="editor")
            yield Label("Raw file editor. Saving checks the file has not changed, then records an undoable edit.",
                        classes="hint")
            with Horizontal(classes="buttons"):
                yield Button("Cancel", id="btn-cancel")
                yield Button("Save", variant="primary", id="btn-save")

    def on_mount(self) -> None:
        self.query_one("#editor", TextArea).focus()

    @on(Button.Pressed, "#btn-save")
    def on_save_button(self) -> None:
        self.action_save()

    @on(Button.Pressed, "#btn-cancel")
    def on_cancel_button(self) -> None:
        self.action_cancel()

    def action_save(self) -> None:
        self.dismiss(self.query_one("#editor", TextArea).text)

    def action_cancel(self) -> None:
        self.dismiss(None)


class MoreActionsModal(ModalScreen[str | None]):
    """Touch-friendly modal menu for secondary item actions."""

    BINDINGS = [Binding("escape,q", "dismiss(None)", "Cancel")]
    DEFAULT_CSS = """
    MoreActionsModal { align: center middle; }
    MoreActionsModal > Vertical { width: 95%; max-width: 50; height: auto; max-height: 80%;
        border: thick $primary; background: $surface; padding: 1 2; }
    MoreActionsModal OptionList { height: auto; max-height: 15; margin: 1 0; }
    """

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("Actions", classes="title")
            yield OptionList(
                Option("Disable item(s)", id="disable"),
                Option("Enable item(s)", id="enable"),
                Option("Delete item(s)", id="delete"),
                Option("Copy to scope…", id="copy"),
                Option("Move to scope…", id="move"),
                Option("Undo last change", id="undo"),
                Option("Doctor checks", id="doctor"),
                Option("Change history", id="history"),
                Option("Rescan deck", id="reload"),
                Option("Select / unselect all", id="select_all"),
                Option("Next theme", id="cycle_theme"),
                Option("Help", id="help"),
                Option("Quit", id="quit"),
                id="more-options",
            )
            yield Label("Tap an action · Esc to close", classes="hint")

    @on(OptionList.OptionSelected, "#more-options")
    def on_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(str(event.option.id))


class HelpScreen(ModalScreen[None]):
    """Task-oriented guide, then keys read from the app's bindings so they can't drift."""

    BINDINGS = [Binding("escape,question_mark,q", "dismiss(None)", "Close")]
    DEFAULT_CSS = """
    HelpScreen { align: center middle; }
    HelpScreen > VerticalScroll { width: 95%; max-width: 80; height: auto; max-height: 90%; border: thick $primary;
        background: $surface; padding: 1 2; }
    """

    def compose(self) -> ComposeResult:
        keys = Text()
        keys.append("Getting started\n", "bold")
        keys.append("Browse with the sidebar or type a name in Search. Search accepts words plus filters:\n")
        keys.append("  kind:skill  provider:codex  tag:review  enabled:no  warn:yes  fav:yes\n"
                    "  sync:attention  used:no\n\n", "cyan")
        keys.append("Work with items\n", "bold")
        keys.append("  Select one or more rows, then disable, enable, delete, favorite, tag, copy, move, or sync.\n")
        keys.append("  Copy creates a tracked copy. When a tracked copy changes, Sync shows its diff and lets you\n")
        keys.append("  push the source, pull the copy, or detach it without deleting either file.\n\n")
        keys.append("Stay safe\n", "bold")
        keys.append("  Every file-changing action shows a plan first; y applies it and n cancels it. Doctor finds\n")
        keys.append("  configuration problems. Undo reverses the newest completed change.\n\n")
        keys.append("Keys\n", "bold")
        for b in self.app.BINDINGS:
            label = self.app.get_key_display(b) if hasattr(self.app, "get_key_display") else b.key
            keys.append(f"  {label:<10}", "cyan")
            keys.append(f"{b.description}\n")
        keys.append("\nSymbols\n", "bold")
        use_ascii = platform.is_ascii_mode()
        symbols_list = [
            ("x" if use_ascii else "✗", "disabled"),
            ("*" if use_ascii else "★", "favorite"),
            ("!" if use_ascii else "⚠", "has warnings"),
            ("*" if use_ascii else "●", "selected"),
            *((
                ({"ok": "ok", "changed": "^", "edited": "*", "conflict": "!", "orphaned": "x"}.get(k, v[0])
                 if use_ascii else v[0]),
                f"tracked copy: {v[1]}"
            ) for k, v in sync.STATES.items())
        ]
        for sym, meaning in symbols_list:
            keys.append(f"  {sym:<10}", "cyan")
            keys.append(f"{meaning}\n")
        keys.append("\nPress esc or ? to close this guide.")
        with VerticalScroll():
            yield Static(keys)


class ScopePicker(ModalScreen[str | None]):
    """Pick a destination scope: global, a known project, or type a path."""

    BINDINGS = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    ScopePicker { align: center middle; }
    ScopePicker > Vertical { width: 95%; max-width: 80; height: auto; max-height: 80%; border: thick $primary;
        background: $surface; padding: 1 2; }
    ScopePicker OptionList { height: auto; max-height: 20; margin: 1 0; }
    """

    def __init__(self, verb: str, count: int, scopes: list[str]) -> None:
        super().__init__()
        self.verb, self.count, self.scopes = verb, count, scopes

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label(f"{self.verb.capitalize()} {self.count} item(s) to…", markup=False)
            yield OptionList(*[Option(Text(short(sc.removeprefix("project:"))), id=sc) for sc in self.scopes])
            yield Input(placeholder="…or type a project path, e.g. ~/Projects/repohub")

    @on(OptionList.OptionSelected)
    def picked(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)

    @on(Input.Submitted)
    def typed(self, event: Input.Submitted) -> None:
        try:
            self.dismiss(sync.parse_scope(event.value.strip()))
        except ValueError as e:
            self.notify(str(e), severity="error")

    def action_cancel(self) -> None:
        self.dismiss(None)


class ConflictScreen(Screen[str | None]):
    """A tracked copy that needs a decision: diff, then push / pull / detach."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Back"), Binding("p", "dismiss('push')", "Push source → copy"),
                Binding("l", "dismiss('pull')", "Pull copy → source"), Binding("x", "dismiss('detach')", "Detach")]
    DEFAULT_CSS = """
    ConflictScreen #what { padding: 1 2; background: $panel; }
    ConflictScreen VerticalScroll { padding: 0 1; }
    """

    def __init__(self, item: Item, text: str) -> None:
        super().__init__()
        self.item, self.text = item, text

    def compose(self) -> ComposeResult:
        from rich.syntax import Syntax

        state = self.item.extra.get("sync", "missing")
        yield Header()
        yield Static(Text(f"{sync.STATES[state][0]} {self.item.name} ({deck.scope_label(self.item)}): "
                          f"{sync.STATES[state][1]}\n"
                          f"a/ = source {self.item.extra.get('sync_source', '?')}   b/ = this copy"), id="what")
        with VerticalScroll():
            yield Static(Syntax(self.text, "diff", theme="ansi_dark", word_wrap=True))
        yield Footer()


class DoctorScreen(Screen[str | None]):
    """Findings table; Enter jumps to the item in the main view."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Back"), Binding("p", "probe", "Probe MCP servers"),
                Binding("i", "toggle_info", "Show/hide info")]

    def __init__(self, items: list[Item]) -> None:
        super().__init__()
        self.items, self.show_info, self.findings = items, False, []

    def compose(self) -> ComposeResult:
        yield Header()
        yield Label("Running checks…", id="doctor-summary")
        yield DataTable(id="findings", cursor_type="row", zebra_stripes=True)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one(DataTable).add_columns("level", "kind", "name", "problem")
        self.run_checks(False)

    @work(thread=True, exclusive=True)
    def run_checks(self, probe: bool) -> None:
        findings = health.doctor(self.items, probe)
        self.app.call_from_thread(self._show, findings, probe)

    def _show(self, findings: list[health.Finding], probe: bool) -> None:
        self.findings = findings
        table = self.query_one(DataTable)
        table.clear()
        colors = {"error": "red", "warn": "yellow", "info": "dim"}
        for n, f in enumerate(findings):
            if f.level == "info" and not self.show_info:
                continue
            table.add_row(Text(f.level, colors[f.level]), str(f.item.kind) if f.item else "",
                          Text(f.item.name if f.item else ""), Text(f.message), key=str(n))
        counts = {lvl: sum(f.level == lvl for f in findings) for lvl in colors}
        probed = "  (MCP servers probed)" if probe else "  (p to probe MCP servers)"
        self.query_one("#doctor-summary", Label).update(
            f"{counts['error']} errors · {counts['warn']} warnings · {counts['info']} info{probed}")

    def action_probe(self) -> None:
        self.query_one("#doctor-summary", Label).update("Probing MCP servers…")
        self.run_checks(True)

    def action_toggle_info(self) -> None:
        self.show_info = not self.show_info
        self._show(self.findings, False)

    @on(DataTable.RowSelected)
    def jump(self, event: DataTable.RowSelected) -> None:
        f = self.findings[int(event.row_key.value)]
        self.dismiss(f.item.id if f.item else None)


class HistoryScreen(Screen[None]):
    BINDINGS = [Binding("escape", "dismiss(None)", "Back")]

    def compose(self) -> ComposeResult:
        yield Header()
        table = DataTable(cursor_type="row", zebra_stripes=True)
        table.add_columns("when", "change", "actions")
        for e in reversed(planmod.history()):
            at = e["at"]
            when = f"{at[:4]}-{at[4:6]}-{at[6:8]} {at[9:11]}:{at[11:13]}:{at[13:15]}"
            table.add_row(when, Text(e["summary"]), str(len(_visible(e["actions"]))))
        yield table if table.row_count else Label("No changes yet.")
        yield Footer()


class ItemTable(DataTable):
    def on_resize(self, *args, **kwargs) -> None:
        self.app.call_after_refresh(self.app._fit_columns)


class AgentDeckApp(App):
    TITLE = "agentdeck"
    SUB_TITLE = ""
    CSS = """
    #mobile-tabs { display: none; }
    #mobile-actions { display: none; }
    #main-container { layout: horizontal; height: 1fr; }
    #nav { width: 30; border-right: solid $panel; }
    #content-pane { width: 1fr; height: 1fr; }
    #search { margin: 0 1; }
    #table { height: 1fr; }
    #preview { height: 40%; border-top: solid $panel; padding: 0 1; }
    #meta { margin-bottom: 1; }

    /* Short height (keyboard active or landscape) */
    .short #preview { display: none; }
    .short #mobile-actions { display: none; }

    /* Narrow mode (< 80 columns) */
    .narrow #mobile-tabs { display: block; }
    .narrow #mobile-actions { display: block; height: auto; margin: 0 1; }
    .narrow .action-row { height: 1; margin-bottom: 0; align: left middle; }
    .narrow .touch-btn {
        min-width: 6;
        height: 1;
        border: none;
        background: $panel;
        color: $text;
        padding: 0 1;
        margin: 0 1 0 0;
    }
    .narrow .touch-btn:focus, .narrow .touch-btn:hover {
        background: $primary;
        color: $text;
    }
    /* 1fr widths lose the siblings' side margins (#mobile-actions, #search), leaving a dead strip on a phone */
    .narrow #main-container, .narrow #table { width: 100%; }
    .narrow #main-container { layout: vertical; }

    .narrow.view-items #nav { display: none; }
    .narrow.view-items #content-pane { display: block; width: 1fr; height: 1fr; }
    .narrow.view-items #search { display: block; }
    .narrow.view-items #table { display: block; height: 1fr; }
    .narrow.view-items #preview { display: none; }

    .narrow.view-nav #mobile-actions { display: none; }
    .narrow.view-nav #nav { display: block; width: 1fr; height: 1fr; border-right: none; }
    .narrow.view-nav #content-pane { display: none; }

    .narrow.view-preview #nav { display: none; }
    .narrow.view-preview #content-pane { display: block; width: 1fr; height: 1fr; }
    .narrow.view-preview #search { display: none; }
    .narrow.view-preview #table { display: none; }
    .narrow.view-preview #preview { display: block; height: 1fr; border-top: none; }

    /* Dialogs on narrow/short screens. These live here, not in each screen's DEFAULT_CSS: that CSS is scoped
       to the screen, so a selector starting with the app's .narrow/.short class never matches there. */
    .narrow ConfirmPlan VerticalScroll, .short ConfirmPlan VerticalScroll { max-height: 45vh; }
    .narrow ConfirmPlan > Vertical { width: 98%; padding: 1 1; }
    .narrow TagPrompt > Vertical { width: 98%; padding: 1 1; }
    .narrow EditScreen > Vertical { width: 98%; height: 96%; padding: 1 1; }
    .narrow EditScreen Label { width: 100%; }  /* wrap instead of running off the right edge */
    .narrow EditScreen .buttons Button { min-width: 7; height: 1; padding: 0 1; }
    /* a fixed max-height outgrows the dialog on a phone, clipping the last options; scroll inside it instead */
    .narrow MoreActionsModal OptionList, .short MoreActionsModal OptionList { max-height: 40vh; }
    .narrow MoreActionsModal > Vertical { width: 98%; padding: 1 1; }
    .narrow HelpScreen > VerticalScroll { width: 98%; padding: 1 1; }
    .narrow ScopePicker OptionList, .short ScopePicker OptionList { max-height: 30vh; }
    .narrow ScopePicker > Vertical { width: 98%; padding: 1 1; }
    .narrow ConflictScreen #what { padding: 1 1; }
    """
    BINDINGS = [
        Binding("slash", "focus_search", "Search"),
        Binding("space", "toggle_select", "Select"),
        Binding("a", "select_all", "Select all"),
        Binding("escape", "clear", "Clear", show=False),
        Binding("d", "act('disable')", "Disable"),
        Binding("e", "act('enable')", "Enable"),
        Binding("x", "act('delete')", "Delete"),
        Binding("c", "copy('copy')", "Copy to"),
        Binding("m", "copy('move')", "Move to"),
        Binding("s", "sync", "Sync"),
        Binding("t", "tag", "Tag"),
        Binding("f", "favorite", "Fav"),
        Binding("o", "open", "Edit"),
        Binding("u", "undo", "Undo"),
        Binding("D", "doctor", "Doctor"),
        Binding("H", "history", "History"),
        Binding("r", "reload", "Rescan", show=False),
        Binding("f7", "cycle_theme", "Theme", show=False),
        Binding("T", "cycle_theme", "Theme", show=False),
        Binding("v", "cycle_view", "View", show=False),
        Binding("b", "toggle_nav", "Sidebar", show=False),
        Binding("1", "switch_view('items')", "Items", show=False),
        Binding("2", "switch_view('nav')", "Filters", show=False),
        Binding("3", "switch_view('preview')", "Detail", show=False),
        Binding("y", "copy_item", "Copy info", show=False),
        Binding("question_mark", "help", "Help"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.items: list[Item] = []
        self.by_id: dict[str, Item] = {}
        self.shown: list[Item] = []
        self.selected: set[str] = set()
        self.nav_filter = ""

    # ------------------------------------------------------------ layout

    def compose(self) -> ComposeResult:
        yield Header()
        yield Tabs(
            Tab("Items", id="tab-items"),
            Tab("Filters", id="tab-nav"),
            Tab("Detail", id="tab-preview"),
            id="mobile-tabs",
        )
        with Vertical(id="mobile-actions"):
            with Horizontal(classes="action-row"):
                sel_btn = Button("Sel", id="action-sel", classes="touch-btn")
                sel_btn.tooltip = "Select item"
                yield sel_btn
                tag_btn = Button("Tag", id="action-tag", classes="touch-btn")
                tag_btn.tooltip = "Add tags"
                yield tag_btn
                fav_btn = Button("Fav", id="action-fav", classes="touch-btn")
                fav_btn.tooltip = "Toggle favorite"
                yield fav_btn
                sync_btn = Button("Sync", id="action-sync", classes="touch-btn")
                sync_btn.tooltip = "Sync item"
                yield sync_btn
            with Horizontal(classes="action-row"):
                edit_btn = Button("Edit", id="action-edit", classes="touch-btn")
                edit_btn.tooltip = "Edit item"
                yield edit_btn
                doc_btn = Button("Doc", id="action-doc", classes="touch-btn")
                doc_btn.tooltip = "View documentation"
                yield doc_btn
                copy_btn = Button("Copy", id="action-copy", classes="touch-btn")
                copy_btn.tooltip = "Copy item"
                yield copy_btn
                more_btn = Button("More▾", id="action-more", classes="touch-btn")
                more_btn.tooltip = "More actions"
                yield more_btn
        with Horizontal(id="main-container"):
            yield OptionList(id="nav")
            with Vertical(id="content-pane"):
                yield Input(placeholder="/ search  ·  filters: kind: scope: tag: enabled: warn: fav:", id="search")
                yield ItemTable(id="table", cursor_type="row", zebra_stripes=True)
                with VerticalScroll(id="preview"):
                    yield Static(id="meta")
                    yield Markdown(id="body")
        yield Footer()

    def on_mount(self) -> None:
        self.register_theme(DEEP_SPACE)
        theme = deck.prefs().get("theme")
        if theme in THEMES:
            self.theme = theme

        # Set initial layout classes based on terminal size
        cols, rows = self.size.width, self.size.height
        self.set_class(platform.is_narrow(cols), "narrow")
        self.set_class(platform.is_short(rows), "short")
        self.set_class(platform.is_compact(cols), "compact")
        self.add_class("view-items")
        if platform.is_narrow(cols) or platform.is_short(rows):
            self.query_one("#search", Input).placeholder = "/ search"

        table = self.query_one("#table", DataTable)
        for label, width in ((" ", 1), (" ", 1), ("kind", 7), ("name", 34), ("scope", 28), ("description", 40)):
            table.add_column(label, width=width)
        self.query_one("#table").loading = True
        self.reload()

    def on_resize(self, event: Resize) -> None:
        cols, rows = event.size.width, event.size.height
        self.set_class(platform.is_narrow(cols), "narrow")
        self.set_class(platform.is_short(rows), "short")
        self.set_class(platform.is_compact(cols), "compact")
        if not (self.has_class("view-items") or self.has_class("view-nav") or self.has_class("view-preview")):
            self.add_class("view-items")
        search = self.query_one("#search", Input)
        if platform.is_narrow(cols) or platform.is_short(rows):
            search.placeholder = "/ search"
        else:
            search.placeholder = "/ search  ·  filters: kind: scope: tag: enabled: warn: fav:"
        self.call_after_refresh(self._fit_columns)

    def _fit_columns(self) -> None:
        """Adjust column widths responsively according to available width."""
        table = self.query_one("#table", DataTable)
        cols = table.ordered_columns
        if len(cols) == 6:
            # a hidden table (other mobile view) has no region yet; assume it will get the screen minus its scrollbar
            width = table.scrollable_content_region.width or self.size.width - 2
            # (fixed widths, flexible column, its minimum); None is the flexible one, 0 hides a column
            if platform.is_tiny(width):
                widths, flex_min = [1, 1, 0, None, 0, 0], 8
            elif platform.is_compact(width):
                widths, flex_min = [1, 1, 5, None, 0, 0], 8
            elif platform.is_narrow(width):
                widths, flex_min = [1, 1, 6, 20, 14, None], 0
            else:
                widths, flex_min = [1, 1, 7, 34, 28, None], 20
            # every column, even a hidden one, still draws its cell padding
            rest = width - sum(w or 0 for w in widths) - 2 * table.cell_padding * len(cols)
            for col, w in zip(cols, widths, strict=False):
                col.width = max(flex_min, rest) if w is None else w
            table._require_update_dimensions = True  # no public API: re-measure so the scroll extent matches
            table.refresh()

    MAIN_ONLY = {"help", "focus_search", "toggle_select", "select_all", "clear", "act", "copy", "sync", "tag",
                 "favorite", "open", "undo", "doctor", "history", "reload", "cycle_theme", "cycle_view",
                 "toggle_nav", "switch_view", "copy_item", "show_more_actions"}

    def check_action(self, action: str, parameters: tuple) -> bool | None:
        """Main-view shortcuts only work on the main view, never under a dialog or on Doctor/History."""
        return action not in self.MAIN_ONLY or len(self.screen_stack) == 1

    # ------------------------------------------------------------ data

    @work(thread=True, exclusive=True)
    def reload(self) -> None:
        items = deck.load()
        self.call_from_thread(self._loaded, items)

    def _loaded(self, items: list[Item]) -> None:
        self.items, self.by_id = items, {i.id: i for i in items}
        self.selected &= self.by_id.keys()
        self.query_one("#table").loading = False
        self._fill_nav()
        self.refilter()
        self.call_after_refresh(self._fit_columns)

    def _fill_nav(self) -> None:
        nav = self.query_one("#nav", OptionList)
        keep = nav.highlighted
        nav.clear_options()
        for q, label in deck.NAV:
            q = q or "all"
            if q == "fav:yes":
                nav.add_option(None)
            n = len(self.items) if q == "all" else len(deck.search(self.items, q))
            nav.add_option(Option(Text(f"{label:<17}{n:>5}"), id=q))
        nav.add_option(None)
        for t, n in deck.tag_counts(self.items).most_common(30):
            nav.add_option(Option(Text(f"#{t[:15]:<16}{n:>5}"), id=f"tag:{t}"))
        nav.highlighted = keep if keep is not None else 0

    def refilter(self) -> None:
        text = self.query_one("#search", Input).value
        self.shown = deck.search(self.items, f"{self.nav_filter} {text}".strip()) if (
            self.nav_filter or text.strip()) else sorted(self.items, key=lambda i: (i.kind, i.name))
        table = self.query_one("#table", DataTable)
        cur = self._current()
        table.clear()
        for i in self.shown:
            table.add_row(self._sel(i), _mark(i), str(i.kind), Text(i.name, overflow="ellipsis"),
                          Text(deck.scope_label(i), overflow="ellipsis"), Text(i.description[:300]), key=i.id)
        if cur and cur.id in table.rows:
            table.move_cursor(row=table.get_row_index(cur.id))
        self._update_title()
        self._preview()

    def _sel(self, i: Item) -> Text:
        if i.id in self.selected:
            sym = "*" if platform.is_ascii_mode() else "●"
            style = "default" if platform.get_color_mode() == "mono" else "bold"
            return Text(sym, style)
        return Text(" ")

    def _update_title(self) -> None:
        sel = f" · {len(self.selected)} selected" if self.selected else ""
        self.sub_title = f"{len(self.shown)} of {len(self.items)}{sel}"

    def _current(self) -> Item | None:
        table = self.query_one("#table", DataTable)
        if not table.row_count:
            return None
        key = table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
        return self.by_id.get(key)

    def _targets(self) -> list[Item]:
        if self.selected:
            return [self.by_id[i] for i in self.selected if i in self.by_id]
        cur = self._current()
        return [cur] if cur else []

    # ------------------------------------------------------------ events

    @on(OptionList.OptionHighlighted, "#nav")
    def nav_changed(self, event: OptionList.OptionHighlighted) -> None:
        q = event.option.id or "all"
        self.nav_filter = "" if q == "all" else q
        if self.items:
            self.refilter()

    @on(OptionList.OptionSelected, "#nav")
    def nav_selected(self, event: OptionList.OptionSelected) -> None:
        if self.has_class("narrow"):
            self.action_switch_view("items")

    @on(Tabs.TabActivated, "#mobile-tabs")
    def mobile_tab_activated(self, event: Tabs.TabActivated) -> None:
        view = (event.tab.id or "").removeprefix("tab-")
        # switch_view sets tabs.active itself; ignore that echo or it steals focus back (e.g. from search)
        if view in ("items", "nav", "preview") and not self.has_class(f"view-{view}"):
            self.action_switch_view(view)

    @on(Button.Pressed)
    def handle_touch_button(self, event: Button.Pressed) -> None:
        bid = event.button.id
        if bid == "action-sel":
            self.action_toggle_select()
        elif bid == "action-tag":
            self.action_tag()
        elif bid == "action-fav":
            self.action_favorite()
        elif bid == "action-sync":
            self.action_sync()
        elif bid == "action-edit":
            self.action_open()
        elif bid == "action-doc":
            self.action_doctor()
        elif bid == "action-copy":
            self.action_copy_item()
        elif bid == "action-more":
            self.action_show_more_actions()

    @on(Input.Changed, "#search")
    def search_changed(self) -> None:
        self.refilter()

    @on(Input.Submitted, "#search")
    def search_submitted(self) -> None:
        self.query_one("#table").focus()

    @on(DataTable.RowHighlighted, "#table")
    def row_changed(self) -> None:
        self._preview()

    def _preview(self) -> None:
        item = self._current()
        meta, body = self.query_one("#meta", Static), self.query_one("#body", Markdown)
        if not item:
            meta.update(Text("No items match.", "dim"))
            body.update("")
            return
        t = Text()
        t.append(item.name, "bold")
        t.append("   ")
        t.append(f"{item.id}\n", "dim")
        rows = [("path", short(item.path)), ("scope", deck.scope_label(item)),
                ("state", "disabled" if not item.enabled else "read-only" if item.readonly else "enabled"),
                ("tags", ", ".join(item.extra.get("tags", [])) or "-")]
        if used := deck.usage_text(item):
            rows.append(("used", used))
        if link := item.extra.get("link"):
            rows.append(("links to", short(link)))
        if state := item.extra.get("sync"):
            sym, meaning = sync.STATES[state]
            rows.append(("copy of", f"{item.extra.get('sync_source')}  {sym} {meaning}"))
        if copies := item.extra.get("copies"):
            recs = sync.records()
            rows.append(("copies", ", ".join(sync.target_label(recs[c])
                                             for c in copies if c in recs)))
        for k, v in rows:
            t.append(f"{k:<10}", "cyan")
            t.append(f"{v}\n")
        for w in item.warnings:
            t.append(f"⚠ {w}\n", "yellow")
        if item.description:
            t.append(f"\n{item.description}", "italic")
        meta.update(t)
        body.update(deck.preview(item))

    # ------------------------------------------------------------ actions

    def action_cycle_view(self) -> None:
        views = ["items", "nav", "preview"]
        current = "items"
        for v in views:
            if self.has_class(f"view-{v}"):
                current = v
                break
        nxt = views[(views.index(current) + 1) % len(views)]
        self.action_switch_view(nxt)

    def action_toggle_nav(self) -> None:
        if self.has_class("view-nav"):
            self.action_switch_view("items")
        else:
            self.action_switch_view("nav")

    def action_switch_view(self, view: str) -> None:
        if view not in ("items", "nav", "preview"):
            return
        self.remove_class("view-items", "view-nav", "view-preview")
        self.add_class(f"view-{view}")
        tabs = self.query_one("#mobile-tabs", Tabs)
        target = f"tab-{view}"
        if tabs.active != target:
            tabs.active = target
        if view == "items":
            self.query_one("#table", DataTable).focus()
        elif view == "nav":
            self.query_one("#nav", OptionList).focus()
        elif view == "preview":
            self.query_one("#preview", VerticalScroll).focus()

    def action_copy_item(self) -> None:
        item = self._current()
        if not item:
            self.notify("No item selected.")
            return
        text = str(item.path)
        self.copy_to_clipboard(text)  # OSC 52 through Textual's driver; raw stdout writes would garble the screen
        self._copy_external(text)
        self.notify(f"Copied {item.name} path: {short(text)}")

    @work(thread=True, group="clipboard")
    def _copy_external(self, text: str) -> None:
        # termux-clipboard-set / wl-copy / xclip for terminals without OSC 52; can block for seconds, so off the UI
        platform.copy_to_clipboard(text, osc52=False)

    def action_show_more_actions(self) -> None:
        def on_chosen(choice: str | None) -> None:
            if not choice:
                return
            if choice == "disable":
                self.action_act("disable")
            elif choice == "enable":
                self.action_act("enable")
            elif choice == "delete":
                self.action_act("delete")
            elif choice == "copy":
                self.action_copy("copy")
            elif choice == "move":
                self.action_copy("move")
            elif choice == "undo":
                self.action_undo()
            elif choice == "doctor":
                self.action_doctor()
            elif choice == "history":
                self.action_history()
            elif choice == "reload":
                self.action_reload()
            elif choice == "select_all":
                self.action_select_all()
            elif choice == "cycle_theme":
                self.action_cycle_theme()
            elif choice == "help":
                self.action_help()
            elif choice == "quit":
                self.exit()

        self.push_screen(MoreActionsModal(), on_chosen)

    def action_focus_search(self) -> None:
        if self.has_class("narrow") and not self.has_class("view-items"):
            self.action_switch_view("items")
        self.query_one("#search", Input).focus()

    def action_clear(self) -> None:
        if self.has_class("narrow") and not self.has_class("view-items"):
            self.action_switch_view("items")
            return
        search = self.query_one("#search", Input)
        if self.selected:
            self.selected.clear()
            self.refilter()
        elif search.value:
            search.value = ""
        self.query_one("#table").focus()

    def action_toggle_select(self) -> None:
        item = self._current()
        if not item:
            return
        self.selected ^= {item.id}
        table = self.query_one("#table", DataTable)
        table.update_cell(item.id, table.ordered_columns[0].key, self._sel(item))
        self._update_title()
        table.action_cursor_down()

    def action_select_all(self) -> None:
        ids = {i.id for i in self.shown}
        self.selected = self.selected - ids if ids <= self.selected else self.selected | ids
        self.refilter()

    def _apply(self, p: planmod.Plan, title: str | None = None) -> None:
        if not p.actions:
            self.notify("\n".join(p.skipped) or "Nothing to do.", severity="warning")
            return
        lines = [planmod.describe(a) for a in _visible(p.actions)]

        def done(ok: bool | None) -> None:
            if not ok:
                return
            try:
                planmod.apply(p)
            except planmod.ApplyError as e:
                self.notify(f"Nothing changed: {e}", severity="error", timeout=20)
                return
            self.selected.clear()
            self.notify(f"{p.summary}. Press u to undo.")
            self.reload()

        self.push_screen(ConfirmPlan(title or f"Plan: {p.summary}", lines, p.skipped), done)

    def action_act(self, verb: str) -> None:
        targets = self._targets()
        if targets:
            self._apply(deck.plan(verb, targets))

    def action_copy(self, verb: str) -> None:
        targets = self._targets()
        if not targets:
            return
        scopes = deck.destinations(self.items)

        def done(scope: str | None) -> None:
            if scope:
                self._apply(sync.plan_copy(self.items, targets, scope, move=verb == "move"))

        self.push_screen(ScopePicker(verb, len(targets), scopes), done)

    def action_sync(self) -> None:
        targets = [i for i in self._targets() if "sync" in i.extra]
        if not targets:
            self.notify("Not a tracked copy. Use c to copy something to another scope first.", severity="warning")
            return
        needs_choice = [i for i in targets if i.extra["sync"] not in ("ok", "changed")]
        if len(targets) > 1 or not needs_choice:
            self._apply(sync.plan_sync(self.items, targets, "push"))
            return
        item = needs_choice[0]

        def done(direction: str | None) -> None:
            if direction:
                self._apply(sync.plan_sync(self.items, [item], direction, force=True))

        self.push_screen(ConflictScreen(item, sync.diff(self.items, item)), done)

    def action_tag(self) -> None:
        targets = self._targets()
        if not targets:
            return
        current = sorted({t for i in targets for t in i.extra.get("tags", [])})

        def done(value: str | None) -> None:
            if not value:
                return
            words = value.split()
            add = [w.lstrip("+") for w in words if not w.startswith("-")]
            remove = [w[1:] for w in words if w.startswith("-")]
            p = deck.plan_tags(targets, add, remove)
            if p.actions:
                self._apply(p)

        self.push_screen(TagPrompt(len(targets), current), done)

    def action_favorite(self) -> None:
        targets = self._targets()
        if targets:
            on = not all(i.extra.get("favorite") for i in targets)
            self._apply(deck.plan_favorite(targets, on))

    def action_open(self) -> None:
        item = self._current()
        if not item:
            return
        path = deck.editable_path(item)
        if not path:
            self.notify("This item is read-only or needs a dedicated configuration editor.", severity="warning")
            return
        try:
            original = path.read_text()
        except OSError as e:
            self.notify(f"Couldn't open {short(path)} ({e}).", severity="error", timeout=20)
            return

        def done(content: str | None) -> None:
            if content is None or content == original:
                return
            p = planmod.Plan(summary=f"edit {item.name}")
            p.replace(path, original, content)
            self._apply(p, title=f"Review edit: {item.name}")

        self.push_screen(EditScreen(item, original), done)

    def action_undo(self) -> None:
        entries = planmod.history()
        if not entries:
            self.notify("Nothing to undo.")
            return
        last = entries[-1]
        lines = [planmod.describe(planmod.invert(a)) for a in reversed(_visible(last["actions"]))]

        def done(ok: bool | None) -> None:
            if not ok:
                return
            try:
                planmod.undo()
            except planmod.ApplyError as e:
                self.notify(f"Nothing changed: {e}", severity="error", timeout=20)
                return
            self.notify(f"Undid: {last['summary']}")
            self.reload()

        self.push_screen(ConfirmPlan(f"Undo: {last['summary']}", lines, []), done)

    def action_doctor(self) -> None:
        def done(item_id: str | None) -> None:
            if item_id and item_id in self.by_id:
                self.query_one("#search", Input).value = ""
                self.query_one("#nav", OptionList).highlighted = 0
                self.nav_filter = ""
                self.refilter()
                table = self.query_one("#table", DataTable)
                table.move_cursor(row=table.get_row_index(item_id))
                table.focus()

        self.push_screen(DoctorScreen(self.items), done)

    def action_help(self) -> None:
        self.push_screen(HelpScreen())

    def action_history(self) -> None:
        self.push_screen(HistoryScreen())

    def action_reload(self) -> None:
        self.reload()

    def action_cycle_theme(self) -> None:
        self.theme = THEMES[(THEMES.index(self.theme) + 1) % len(THEMES)] if self.theme in THEMES else THEMES[0]

    def watch_theme(self, theme: str) -> None:
        if theme in THEMES and deck.prefs().get("theme", THEMES[0]) != theme:
            deck.set_pref("theme", theme)


def run() -> None:
    AgentDeckApp().run()
