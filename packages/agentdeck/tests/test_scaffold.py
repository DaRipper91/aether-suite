import pytest

from agentdeck.model import Kind
from agentdeck.plan import Conflict, apply, undo
from agentdeck.scaffold import (
    SUPPORTED_TARGETS,
    plan_create_item,
    render_template,
    resolve_destination,
    validate_name,
)


def test_validate_name():
    assert validate_name("my-agent") == "my-agent"
    assert validate_name("recon_1") == "recon_1"
    assert validate_name("Agent99") == "Agent99"

    with pytest.raises(ValueError, match="cannot be empty"):
        validate_name("   ")

    with pytest.raises(ValueError, match="Invalid item name"):
        validate_name("-invalid-leading")

    with pytest.raises(ValueError, match="Invalid item name"):
        validate_name("name with spaces")

    with pytest.raises(ValueError, match="directory traversal"):
        validate_name("evil/path")

    with pytest.raises(ValueError, match="directory traversal"):
        validate_name("../escape")


def test_resolve_and_render_all_supported_targets(home):
    for target in SUPPORTED_TARGETS:
        dst, root = resolve_destination(target.kind, target.provider, "test-item")
        assert dst.is_relative_to(root)
        content = render_template(target.kind, target.provider, "test-item", "A test description")
        assert len(content) > 10

        # Provider specific format checks
        if target.provider == "codex" and target.kind is Kind.AGENT:
            assert dst.name == "test_item.toml"
            assert 'developer_instructions = """' in content
        elif target.provider == "claude" and target.kind is Kind.AGENT:
            assert dst.name == "test-item.md"
            assert "---" in content
        elif target.kind is Kind.SKILL:
            assert dst.name == "SKILL.md"
            assert "# test-item" in content
        elif target.kind is Kind.CHAIN:
            assert dst.name == "test-item.toml"
            assert "[[stages]]" in content


def test_plan_create_item_execution_and_undo(home):
    plan, dst = plan_create_item(Kind.AGENT, "claude", "scout-bot", "Autonomous reconnaissance")
    assert not dst.exists()
    assert len(plan.actions) == 1
    assert plan.actions[0]["op"] == "write"

    # Apply plan
    apply(plan)
    assert dst.exists()
    content = dst.read_text()
    assert "name: scout-bot" in content
    assert "Autonomous reconnaissance" in content

    # Applying again should raise Conflict
    with pytest.raises(Conflict, match="already exists"):
        plan_create_item(Kind.AGENT, "claude", "scout-bot", "Duplicate attempt")

    # Undo plan
    reverted = undo()
    assert reverted is not None
    assert not dst.exists()


def test_codex_agent_is_toml_and_snake_cased(home):
    plan, dst = plan_create_item(Kind.AGENT, "codex", "code-generator", "Generates code")
    assert dst.name == "code_generator.toml"
    apply(plan)
    assert dst.exists()
    text = dst.read_text()
    assert 'name = "code_generator"' in text
    assert 'description = "Generates code"' in text
    assert 'developer_instructions = """' in text
