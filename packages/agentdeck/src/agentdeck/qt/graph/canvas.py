"""Interactive 2D node-graph canvas for multi-agent chains.

Integrates NodeGraphQt with agentdeck's Hexmind chain model, supporting:
- Visual StageNode representations
- Automatic topological DAG layout (rank by dependency depth)
- Dynamic connection updates to depends_on
- Minimap and quick-search floating overlays
- Save-through-plan synchronization
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from NodeGraphQt import NodeGraph
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .nodes import AssertionNode, GlyphNode, StageNode
from .overlays import GraphMinimap, NodeSearchWidget

if TYPE_CHECKING:
    from ...chain import Chain


class ChainGraphCanvas(QWidget):
    """Visual node-graph editor widget for multi-agent chains."""

    chain_modified = Signal()
    stage_selected = Signal(str)
    save_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("chainGraphCanvas")
        self.setAccessibleName("Chain Graph Canvas")

        self._chain: Chain | None = None
        self._stage_nodes: dict[str, StageNode] = {}
        self._loading: bool = False

        # Initialize NodeGraph
        self._graph = NodeGraph()
        self._graph.register_node(StageNode)
        self._graph.register_node(GlyphNode)
        self._graph.register_node(AssertionNode)

        # Style pipes: curved layout (0)
        viewer = self._graph.viewer()
        viewer.set_pipe_layout(0)

        # Wire graph signals
        self._graph.port_connected.connect(self._on_port_connected)
        self._graph.port_disconnected.connect(self._on_port_disconnected)
        self._graph.node_selection_changed.connect(self._on_node_selection_changed)

        # Top control bar
        self._bar = QHBoxLayout()
        self._bar.setContentsMargins(6, 4, 6, 4)

        self.btn_autolayout = QPushButton("Auto-Layout")
        self.btn_autolayout.setAccessibleName("Auto-layout graph stages")
        self.btn_autolayout.clicked.connect(self.auto_layout)

        self.btn_minimap = QPushButton("🗺 Minimap")
        self.btn_minimap.setCheckable(True)
        self.btn_minimap.setChecked(True)
        self.btn_minimap.setAccessibleName("Toggle graph minimap")
        self.btn_minimap.clicked.connect(self._toggle_minimap)

        self.btn_search = QPushButton("🔍 Find Stage")
        self.btn_search.setAccessibleName("Search stages on graph")
        self.btn_search.clicked.connect(self._toggle_search)

        self.btn_save = QPushButton("Save Graph")
        self.btn_save.setAccessibleName("Save graph chain")
        self.btn_save.clicked.connect(self.save_requested.emit)

        self.info_label = QLabel("No chain loaded")
        self.info_label.setStyleSheet("color: #9A9A9A; font-size: 11px;")

        self._bar.addWidget(self.btn_autolayout)
        self._bar.addWidget(self.btn_minimap)
        self._bar.addWidget(self.btn_search)
        self._bar.addWidget(self.btn_save)
        self._bar.addStretch(1)
        self._bar.addWidget(self.info_label)

        # Main layout
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(self._bar)

        # Graph widget
        graph_widget = self._graph.widget
        graph_widget.setAccessibleName("Graph Scene")
        layout.addWidget(graph_widget, 1)

        # Overlays: Minimap and Search
        self._minimap = GraphMinimap(viewer, self._graph.scene(), parent=self)
        self._search = NodeSearchWidget(parent=self)
        self._search.node_selected.connect(self.focus_stage)

        self._reposition_overlays()

    def closeEvent(self, event) -> None:  # noqa: N802
        self.stop()
        super().closeEvent(event)

    def stop(self) -> None:
        """Stop background timers and disconnect signals for clean shutdown."""
        if hasattr(self, "_minimap"):
            self._minimap.stop()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._reposition_overlays()

    def _reposition_overlays(self) -> None:
        if hasattr(self, "_minimap"):
            # Position minimap at bottom-right
            mw, mh = self._minimap.width(), self._minimap.height()
            self._minimap.move(self.width() - mw - 16, self.height() - mh - 16)
        if hasattr(self, "_search"):
            # Center search widget horizontally near top
            sw = self._search.width()
            self._search.move((self.width() - sw) // 2, 45)

    def _toggle_minimap(self) -> None:
        self._minimap.setVisible(self.btn_minimap.isChecked())

    def _toggle_search(self) -> None:
        if self._search.isVisible():
            self._search.hide()
        else:
            self._search.set_nodes(list(self._stage_nodes.keys()))
            self._search.show()
            self._search.search_input.setFocus()

    def load_chain(self, chain: Chain) -> None:
        """Load a Chain model and populate the visual graph canvas."""
        self._chain = chain
        self._loading = True
        self._stage_nodes.clear()

        try:
            self._graph.clear_session()
            self.info_label.setText(f"{chain.name} ({len(chain.stages)} stages)")

            # Create StageNode for each stage
            for s in chain.stages:
                node: StageNode = self._graph.create_node(
                    "agentdeck.chain.StageNode",
                    name=s.name,
                )
                node.set_property("stage_name", s.name)
                target = s.from_agent or s.agent or ""
                node.set_property("agent_target", target)
                node.set_property("skills", ", ".join(s.skills))
                node.set_property("command", s.command or "")
                node.set_property("gate", s.gate)
                node.set_property("domain", s.domain or "")
                node.set_property("instructions", s.instructions)
                node.update_style()
                self._stage_nodes[s.name] = node

            # Connect dependencies (depends_on)
            for s in chain.stages:
                node = self._stage_nodes[s.name]
                p_in = node.inputs()["in"]
                for dep_name in s.depends_on:
                    if dep_name in self._stage_nodes:
                        dep_node = self._stage_nodes[dep_name]
                        p_out = dep_node.outputs()["out"]
                        p_out.connect_to(p_in)

            self.auto_layout()
            self._search.set_nodes(list(self._stage_nodes.keys()))
        finally:
            self._loading = False

    def auto_layout(self) -> None:
        """Automatically arrange stage nodes into clean columns based on DAG dependency depth."""
        if not self._chain or not self._stage_nodes:
            return

        # 1. Compute topological ranks
        ranks: dict[str, int] = {}
        for s in self._chain.stages:
            if not s.depends_on:
                ranks[s.name] = 0

        # Iteratively assign ranks
        changed = True
        while changed:
            changed = False
            for s in self._chain.stages:
                if s.name not in ranks:
                    valid_deps = [dep for dep in s.depends_on if dep in ranks]
                    if len(valid_deps) == len(s.depends_on):
                        ranks[s.name] = 1 + max(ranks[dep] for dep in valid_deps)
                        changed = True

        # Assign fallback rank for any cycles or disconnected nodes
        max_rank = max(ranks.values(), default=0)
        for s in self._chain.stages:
            if s.name not in ranks:
                ranks[s.name] = max_rank + 1

        # 2. Position nodes by rank columns
        cols: dict[int, list[str]] = {}
        for s in self._chain.stages:
            r = ranks.get(s.name, 0)
            cols.setdefault(r, []).append(s.name)

        col_width = 340.0
        row_height = 180.0

        for col_idx in sorted(cols.keys()):
            stage_names = cols[col_idx]
            for row_idx, sname in enumerate(stage_names):
                node = self._stage_nodes.get(sname)
                if node:
                    x = col_idx * col_width
                    y = row_idx * row_height
                    node.set_pos(x, y)

        self._graph.fit_to_selection()

    def sync_to_chain(self, chain: Chain) -> None:
        """Synchronize node connections back into Chain.stages depends_on fields."""
        for s in chain.stages:
            node = self._stage_nodes.get(s.name)
            if node and "in" in node.inputs():
                p_in = node.inputs()["in"]
                connected_deps: list[str] = []
                for p in p_in.connected_ports():
                    source_node = p.node()
                    if isinstance(source_node, StageNode) and source_node.name() != s.name:
                        connected_deps.append(source_node.name())
                s.depends_on = sorted(connected_deps)

    def focus_stage(self, stage_name: str) -> None:
        """Center the viewport on the named stage node and select it."""
        node = self._stage_nodes.get(stage_name)
        if node:
            self._graph.clear_selection()
            node.set_selected(True)
            self._graph.center_on([node])
            self.stage_selected.emit(stage_name)

    def _on_port_connected(self, p_in, p_out) -> None:
        if self._loading:
            return
        node_in = p_in.node()
        node_out = p_out.node()
        if isinstance(node_in, StageNode) and isinstance(node_out, StageNode):
            dep_name = node_out.name()
            target_name = node_in.name()
            if self._chain:
                for s in self._chain.stages:
                    if s.name == target_name and dep_name not in s.depends_on:
                        s.depends_on.append(dep_name)
                        break
            self.chain_modified.emit()

    def _on_port_disconnected(self, p_in, p_out) -> None:
        if self._loading:
            return
        node_in = p_in.node()
        node_out = p_out.node()
        if isinstance(node_in, StageNode) and isinstance(node_out, StageNode):
            dep_name = node_out.name()
            target_name = node_in.name()
            if self._chain:
                for s in self._chain.stages:
                    if s.name == target_name and dep_name in s.depends_on:
                        s.depends_on.remove(dep_name)
                        break
            self.chain_modified.emit()

    def _on_node_selection_changed(self, nodes) -> None:
        if not nodes:
            return
        for node in nodes:
            if isinstance(node, StageNode):
                self.stage_selected.emit(node.name())
                break
