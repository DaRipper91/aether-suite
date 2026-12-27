"""``aether dashboard``."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from aether import textdash
from aether.data import Result

ROOT = Path(__file__).resolve().parents[1]


def test_it_runs_with_neither_pyside6_nor_pyte(tmp_path) -> None:
    code = ("import sys; sys.modules['PySide6'] = None; sys.modules['pyte'] = None; "
            "from aether.cli import main; raise SystemExit(main(['dashboard', '--json']))")
    env = {**os.environ, "HOME": str(tmp_path), "PYTHONPATH": str(ROOT), "AETHER_PROJECTS_DIR": str(tmp_path),
           "AETHER_ARMORY_DIR": str(tmp_path / "armory")}
    (tmp_path / "armory" / "hosts").mkdir(parents=True)
    (tmp_path / "armory" / "hosts" / "registry.toml").write_text('[laptop]\nkind = "linux"\n')
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=120)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert list(out) == list(textdash.RENDER)
    assert out["fleet"]["ok"] and out["repos"]["ok"]


def test_hostile_text_cannot_steer_the_terminal_and_lines_fit_a_phone() -> None:
    results = {
        "activity": Result.success({"events": [{"when": 0, "source": "r", "text": "\x1b]0;owned\x07\n" + "x " * 80}],
                                    "notes": []}),
        "agents": Result.failure("boom"),
        "skills": Result.success({"audit_totals": None}),
    }
    out = textdash.render(results, 40)
    assert "\x1b" not in out and "\x07" not in out
    assert all(len(line) <= 40 for line in out.splitlines())
    assert "unavailable: boom" in out and "unexpected data" in out


def test_one_section_can_be_asked_for(capsys, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("AETHER_PROJECTS_DIR", str(tmp_path))
    assert textdash.main(["repos"]) == 0
    assert capsys.readouterr().out.startswith("REPOS\n0 repositories")


def test_a_hyphenated_name_is_not_split_across_lines() -> None:
    sets = {"sets": [{"name": "core", "members": [{"where": {"pixel": "same"}}]}],
            "tools": [], "hosts": {"pixel": "x"}}
    out = textdash.render({"sets": Result.success(sets)}, 24)
    assert "pixel 1/1" in out.replace("\n    ", " ")
    assert "da-\n" not in out
