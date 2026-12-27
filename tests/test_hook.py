"""The opt-in InstructionsLoaded hook: the settings edit and the log. Payload fields were captured on 2.1.352."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from aether import toolcli
from aether.agentcfg import hook

ROOT = Path(__file__).resolve().parents[1]


def payload(**extra: str) -> str:
    return json.dumps({"session_id": "s1", "cwd": "/p", "hook_event_name": hook.EVENT, "file_path": "/p/CLAUDE.md",
                       "memory_type": "Project", "load_reason": "session_start", "content": "SECRET", **extra})


def test_record_keeps_only_paths_and_labels(tmp_path: Path) -> None:
    log = tmp_path / "state" / "log.jsonl"
    assert hook.record(payload(), log)
    assert not hook.record("not json", log) and not hook.record("[]", log) and not hook.record("{}", log)
    [entry] = hook.read_log(log)
    assert entry["file_path"] == "/p/CLAUDE.md" and "SECRET" not in log.read_text()
    assert log.stat().st_mode & 0o777 == 0o600


def test_install_keeps_other_settings_and_hooks_and_remove_restores_them(tmp_path: Path) -> None:
    path = hook.settings_path(tmp_path)
    path.parent.mkdir()
    before = {"model": "x", "hooks": {"Stop": [{"hooks": []}], hook.EVENT: [{"hooks": [{"command": "mine"}]}]}}
    path.write_text(json.dumps(before))
    hook.install(tmp_path, "/venv/bin/python")
    assert hook.installed(tmp_path) and "already" in hook.install(tmp_path)
    after = json.loads(path.read_text())
    assert after["hooks"]["Stop"] == before["hooks"]["Stop"] and len(after["hooks"][hook.EVENT]) == 2
    assert list(path.parent.glob("settings.json.aether-bak-*"))
    hook.remove(tmp_path)
    assert json.loads(path.read_text()) == before


def test_a_linked_settings_file_stays_a_link_and_a_broken_one_is_left_alone(tmp_path: Path) -> None:
    real = tmp_path / "dotfiles" / "settings.json"
    real.parent.mkdir()
    real.write_text("{}")
    path = hook.settings_path(tmp_path)
    path.parent.mkdir()
    path.symlink_to(real)
    hook.install(tmp_path)
    assert path.is_symlink() and hook.EVENT in real.read_text()
    real.write_text("{ not json")
    with pytest.raises(ValueError):
        hook.install(tmp_path)
    assert real.read_text() == "{ not json"


def test_the_command_asks_before_changing_and_never_prints_other_settings(tmp_path: Path, monkeypatch,
                                                                          capsys) -> None:
    path = tmp_path / "settings.json"
    path.write_text('{"env": {"API_KEY": "SECRET"}}')
    monkeypatch.setattr(hook, "settings_path", lambda home=None: path)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert toolcli.run(["hook", "install"]) == 1                      # no terminal to confirm on
    assert hook.EVENT not in path.read_text() and "SECRET" not in capsys.readouterr().out


def test_the_installed_command_runs_from_another_folder_and_exits_zero(tmp_path: Path) -> None:
    command = [sys.executable, "-P", "-m", "aether.agentcfg.hook", "record"]
    env = {"XDG_STATE_HOME": str(tmp_path), "PYTHONPATH": str(ROOT), "HOME": str(tmp_path)}
    for text in (payload(), "garbage"):
        assert subprocess.run(command, input=text, text=True, env=env, cwd=tmp_path, timeout=30).returncode == 0
    assert len(hook.read_log(hook.log_path(tmp_path, env))) == 1
