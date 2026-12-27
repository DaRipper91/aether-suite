"""The Skill sets and Activity panels."""
from __future__ import annotations

import hashlib
import json
import subprocess

from aether.data import Result
from aether.data.activity import ActivitySource
from aether.data.skillsets import SkillSetsSource, tally
from aether.ui.views.dashboard import render_activity, render_skillsets
from aether.ui.views.skillsets import SkillSetsDialog


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def sets_fixture(tmp_path):
    agentic, armory, home = tmp_path / "agentic", tmp_path / "armory", tmp_path / "home"
    group = agentic / "rip-it-apart-family/core"
    put(group / "skills/one/SKILL.md", "one")
    put(group / "skills/two/SKILL.md", "two")
    put(group / "agents/critic.md", "critic")
    put(group / "agents/critic.2.toml", "critic again")
    put(home / ".claude/skills/one/SKILL.md", "one")
    put(home / ".claude/skills/two/SKILL.md", "changed")
    put(home / ".claude/agents/critic.md", "critic")
    put(home / ".codex/skills/one/SKILL.md", "one")
    sha = hashlib.sha256(b"one").hexdigest()[:16]
    put(armory / "inventory/pixel.json",
        json.dumps({"generated": "2026-10-20T10", "items": [{"kind": "skill", "name": "one", "sha": sha}]}))
    put(armory / "inventory/broken.json", "not json")
    return SkillSetsSource(agentic, armory, home)


def test_skill_sets_count_what_each_place_has(qapp, tmp_path) -> None:
    result = sets_fixture(tmp_path).fetch()
    assert result.ok, result.error
    data = result.data
    members = data["sets"][0]["members"]
    assert [m["name"] for m in members] == ["critic", "one", "two"]
    assert data["tools"] == ["claude", "codex"] and data["hosts"] == {"pixel": "2026-10-20"}
    assert tally(members, "claude") == (3, 3, 1)
    assert tally(members, "codex") == (1, 2, 0)                       # agents do not apply to Codex
    assert tally(members, "pixel") == (1, 3, 0)
    assert "3/3*" in render_skillsets(data) and "1/2" in render_skillsets(data)
    dialog = SkillSetsDialog(data)
    top = dialog.table.topLevelItem(0)
    assert top.childCount() == 3 and top.child(2).text(1) == "differs" and top.child(2).text(2) == "missing"


def test_activity_merges_sources_and_survives_a_missing_one(tmp_path) -> None:
    repo = tmp_path / "projects/app"
    repo.mkdir(parents=True)
    for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "token=ghp_" + "a" * 36]):
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                       check=True, capture_output=True)
    source = ActivitySource(tmp_path / "projects", "http://127.0.0.1:1", moves_root=tmp_path / "moves", timeout=0.3)
    result = source.fetch()
    assert result.ok, result.error
    assert [e["source"] for e in result.data["events"]] == ["app"]
    assert "ghp_" not in result.data["events"][0]["text"]
    assert result.data["notes"] == ["Mímir not read"]
    assert "Mímir not read" in render_activity(result.data)
    assert "Nothing recent." in render_activity(Result.success({"events": [], "notes": []}).data)


def test_the_dashboard_scrolls_rather_than_forcing_a_tall_window(qapp, theme) -> None:
    from aether.core.bus import SignalBus
    from aether.ui.views.dashboard import DashboardView

    view = DashboardView(theme, SignalBus())
    try:
        assert view.minimumSizeHint().height() <= 600
    finally:
        view.close()


def test_the_repositorys_status_banner_is_not_a_difference(tmp_path) -> None:
    from aether.data.skillsets import _sha

    plain = "---\nname: one\n---\n\nBody\n"
    banner = "<!-- ai-agentic:status:begin -->\n> **AI_Agentic status:** X\n<!-- ai-agentic:status:end -->\n"
    put(tmp_path / "plain.md", plain)
    put(tmp_path / "marked.md", plain.replace("---\n\nBody", "---\n\n" + banner + "\n\nBody"))
    put(tmp_path / "plain.toml", 'name = "one"\n')
    put(tmp_path / "marked.toml", '# AI_Agentic status: X\n# Lineage: y\nname = "one"\n')
    assert _sha(tmp_path / "marked.md") == _sha(tmp_path / "plain.md")
    assert _sha(tmp_path / "marked.toml") == _sha(tmp_path / "plain.toml")


def test_names_on_the_dashboard_lead_somewhere(qapp, theme, tmp_path) -> None:
    from aether.core.bus import SignalBus
    from aether.ui.views.dashboard import DashboardView, render_repos

    repo = {"name": "a <b>", "path": str(tmp_path / "a b:c"), "branch": "main", "dirty": 1, "ahead": 0,
            "behind": 0, "error": "", "ci": ""}
    out = render_repos({"repos": [repo]})
    assert "a &lt;b&gt;" in out and "href='map:" in out
    href = out.split("href='")[1].split("'")[0]
    bus = SignalBus()
    seen: list[tuple] = []
    bus.folder_requested.connect(lambda p: seen.append(("map", p)))
    bus.device_requested.connect(lambda h: seen.append(("device", h)))
    bus.dock_requested.connect(lambda v: seen.append(("view", v)))
    view = DashboardView(theme, bus, [])
    try:
        for link in (href, "device:pixel", "view:mimir", "nonsense:x"):
            view.follow(link)
    finally:
        view.close()
    assert seen == [("map", repo["path"]), ("device", "pixel"), ("view", "mimir")]


def test_the_window_takes_a_link_to_the_map(qapp, theme, settings, tmp_path) -> None:
    from aether.core.bus import SignalBus
    from aether.ui.main_window import AetherMainWindow

    bus = SignalBus()
    window = AetherMainWindow(settings, theme, bus)
    try:
        bus.folder_requested.emit(str(tmp_path))
        assert window._stack.currentWidget()._fixed_root == str(tmp_path)
        bus.device_requested.emit("pixel")
    finally:
        window.shutdown()
