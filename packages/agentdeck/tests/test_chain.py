"""Tests for chain model, Hexmind TOML parsing, doctor validation, and plan ops."""

from pathlib import Path

from agentdeck.chain import (
    Chain,
    ChainStage,
    doctor_check_chain,
    load_chain,
    plan_create_chain,
    plan_delete_chain,
    plan_save_chain,
    scan_chains,
)
from agentdeck.model import Item, Kind


def test_chain_roundtrip_toml(tmp_path: Path):
    stage1 = ChainStage(
        name="spec",
        instructions="Draft technical specification.",
        agent="opencode",
        domain="research",
        gate=True,
    )
    stage2 = ChainStage(
        name="build",
        instructions="Implement according to spec.",
        from_agent="code-implementer",
        skills=["rapid-tdd-loop", "code-researcher"],
        command="/review",
        depends_on=["spec"],
        domain="implementation",
    )
    chain = Chain(
        name="test-pipeline",
        path=tmp_path / "test-pipeline.toml",
        description="A multi-stage pipeline",
        stages=[stage1, stage2],
    )

    toml_text = chain.to_toml()
    assert 'name = "test-pipeline"' in toml_text
    assert 'description = "A multi-stage pipeline"' in toml_text
    assert 'skills = ["rapid-tdd-loop", "code-researcher"]' in toml_text
    assert 'depends_on = ["spec"]' in toml_text
    assert 'from = "code-implementer"' in toml_text
    assert 'command = "/review"' in toml_text
    assert "gate = true" in toml_text

    target_file = tmp_path / "test-pipeline.toml"
    target_file.write_text(toml_text, encoding="utf-8")

    loaded = load_chain(target_file)
    assert loaded.name == "test-pipeline"
    assert loaded.description == "A multi-stage pipeline"
    assert len(loaded.stages) == 2
    assert loaded.stages[0].name == "spec"
    assert loaded.stages[0].gate is True
    assert loaded.stages[1].from_agent == "code-implementer"
    assert loaded.stages[1].skills == ["rapid-tdd-loop", "code-researcher"]
    assert loaded.stages[1].depends_on == ["spec"]


def test_doctor_check_structure():
    # Empty chain
    c_empty = Chain(name="", path=Path("empty.toml"), description="", stages=[])
    w = doctor_check_chain(c_empty)
    assert "Chain has no name" in w
    assert "Chain has no description" in w
    assert "Chain has no stages" in w

    # Duplicate stage names
    c_dup = Chain(
        name="dup-chain",
        path=Path("dup.toml"),
        description="desc",
        stages=[
            ChainStage(name="step", agent="claude"),
            ChainStage(name="step", agent="opencode"),
        ],
    )
    w = doctor_check_chain(c_dup)
    assert any("duplicate stage names" in msg for msg in w)

    # Missing target
    c_no_target = Chain(
        name="no-target",
        path=Path("no-target.toml"),
        description="desc",
        stages=[ChainStage(name="step-1")],
    )
    w = doctor_check_chain(c_no_target)
    assert any("specifies no agent, from, or command" in msg for msg in w)


def test_doctor_check_dag_validation():
    # Self-dependency
    c_self = Chain(
        name="self-dep",
        path=Path("self.toml"),
        description="desc",
        stages=[ChainStage(name="step-1", agent="claude", depends_on=["step-1"])],
    )
    w = doctor_check_chain(c_self)
    assert any("depends on itself" in msg for msg in w)

    # Non-existent dependency
    c_missing_dep = Chain(
        name="missing-dep",
        path=Path("missing.toml"),
        description="desc",
        stages=[ChainStage(name="step-1", agent="claude", depends_on=["unknown-step"])],
    )
    w = doctor_check_chain(c_missing_dep)
    assert any("depends on non-existent stage" in msg for msg in w)

    # Cycle detection: A -> B -> A
    c_cycle = Chain(
        name="cycle-chain",
        path=Path("cycle.toml"),
        description="desc",
        stages=[
            ChainStage(name="step-a", agent="claude", depends_on=["step-b"]),
            ChainStage(name="step-b", agent="opencode", depends_on=["step-a"]),
        ],
    )
    w = doctor_check_chain(c_cycle)
    assert any("Dependency cycle detected" in msg for msg in w)


def test_doctor_check_catalog_cross_referencing():
    catalog = [
        Item(Kind.AGENT, "code-implementer", "claude", "global", "/path/to/agent.md"),
        Item(Kind.SKILL, "rapid-tdd-loop", "claude", "global", "/path/to/skill"),
        Item(Kind.COMMAND, "review", "claude", "global", "/path/to/cmd.md"),
    ]

    c = Chain(
        name="valid-refs",
        path=Path("valid.toml"),
        description="desc",
        stages=[
            ChainStage(
                name="step-1",
                from_agent="code-implementer",
                skills=["rapid-tdd-loop"],
                command="/review",
            )
        ],
    )
    assert not doctor_check_chain(c, catalog=catalog)

    c_bad_refs = Chain(
        name="bad-refs",
        path=Path("bad.toml"),
        description="desc",
        stages=[
            ChainStage(
                name="step-1",
                from_agent="missing-agent",
                skills=["missing-skill"],
                command="/missing-command",
            )
        ],
    )
    w = doctor_check_chain(c_bad_refs, catalog=catalog)
    assert any("references agent 'missing-agent'" in msg for msg in w)
    assert any("references skill 'missing-skill'" in msg for msg in w)
    assert any("references command '/missing-command'" in msg for msg in w)


def test_scan_chains(tmp_path: Path):
    d1 = tmp_path / "chains1"
    d2 = tmp_path / "chains2"
    d1.mkdir()
    d2.mkdir()

    (d1 / "c1.toml").write_text('name = "c1"\ndescription = "c1 desc"\n[[stages]]\nname = "s1"\nagent = "claude"\n')
    (d2 / "c2.toml").write_text('name = "c2"\ndescription = "c2 desc"\n[[stages]]\nname = "s1"\nagent = "opencode"\n')
    (d2 / "bad.toml").write_text("invalid toml{{")

    chains = scan_chains(roots=[d1, d2])
    assert len(chains) == 3
    by_name = {c.name: c for c in chains}
    assert "c1" in by_name
    assert "c2" in by_name
    assert "bad" in by_name
    assert any("Malformed TOML" in msg for msg in by_name["bad"].warnings)


def test_plan_create_save_and_delete(tmp_path: Path):
    # 1. Create plan
    chain, p_create = plan_create_chain("new-chain", "A newly created chain", directory=tmp_path)
    assert p_create.summary == "create chain 'new-chain'"
    assert p_create.actions[0]["op"] == "write"

    # Write file out
    chain.path.write_text(chain.to_toml(), encoding="utf-8")

    # 2. Save plan (edit)
    chain.description = "Updated description"
    p_save = plan_save_chain(chain)
    assert p_save.summary == "save chain 'new-chain'"
    assert p_save.actions[0]["op"] == "replace"
    assert "Updated description" in p_save.actions[0]["content"]

    # 3. Delete plan
    p_del = plan_delete_chain(chain)
    assert p_del.summary == "delete chain 'new-chain'"
    assert p_del.actions[0]["op"] == "move"
    assert "trash" in p_del.actions[0]["dst"]
