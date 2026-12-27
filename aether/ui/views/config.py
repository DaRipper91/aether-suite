"""Config view: which instruction files each harness loads, and what to fix.

Pick a harness and a folder; the left pane lists the files that harness puts into a session started there,
in order, each marked tested, doc or unverified. The right pane lists problems found across every harness
(a file loaded twice, a broken link) with fixes you apply one at a time, each shown in full and confirmed
first. Nothing here writes anything until you press Apply on a confirmed fix.
"""
from __future__ import annotations

import html
import os
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from aether.agentcfg import doctor
from aether.agentcfg.resolver import Route, resolve, rule_tools
from aether.agentcfg.verify import SESSION_READERS, verify
from aether.core.bus import SignalBus
from aether.theme.tokens import Theme
from aether.ui.glass import GAP, PaneFrame

HOME = Path.home()
WAIT_MS = 15_000


def _short(p: str) -> str:
    return "~" + p[len(str(HOME)):] if p.startswith(str(HOME)) else p


def render_route(route: Route, color) -> str:
    """The loading order as rich text. ``color`` maps a token name to a colour."""
    mark = {"tested": color("accent_lime"), "doc": color("accent_cyan"), "unverified": color("accent_amber")}
    dim = color("fg_secondary")
    out = [f"<p style='color:{dim}'>{html.escape(route.tool)} started in <b>{html.escape(_short(route.start))}</b>"
           + (f", then reading <b>{html.escape(_short(route.target))}</b>" if route.target else "") + "</p>"]
    if not route.steps:
        out.append("<p>No instruction file is loaded from here.</p>")
    for s in route.steps:
        style = f"color:{dim}; text-decoration:line-through" if not s.loaded else ""
        out.append(f"<p><b>{s.order}.</b> <span style='color:{mark[s.status]}'>[{s.status}]</span> "
                   f"<span style='{style}'>{html.escape(_short(s.path))}</span>"
                   + ("" if s.loaded else f" <span style='color:{dim}'>(not loaded)</span>")
                   + f"<br><span style='color:{dim}'>{html.escape(s.why)}; {html.escape(s.when)}</span>"
                   + "".join(f"<br><span style='color:{dim}'>&rarr; link to {html.escape(_short(h))}</span>"
                             for h in s.hops) + "</p>")
    for status, text in route.notes:
        out.append(f"<p style='color:{dim}'>[{status}] {html.escape(text)}</p>")
    return "".join(out)


def render_finding(f: doctor.Finding, color) -> str:
    dim = color("fg_secondary")
    sev = color("accent_amber") if f.severity == "problem" else dim
    body = "<br>".join(html.escape(line) for line in f.body.splitlines())
    return f"<p><b style='color:{sev}'>{html.escape(f.title)}</b></p><p>{body}</p>"


def effect_text(fix: doctor.Fix) -> str:
    parts = [f"Removes {fix.reduces} repeated load(s) across {fix.checked} folders checked."]
    if fix.loses:
        parts.append(f"{len(fix.loses)} case(s) where a tool would stop reading the file at all, for example: "
                     + "; ".join(fix.loses[:3]) + ".")
    else:
        parts.append("No tool stops reading the file in any folder checked.")
    return " ".join(parts)


class _Signals(QObject):
    verified = Signal(object)


class _VerifyTask(QRunnable):
    def __init__(self, tool: str, signals: _Signals) -> None:
        super().__init__()
        self._tool, self._signals = tool, signals

    def run(self) -> None:
        try:
            result: object = verify(self._tool, limit=40)
        except Exception as exc:  # noqa: BLE001 - shown to the user, not swallowed
            result = exc
        self._signals.verified.emit(result)


class ConfigView(QWidget):
    def __init__(self, theme: Theme, bus: SignalBus, home: Path | None = None) -> None:
        super().__init__()
        self._theme, self._bus = theme, bus
        self._home = home or HOME
        self._closed = False
        self._findings: list[doctor.Finding] = []
        self._pool = QThreadPool()
        self._pool.setMaxThreadCount(1)
        self._signals = _Signals()
        self._signals.verified.connect(self._on_verified)

        self._tool = QComboBox()
        self._tool.setAccessibleName("Harness")
        self._tool.addItems(rule_tools())
        self._tool.setCurrentText("claude-code")
        self._folder = QLineEdit(str(self._home))
        self._folder.setAccessibleName("Folder the harness is started in")
        self._file = QLineEdit()
        self._file.setAccessibleName("File it then reads (optional)")
        self._file.setPlaceholderText("a file it then reads or edits (optional)")
        browse = QPushButton("Choose…")
        browse.clicked.connect(self._browse)
        self._route = QTextBrowser()
        self._route.setObjectName("configRoute")
        self._route.setAccessibleName("Loading order")

        controls = QWidget(self)
        row = QHBoxLayout(controls)
        row.setContentsMargins(12, 10, 12, 4)
        row.addWidget(self._tool)
        row.addWidget(self._folder, 1)
        row.addWidget(browse)
        left = QWidget(self)
        lay = QVBoxLayout(left)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(controls)
        file_row = QWidget(self)
        fr = QHBoxLayout(file_row)
        fr.setContentsMargins(12, 0, 12, 4)
        fr.addWidget(self._file)
        lay.addWidget(file_row)
        lay.addWidget(self._route, 1)

        self._list = QListWidget()
        self._list.setAccessibleName("Problems and notes")
        self._list.currentRowChanged.connect(self._show_finding)
        self._detail = QTextBrowser()
        self._detail.setAccessibleName("Problem detail")
        self._fixes = QWidget(self)
        self._fix_layout = QVBoxLayout(self._fixes)
        self._fix_layout.setContentsMargins(12, 0, 12, 0)
        self._verify_btn = QPushButton("Check against my recent sessions")
        self._verify_btn.setToolTip("Compare this prediction with what real sessions recorded as loaded "
                                    "Reads only what each session loaded as instructions, never the chat.")
        self._verify_btn.clicked.connect(self._start_verify)
        self._verify_out = QLabel("")
        self._verify_out.setWordWrap(True)
        self._verify_out.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        right = QWidget(self)
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 8)
        rl.addWidget(self._list, 1)
        rl.addWidget(self._detail, 2)
        rl.addWidget(self._fixes)
        vrow = QWidget(self)
        vl = QHBoxLayout(vrow)
        vl.setContentsMargins(12, 0, 12, 0)
        vl.addWidget(self._verify_btn)
        vl.addWidget(self._verify_out, 1)
        rl.addWidget(vrow)

        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(GAP)
        grid.addWidget(PaneFrame("Loading order", left, theme), 0, 0)
        grid.addWidget(PaneFrame("Problems and fixes", right, theme), 0, 1)
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)

        self._tool.currentIndexChanged.connect(self.refresh)
        self._folder.editingFinished.connect(self.refresh)
        self._file.editingFinished.connect(self.refresh)
        bus.view_changed.connect(self._on_view_changed)   # nothing is read from disk until the tab is opened

    # ---- state -----------------------------------------------------------------------------------
    def _color(self, token: str) -> str:
        return self._theme.hex(token)

    def _on_view_changed(self, view_id: str) -> None:
        if view_id == "config":
            self.refresh()

    def _browse(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Folder the harness is started in", self._folder.text())
        if chosen:
            self._folder.setText(chosen)
            self.refresh()

    def _start_dir(self) -> str:
        text = os.path.expanduser(self._folder.text().strip() or str(self._home))
        return text if os.path.isdir(text) else ""

    def refresh(self, *_: object) -> None:
        start = self._start_dir()
        if not start:
            self._route.setHtml(f"<p style='color:{self._color('accent_amber')}'>That folder does not exist.</p>")
            self._set_findings([])
            return
        target = os.path.expanduser(self._file.text().strip()) or None
        route = resolve(self._tool.currentText(), start, target, home=self._home)
        self._route.setHtml(render_route(route, self._color))
        self._set_findings(doctor.diagnose(start, self._home))

    def _set_findings(self, findings: list[doctor.Finding]) -> None:
        self._findings = findings
        self._list.clear()
        for f in findings:
            item = QListWidgetItem(("! " if f.severity == "problem" else "· ") + f.title)
            self._list.addItem(item)
        if findings:
            self._list.setCurrentRow(0)
        else:
            self._detail.setHtml(f"<p style='color:{self._color('accent_lime')}'>Nothing to fix here: no file "
                                 "loads twice and no link is broken for this folder.</p>")
            self._show_fixes([])

    def _show_finding(self, row: int) -> None:
        if not 0 <= row < len(self._findings):
            return
        f = self._findings[row]
        self._detail.setHtml(render_finding(f, self._color))
        self._show_fixes(f.fixes)

    def _show_fixes(self, fixes: list[doctor.Fix]) -> None:
        while self._fix_layout.count():
            w = self._fix_layout.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        for fix in fixes:
            btn = QPushButton(f"{fix.label}  ({fix.reduces} repeat{'' if fix.reduces == 1 else 's'} removed"
                              + (f", {len(fix.loses)} case{'' if len(fix.loses) == 1 else 's'} lose the file"
                                 if fix.loses else "") + ")")
            btn.setToolTip(effect_text(fix))
            btn.clicked.connect(lambda _=False, x=fix: self.apply_fix(x))
            self._fix_layout.addWidget(btn)

    # ---- fixing ----------------------------------------------------------------------------------
    def _confirm(self, fix: doctor.Fix) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("Apply this change?")
        box.setText(fix.label)
        box.setInformativeText(f"{fix.detail}\n\n{effect_text(fix)}")
        box.setStandardButtons(QMessageBox.StandardButton.Apply | QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        return box.exec() == QMessageBox.StandardButton.Apply

    def apply_fix(self, fix: doctor.Fix) -> bool:
        """Confirm, apply, then look again. Returns True when the change was made."""
        if not self._confirm(fix):
            return False
        try:
            message = doctor.apply(fix, self._home)
        except ValueError as exc:
            self._bus.show_toast.emit(str(exc), "error")
            return False
        self._bus.show_toast.emit(message, "info")
        self.refresh()
        return True

    # ---- verify ----------------------------------------------------------------------------------
    def _start_verify(self) -> None:
        tool = self._tool.currentText()
        if tool not in SESSION_READERS:
            self._verify_out.setText(f"No session reader for {tool} yet (only {', '.join(SESSION_READERS)}).")
            return
        self._verify_btn.setEnabled(False)
        self._verify_out.setText("reading session records…")
        self._pool.start(_VerifyTask(tool, self._signals))

    def _on_verified(self, result: object) -> None:
        self._verify_btn.setEnabled(True)
        if isinstance(result, Exception):
            self._verify_out.setText(f"Could not check: {result}")
            return
        tally: dict[str, int] = {}
        for c in result:  # type: ignore[attr-defined]
            tally[c.verdict] = tally.get(c.verdict, 0) + 1
        self._verify_out.setText(", ".join(f"{n} {v}" for v, n in sorted(tally.items())) + f" of {len(result)} sessions"  # type: ignore[arg-type]
                                 if tally else "No session with a recorded instruction list was found.")

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt's spelling
        self._closed = True
        self._pool.clear()
        self._pool.waitForDone(WAIT_MS)
        super().closeEvent(event)
