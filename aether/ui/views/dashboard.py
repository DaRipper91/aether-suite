"""Dashboard view — read-only summary cards over Aether's data sources.

Each card shows one source (Fleet, Security, Agents). A source that is down degrades its own
card to an error line with Retry; the other cards are unaffected. Fetches run on a private
thread pool and are bounded by the data layer's timeouts. ``closeEvent`` stops the refresh timer
and waits for in-flight fetches, so no worker thread outlives the window.

Cards are summaries. "Open" jumps to the full view through ``SignalBus.dock_requested``.
"""
from __future__ import annotations

import html
import time
from typing import Any
from urllib.parse import quote, unquote

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from aether.core.bus import SignalBus
from aether.data import (
    FleetSource,
    HexmindSource,
    MimirSource,
    ReposSource,
    Result,
    ReviewSource,
    SkillsSource,
    Source,
)
from aether.data.activity import ActivitySource
from aether.data.defaults import agentic_dir as default_agentic_dir
from aether.data.defaults import armory_dir as default_armory_dir
from aether.data.defaults import hexmind_token, mimir_token, port
from aether.data.defaults import projects_dir as default_projects_dir
from aether.data.review import PR_LIMIT
from aether.data.skillsets import SkillSetsSource, tally
from aether.theme.tokens import Theme
from aether.ui.glass import GAP, PaneFrame
from aether.ui.views.skillsets import SkillSetsDialog

REFRESH_MS = 15_000
REPOS_SHOWN = 15
WAIT_FOR_FETCHES_MS = 8_000


# --- rendering: pure functions so they can be tested without Qt ---------------------------------

def _link(kind: str, target: str, label: str = "") -> str:
    """A clickable name. ``kind:target`` is what ``DashboardView.follow`` acts on."""
    return f"<a href='{kind}:{html.escape(quote(target))}'>{html.escape(label or target)}</a>"


def _lines(lines: list[str]) -> str:
    """Already-escaped lines as rich text that keeps its indentation."""
    return "<div style='white-space:pre-wrap'>" + "<br>".join(lines) + "</div>"


def render_fleet(data: dict[str, Any]) -> str:
    lines = []
    for host_id, h in sorted(data.get("hosts", {}).items()):
        snap = h.get("snapshot")
        head = f"{_link('device', host_id)}  " + html.escape(
            f"({h.get('kind', '?')}, {h.get('arch', '?')}, {h.get('pkg', '?')})")
        if not snap:
            lines.append(f"{head}\n    no inventory snapshot")
            continue
        kinds = ", ".join(f"{n} {k}" for k, n in sorted(snap["by_kind"].items(), key=lambda kv: -kv[1])[:4])
        lines.append(f"{head}\n    " + html.escape(f"{snap['total']} items ({kinds}), {snap['mcp_servers']} MCP, "
                                               f"snapshot {snap['generated'][:10] or '?'}"))
    return _lines(lines) if lines else "No hosts in the registry."


def render_security(data: dict[str, Any]) -> str:
    lines = [
        f"{data['flag_count']} flagged · {data['quarantined']} quarantined · "
        f"{data['journal_entries']} journal entries · {data['running_agents']} agents running",
        html.escape(f"scanned {data['scanned_at'] or '?'}"),
    ]
    for f in data.get("flags", [])[:5]:
        text = f.get("title") or f.get("msg") or f.get("message") or f.get("kind") or "flag"
        level = f.get("level")
        lines.append("  ! " + _link("view", "mimir", f"[{level}] {text}" if level else str(text)))
    return _lines(lines)


def render_agents(data: dict[str, Any]) -> str:
    state = "busy" if data["busy"] else "idle"
    lines = [
        html.escape(f"lead: {data['lead'] or 'not chosen'} · {state} · backend: {data['backend'] or '?'}"),
        f"{len(data['members'])} members · {data['active_tasks']} active tasks · "
        f"audit {'on' if data['audit'] else 'off'}",
    ]
    if data["active_tasks"]:
        lines.append(_link("view", "room", f"see the {data['active_tasks']} active tasks"))
    if data["pending_plan_tasks"]:
        lines.append(_link("view", "room", f"plan waiting for approval: {data['pending_plan_tasks']} tasks"))
    return _lines(lines)


def render_skills(data: dict[str, Any]) -> str:
    kinds = ", ".join(f"{n} {k}" for k, n in sorted(data.get("by_kind", {}).items(), key=lambda kv: -kv[1]))
    audit = data.get("audit_totals", {})
    families = ", ".join(_link("set", f) for f in data.get("families", [])) or "none"
    return _lines([html.escape(line) for line in (
        f"{data.get('total', 0)} total ({kinds or 'none'}) · "
        f"{data.get('verified_clean', 0)} clean · {data.get('enhanced', 0)} enhanced\n"
        f"audit: {audit.get('ERROR', 0)} err · {audit.get('HIGH', 0)} high · {audit.get('MED', 0)} med"
    ).split("\n")] + [f"families: {families}"])


class _Html(str):
    """A cell that is already markup."""


def _table(rows: list[list[str]]) -> str:
    cells = ("".join(f"<td style='padding-right:14px'>{c if isinstance(c, _Html) else html.escape(str(c))}</td>"
                     for c in row) for row in rows)
    return "<table>" + "".join(f"<tr>{row}</tr>" for row in cells) + "</table>"


def render_skillsets(data: dict[str, Any]) -> str:
    """One row per set; each cell is how many of its skills are there, with * when some differ."""
    sets, places = data.get("sets", []), [*data.get("tools", []), *data.get("hosts", {})]
    if not sets:
        return html.escape("No skill sets found.")

    def cell(members: list[dict], place: str) -> str:
        have, total, differ = tally(members, place)
        return (f"{have}/{total}" if total else "–") + ("*" if differ else "")

    hosts = data.get("hosts", {})
    rows = [["set", *(f"{p} ({hosts[p][5:]})" if hosts.get(p) else p for p in places)]]
    rows += [[_Html(_link("set", s["name"])), *(cell(s["members"], p) for p in places)] for s in sets]
    return _table(rows) + html.escape("* some copies differ from the repository. Device names are snapshots.")


def render_activity(data: dict[str, Any]) -> str:
    def source(e: dict) -> str:
        if e.get("path"):
            return _Html(_link("map", e["path"], e["source"]))
        return _Html(_link("view", "mimir", e["source"])) if e["source"] == "Mímir" else e["source"]

    rows = [[time.strftime("%d %b %H:%M", time.localtime(e["when"])), source(e), e["text"]]
            for e in data.get("events", [])]
    body = _table(rows) if rows else html.escape("Nothing recent.")
    notes = data.get("notes", [])
    return body + (html.escape("; ".join(notes)) if notes else "")


def render_repos(data: dict[str, Any]) -> str:
    """Those needing attention first; the quiet ones are counted, not listed."""
    def trouble(r: dict) -> list[str]:
        words = [r["error"]] if r["error"] else []
        words += [f"{r['dirty']} uncommitted"] if r["dirty"] else []
        words += [f"{r['ahead']} to push"] if r["ahead"] else []
        words += [f"{r['behind']} behind"] if r["behind"] else []
        words += [f"CI {r['ci']}"] if r["ci"] in ("failed", "running", "unknown", "cancelled") else []
        return words

    repos = data.get("repos", [])
    if not repos:
        return html.escape("No repositories found.")
    loud = sorted((r for r in repos if trouble(r)), key=lambda r: (r["ci"] != "failed", r["name"].casefold()))
    rows = []
    for r in loud[:REPOS_SHOWN]:
        name = _link("map", r["path"], r["name"]) if r.get("path") else html.escape(r["name"])
        rows.append("<tr>" + "".join(f"<td style='padding-right:14px'>{c}</td>" for c in
                                     (name, html.escape(r["branch"]), html.escape(", ".join(trouble(r))))) + "</tr>")
    passed = sum(r["ci"] == "passed" for r in repos)
    foot = [f"{len(repos)} repositories", f"{len(repos) - len(loud)} with nothing to do"]
    if len(loud) > REPOS_SHOWN:
        foot.append(f"{len(loud) - REPOS_SHOWN} more need attention")
    if data.get("ci_asked"):
        foot.append(f"CI passed on {passed}")
    return f"<table>{''.join(rows)}</table><p>{html.escape(' · '.join(foot))}</p>"


PR_TITLE_MAX = 80
REPO_NAME_MAX = 60


def _truncate(text: Any, limit: int) -> str:
    text = str(text)
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _pr_line(pr: dict[str, Any]) -> str:
    repo = _truncate((pr.get("repository") or {}).get("nameWithOwner") or "?", REPO_NAME_MAX)
    title = _truncate(pr.get("title") or "", PR_TITLE_MAX)
    label = f"{repo} #{pr.get('number', '?')}: {title}"
    url = pr.get("url", "")
    if isinstance(url, str) and url.startswith("https://github.com/"):
        return "  " + _link("url", url, label)
    return "  " + html.escape(label)


def render_review(data: dict[str, Any]) -> str:
    """Everything waiting on you: a Hexmind plan, Mímir flags, and (once asked) open PRs.

    Never reports "nothing pending" while a source is down or PRs have not been checked — each
    of those states gets its own line instead of being silently skipped."""
    down = data.get("sources_down", [])
    plan_tasks = data.get("pending_plan_tasks", 0)
    flag_count = len(data.get("flags", []))
    quarantined = data.get("quarantined", 0)
    prs_checked = bool(data.get("prs_checked"))
    prs = data.get("prs", [])

    lines = []
    if "Hexmind" in down:
        lines.append(html.escape("Hexmind is unavailable; a pending plan may not show here."))
    elif plan_tasks:
        lines.append(_link("view", "room", f"Hexmind: plan waiting for approval ({plan_tasks} tasks)"))

    if "Mímir" in down:
        lines.append(html.escape("Mímir is unavailable; flags may not show here."))
    elif flag_count or quarantined:
        lines.append(_link("view", "mimir", f"Mímir: {flag_count} flagged · {quarantined} quarantined"))

    if not prs_checked:
        note = data.get("pr_note")
        lines.append(html.escape(f"Pull requests: {note}." if note else "Pull requests: press Check PRs to look."))
    elif prs:
        lines.append(f"{len(prs)} open pull request{'s' if len(prs) != 1 else ''}:")
        lines += [_pr_line(pr) for pr in prs]
        if data.get("pr_limit_reached"):
            lines.append(html.escape(f"stopped at {PR_LIMIT} results; there may be more"))
    else:
        lines.append(html.escape("No open pull requests."))

    if not down and not plan_tasks and not flag_count and not quarantined and prs_checked and not prs:
        return _lines([html.escape("Nothing pending.")])
    return _lines(lines)


# --- sources and configuration ------------------------------------------------------------------

def default_sources() -> list[tuple[Source, Any, str, str]]:
    """(source, renderer, title, view to open)."""
    mimir = MimirSource(f"http://127.0.0.1:{port('MIMIR_PORT', 8766)}", mimir_token())
    hexmind = HexmindSource(f"http://127.0.0.1:{port('HEXMIND_PORT', 8765)}", hexmind_token())
    return [
        (ReviewSource(mimir, hexmind), render_review, "Needs review", ""),
        (FleetSource(default_armory_dir()), render_fleet, "Fleet", ""),
        (mimir, render_security, "Security · Mímir", "mimir"),
        (hexmind, render_agents, "Agents · Hexmind", "room"),
        (SkillsSource(default_agentic_dir()), render_skills, "Skills", "deck"),
        (SkillSetsSource(default_agentic_dir(), default_armory_dir()), render_skillsets, "Skill sets", ""),
        (ActivitySource(default_projects_dir(), f"http://127.0.0.1:{port('MIMIR_PORT', 8766)}",
                        mimir_token()), render_activity, "Activity", ""),
        (ReposSource(default_projects_dir()), render_repos, "Repos", ""),
    ]


# --- widgets ------------------------------------------------------------------------------------

class _Signals(QObject):
    done = Signal(str, object)


class _FetchTask(QRunnable):
    def __init__(self, source: Source, signals: _Signals) -> None:
        super().__init__()
        self._source, self._signals = source, signals

    def run(self) -> None:
        self._signals.done.emit(self._source.name, self._source.fetch())


class PanelCard(QWidget):
    """The content of one dashboard pane: a rendering of a Result, or the error and a Retry button."""

    def __init__(self, open_view: str, bus: SignalBus, retry) -> None:
        super().__init__()
        self.setObjectName("dashCardRoot")
        self._data: dict[str, Any] = {}
        self._status = QLabel("loading…")
        self._status.setObjectName("dashCardStatus")
        self._body = QLabel("")
        self._body.setObjectName("dashCardBody")
        self._body.setWordWrap(True)
        self._body.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self._body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                           | Qt.TextInteractionFlag.LinksAccessibleByMouse
                                           | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        self._retry = QPushButton("Retry")
        self._retry.clicked.connect(retry)
        self._retry.hide()
        self._open = QPushButton("Open")
        self._open.setVisible(bool(open_view))
        self._open.clicked.connect(lambda: bus.dock_requested.emit(open_view))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.addWidget(self._status)
        lay.addWidget(self._body, 1)
        # The button row is a child widget with a layout created *with its parent*. Building a
        # parentless QHBoxLayout, filling it, then passing it to addLayout() left the layout with
        # confused ownership in PySide 6.12 and crashed the process intermittently when the card
        # was destroyed (reproduced at ~50% of runs; 0/30 after this change).
        row = QWidget(self)
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.addWidget(self._retry)
        row_layout.addWidget(self._open)
        row_layout.addStretch(1)
        lay.addWidget(row)
        self._buttons = row_layout

    def add_button(self, label: str, action, tip: str = "") -> None:
        button = QPushButton(label)
        button.setToolTip(tip)
        button.clicked.connect(action)
        self._buttons.insertWidget(self._buttons.count() - 1, button)

    def data(self) -> dict[str, Any]:
        """What the last good fetch returned."""
        return self._data

    def show_result(self, result: Result, render) -> None:
        self._data = result.data if result.ok else {}
        self._status.setVisible(not result.ok)  # no empty line above a healthy card
        if result.ok:
            self._status.setText("")
            self._body.setText(render(result.data))
            self._retry.hide()
        else:
            self._status.setText("unavailable")
            self._body.setText(_lines([html.escape(result.error)]))
            self._retry.show()
        self._status.setProperty("state", "ok" if result.ok else "error")
        self._status.style().unpolish(self._status)
        self._status.style().polish(self._status)


class DashboardView(QWidget):
    def __init__(self, theme: Theme, bus: SignalBus,
                 sources: list[tuple[Source, Any, str, str]] | None = None) -> None:
        super().__init__()
        self._theme = theme
        self._bus = bus
        # Neither is a child of the view. A fetch runs on a pool thread and emits through
        # ``_Signals``; if that object were destroyed with the view mid-emit, the process could
        # crash. Each task holds a reference to it, so it outlives the view until the task ends.
        self._closed = False
        self._pool = QThreadPool()
        self._pool.setMaxThreadCount(3)
        self._signals = _Signals()
        self._signals.done.connect(self._on_done)
        self._inflight: set[str] = set()
        self._cards: dict[str, PanelCard] = {}
        self._renderers: dict[str, Any] = {}
        self._sources: dict[str, Source] = {}

        # Scrolled: the panes are taller together than a laptop screen.
        body = QWidget()
        grid = QGridLayout(body)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        body.setAutoFillBackground(False)                  # the glass backdrop shows through
        scroll.viewport().setAutoFillBackground(False)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(GAP)

        self.sets_dialog: SkillSetsDialog | None = None
        row, column = 0, 0
        for source, render, title, open_view in sources if sources is not None else default_sources():
            card = PanelCard(open_view, bus, lambda _=False, s=source.name: self.refresh(s))
            card._body.linkActivated.connect(self.follow)
            self._cards[source.name] = card
            self._renderers[source.name] = render
            self._sources[source.name] = source
            if isinstance(source, SkillSetsSource):
                card.add_button("Which skills…", self.show_skill_sets, "Each set's skills, and where each one is")
            if isinstance(source, ReposSource):
                card.add_button("Check CI", lambda _=False, s=source: (s.ask_ci(), self.refresh(s.name)),
                                "Asks GitHub, through gh, for the newest run of each repository's branch")
                card.add_button("Checkpoints…", lambda _=False: bus.checkpoints_requested.emit(),
                                "Archive tags and bundles, and whether each is on a remote")
            if isinstance(source, ReviewSource):
                card.add_button("Check PRs", lambda _=False, s=source: (s.ask_prs(), self.refresh(s.name)),
                                "Asks GitHub, through gh, for your open, non-draft pull requests")
            pane = PaneFrame(title, card, theme)
            if isinstance(source, (ReposSource, SkillSetsSource, ActivitySource)):   # wide tables: a row each
                row += column
                grid.addWidget(pane, row, 0, 1, 2)
                row, column = row + 1, 0
            else:
                grid.addWidget(pane, row, column)
                row, column = row + column, 1 - column

        self._timer = QTimer(self)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        bus.view_changed.connect(self._on_view_changed)  # a bound method: dropped when the view dies
        QTimer.singleShot(0, self, self.refresh)  # with a context: cancelled if the view is gone first

    def follow(self, link: str) -> None:
        """A name in a card was clicked: go to what it names."""
        kind, _, target = link.partition(":")
        target = unquote(target)
        if kind == "view":
            self._bus.dock_requested.emit(target)
        elif kind == "map":
            self._bus.folder_requested.emit(target)
        elif kind == "device":
            self._bus.device_requested.emit(target)
        elif kind == "url":
            if target.startswith("https://github.com/"):
                QDesktopServices.openUrl(QUrl(target))
        elif kind == "set":
            self.show_skill_sets(group=target)

    def show_skill_sets(self, _checked: bool = False, group: str = "") -> None:
        data = self._cards["skillsets"].data()
        if not data:
            self._bus.show_toast.emit("Skill sets have not loaded", "info")
            return
        self.sets_dialog = SkillSetsDialog(data, self, group)
        self.sets_dialog.show()

    def _on_view_changed(self, view_id: str) -> None:
        if view_id == "dashboard":
            self.refresh()

    def _tick(self) -> None:
        if self.isVisible():
            self.refresh()

    def refresh(self, name: str | None = None) -> None:
        if self._closed:  # a closed view starts no new work (a queued refresh can still arrive)
            return
        for n, source in self._sources.items():
            if (name is None or n == name) and n not in self._inflight:
                self._inflight.add(n)
                self._pool.start(_FetchTask(source, self._signals))

    def _on_done(self, name: str, result: Result) -> None:
        self._inflight.discard(name)
        self._cards[name].show_result(result, self._renderers[name])

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        """Stop the timer and wait for fetches, so no pool thread survives the window."""
        self._closed = True
        self._timer.stop()
        self._pool.clear()
        self._pool.waitForDone(WAIT_FOR_FETCHES_MS)
        super().closeEvent(event)
