"""The tour's script: one ``Step`` per thing a user can see or do.

The catalogue is data. Host facts (views, shortcuts, settings, dashboard cards) are built from the
same tables the window uses, so a new view or setting cannot be added without the tour noticing:
``tests/test_tour.py`` fails when a view, a window shortcut or an editable setting has no step.
Guest widgets (agentdeck's Deck, Hexmind's Room) are described from their public structure and
located by accessible name, so a guest that changes a name degrades to a centred bubble, never
to an error.

A step may carry ``setup`` actions run before it is shown, e.g. ``("view", "deck")`` switches the
view and ``("deck_tab", "Chains")`` opens a guest's tab, so the thing being explained is on screen.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from aether.config.settings import SettingsDef

HELP_KEY = "F1"

# F1 opens the tour at the first step of the view you are looking at.
CONTEXT_STEP_IDS = {"dashboard": "dash", "room": "room", "deck": "deck", "mimir": "mimir", "workspace": "ws",
                    "config": "config", "map": "map", "mcp": "mcp"}

# What each editable setting does. A new setting without an entry here fails the tour's tests.
SETTING_HELP: dict[str, str] = {
    "inbox_folder": "A folder to watch, such as <code>~/Downloads</code>. Each new file there is offered a "
                    "home; nothing moves without a plan. Empty switches it off.",
    "watch_agent_files": "Notices a new instruction file, skill or agent left in your home folder, Desktop or "
                         "Downloads. It only lists it.",
    "workspace_root": "The project folder. The bar shows it (and its git branch) at once. The Explorer "
                      "opens it the next time Aether starts. Type a path; <code>~</code> means your home "
                      "folder. A path that does not exist shows an error toast and an empty Explorer.",
    "current_theme": "The colour palette for the whole window, including the guests. Pick one and the "
                     "preview underneath shows the colours before you press OK. Every palette is tested for "
                     "readable contrast.",
    "font_sans": "The interface font (labels, tabs, buttons). Any installed family name works; an "
                 "unknown name falls back to the system sans.",
    "font_mono": "The font for the editor, the terminal and code. Use a monospaced family so terminal "
                 "columns line up.",
    "font_size_mono": "The size of the editor and terminal text, from 8 to 36.",
    "glass": "Translucent panes over the aurora wallpaper. Off gives solid, flat panes, which is "
             "easier on a slow GPU or in bright light.",
    "animations": "The shimmer on the active pill, the toast slide and the breathing glow on the "
                  "focused pane. Off makes everything hold still.",
    "action_animations": "Short movement after you do something on the Map: boxes glide, a folder zooms "
                         "open, and whatever changed pulses once. Separate from the ambient effects.",
}


@dataclass(frozen=True)
class Step:
    id: str
    section: str
    title: str
    body: str  # small rich text: <b>, <code>, <br>
    anchor: str | None = None  # see anchors.py; None centres the bubble
    keys: tuple[tuple[str, str], ...] = ()  # (key, what it does) shown under the text
    setup: tuple[tuple[str, str], ...] = ()  # actions run before the step is shown
    view: str | None = None  # the view this step belongs to (switched to first)


def _b(*lines: str) -> str:
    return "<br>".join(lines)


def build_steps(view_meta: dict[str, tuple[str, str, str]], schema: dict[str, list[SettingsDef]],
                app_state_keys: frozenset[str] | set[str]) -> list[Step]:
    S: list[Step] = []
    add = S.append

    # ---- 1. welcome ---------------------------------------------------------------------------
    add(Step("welcome", "Welcome", "Welcome to Aether",
             _b("Aether is one window for your whole AI setup: a <b>Dashboard</b> of what is running, "
                "a team <b>Room</b>, a toolkit <b>Deck</b>, the <b>Mímir</b> safety firewall and a "
                "<b>Workspace</b> with an editor and a terminal.",
                "This tour visits every part of the window and every control. A bubble points at the "
                "thing it explains, and the rest of the window is dimmed."),
             keys=(("→  Enter  Space", "next step"), ("←  Backspace", "previous step"),
                   ("Home / End", "first / last step"), ("Esc", "leave the tour"),
                   (HELP_KEY, "open the tour at the view you are in"),
                   ("Help pill", "open the tour from the beginning"))))
    add(Step("tour-controls", "Welcome", "Driving the tour",
             _b("Use <b>Next</b> and <b>Back</b>, or the keys below. The <b>Jump to</b> list skips to a "
                "section, so you can come back later for just the Workspace or just the Deck.",
                "Nothing you do in the tour changes your files or settings. It switches tabs so that "
                "what it explains is on screen."),
             keys=(("Esc", "close"), ("Jump to", "pick a section"))))

    # ---- 2. window anatomy --------------------------------------------------------------------
    add(Step("rail", "The window", "The navigation rail",
             _b("The rail on the left switches views. The glowing pill is where you are. The number "
                "on the right of each pill is its shortcut. Aether remembers your last view and "
                "reopens it next time.",
                "Tab moves between the pills, and Enter or Space opens one; a dashed ring shows the "
                "keyboard focus."),
             anchor="rail", view="dashboard"))
    for i, (vid, (rune, name, tip)) in enumerate(view_meta.items(), start=1):
        add(Step(f"rail-{vid}", "The window", f"{rune}  {name}",
                 _b(tip.rsplit(" (", 1)[0] + ".", f"Open it by clicking the pill or pressing <b>Alt+{i}</b>."),
                 anchor=f"rail:{vid}", keys=((f"Alt+{i}", f"open {name}"),)))
    add(Step("rail-help", "The window", "Help",
             _b("This pill starts the tour from the beginning. <b>F1</b>, the key shown on it, "
                "starts it at the part of the window you are in, so pressing F1 in the Deck opens "
                "the Deck section."),
             anchor="rail:help", keys=((HELP_KEY, "tour at the current view"),)))
    add(Step("palette", "The window", "Command palette",
             _b("<b>Ctrl+P</b> opens a box you type into. Type a few words and press Enter: "
                "<code>go dec</code> switches to the Deck, <code>settings</code> opens Settings, "
                "<code>tour work</code> jumps to the Workspace part of this tour. Type two or more "
                "letters of a file name to open any file in your workspace folder. "
                "Every word you type must match. Esc closes it."),
             keys=(("Ctrl+P", "open or close the palette"), ("↑ ↓", "choose"), ("Enter", "run"),
                   ("Esc", "close"))))
    add(Step("rail-settings", "The window", "Settings pill",
             _b("Opens Aether's settings (covered in the Settings section at the end of the tour)."),
             anchor="rail:settings", keys=(("Ctrl+,", "open settings"),)))
    add(Step("bar", "The window", "The powerline bar",
             _b("The strip along the bottom shows where you are, from left to right:",
                "<b>view</b> (the gold segment), the <b>git branch</b> of your workspace folder "
                "(read from <code>.git/HEAD</code>, so it appears only for a git folder), "
                "the <b>workspace root</b> path, the <b>theme</b> name and this <b>host</b> "
                "(machine name and CPU)."),
             anchor="bar"))
    add(Step("bar-theme", "The window", "Theme segment",
             _b("The theme segment is a button: click it to open Settings and change the palette."),
             anchor="bar:theme"))
    add(Step("toast", "The window", "Toasts",
             _b("Short messages slide in at the top right for about 2.5 seconds, then drain away. A gold "
                "badge is information, green is success and red is an error, for example "
                "<i>Could not open /path</i> or <i>Workspace root not found</i>."),
             anchor="toast", setup=(("toast", "This is a toast: it appears, then drains away."),)))
    add(Step("panes", "The window", "Panes and focus",
             _b("Every section sits in a glass pane with a title bar. The pane you are working in "
                "glows and its three dots light up; the others dim. Click inside a pane to focus it."),
             anchor="view:current"))

    # ---- 3. dashboard -------------------------------------------------------------------------
    add(Step("dash", "Dashboard", "Dashboard: your setup at a glance",
             _b("Eight cards, one per data source. Each loads on its own, so one source being down "
                "never blocks the others. Cards refresh by themselves every 15 seconds while this "
                "view is open, and again each time you switch back to it. Text in a card can be "
                "selected and copied."),
             anchor="view:current", view="dashboard", setup=(("view", "dashboard"),)))
    add(Step("dash-review", "Dashboard", "Needs review",
             _b("Everything waiting on you, read-only, in one place: a Hexmind plan waiting for "
                "approval, Mímir's flagged and quarantined items, and your open, non-draft pull "
                "requests once you press <b>Check PRs</b>. Nothing here approves, merges or "
                "dispatches anything; every name is a link to where you act."),
             anchor="card:Needs review", view="dashboard"))
    add(Step("dash-fleet", "Dashboard", "Fleet",
             _b("Your machines from the armory host registry: name, kind, CPU and package manager, "
                "then item counts by kind, MCP servers and when the inventory snapshot was taken. "
                "A host with no snapshot says so."),
             anchor="card:Fleet", view="dashboard"))
    add(Step("dash-security", "Dashboard", "Security · Mímir",
             _b("Flags raised, items quarantined, journal entries and agents running, plus the first "
                "few flag messages. <b>Open</b> jumps to the Mímir view."),
             anchor="card:Security · Mímir", view="dashboard"))
    add(Step("dash-agents", "Dashboard", "Agents · Hexmind",
             _b("The team lead, whether it is busy or idle, the model backend, member count, active "
                "tasks, whether peer audit is on, and any plan waiting for your approval. "
                "<b>Open</b> jumps to the Room."),
             anchor="card:Agents · Hexmind", view="dashboard"))
    add(Step("dash-skills", "Dashboard", "Skills",
             _b("Totals of skills, agents and commands by kind, how many are verified clean or "
                "enhanced, audit counts by severity (error, high, medium) and the skill families. "
                "<b>Open</b> jumps to the Deck."),
             anchor="card:Skills", view="dashboard"))
    add(Step("dash-sets", "Dashboard", "Skill sets",
             _b("Each rip-it-apart set and how many of its skills each tool on this device has, then each "
                "device's last inventory snapshot. An asterisk means some copies differ from the repository. "
                "<b>Which skills…</b> lists them one by one. Nothing is synced from here."),
             anchor="card:Skill sets", view="dashboard"))
    add(Step("dash-activity", "Dashboard", "Activity",
             _b("The newest moves made by Aether, recent commits in your repositories and Mímir's journal, "
                "newest first. Hexmind keeps no history to show."),
             anchor="card:Activity", view="dashboard"))
    add(Step("dash-repos", "Dashboard", "Repos",
             _b("Every repository under your projects folder that needs something: uncommitted files, commits "
                "to push or pull, or a failing build. The rest are only counted. <b>Check CI</b> asks GitHub, "
                "through <code>gh</code>, for each branch's newest run; nothing is sent to GitHub until you "
                "press it."),
             anchor="card:Repos", view="dashboard"))
    add(Step("dash-links", "Dashboard", "Click a name to go there",
             _b("Underlined names are links: a repository opens in the Map, a device in the Deck's device list, "
                "a skill set in its own list, and a security flag or a task in the view that handles it."),
             anchor="card:Repos", view="dashboard"))
    add(Step("dash-states", "Dashboard", "When a card says “unavailable”",
             _b("That source did not answer: Mímir or Hexmind may not be running, or a path is "
                "missing. The card shows the reason and a <b>Retry</b> button. Everything else on "
                "the dashboard keeps working."),
             anchor="card:Security · Mímir", view="dashboard"))

    # ---- 4. room (hexmind) --------------------------------------------------------------------
    add(Step("room", "Room", "Room: your AI team",
             _b("The Room is Hexmind's team chat. You ask; a <b>lead</b> model plans the work, "
                "other models take tasks, and the lead writes your answer. It runs only if the "
                "<code>room</code> extra is installed; otherwise this tab shows an install card "
                "with the command to run."),
             anchor="view:current", view="room", setup=(("view", "room"),)))
    add(Step("room-lead", "Room", "Lead",
             _b("Who plans the work and writes your answer. <b>Nothing runs without a lead.</b> "
                "Choose the strongest model you have."),
             anchor="name:Lead", view="room"))
    add(Step("room-team", "Room", "Select Team…",
             _b("Choose which models are in the room. Only members you pick can take tasks."),
             anchor="text:Select Team…", view="room"))
    add(Step("room-audit", "Room", "Peer audit",
             _b("A runner-up model reviews every task in a bounded revise loop. Slower and more "
                "expensive, but it catches mistakes before they reach your answer."),
             anchor="text:Peer audit", view="room"))
    add(Step("room-status", "Room", "Status and turn meter",
             _b("<b>Status</b> says what the room is doing now. The <b>turn meter</b> shows how far "
                "the current turn has run against its limit."),
             anchor="name:Status", view="room"))
    add(Step("room-chat", "Room", "Conversation",
             _b("Everything the team says, in order. Select and copy text freely."),
             anchor="name:Conversation", view="room"))
    add(Step("room-input", "Room", "Ask the team",
             _b("Type your request here. <b>Enter</b> sends it. Type <code>/help</code> to list the "
                "room's slash commands."),
             anchor="name:Ask the team", view="room", keys=(("Enter", "send"),)))
    add(Step("room-send-stop", "Room", "Send and Stop",
             _b("<b>Send</b> does the same as Enter. <b>Stop ■</b> ends the running turn at once."),
             anchor="text:Send", view="room"))
    add(Step("room-search", "Room", "Search the conversation",
             _b("Find text in the transcript. <b>Next</b> and <b>Previous</b> step through matches."),
             anchor="name:Search conversation", view="room",
             keys=(("Ctrl+F", "jump to the search box"), ("Ctrl+L", "clear the transcript"),
                   ("Ctrl+K", "open the command palette"))))
    add(Step("room-tabs", "Room", "Side tabs",
             _b("The right-hand tabs show the same room from other angles. Next, each in turn."),
             anchor="name:Room views", view="room"))
    add(Step("room-tab-team", "Room", "Team tab", _b("The models in the room and their state."),
             anchor="name:Room views", view="room", setup=(("room_tab", "Team"),)))
    add(Step("room-tab-tasks", "Room", "Tasks tab",
             _b("The task board: what each model is doing. Select a task to read its instructions and "
                "output in the <b>Task detail</b> pane, which renders markdown; the small arrow button "
                "shows or hides that pane. A file path in a task title opens in the Workspace when "
                "you double-click it."),
             anchor="name:Room views", view="room", setup=(("room_tab", "Tasks"),)))
    add(Step("room-tab-live", "Room", "Live Tap tab",
             _b("A read-only feed of the backend's output and the room's lifecycle events, line by line, as "
                "the turn runs."),
             anchor="name:Room views", view="room", setup=(("room_tab", "Live Tap"),)))
    add(Step("room-tab-graph", "Room", "Graph, Timeline and Stats tabs",
             _b("<b>Graph</b> draws the task dependency graph. <b>Timeline</b> shows what the auditor said "
                "about each task, in plan order, so you can see whether the work survived the audit. "
                "<b>Stats</b> shows who is reliable and where the team struggles, from the auditor's "
                "pass and fail record per model and domain. A tab is left out if its panel fails to load."),
             anchor="name:Room views", view="room"))
    add(Step("room-tab-deck", "Room", "Agentdeck tab",
             _b("When agentdeck is installed, this tab is a searchable table of your skills, agents and "
                "commands, so you can look one up without leaving the chat."),
             anchor="name:Room views", view="room"))

    # ---- 5. deck (agentdeck) ------------------------------------------------------------------
    add(Step("deck", "Deck", "Deck: your toolkit",
             _b("The Deck is agentdeck: every skill, agent, command, MCP server and plugin across "
                "Claude Code, Codex, Antigravity, OpenCode, Kimi, Copilot and Cursor, in one list. "
                "Files on disk stay the source of truth; every change shows a plan and can be "
                "undone. If agentdeck is not installed, this tab shows the install command."),
             anchor="view:current", view="deck", setup=(("view", "deck"),)))
    add(Step("deck-rail", "Deck", "Catalog, Chains, Devices",
             _b("The narrow rail on the left of the Deck. <b>Catalog</b> is your toolkit, <b>Chains</b> "
                "builds multi-stage agent pipelines and <b>Devices</b> compares what each of your "
                "machines has. <b>Doctor</b> and <b>History</b> open their windows, and "
                "<b>Settings</b> at the bottom edits the Deck's own settings. (If the Deck is set to "
                "another layout, the same three pages are tabs across the top.)"),
             anchor="deck:rail", view="deck", setup=(("deck_tab", "Items"),)))
    add(Step("deck-header", "Deck", "The counts header",
             _b("Four live counts: <b>items</b> in total, how many are <b>off</b> (disabled), how many "
                "<b>need attention</b> (warnings) and how many are <b>out of step</b> (tracked copies "
                "that drifted). Click one to filter the list to exactly those items."),
             anchor="deck:header", view="deck", setup=(("deck_tab", "Items"),)))
    add(Step("deck-mode", "Deck", "Basic and Advanced",
             _b("<b>Basic</b> shows the everyday buttons. <b>Advanced</b> adds Copy to…, Move to…, "
                "Sync, Tag…, Doctor and Refresh. The choice is remembered."),
             anchor="name:Basic toolbar mode", view="deck"))
    add(Step("deck-toolbar", "Deck", "The toolbar and its keys",
             _b("Every button has a key, because toolbar buttons do not take keyboard focus. "
                "The same actions are in the right-click menu on the list (or the Menu key)."),
             anchor="deck:toolbar", view="deck",
             keys=(("New…", "Ctrl+N"), ("Disable / Enable", "Ctrl+D / Ctrl+E"), ("Delete", "Del"),
                   ("Copy to… / Move to…", "Ctrl+Shift+C / Ctrl+Shift+M"), ("Sync", "Ctrl+Shift+S"),
                   ("Favorite", "Ctrl+B"), ("Tag…", "Ctrl+T"), ("Undo", "Ctrl+Z"),
                   ("History", "Ctrl+H"), ("Doctor", "Ctrl+Shift+D"), ("Refresh", "F5"),
                   ("Settings…", "Ctrl+,  (the Deck's own, not Aether's)"))))
    add(Step("deck-actions", "Deck", "What each action does",
             _b("<b>New…</b> creates a skill, agent or command from a template. <b>Disable</b> moves "
                "an item aside and <b>Enable</b> restores it. <b>Delete</b> goes to agentdeck's trash, "
                "never a plain remove. <b>Copy to…</b> and <b>Move to…</b> send an item to another "
                "project, global scope or another AI tool, converting formats. <b>Sync</b> pushes or "
                "pulls a tracked copy that drifted. <b>Favorite</b> and <b>Tag…</b> organise. "
                "<b>Undo</b> reverses the last change and <b>History</b> lists them. <b>Doctor</b> "
                "finds broken MCP servers, weak descriptions and duplicates. <b>Refresh</b> rescans."),
             anchor="deck:toolbar", view="deck"))
    add(Step("deck-search", "Deck", "Search and filters",
             _b("Type words to fuzzy-search names and descriptions, or add filters:",
                "<code>kind:</code> skill, agent, command, mcp, plugin · <code>scope:</code> global, "
                "synced, plugin, project · <code>provider:</code> claude, codex, agy, opencode, kimi, "
                "copilot, cursor, device · <code>tag:</code> · <code>enabled:</code> / "
                "<code>warn:</code> / <code>fav:</code> yes or no · <code>sync:</code> state · "
                "<code>used:</code> yes or no."),
             anchor="name:Search items", view="deck", keys=(("Ctrl+F", "focus the search box"),)))
    add(Step("deck-basket", "Deck", "The selection basket",
             _b("Select one or more cards and a bar appears under the list in Basic mode: "
                "<b>N selected</b> with <b>Turn off</b>, <b>Turn on</b>, <b>★ Favorite</b>, "
                "<b>Tag…</b> and <b>Clear</b>. It acts on everything selected at once."),
             anchor="deck:list", view="deck"))
    add(Step("deck-filters", "Deck", "Filters sidebar",
             _b("Click to narrow the list by kind, favorites, disabled items, warnings, scope or tag. "
                "It works together with the search box."),
             anchor="name:Filters", view="deck"))
    add(Step("deck-list", "Deck", "The item list",
             _b("Click one item, or select many with Shift and Ctrl; actions apply to all selected. "
                "<b>Enter</b> or double-click opens the item's file in Aether's <b>Workspace</b> editor."),
             anchor="name:Items", view="deck", keys=(("Enter", "open in the Workspace"),
                                                    ("Menu key / right-click", "all actions"))))
    add(Step("deck-detail", "Deck", "Details and preview",
             _b("<b>Item details</b> describes the selected item, with state words in colour. "
                "<b>Preview</b> renders the skill or agent file. "
                "The <b>Code Editor</b> tab edits it in place: <b>Ctrl+S</b> saves, and Revert "
                "drops unsaved edits. Edits show their plan first."),
             anchor="name:Item preview", view="deck",
             keys=(("Ctrl+S", "save the Deck's code editor"), ("Ctrl+F", "find text in the code editor"),
                   ("Ctrl+G", "go to a line in the code editor"))))
    add(Step("deck-chains", "Deck", "Chains page",
             _b("A chain is an ordered list of agent stages. The table lists your chains. "
                "<b>+ New Chain…</b>, <b>Duplicate…</b> and <b>Delete</b> manage them; <b>Refresh</b> "
                "rescans."),
             anchor="name:Chains list table", view="deck", setup=(("deck_tab", "Chains"),)))
    add(Step("deck-stages", "Deck", "Editing stages",
             _b("Pick a chain to see its stages. <b>+ Add Stage</b> and <b>− Remove Stage</b> change the "
                "list, and <b>▲ Up</b> / <b>▼ Down</b> reorder it. Each stage has a domain and "
                "its own fields. <b>Save Chain</b> writes the file."),
             anchor="name:Stages table", view="deck", setup=(("deck_tab", "Chains"),)))
    add(Step("deck-graph", "Deck", "Form or graph",
             _b("<b>Stages &amp; Form</b> edits stage by stage. <b>Chain Graph (2D Canvas)</b> draws "
                "the same chain as boxes and arrows."),
             anchor="name:Chain view mode switcher", view="deck",
             setup=(("deck_tab", "Chains"),), keys=(("Ctrl+Tab / Ctrl+Shift+Tab", "switch the two views"),)))
    add(Step("deck-devices", "Deck", "Devices page",
             _b("Compares your machines: which items each one has and which are missing. "
                "Select a row and use <b>Fetch to this device…</b> to bring an item from another machine to "
                "this one, or <b>Refresh fleet</b> to reload the inventory. The search box here takes "
                "<code>kind:</code> <code>status:</code> <code>diff:</code> <code>missing:</code> "
                "<code>host:</code> or an item name. On the Chains page it searches chain names and stages."),
             anchor="name:Fetch selected item to this device", view="deck", setup=(("deck_tab", "Devices"),),
             keys=(("Ctrl+Shift+F", "fetch the selected item"),)))
    add(Step("deck-dialogs", "Deck", "History, Doctor and Settings",
             _b("<b>History</b> lists recent changes. <b>Doctor</b> lists problems by severity, and its "
                "<b>Probe MCP servers</b> button starts each server to see whether it answers. "
                "<b>Settings…</b> edits the project folders the Deck scans; Ctrl+Z undoes it."),
             anchor="deck:toolbar", view="deck", setup=(("deck_tab", "Items"),)))

    # ---- 6. mimir ------------------------------------------------------------------------------
    add(Step("mimir", "Mímir", "Mímir: the safety firewall",
             _b("Mímir is a safety firewall for the rules, memory, hooks, settings and skills your AI agents "
                "load: you review and safely edit them, and it flags or quarantines risky ones. This tab "
                "embeds its control deck, a web page served on this machine only (port 8766 unless "
                "<code>MIMIR_PORT</code> is set). Aether signs you in with a cookie, so the token "
                "never appears in an address."),
             anchor="view:current", view="mimir", setup=(("view", "mimir"),)))
    add(Step("mimir-card", "Mímir", "When Mímir is not running",
             _b("A card explains it and shows the command to start Mímir. <b>Retry</b> checks again; "
                "Aether also checks whenever you open this tab. If QtWebEngine is missing, the card "
                "gives the address to open in a browser, or <code>python -m mimir open</code>. "
                "Flags and quarantine counts appear on the Dashboard whenever Mímir is up."),
             anchor="view:current", view="mimir"))

    # ---- 7. workspace --------------------------------------------------------------------------
    add(Step("ws", "Workspace", "Workspace: edit and run",
             _b("Three panes: the <b>Explorer</b> on the left, the <b>Editor</b> above the "
                "<b>Terminal</b> on the right. Drag the gaps between panes to resize them. The Deck "
                "and Room open files here, and a path opened anywhere lands in the editor."),
             anchor="view:current", view="workspace", setup=(("view", "workspace"),)))
    add(Step("ws-tree", "Workspace", "Explorer",
             _b("Your workspace folder (set in Settings; changing it there re-points the Explorer "
                "at once). Click the arrow to open a folder and "
                "<b>double-click a file</b> to open it. Folders are gold and Python files lime. "
                "A file with unsaved changes turns amber and gets a <b>●</b>. Hidden files and noise "
                "folders (<code>.git</code>, <code>node_modules</code>, <code>.venv</code>, "
                "<code>__pycache__</code>, <code>dist</code>, <code>build</code>, caches) are not shown. "
                "You can drag a file out of the tree."),
             anchor="pane:Explorer", view="workspace"))
    add(Step("ws-editor", "Workspace", "Editor",
             _b("Every file opens in its own tab; opening it again just selects the tab. You get line "
                "numbers, a highlighted current line and syntax colours. A file with unsaved edits shows "
                "<b>●</b> in the Explorer. The <b>✕</b> on a tab closes it."),
             anchor="pane:Editor", view="workspace", keys=(("Ctrl+S", "save this file"),)))
    add(Step("ws-save", "Workspace", "Saving",
             _b("<b>Ctrl+S</b> saves the file in the focused editor and confirms with a toast. "
                "Aether never writes a file otherwise without asking: close a modified tab, or the "
                "window, and a dialog offers <b>Save</b>, <b>Discard</b> or <b>Cancel</b> (Esc is "
                "Cancel). Closing the dialog counts as Cancel, so your changes are safe."),
             anchor="pane:Editor", view="workspace", keys=(("Ctrl+S", "save"),)))
    add(Step("ws-terminal", "Workspace", "Terminal",
             _b("A real shell (<code>$SHELL</code>, or <code>/bin/sh</code>) starting in your home "
                "folder. Click it to type. It passes your characters and the editing keys (Enter, "
                "Backspace, Tab, arrows, Home, End, Delete, Page Up and Down, Esc) and the control "
                "keys, and shows colours using the theme. Closing the window stops the shell."),
             anchor="pane:Terminal", view="workspace",
             keys=(("Ctrl+C", "interrupt the running command"), ("Ctrl+D", "end input / log out"),
                   ("Ctrl+L", "clear the screen"), ("Ctrl+R", "search shell history"),
                   ("Ctrl+A / Ctrl+E", "start / end of line"))))

    # ---- 7b. config ---------------------------------------------------------------------------
    add(Step("config", "Config", "Config: what each harness loads",
             _b("A <b>harness</b> is the program (<code>claude</code>, <code>codex</code>, <code>opencode</code>, "
                "<code>agy</code>). Pick one and a folder: the left pane lists, in order, the instruction files "
                "a session started there would load. Each is marked <b>tested</b> (run on the installed "
                "harness), <b>doc</b> (from its documentation) or <b>unverified</b>. A crossed-out file exists "
                "but is not loaded, with the reason. Fill in the optional file box to also see what loads when "
                "the session then reads that file."),
             anchor="view:current", view="config", setup=(("view", "config"),)))
    add(Step("config-fix", "Config", "Problems and fixes",
             _b("The right pane looks at every harness for that folder and lists what is wrong: a file loaded "
                "twice (for example one master file behind several links), or a broken link. Pick a problem "
                "to see the exact change each fix would make and how many of your project folders it "
                "helps, or hurts. A fix runs only after you confirm it, and can be undone: a link goes to "
                "the Trash, a settings file is copied first."),
             anchor="view:current", view="config"))
    add(Step("config-verify", "Config", "Check against my recent sessions",
             _b("Compares the prediction with what real Claude Code sessions recorded as loaded. It reads only "
                "the instruction-file lists in the session records, never the conversation. The result is "
                "how many sessions match, differ in order, or show a gap."),
             anchor="view:current", view="config"))
    # ---- 7d. mcp ------------------------------------------------------------------------------
    add(Step("mcp", "MCP", "MCP: your servers in one table",
             _b("Every MCP server your AI tools have configured, with whether it is on. <b>Probe</b> starts "
                "the selected server and shows whether it answers; <b>Probe all enabled</b> does that for "
                "each one shown. <b>Turn off</b> and <b>Turn on</b> show the file changes first and write "
                "only when you confirm. Secrets are never shown. It needs agentdeck."),
             anchor="view:current", view="mcp", setup=(("view", "mcp"),)))
    # ---- 7c. map ------------------------------------------------------------------------------
    add(Step("map", "Map", "Map: a folder at a glance",
             _b("The workspace folder as boxes sized by what they hold. Click a box to inspect it; "
                "double-click a folder to zoom in, and use the path buttons to come back. Dashed boxes "
                "were not scanned (caches and the like), could not be read, or are broken links. "
                "<b>Rescan</b> reads the folder again. The overlay list "
                "marks what git reports as changed or new, what has not been touched in half a year, "
                "identical files, or files that point at each other in a loop. "
                "The command palette can point the Map at another folder. <b>Diagram</b> draws what points "
                "at the selection, one column per step out, as far as the depth box says. <b>Chain</b> draws how "
                "your master instruction files are built and which agent reads each, and marks with <b>!</b> "
                "a file that no longer matches its source. <b>Agent files</b> lists only what your agents "
                "use, with a badge for each agent that reads it; tick agents off, or show only what they "
                "all share; <b>Check sessions</b> adds what recorded sessions really read. <b>Paths</b> draws "
                "the folders and files each agent goes through from here, one lane per agent. <b>Review</b> "
                "takes the selected document: a walk-through, where its text also lives, and who points at it."),
             anchor="pane:Map", view="map", setup=(("view", "map"),),
             keys=(("Arrows", "move between boxes"), ("Enter", "open a folder"), ("Backspace", "go up"))))
    add(Step("map-changes", "Map", "Changing things",
             _b("<b>Rename</b>, <b>Move to…</b> (or drag a box onto a folder), <b>New folder</b> and <b>Trash</b> "
                "each show a plan first; nothing changes until <b>Apply</b>. Risky paths, such as hidden agent "
                "folders or another drive, have to be ticked. Files that name the old path are listed, and are "
                "updated only if ticked. <b>Undo</b> takes back the newest change. Nothing is ever overwritten. "
                "<b>Protect</b> makes the Map ask before the selected file or folder is moved, or anything moves into "
                "it; a padlock marks it. "
                "<b>Organise</b> links a repo's duplicate <code>CLAUDE.md</code> and <code>GEMINI.md</code> to "
                "<code>AGENTS.md</code>. <b>Leftovers</b> lists what removed AI tools left, each with a link to "
                "trash it; the file sorter's suggestions have a <b>Move it here</b> link. <b>Clean up Trash</b> "
                "shows what is older than the days you choose and deletes it for good only when you press the "
                "button; automatic emptying is off unless you tick it. <b>Copy to phone…</b> appears when KDE "
                "Connect can reach a paired phone: it never replaces a file there, checks each copy, and moves "
                "the original to the Trash only if you tick it. The <b>Layout rules</b> overlay marks "
                "repositories outside your projects folder and worktrees away from their repository (edit the "
                "rules from the command palette). <b>Snapshot</b> records names and sizes before you reorganise and "
                "lists what moved, changed or broke after."),
             anchor="pane:Map", view="map",
             keys=(("R", "rename"), ("M", "move"), ("N", "new folder"), ("T", "trash"),
                   ("Ctrl+Z", "undo"))))
    add(Step("map-inspector", "Map", "Inspector",
             _b("Path, size, the largest things inside a folder, where a link points, and the first "
                "lines of a text file. Files that hold secrets show their path only. Tick <b>Where used</b> "
                "to list everything that points at the selection, grouped by folder. It reads the index "
                "made by <code>aether refs --reindex</code>. <b>Associated folders</b> lists the folders tied to "
                "the one you have open, counting references in each direction. "
                "Drop a file from a file manager on the Map to move it into a folder (a plan first), or to see "
                "up to three folders it could live in, with reasons; nothing is moved."),
             anchor="pane:Inspector", view="map"))
    add(Step("map-terminal", "Map", "A terminal that follows",
             _b("With <b>Terminal follows</b> ticked, selecting a box sends <code>cd</code> to this shell. "
                "It stays put while a command is running or you have typed something and not pressed "
                "Enter."),
             anchor="pane:Terminal", view="map"))

    add(Step("terms", "Config", "Terms: what things are called", "Terms: what things are called",
             _b("Press <b>F2</b> anywhere for the list of words Aether keeps apart: <b>harness</b> (the "
                "program), <b>session</b> (one running copy), <b>model</b> (the LLM), <b>agent</b> (a named "
                "session with a role) and <b>subagent</b> (a helper a session starts), plus instruction "
                "file, master file, link, loading order and rule status."),
             keys=(("F2", "open the terms list"),)))

    # ---- 8. settings --------------------------------------------------------------------------
    add(Step("settings", "Settings", "Settings dialog",
             _b("Opens as a window over Aether. Change fields, then <b>OK</b> applies and saves them; "
                "<b>Cancel</b> discards. Appearance changes apply to the whole window immediately. "
                "The next steps cover every option."),
             anchor="rail:settings", keys=(("Ctrl+,", "open settings"),)))
    for category, defs in schema.items():
        for d in defs:
            if d.key in app_state_keys:
                continue
            add(Step(f"setting-{d.key}", "Settings", f"{d.label}",
                     _b(f"<code>{category}</code> setting. {SETTING_HELP.get(d.key, '')}"),
                     anchor="rail:settings"))

    # ---- 9. outside the window ---------------------------------------------------------------
    add(Step("cli", "Command line", "Starting Aether from a terminal",
             _b("<code>aether</code> opens the window. <code>aether --check</code> prints your platform "
                "and what Aether can use here (Qt, QtWebEngine, the guests, Mímir) and exits, which is "
                "the first thing to run when a tab shows an install card. <code>aether --version</code> "
                "prints the version."),
             keys=(("aether --check", "report capabilities"), ("aether --version", "print the version"))))
    add(Step("env", "Command line", "Environment variables",
             _b("<code>MIMIR_PORT</code> and <code>MIMIR_TOKEN</code> point Aether at Mímir. "
                "<code>HEXMIND_PORT</code> and <code>HEXMIND_TOKEN</code> do the same for Hexmind. "
                "<code>AETHER_ARMORY_DIR</code> and <code>AETHER_AGENTIC_ROOT</code> choose the "
                "folders the Fleet and Skills cards read."),
             keys=(("MIMIR_PORT", "default 8766"), ("HEXMIND_PORT", "default 8765"))))
    add(Step("done", "Done", "That is the whole tour",
             _b("You have seen every view, every control and every shortcut. Press "
                f"<b>{HELP_KEY}</b> whenever you want it again, or use the <b>Help</b> pill."),
             keys=((HELP_KEY, "replay the tour"), ("Alt+1 … Alt+7", "switch views"),
                   ("Ctrl+,", "settings"))))
    return S


@dataclass
class Sections:
    """Section name -> index of its first step, in order."""
    first: dict[str, int] = field(default_factory=dict)

    @classmethod
    def of(cls, steps: list[Step]) -> Sections:
        out = cls()
        for i, s in enumerate(steps):
            out.first.setdefault(s.section, i)
        return out
