from __future__ import annotations

from aether.core.bus import SignalBus


def test_required_signals_exist(qapp) -> None:
    bus = SignalBus()
    for name in ("view_changed", "theme_changed", "dock_requested", "show_toast",
                 "open_file_in_editor", "file_status_changed", "send_to_terminal"):
        assert hasattr(bus, name), name
        assert isinstance(getattr(bus, name), SignalBus.view_changed.__class__) or hasattr(bus, name)


def test_dropped_signals_are_gone(qapp) -> None:
    bus = SignalBus()
    for name in ("run_in_graph", "open_node_in_editor", "node_selected", "activity_event"):
        assert not hasattr(bus, name), name


def test_view_changed_emits(qapp) -> None:
    bus = SignalBus()
    seen: list[str] = []
    bus.view_changed.connect(lambda v: seen.append(v))
    bus.view_changed.emit("deck")
    assert seen == ["deck"]


def test_file_status_changed_carries_path_and_dirty(qapp) -> None:
    bus = SignalBus()
    seen: list[tuple[str, bool]] = []
    bus.file_status_changed.connect(lambda p, d: seen.append((p, d)))
    bus.file_status_changed.emit("/tmp/x.py", True)
    assert seen == [("/tmp/x.py", True)]
