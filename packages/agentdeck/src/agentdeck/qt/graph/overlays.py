"""Minimap and search overlay widgets for the NodeGraphQt canvas.

Ported from Aether-legacy aether/ui/graph/minimap.py and node_search.py,
strictly optimized per Jules' bolt rules:
- Pre-cached QColor and QPen objects
- No QColor parsing in paint loops
- Full accessibility naming
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget


class GraphMinimap(QWidget):
    """Scaled-down minimap overlay of the NodeGraphQt scene with viewport indicator."""

    def __init__(self, viewer, scene, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._viewer = viewer
        self._scene = scene

        self.setFixedSize(180, 130)
        self.setObjectName("graphMinimap")
        self.setAccessibleName("Graph Minimap")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        # Pre-cached styling colors & pens (Jules mandate: avoid parsing in paintEvent)
        self._bg_color = QColor("#1A0B2E")
        self._border_pen = QPen(QColor("#3D1F7A"), 1)
        self._viewport_pen = QPen(QColor("#D4AF37"), 2)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.update)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._timer.start(100)  # 10 FPS is optimal for minimap

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._timer.stop()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        super().closeEvent(event)

    def stop(self) -> None:
        self._timer.stop()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # 1. Background
        painter.setBrush(self._bg_color)
        painter.setPen(self._border_pen)
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))

        # 2. Render Scene
        scene_rect = self._scene.itemsBoundingRect()
        if scene_rect.isEmpty() or scene_rect.width() <= 0 or scene_rect.height() <= 0:
            scene_rect = QRectF(-500, -500, 1000, 1000)

        target_rect = QRectF(self.rect().adjusted(6, 6, -6, -6))
        self._scene.render(painter, target_rect, scene_rect)

        # 3. Viewport Indicator
        view_polygon = self._viewer.mapToScene(self._viewer.viewport().rect())
        view_rect = view_polygon.boundingRect()

        sx = target_rect.width() / scene_rect.width()
        sy = target_rect.height() / scene_rect.height()

        vx = target_rect.x() + (view_rect.x() - scene_rect.x()) * sx
        vy = target_rect.y() + (view_rect.y() - scene_rect.y()) * sy
        vw = view_rect.width() * sx
        vh = view_rect.height() * sy

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(self._viewport_pen)
        painter.drawRect(QRectF(vx, vy, vw, vh))


class NodeSearchWidget(QFrame):
    """Floating quick-search bar to locate and select nodes on the graph."""

    node_selected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedWidth(280)
        self.setFixedHeight(180)
        self.setObjectName("nodeSearchWidget")
        self.setAccessibleName("Node Search")

        self.setStyleSheet("""
            #nodeSearchWidget {
                background-color: rgba(26, 16, 40, 230);
                border: 1px solid #D4AF37;
                border-radius: 6px;
            }
            QLineEdit {
                background: #140C24;
                color: #EDE6F7;
                border: 1px solid #3D1F7A;
                padding: 4px;
                border-radius: 4px;
            }
            QListWidget {
                background: transparent;
                border: none;
                color: #EDE6F7;
            }
            QListWidget::item:selected {
                background: #4A3866;
                color: #D4AF37;
            }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Find stage…")
        self.search_input.setAccessibleName("Find stage input")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._on_text_changed)
        self.search_input.returnPressed.connect(self._on_enter_pressed)
        layout.addWidget(self.search_input)

        self.results_list = QListWidget()
        self.results_list.setAccessibleName("Stage search results")
        self.results_list.itemClicked.connect(self._on_item_clicked)
        layout.addWidget(self.results_list)

        self._nodes: list[str] = []
        self.hide()

    def set_nodes(self, names: list[str]) -> None:
        self._nodes = names
        self._populate_list(names)

    def _populate_list(self, names: list[str]) -> None:
        self.results_list.clear()
        for name in names:
            item = QListWidgetItem(name)
            self.results_list.addItem(item)
        if self.results_list.count() > 0:
            self.results_list.setCurrentRow(0)

    def _on_text_changed(self, text: str) -> None:
        term = text.lower().strip()
        filtered = [n for n in self._nodes if term in n.lower()]
        self._populate_list(filtered)

    def _on_enter_pressed(self) -> None:
        if current := self.results_list.currentItem():
            self._select_node(current.text())

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        self._select_node(item.text())

    def _select_node(self, name: str) -> None:
        self.node_selected.emit(name)
        self.hide()
