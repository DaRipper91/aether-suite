"""NodeGraphQt custom node implementations for agentdeck multi-agent chains and symbolic types.

Ported and extended from Aether-legacy aether/ui/graph/nodes/ with adherence to Jules' rules:
- Pre-cached color tuples
- StageNode for Hexmind DAG stages with dependency wiring
- GlyphNode and AssertionNode preserved per owner mandate
"""

from __future__ import annotations

from NodeGraphQt import BaseNode

# Pre-cached RGB tuples for nodes
COLOR_STAGE_NORMAL = (38, 18, 69)     # Deep purple #261245
COLOR_STAGE_GATE = (85, 25, 35)       # Crimson tint for human gate
COLOR_STAGE_COMMAND = (25, 45, 65)    # Deep teal for slash command
COLOR_PORT_IN = (212, 175, 55)        # Liquid gold #D4AF37
COLOR_PORT_OUT = (185, 163, 227)      # Lavender #B9A3E3
COLOR_GLYPH = (123, 47, 201)          # Amethyst #7B2FC9
COLOR_ASSERTION = (42, 20, 50)        # Dark plum #2A1432


class StageNode(BaseNode):
    """Visual representation of a Hexmind ChainStage."""

    __identifier__ = "agentdeck.chain"
    NODE_NAME = "Stage"

    def __init__(self) -> None:
        super().__init__()
        self.set_color(*COLOR_STAGE_NORMAL)

        # Multi-input port for dependencies (depends_on)
        self.add_input("in", multi_input=True, display_name=True, color=COLOR_PORT_IN)
        # Multi-output port for dependents
        self.add_output("out", multi_output=True, display_name=True, color=COLOR_PORT_OUT)

        # Custom metadata properties
        self.create_property("stage_name", "stage")
        self.create_property("agent_target", "")
        self.create_property("skills", "")
        self.create_property("command", "")
        self.create_property("gate", False)
        self.create_property("domain", "")
        self.create_property("instructions", "")

    def update_style(self) -> None:
        """Update node background tint based on stage type (gate, command, or standard)."""
        if self.get_property("gate"):
            self.set_color(*COLOR_STAGE_GATE)
        elif self.get_property("command"):
            self.set_color(*COLOR_STAGE_COMMAND)
        else:
            self.set_color(*COLOR_STAGE_NORMAL)


class GlyphNode(BaseNode):
    """Visual representation of an Aether GLYPH symbolic structure."""

    __identifier__ = "aether.types"
    NODE_NAME = "Glyph"

    def __init__(self) -> None:
        super().__init__()
        self.set_name("GLYPH: Ω")
        self.set_color(*COLOR_GLYPH)

        self.add_output("glyph_out", multi_output=True, color=COLOR_PORT_IN)
        self.create_property("symbol", "Ω")
        self.create_property("semantic_id", "core.omega")


class AssertionNode(BaseNode):
    """Visual representation of an Aether ASSERT constraint/gate structure."""

    __identifier__ = "aether.types"
    NODE_NAME = "Assertion"

    def __init__(self) -> None:
        super().__init__()
        self.set_name("ASSERT: IDENTITY")
        self.set_color(*COLOR_ASSERTION)

        self.add_input("in", multi_input=True, color=COLOR_PORT_IN)
        self.add_output("out", multi_output=True, color=(217, 37, 37))

        self.create_property("assertion_type", "IDENTITY")
        self.create_property("uncertainty", 0.15)
