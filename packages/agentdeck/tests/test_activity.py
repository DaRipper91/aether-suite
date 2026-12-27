import json
from pathlib import Path

from agentdeck.activity import ActivityEvent, ActivityStore, record_event


def test_append_and_recent_roundtrip(tmp_path: Path) -> None:
    store = ActivityStore(path=tmp_path / "activity.jsonl")
    store.append(ActivityEvent(event="run.started", provider="claude", run_id="r1", detail="hello"))
    store.append(ActivityEvent(event="run.finished", provider="claude", run_id="r1"))
    events = store.recent()
    assert len(events) == 2
    assert events[0].event == "run.started"
    assert events[1].event == "run.finished"
    assert events[0].detail == "hello"


def test_recent_respects_limit(tmp_path: Path) -> None:
    store = ActivityStore(path=tmp_path / "activity.jsonl")
    for i in range(5):
        store.append(ActivityEvent(event=f"e{i}", provider="x"))
    assert len(store.recent(limit=2)) == 2


def test_malformed_lines_skipped(tmp_path: Path) -> None:
    path = tmp_path / "activity.jsonl"
    path.write_text('{"event":"ok","provider":"p"}\nnot json\n{"event":"ok2","provider":"p2"}\n')
    store = ActivityStore(path=path)
    events = store.recent()
    assert [e.event for e in events] == ["ok", "ok2"]


def test_record_event_helper(tmp_path: Path, monkeypatch) -> None:
    import agentdeck.activity as mod
    monkeypatch.setattr(mod, "data_dir", lambda: tmp_path)
    ev = record_event("run.failed", "codex", run_id="r2", detail="boom")
    assert ev.event == "run.failed"
    lines = (tmp_path / "activity.jsonl").read_text().splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["provider"] == "codex"
    assert payload["detail"] == "boom"


def test_clear_removes_file(tmp_path: Path) -> None:
    path = tmp_path / "activity.jsonl"
    store = ActivityStore(path=path)
    store.append(ActivityEvent(event="x", provider="p"))
    assert path.exists()
    store.clear()
    assert not path.exists()
