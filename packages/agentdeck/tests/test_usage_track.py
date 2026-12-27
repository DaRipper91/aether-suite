import json

from typer.testing import CliRunner

from agentdeck import deck, plan, sync, usage
from agentdeck.cli import app

runner = CliRunner()


def transcript(home, name, lines):
    f = home / ".claude/projects/-home-x" / f"{name}.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("".join(json.dumps(x) + "\n" for x in lines))
    return f


def tool(name, **inp):
    return {"timestamp": "2026-09-20T10:00:00Z",
            "message": {"content": [{"type": "tool_use", "name": name, "input": inp}]}}


def test_usage_counts_skills_agents_mcp_and_slash(home):
    transcript(home, "a", [
        tool("Skill", skill="pdf-tools"), tool("Skill", skill="pdf-tools", args="x"),
        tool("Skill", skill="tool@market:tool-skill"), tool("Agent", subagent_type="reviewer", prompt="p"),
        tool("mcp__fetch__get", url="u"),
        {"timestamp": "2026-09-21T09:00:00Z", "message": {"content": "<command-name>/deploy</command-name>"}},
    ])
    items = {i.id: i for i in deck.load()}
    assert items["claude:skill:global:pdf-tools"].extra["uses"] == 2
    assert items["claude:skill:global:pdf-tools"].extra["last_used"].startswith("2026-09-20")
    assert items["claude:skill:plugin:tool@market:tool-skill"].extra["uses"] == 1  # namespaced name
    assert items["claude:agent:global:reviewer"].extra["uses"] == 1
    assert items["claude:mcp:global:fetch"].extra["uses"] == 1
    assert items["claude:command:global:deploy"].extra["uses"] == 1
    assert items["claude:skill:global:azure-cost"].extra["uses"] == 0
    assert "uses" not in items["codex:skill:global:niri-forge"].extra  # unknown, not "unused"
    unused = {i.name for i in deck.search(list(items.values()), "used:no kind:skill")}
    assert "azure-cost" in unused and "pdf-tools" not in unused and "niri-forge" not in unused
    assert deck.usage_text(items["claude:skill:global:pdf-tools"]) == "2× · last 2026-09-20"


def test_usage_cache_rescans_only_changed_files(home, monkeypatch):
    f = transcript(home, "b", [tool("Skill", skill="vague")])
    assert usage.counts()["skill:vague"][0] == 1
    calls = []
    real = usage._scan_file
    monkeypatch.setattr(usage, "_scan_file", lambda p: calls.append(p) or real(p))
    usage.counts()
    assert calls == []  # unchanged → cached
    f.write_text(f.read_text() + json.dumps(tool("Skill", skill="vague")) + "\n")
    assert usage.counts()["skill:vague"][0] == 2 and len(calls) == 1


def test_track_existing_copies(home):
    items = deck.load()
    src = next(i for i in items if i.id == "claude:skill:global:pdf-tools")
    copy_ = next(i for i in items if i.id == f"claude:skill:project:{home}/Projects/app:pdf-tools")
    before = (home / "Projects/app/.claude/skills/pdf-tools/SKILL.md").read_text()
    plan.apply(sync.plan_track(src, [copy_]))
    assert (home / "Projects/app/.claude/skills/pdf-tools/SKILL.md").read_text() == before  # no file touched
    assert next(i for i in deck.load() if i.id == copy_.id).extra["sync"] == "edited"  # it diverged
    assert "already tracked" in sync.plan_track(src, [copy_]).skipped[0]
    codex = next(i for i in deck.load() if i.id == "codex:skill:global:pdf-tools")
    plan.apply(sync.plan_track(src, [codex]))
    assert next(i for i in deck.load() if i.id == codex.id).extra["sync"] == "edited"


def test_prune_disables_unused_by_default(home):
    transcript(home, "p", [tool("Skill", skill="pdf-tools")])
    r = runner.invoke(app, ["prune", "--yes"])
    assert r.exit_code == 0
    assert not (home / ".claude/skills/azure-cost").exists()  # unused → disabled
    assert (home / ".claude/skills/pdf-tools").exists()  # used → kept
    assert (home / ".codex/skills/niri-forge").exists()  # no usage data → never targeted
    r = runner.invoke(app, ["undo", "--yes"])
    assert r.exit_code == 0 and (home / ".claude/skills/azure-cost").exists()


def test_prune_delete_flag_trashes_explicit_ref(home):
    r = runner.invoke(app, ["prune", "azure-cost", "--delete", "--yes"])
    assert r.exit_code == 0 and not (home / ".claude/skills/azure-cost").exists()
    r = runner.invoke(app, ["undo", "--yes"])
    assert r.exit_code == 0 and (home / ".claude/skills/azure-cost").exists()
