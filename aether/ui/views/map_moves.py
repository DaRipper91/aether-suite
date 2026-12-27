"""The plan dialog the Map shows before it changes anything.

Every approval and every pointer update is a tick box that starts unticked; Apply stays off until
each approval is ticked and nothing is refused."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPlainTextEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from aether.moves import Plan, with_updates

HOME = str(Path.home())
SHOWN = 200                 # pointer rows listed; the rest are counted


def _short(text: str) -> str:
    return text.replace(HOME, "~")


def _label(text: str, heading: bool = False) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)          # paths are not markup
    label.setWordWrap(True)
    if heading:
        font = label.font()
        font.setBold(True)
        label.setFont(font)
    return label


class PlanDialog(QDialog):
    def __init__(self, plan: Plan, parent: QWidget | None = None, busy=()) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Plan: {plan.kind}")
        self.resize(640, 520)
        self._base, self.plan, self._busy = plan, plan, list(busy)
        self.ack_boxes: dict[str, QCheckBox] = {}
        self._shown_for: dict[str, set[str]] = {}      # code -> the paths listed under its box
        self.update_boxes: dict[str, QCheckBox] = {}

        body = QWidget()
        column = QVBoxLayout(body)
        self._issues = QVBoxLayout()
        column.addLayout(self._issues)
        if plan.pointers:
            offered = all(r.kind == "trash-original" for r in plan.pointers)
            column.addWidget(_label("The originals" if offered else "What names these paths", True))
            for ref in sorted(plan.pointers, key=lambda r: not r.id)[:SHOWN]:
                where = _short(ref.src) + (f":{ref.line}" if ref.line else "")
                if ref.id:
                    text = f"Then move {where} to the Trash" if ref.kind == "trash-original" else f"Update {where}"
                    box = QCheckBox(text.replace("&", "&&"))
                    box.setToolTip(_short(ref.reason))
                    box.toggled.connect(self._rebuild)
                    self.update_boxes[ref.id] = box
                    column.addWidget(box)
                else:
                    column.addWidget(_label(f"{where}  ({_short(ref.reason)})"))
            if len(plan.pointers) > SHOWN:
                column.addWidget(_label(f"and {len(plan.pointers) - SHOWN} more"))
        column.addWidget(_label("Same thing in a terminal", True))
        self._shell = QPlainTextEdit()
        self._shell.setReadOnly(True)
        self._shell.setAccessibleName("Terminal commands for this plan")
        self._shell.setMinimumHeight(90)
        column.addWidget(self._shell)
        column.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply
                                        | QDialogButtonBox.StandardButton.Cancel)
        self.apply_button = self.buttons.button(QDialogButtonBox.StandardButton.Apply)
        self.apply_button.clicked.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        cancel = self.buttons.button(QDialogButtonBox.StandardButton.Cancel)
        cancel.setDefault(True)                     # Enter must never apply
        layout = QVBoxLayout(self)
        layout.addWidget(scroll, 1)
        self.why = _label("")                       # beside the button, so it is never scrolled away
        self.why.setAccessibleName("Why Apply is off")
        layout.addWidget(self.why)
        layout.addWidget(self.buttons)
        self._rebuild()

    def acks(self) -> set[str]:
        return {code for code, box in self.ack_boxes.items() if box.isChecked()}

    def _rebuild(self, *_args) -> None:
        """The plan with the ticked updates, its warnings, and whether Apply may be pressed."""
        ticked, seen = self.acks(), self._shown_for
        chosen = [n for n, box in self.update_boxes.items() if box.isChecked()]
        self.plan = with_updates(self._base, chosen, busy=self._busy) if chosen else self._base
        while self._issues.count():
            widget = self._issues.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        self.ack_boxes, self._shown_for = {}, {}
        for issue in (i for i in self.plan.issues if i.level == "refuse"):
            self._issues.addWidget(_label(f"Refused: {_short(issue.path)}  {_short(issue.message)}", True))
        for code in sorted(self.plan.acks_needed):
            found = [i for i in self.plan.issues if i.code == code and i.needs_ack]
            lines = [f"{_short(i.path)}  {_short(i.message)}".strip() for i in found[:8]]
            if len(found) > 8:
                lines.append(f"and {len(found) - 8} more")
            box = QCheckBox(f"I accept: {code}")
            paths = self._shown_for[code] = {i.path for i in found}
            box.setChecked(code in ticked and paths <= seen.get(code, set()))     # new paths: ask again
            box.toggled.connect(self._enable)
            self.ack_boxes[code] = box
            self._issues.addWidget(box)
            self._issues.addWidget(_label("\n".join(lines)))
        self._shell.setPlainText("\n".join(self.plan.shell))
        self._enable()

    def _enable(self, *_args) -> None:
        refused = [i for i in self.plan.issues if i.level == "refuse"]
        missing = sorted(self.plan.acks_needed - self.acks())
        if refused:
            text = "Apply is off. " + "  ".join(f"{_short(i.path)}: {_short(i.message)}" for i in refused[:3])
            if self.update_boxes and any(box.isChecked() for box in self.update_boxes.values()):
                text += "  Untick that update to go on."
        elif missing:
            text = "Apply is off until you tick: " + ", ".join(missing)
        else:
            text = "" if self.plan.ops else "There is nothing to do."
        self.why.setText(text)
        self.why.setVisible(bool(text))
        self.apply_button.setEnabled(not refused and not missing and bool(self.plan.ops))
