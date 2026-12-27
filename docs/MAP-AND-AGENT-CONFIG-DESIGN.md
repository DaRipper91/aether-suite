# Map view and agent-config tools: design

Status: **proposal, nothing built.** Written 2026-12-18 after a research pass over existing tools.
Every claim about another tool's behaviour is marked **[doc]** (read in that tool's documentation
or README during research) or **[unverified]** (a secondary source, or a conflict between sources).
Nothing marked [unverified] may ship as fact: it must be checked against the tool, or against a
real session log, first (see Phase 2).

## 1. Why

A project on this machine is not one folder. It is a folder plus everything that points at it or out
of it: symlinks, skill links, editable installs, configs that name a path, worktrees, data kept apart
from the project. Moving or deleting any one piece breaks things quietly. The home-folder cleanup
showed it: about 280 skill links into `Aether/`, 14 compatibility symlinks, 349 files naming
`/home/<user>`, editable installs of `agentdeck` and `hexmind`, 48 GB in `workshop/` with no copy.

Separately, nobody can see **why an agent does what it does**: which instruction files it read, in
what order, and what told it to go look at another folder. That is a graph problem too, so it belongs
in the same view.

## 2. What gets built

A sixth view, **Map**, with a terminal beneath it and an inspector beside it, plus the thirteen other tools
in the table, which all work on the same reference graph.

| # | Tool | One line |
|---|------|----------|
| A | Map | Treemap and diagram of a folder, terminal follows the selection |
| B | Associated folders | Toggle: show folders tied to the open project |
| C | Where-used | Pick a file or folder, list every file that references it, grouped by folder |
| D | Agent-config finder | Catalog every agent instruction and config file under the home folder |
| E | Resolver | "Which instruction files load when agent X starts here / reads / edits this?" |
| F | Explainer | What a config or instruction file does, in detail |
| G | Chain view | How the master files flow: source, generator, master, symlinks, consumers |
| H | Plan-first moves | Drag, rename, trash, with a pointer check and undo |
| I | Document reviewer | Read any guide, prompt or doc: find similar files and how they differ, walk through what it does, show who points at it |
| J | Leftovers finder | Files and folders left behind by AI tools and CLIs that are no longer installed |
| K | Agent files view | Every file one or several agents use, on their own, with the folders they sit in |
| L | Agent path map | The filesystem drawn with the route each agent takes to a file, one colour per agent, split where agents share |
| M | Agentic file organiser | Gathers every agentic file, works out what each is for, suggests the best home, and keeps new ones from scattering |
| N | File sorter | Reads any file, works out what it is and what it is about, and suggests the best directory for it |

Search scope is the **whole home folder**. Default skips: caches, Trash, `node_modules`, virtual
environments, build output. Hidden config folders (`~/.config`, `~/.claude`, `~/.codex`, and so on)
are always included.

## 3. The reference graph (the engine under B, C, D, E, G, H)

One module, `aether/refs/`, with no Qt in it, so it is testable and usable from a command line
(`aether refs <path>`).

**Nodes:** files and folders. **Edges** carry a kind and a confidence:

| Edge kind | Found by | Confidence |
|-----------|----------|------------|
| symlink | `os.readlink`, in both directions | exact |
| exact path | the absolute or `~/` path appears in a text file | exact |
| import | Python/JS/shell import or `source` of the file | exact |
| editable install | `*.pth`, `direct_url.json`, `__editable__` finders | exact |
| git | worktrees, submodules, remotes pointing at a path | exact |
| unit / desktop entry | `ExecStart=`, `Exec=`, `Path=` | exact |
| agent import | `@file` in an instruction file, `instructions` globs | exact |
| relative path | resolved against the referring file's folder | probable |
| name only | a bare file name appears | guess, collapsed by default |

**Honest limits** (shown in the UI, not hidden):
- Finds references **written in text**. A path assembled at run time (an f-string, a join) is not found.
- Common names (`README.md`, `config.py`) match everywhere, hence the confidence labels.
- Files that hold secrets (tokens, `.env`, keys, `auth.json`) are listed by **path only**. Their
  contents are never read into the index or shown.
- Read-only. Nothing in the graph rewrites a file.

**Speed:** index with `rg` (already installed), cache per file by path, size and mtime, update on
change. A lookup never rescans the home folder.

## 4. Borrowed from existing projects

| Idea | From | Used for |
|------|------|----------|
| Treemap with zoom, multi-select, exclude rules, user-defined cleanup actions | QDirStat **[doc]** | Map pane, inspector actions, Phase 3 |
| Packages view and "unpackaged files" view | QDirStat **[doc]** | Optional later: which files no package or repo owns |
| Sizes and counts computed in the background so navigation never waits | broot **[doc]** | Scanner design |
| Preview pane that follows the selection | broot, Yazi **[doc]** | Inspector preview |
| Built-in trash | Yazi **[doc]** | Delete is trash only, never `rm` |
| Duplicate files, empty folders, **broken symlinks** as separate scanners | Czkawka, rmlint **[doc]** | Map overlays |
| Local graph with adjustable depth; node size = number of references | Obsidian **[doc]** | Where-used graph, depth slider, hub sizing |
| Same data as a ranked list (outgoing and backlinks) | Obsidian "Graph List" plugin **[doc]** | List mode beside the diagram |
| Folder-grouped graph; cluster and rank to avoid a hairball | Obsidian community plugins **[doc]** | Group callers by folder, rank by importance |
| File-level reverse dependencies, import cycles | ast-bro **[doc]** | Where-used for code, cycle warning |
| Symbol-level references, DOT/Mermaid export | code-graph-cli **[doc]** | Export of a selected graph |
| Status of many repos side by side, run a command over a group | gita, mani, myrepos **[doc]** | Repos board (Phase 6) |
| Near-duplicate text by shingling, word-level diffs | standard text-similarity practice (not taken from one project; verify method choice in Phase 1) | Reviewer fuzzy pass |
| Canonical source, generated per-tool files, `status`, `--dry-run`, `adopt` | rulesync **[doc]** | Chain view states, sync preview |
| `.ruler/` source concatenated, with a root `AGENTS.md` taking precedence | Ruler **[doc]** | Chain view model, drift check |
| `CLAUDE.md` as a one-line `@AGENTS.md` import; symlinks where the format allows | agentmeld **[doc]** | Chain view: shows how this machine already does it |
| Symlink farm versus copy-with-templating; secrets handled separately | GNU Stow, chezmoi, yadm **[doc]** | Explains what a link in the map means; flags links that are really copies |
| Baseline file with reviewed false positives; verification to cut noise | detect-secrets, gitleaks, TruffleHog **[doc]** | Secret-aware indexing, per-file allow list, baseline-rot warning |
| A hook that fires when an instruction file enters context | Claude Code `InstructionsLoaded` **[doc]** | Phase 2 verification (see below) |

**Not borrowed, on purpose:** auto-deleting duplicates (Czkawka and rmlint will; we propose only),
and rewriting configs to "fix" them (rulesync and Ruler overwrite targets; we show a diff first).

## 5. Per-tool loading rules (data for the Resolver)

Stored as data in `aether/agentcfg/rules/<tool>.toml`, each with `verified_on` and `source`. The
Resolver never guesses: a rule without a verified date is shown as unverified.

| Tool | Rule | Status |
|------|------|--------|
| Codex | Global: `~/.codex` (or `CODEX_HOME`), first non-empty of `AGENTS.override.md` then `AGENTS.md`. Project: walks from the project root (usually the Git root) down to the current directory. Per directory: `AGENTS.override.md`, then `AGENTS.md`, then names in `project_doc_fallback_filenames`; at most one file per directory. Concatenated root to leaf, so nearer files come later. Stops at `project_doc_max_bytes` (default 32 KiB). Rebuilt every run. | **[doc]** OpenAI Codex docs (the page moved to learn.chatgpt.com/docs/agent-configuration/agents-md; read through a summary, not verbatim) |
| AGENTS.md spec | Closest file to the edited file takes priority; direct chat instructions override. | **[doc]** agents.md. Differs from Codex's concatenation, so the Resolver shows both views. |
| Claude Code | `CLAUDE.md` and `CLAUDE.local.md` in the working directory and every directory above it, highest first; `.claude/CLAUDE.md` too; sub-folder files load on demand when a file there is read, written or edited; unscoped `.claude/rules/*.md` load at launch, `paths`-scoped ones when a matching file is used. **`AGENTS.md` is read only when no `CLAUDE.md` or `CLAUDE.local.md` exists at or above the working directory** (2.1.277 or later; tested 2026-12-18). Imported files load with the importing file. | **[doc]** Claude Code memory docs, **[tested]** the AGENTS.md fallback. **Setting (tested 2026-12-18):** `pluginConfigs."cc-plugin-agents-md@builtin".options.instructionFiles` is `claude-md-or-agents-md` (default), `claude-md-and-agents-md` or `claude-md`; `managed-only` records no user or project file. **Duplicates:** a project `CLAUDE.md` that is the same real file as the user file or an earlier project file is dropped; an `AGENTS.md` is dropped only when it is the same file as a project `CLAUDE.md`, not when it is the user file. So one master file behind `~/.claude/CLAUDE.md`, `~/CLAUDE.md` and `~/AGENTS.md` loads twice under the "and" setting. Sessions record imports as separate entries. |
| Claude Code | Import depth: **4 hops** past the file that imports. Run on Claude Code 2.1.352 on 2026-12-18 (a 7-file chain loaded `CLAUDE.md` plus four hops and stopped at the fifth); the docs also say four. Which file wins on a conflict: neither, files are concatenated and the model may follow either (doc). | **[tested]** import depth, **[doc]** conflicts |
| Claude Code | `InstructionsLoaded` hook fires when a `CLAUDE.md` or `.claude/rules/*.md` file enters context, at start and on lazy load. | **[doc]** hooks reference (version 2.1.69 or later per a community changelog, **[unverified]**) |
| Gemini CLI / Antigravity | Walks up from the working directory loading every `GEMINI.md`, general to specific; also sub-directories. `@file.md` imports, `.md` only. `/memory show` prints the combined context; `/memory reload` rescans (the current page says `reload`; older mirrors said `refresh`). The file name is configurable (`context.fileName`). When a tool touches a file or folder, that folder and its ancestors are scanned (up to a trusted root); where the upward search stops at startup, and the import depth, are **not stated**. | **[doc]**; stop boundary and import depth **[unverified]** |
| OpenCode | Instructions from `AGENTS.md` plus the `instructions` array (paths, globs, remote URLs with a 5 s timeout); global `~/.config/opencode/opencode.json` lowest precedence, system file highest. | **[doc]**, but the v2 docs say the `instructions` field is **not yet resolved**, so on v2 only `AGENTS.md` is active. Must be tested on the installed version. The current instructions page does **not** say the array is unresolved; it also says `CLAUDE.md` is read in a directory with no `AGENTS.md`, that nested `AGENTS.md` files load on demand, and that `instructions` entries load after the `AGENTS.md` files. v2.6.4 behaviour is **[unverified]** (needs a configured model provider to run). |

## 6. Proof from real sessions

Rules from documentation can drift from behaviour. Phase 2 adds a **verify** mode:

1. Read a past session log (Claude Code transcripts, Codex and OpenCode session files).
2. Extract the instruction and config files the session actually read.
3. Run the Resolver for the same start folder and actions.
4. Show *predicted, actually loaded, and gap* side by side.

For Claude Code, an optional `InstructionsLoaded` hook can append every load to a local log, so the
evidence is recorded as it happens instead of reconstructed. Installing that hook is opt-in and shows
the exact settings change first.

## 7. The Explainer

Two kinds of file, handled differently so the exact part is never mixed with the written part:

- **Known formats: exact, deterministic.** Field-by-field explanation from a built-in knowledge base
  for hook settings, `opencode.json`, Codex `config.toml`, `SKILL.md` frontmatter, agent
  definitions and MCP configs. Each field: what it does, its default, which tool reads it, what
  happens if it is wrong.
- **Instruction prose** (`AGENTS.md`, `CLAUDE.md`): split into directives. Each gets its effect on
  agent behaviour, the tool that reads it, and the files it tells the agent to go read (an edge in
  the graph). "Starts work, then reviews documents in another folder" appears as an arrow.
- **Optional AI narration** through the Room lead, labelled "AI-written", off by default.

## 8. The chain view

Draws the whole pipeline for this machine as it is today, from the files, not from this document:
`~/.config/ai/src` (source), the generator, the generated master, the read-only symlinks
(`~/AGENTS.md`, `CLAUDE.md`, `GEMINI.md`), per-repo `CLAUDE.md` links to `AGENTS.md`, and each
consuming agent. Each node shows owner, read-only or editable, and whether it is a link or a copy.
A **drift check** (from rulesync and Ruler) flags a generated file that no longer matches its source.

## 8b. The document reviewer (tool I)

Pick any document (a guide, a prompt, an `AGENTS.md`, a README, a skill, notes). Three answers.

**1. Where else does this text live, and how does it differ?**
- The document is split into **parts**: headings and their bodies, list items, and fenced blocks.
  In an instruction file each rule or directive is its own part.
- Every part is compared with the parts of every other document in scope. Matching is in two passes:
  an exact pass on normalised text (case, whitespace, list markers and punctuation ignored), then a
  fuzzy pass on word shingles for near-copies. Both are local and deterministic, no model needed.
- Results are grouped by the other document, each as: *same*, *near-copy* (with a word-level diff
  that marks what was added, dropped or reworded), or *same heading, different content*.
- A **family view** for a rule: every file that carries it, with the variants clustered, so
  "this rule appears in 9 files, 6 identical, 2 reworded, 1 contradicts" is one screen. A part that
  says the opposite (an `always` against a `never` on the same subject) is flagged as a possible
  conflict, labelled as a guess.
- Typical catches on this machine: the master instructions copied into per-repo `AGENTS.md` files,
  skills that share a long boilerplate block, prompts that drifted apart after a copy.

**2. A guided walk-through of what the document does and does not do.**
It reuses the tour overlay, one step per section of the document, spotlighting it in a preview.
- **Deterministic part (always on):** the outline; every file, URL, command and tool it names, each
  checked (does the path exist, does the link resolve, is the command installed); what it tells a
  reader or agent to *do*, *never do* and *read first*; size and how much of an agent's budget it
  takes; leftovers such as TODOs, empty sections and duplicated headings.
- **What it does not do:** only measurable gaps are reported. The document is matched to a type
  (README, runbook, agent instructions, skill, plan) and compared with that type's expected parts,
  for example a README with no install or usage section, or agent instructions with no
  verification rule. Each gap says which expectation it comes from. It never invents a purpose.
- **Optional AI narration** through the Room lead or a local model, labelled "AI-written", off by
  default. The deterministic notes stay visible beside it.

**3. Who points at it and who uses it.**
- **Files and folders that reference it** (from the reference graph, section 3), grouped by folder,
  with the matching line.
- **Whether it is agentic**, and if so which agents load it and when, from the Resolver (tool E):
  "Claude Code reads this at launch in any folder under `~`; Codex reads it only inside
  `~/Projects/x`; OpenCode never, its `instructions` field is not active on v2".
- For a **non-agentic** document, the same panel lists which agentic files *mention* it (an
  `AGENTS.md` that says "read `docs/PLAN.md` first" makes it indirectly agent-read), marked
  *indirect*, so you can see what an agent will pull in after starting work.

**Honest limits:** similarity is by words, not meaning, so two rules that say the same thing in
different words can be missed; the conflict flag is a prompt for a human look, not a verdict; and
"what it does not do" is measured against the expected parts, not against the author's intent.

## 8c. Agent leftovers, agent files, agent paths, organiser (tools J to M)

All four sit on a **tool registry**: one data file per AI tool or CLI (`aether/agentcfg/tools/<tool>.toml`)
listing how to tell whether it is installed (binary names, package ids for dnf, flatpak, npm, pipx and
cargo), every place it keeps files (config, state, cache, skills, agents, memory), which of those
are instruction files, and which locations the tool **dictates** (it will only look there). Starting
set: Claude Code, Codex, Gemini CLI, Antigravity (`agy`), OpenCode, Cursor, Copilot, plus any the user adds.
Each entry carries `verified_on` and `source`, like the resolver rules in section 5.

### J. Leftovers finder: files for tools that are not installed anymore
- For each registry entry, decide **installed or not** from the binary on `PATH`, the package
  managers, and the tool's own paths. A tool whose folders exist but which is not installed is a
  **leftover candidate**.
- Lists each candidate with size, last used, what is in it (config, history, skills, auth), and
  whether anything else still **points at it** (a symlink into it, a skill link, a config that names
  it), from the reference graph. A leftover that something still points at is marked *in use by a link*.
- **Secrets first:** leftover folders often hold login tokens that outlive the tool. They are listed by
  path only, with a plain flag "holds credentials", never their content. Removing stale credentials is
  the main safety win of this tool.
- **Shared folders are never attributed to one tool.** `~/.agents/skills` serves several, so it is
  shown as shared, not as a leftover.
- **Honest limit:** "not installed" means not found by the checks above. A tool run from an AppImage,
  a container or another machine looks uninstalled, so every row says *candidate*. The tool shows
  and, in Phase 5, trashes with undo; it never deletes on its own.

### K. Agent files view: every file the agents use, only those
- A view that lists **only agentic files**, grouped by tool, with a filter for one or several
  agents. Selecting several shows the files **any** of them use, with badges for which, and a toggle
  for **only files they all share**.
- Each row: the file, its real path (symlinks resolved), its role (instruction, skill, agent
  definition, hook, MCP config, memory, rules, prompt, plan or handoff), and the folder it lives in.
  A second pane lists those **folders**, with how many agentic files each holds, so you can see the
  spread at a glance.
- "Use" comes from the resolver (section 5): predicted from the loading rules, and where a session
  log exists, marked **observed**. The two are shown separately and never mixed.

### L. Agent path map: the route each agent takes to a file
- The Map's filesystem diagram, with a **route highlighted**: from the starting folder (or the home
  folder for global files) along the exact folders the agent walks, through each symlink hop and
  import, to the file. Steps are numbered, so the order of loading is visible.
- **One colour per agent**, drawn from theme tokens (no hardcoded hex), plus a **letter badge and a
  line pattern** per agent so the map still reads for colour-blind users. Where two or more selected
  agents reach the same file or folder, the highlight is **split into stripes** of their colours, and
  the inspector says which agents share it.
- Pick a file to see all the routes into it, or pick an agent and a start folder to see everything
  it would load. A **predicted / observed** toggle compares the resolver's route with a real session.
- **Honest limit:** a route is only as good as the verified rule behind it. A route built on an
  **[unverified]** row in section 5 is drawn dashed and labelled so.

### M. Agentic file organiser: gather, understand, place, keep tidy
- **Gather:** one inventory of every agentic file on the machine, for the agents themselves
  (global files, skills, agent definitions, hooks, MCP and memory) and for each project or folder
  (`AGENTS.md`, `CLAUDE.md`, rules, handoffs, plans, prompts). Sources are the finder (tool D) and
  the leftovers finder (tool J).
- **Understand:** for each file, work out its purpose with the explainer (section 7) and the
  reviewer (tool I): role, which agents read it, what it tells them to do, what points at it, and
  whether another file duplicates it (family view).
- **Place:** suggest the **best home** for each file from rules, never from a guess, and show the
  reason. The rules are data and come in three layers, later layers win:
  1. **What the tool dictates.** A file a tool only reads from one place (for example Codex's
     `~/.codex/AGENTS.md`) is **pinned**: it is never proposed for a move, only for a link.
  2. **Single source of truth.** The repository root's `AGENTS.md` is canonical, and `CLAUDE.md`,
     `GEMINI.md` and `.cursorrules` are symlinks to it. Global instructions come from one source
     with the per-tool files generated or linked from it. Skills have one canonical folder, linked
     into each tool's skill folder. Handoffs and notes go to one notes folder per project.
  3. **The user's layout rules** (section 9, Phase 6), seeded from the home-layout notes already
     written for this machine.
- **Scatter score** per project and per tool: how many places hold its agentic files, how many
  duplicates, how many copies where a link would do, how many files outside their rule-assigned home.
- **Act through plan-first moves (tool H):** a plan lists each move, link or merge, the pointer
  check for everything that names the old path, and a backup. Nothing runs until approved, delete
  is trash only, and the whole batch is undoable.
- **Stop new scatter (opt-in, off by default):** a watcher notes when an agentic file appears
  outside its rule-assigned home and offers to place or link it. It only watches folders the user
  enables, and it only suggests.
- **Honest limits:** a placement is a recommendation with its reason, not an instruction. Moving
  a file can change what an agent loads, so every plan includes the resolver's before and after
  for each affected agent, and a move that would change an agent's loaded set is flagged.

## 8d. File sorter (tool N): where should this file go?

Give it any file (drop it on the Map, pick it, or use the palette entry "Where should this go?").
It answers three questions in order.

**1. What kind of file is it?** From content first, name second.
- **Script or code:** a shebang, the language by extension and syntax, and for Python or shell a
  parse of its docstring or header comment, imports, the commands it calls and the paths it names.
- **Document:** Markdown, text, PDF text, office documents. Title, headings, frontmatter and the
  first paragraphs.
- **Config, data, media, archive, installer, log:** by type and, for text formats, by keys and shape.
- **Agentic file:** recognised by the finder (tool D) and **handed to the organiser (tool M)**, which
  owns those placement rules, including the files a tool dictates the location of.
- Files that cannot be read as text are classified by type and metadata only.

**2. What is it about?** The **subject**, found deterministically:
- Title, first heading, docstring or header comment; the most distinctive words (weighted against
  the other files in scope, so common words such as "the" or "file" do not count); names of projects,
  tools and repos it mentions; local modules it imports; paths it refers to; the git repo it sits in
  or refers to.
- The result is a short list of subject terms with where each came from, so the user can see why.
- **Optional AI summary** through the Room lead or a local model, labelled "AI-written", off by
  default. It never replaces the deterministic terms.

**3. Where does it belong?** A ranked list of up to three directories, each with the reasons.
Candidates come from three sources, and a reason is always shown:
- **Reference:** the file names a project, imports its modules or is named in its files, so the
  project's folder scores high ("imports `agentdeck.qt`, lives with `~/Projects/agentdeck`").
- **Folder profile:** each existing folder gets a profile built from the subject terms of the files
  already in it. The file is matched to the closest profile ("six other files about Droidian builds
  live in `nothing-2a/workshop`").
- **Rules:** the layout rules (Phase 6), the single-source-of-truth rules and what a tool
  dictates, as in tool M. A rule beats a profile match, and the answer says which rule applied.
- When nothing scores well, it says so and **suggests a new folder name and parent** instead of
  forcing a poor match.

Shown with the reasons: confidence, the other files that would be its neighbours, and whether any
file already in the target has the same or similar content (reviewer, tool I), so it never files a
duplicate. Choosing a suggestion creates a **plan** (tool H) with the pointer check and undo. The
sorter itself moves nothing.

**Inbox mode (opt-in):** point it at a folder such as `~/Downloads` and it proposes a home for every
new file there, as one reviewable batch.

**Honest limits:** profiles are built from words, so a folder with few files gives weak evidence and
the confidence says so; a recommendation is a ranking of reasons, not a certainty; and files that
hold secrets are placed by type and name only, their contents are never read.

## 9. Phases

Each phase ships on its own PR, with tests, and a matching tour step (the tour's coverage tests
fail if a view, shortcut or control has no step).

**Phase 1: reference engine and finder (no UI).**
- `aether/refs/` graph, edge kinds from section 3, secret-path-only rule, cache, `aether refs`.
- Agent-config finder (tool D) catalog, with skill families collapsed.
- File classifier and subject extractor for tool N (kind by content, subject terms with their
  sources), CLI `aether sort <file>` printing kind, subject and reasons. Proof: a set of known files
  from this machine (a Python script, a runbook, a handoff, a config) must come out with the right
  kind and sensible subject terms.
- Tool registry (installed checks, locations, dictated locations) for the starting set of tools, and
  the leftovers finder (tool J) with its credentials flag. Proof: it must find the leftovers that are
  really on this machine, checked by hand, and must not flag `~/.agents/skills` or any folder of an
  installed tool.
- Document part-splitter and similarity engine for tool I (exact and fuzzy passes, family clustering,
  word-level diff), CLI `aether docs similar <file>`. Proof: the master instructions copied across
  repos and the shared blocks in skills must come out as known families.
- Proof: run on the real home folder; check known answers (the ~280 skill links into `Aether/`, the
  14 home symlinks, the editable installs) against the engine's output.
- Tests: fixtures for every edge kind, a secrets fixture proving content is never read, a speed budget.

**Phase 2: resolver and rules data.**
- Rules files for Codex, Claude Code, Gemini/Antigravity, OpenCode with `verified_on` and `source`.
- Verify each **[unverified]** row in section 5 against the installed tool or a real session log.
- Verify mode (section 6). Optional `InstructionsLoaded` hook helper.
- Route computation for tool L (the ordered folders, link hops and imports each agent walks to a
  file), still without a UI, with predicted and observed kept apart.

**Phase 3: explainer.**
- Knowledge base for the known formats, field coverage tested (a missing field fails a test, like
  the tour's setting coverage).
- Directive splitter for prose, with the graph edges it produces.
- Folder profiles for tool N (subject terms of the files in each folder, cached), the three-source
  candidate ranking, the new-folder suggestion and the duplicate-in-target check.
- Document reviewer (tool I) walk-through data: outline, checked references, do / never / read-first,
  document-type expectations table, gap report. Each expectation is data with its source.

**Phase 4: Map view, read-only.**
- Treemap and diagram, breadcrumb zoom, inspector with preview, terminal that follows the selection.
- Toggles B (associated folders) and C (where-used, with depth slider, ranked list beside the graph).
- Overlays: git state, symlinks (broken in red), duplicates, staleness, cycles.
- Chain view (section 8). Command-palette entries: "Map: where is this used", "Map: open folder".
- File sorter (tool N): drop-to-sort on the Map, the palette entry, the ranked suggestions with their
  reasons and neighbours.
- Agent files view (tool K) with the multi-agent filter and the shared-only toggle.
- Agent path map (tool L): per-agent colours from theme tokens with letter badges and line patterns,
  striped highlight where agents share a route, numbered steps, predicted / observed toggle.
- Document reviewer panel (tool I): similar-files list, family view, guided walk-through on the tour
  overlay, who-points-at-it with the agents that load it.
- Cannot change any file.

**Phase 5: plan-first moves, trash, undo.**
- Drag, rename, new folder show a plan first, including the **pointer check** (everything that
  names the old path). Delete goes to the trash only. Undo log and a saved snapshot before a batch.
- The terminal shows the equivalent `mv`, so the Map teaches the commands.
- Protected zones: folders the Map refuses to plan moves into or out of.
- Pointer updates are offered as a reviewed diff, never silent.
- File sorter (tool N) gains its action: choosing a suggestion builds a plan with the pointer check
  and undo.
- Agentic file organiser (tool M): gather, purpose, best-home suggestion with reasons, scatter score,
  and plans built on the moves above, with the resolver's before and after for every affected agent.
- Leftovers finder (tool J) gains its action: trash a leftover through a plan, with undo.

**Phase 6: layout rules, snapshots, repos board.** *(Built 2026-12-19. The organiser watcher looks only at the top of the home folder, Desktop and Downloads, on a timer.)*
- A small rules file ("projects live under `~/Projects`", "worktrees sit beside their repo"); boxes
  that break a rule glow.
- Snapshot and compare before and after a reorganisation.
- Dashboard **Repos board**: branch, dirty, ahead and behind, CI state for every repo (gita, mani).
- Checkpoints view: git bundles and archive tags, and whether each is on the remote.
- Find in files (`rg`) in the command palette.
- Sorter inbox mode (opt-in): propose a home for each new file in a chosen folder such as Downloads.
- Organiser watcher (opt-in): suggests a home for a new agentic file that appears outside its rule-assigned place.

## 10. Decisions already made

- Whole home folder is the search scope, with the default skips above.
- Both new toggles are **off by default** and remembered per project.
- Secret-bearing files appear by path only.
- The reviewer compares documents by words, locally, with no model required; AI narration is optional.
- The sorter reads a file only to classify it and find its subject, never moves it, and never reads
  the contents of files that hold secrets.
- Leftover credentials are reported by path and a flag only; their content is never read or shown.
- Files a tool dictates the location of are never proposed for a move, only for a link.
- Nothing in Phases 1 to 4 writes to disk, other than the cache and the explicit hook helper.

## 11. Open questions

- Which tools beyond the starting set go in the registry first, and where a user-added tool's file lives.
- Whether the organiser's watcher uses inotify or a periodic scan (inotify limits on a big home folder).
- Where the cache lives (`~/.cache/aether/refs/`, rebuilt when missing).
- Whether `aether refs` is a console script or a subcommand of the existing entry point.
- Which log formats to parse first for verify mode (Claude Code transcripts are the best-documented).
- Whether Windows or macOS matter. This design assumes Linux paths and symlinks.

## 12. Sources

QDirStat ([github.com/shundhammer/qdirstat](https://github.com/shundhammer/qdirstat), Debian manpage);
Ruler ([github.com/intellectronica/ruler](https://github.com/intellectronica/ruler)); rulesync
([pypi.org/project/rulesync](https://pypi.org/project/rulesync/)); agentmeld
([pypi.org/project/agentmeld](https://pypi.org/project/agentmeld/));
Claude Code docs ([memory](https://code.claude.com/docs/en/memory), [hooks](https://code.claude.com/docs/en/hooks));
Codex ([developers.openai.com/codex/guides/agents-md](https://developers.openai.com/codex/guides/agents-md));
AGENTS.md ([agents.md](https://agents.md/)); OpenCode ([opencode.ai/docs/instructions](https://opencode.ai/docs/instructions.md));
Gemini CLI ([geminicli.com/docs/cli/gemini-md](https://geminicli.com/docs/cli/gemini-md/));
chezmoi, Stow, yadm comparisons ([dotfiles.github.io/utilities](https://dotfiles.github.io/utilities));
Czkawka ([github.com/qarmin/czkawka](https://github.com/qarmin/czkawka)); rmlint
([github.com/sahib/rmlint](https://github.com/sahib/rmlint)); gita
([pypi.org/project/gita](https://pypi.org/project/gita/)); mani
([github.com/alajmo/mani](https://github.com/alajmo/mani)); broot
([github.com/Canop/broot](https://github.com/Canop/broot)); Yazi
([github.com/sxyazi/yazi](https://github.com/sxyazi/yazi)); ast-bro
([github.com/aeroxy/ast-bro](https://github.com/aeroxy/ast-bro)); Obsidian graph view
([obsidian.md/help/Plugins/Graph+view](https://obsidian.md/help/Plugins/Graph+view));
detect-secrets ([github.com/ibm/detect-secrets](https://github.com/ibm/detect-secrets));
gitleaks ([github.com/gitleaks/gitleaks](https://github.com/gitleaks/gitleaks)).

Most were read as search snippets, not full pages. Treat every **[doc]** mark as "seen in the
tool's own documentation or README", and re-check the exact wording before it becomes shipped text.
