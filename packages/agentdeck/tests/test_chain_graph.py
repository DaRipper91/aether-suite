
from PySide6.QtWidgets import QApplication

from agentdeck.chain import Chain, ChainStage
from agentdeck.qt.graph import AssertionNode, ChainGraphCanvas, GlyphNode, StageNode


def test_chain_graph_node_types():
    QApplication.instance() or QApplication([])
    s = StageNode()
    assert s.NODE_NAME == "Stage"
    assert "in" in s.inputs()
    assert "out" in s.outputs()

    g = GlyphNode()
    assert g.NODE_NAME == "Glyph"
    assert "glyph_out" in g.outputs()
    assert g.get_property("symbol") == "Ω"

    a = AssertionNode()
    assert a.NODE_NAME == "Assertion"
    assert "in" in a.inputs()
    assert "out" in a.outputs()


def test_chain_graph_load_and_autolayout(home):
    app = QApplication.instance() or QApplication([])

    stages = [
        ChainStage(name="recon", agent="opencode"),
        ChainStage(name="build", from_agent="code-implementer", depends_on=["recon"]),
        ChainStage(name="verify", agent="opencode", depends_on=["build"]),
        ChainStage(name="doc", from_agent="readme-forge", depends_on=["recon"]),
        ChainStage(name="release", agent="claude", depends_on=["verify", "doc"], gate=True),
    ]
    chain = Chain(name="full-pipeline", path=home / "full-pipeline.toml", stages=stages)

    canvas = ChainGraphCanvas()
    try:
        canvas.load_chain(chain)

        assert len(canvas._stage_nodes) == 5
        assert "recon" in canvas._stage_nodes
        assert "release" in canvas._stage_nodes

        # Release stage has gate=True
        release_node = canvas._stage_nodes["release"]
        assert release_node.get_property("gate") is True

        # Check position columns (topological DAG rank)
        recon_x = canvas._stage_nodes["recon"].pos()[0]
        build_x = canvas._stage_nodes["build"].pos()[0]
        verify_x = canvas._stage_nodes["verify"].pos()[0]
        release_x = canvas._stage_nodes["release"].pos()[0]

        assert recon_x < build_x
        assert build_x < verify_x
        assert verify_x < release_x
    finally:
        canvas.stop()
        canvas.deleteLater()
        app.processEvents()


def test_chain_graph_wiring_and_sync(home):
    app = QApplication.instance() or QApplication([])

    stages = [
        ChainStage(name="stage-a", agent="opencode"),
        ChainStage(name="stage-b", agent="opencode"),
    ]
    chain = Chain(name="wire-test", path=home / "wire.toml", stages=stages)

    canvas = ChainGraphCanvas()
    try:
        canvas.load_chain(chain)

        modified_events = []
        canvas.chain_modified.connect(lambda: modified_events.append(True))

        # Connect stage-a -> stage-b
        node_a = canvas._stage_nodes["stage-a"]
        node_b = canvas._stage_nodes["stage-b"]

        node_a.outputs()["out"].connect_to(node_b.inputs()["in"])
        assert len(modified_events) > 0
        assert "stage-a" in chain.stages[1].depends_on

        # Sync to chain
        canvas.sync_to_chain(chain)
        assert chain.stages[1].depends_on == ["stage-a"]

        # Disconnect
        node_a.outputs()["out"].disconnect_from(node_b.inputs()["in"])
        assert "stage-a" not in chain.stages[1].depends_on
    finally:
        canvas.stop()
        canvas.deleteLater()
        app.processEvents()
