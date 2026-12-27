import signal
import subprocess
import sys

from agentdeck import health


def test_stdio_probe_starts_and_stops_process_group(monkeypatch, tmp_path):
    server = tmp_path / "srv.py"
    server.write_text("import sys\nsys.stdin.readline()\n"
                      "print('{\"jsonrpc\":\"2.0\",\"id\":1,\"result\":{}}', flush=True)\n")
    real_popen = subprocess.Popen
    options = {}
    signals = []

    def popen(*args, **kwargs):
        options.update(kwargs)
        return real_popen(*args, **kwargs)

    monkeypatch.setattr(health.subprocess, "Popen", popen)
    monkeypatch.setattr(health.os, "killpg", lambda pid, sig: signals.append((pid, sig)))

    cfg = {"command": sys.executable, "args": [str(server)]}
    assert health._probe_stdio(cfg, 2) is None
    assert options["start_new_session"] is True
    assert signals[0][1] == signal.SIGTERM
    assert signals[1][1] == signal.SIGKILL


def test_stop_process_group_escalates_and_reaps(monkeypatch):
    class Process:
        pid = 9876
        waits = 0

        def wait(self, timeout=None):
            self.waits += 1
            if timeout is not None:
                raise subprocess.TimeoutExpired("mcp", timeout)
            return -signal.SIGKILL

    proc = Process()
    signals = []
    monkeypatch.setattr(health.os, "killpg", lambda pid, sig: signals.append((pid, sig)))

    health._stop_process_group(proc)

    assert signals == [(proc.pid, signal.SIGTERM), (proc.pid, signal.SIGKILL)]
    assert proc.waits == 2



class _GoneStdin:
    def write(self, data):
        return len(data)

    def flush(self):
        raise BrokenPipeError(32, "Broken pipe")

    def close(self):
        raise BrokenPipeError(32, "Broken pipe")  # buffered bytes still can't be written


def _fake_server(code):
    proc = type("P", (), {})()
    proc.stdin, proc.pid = _GoneStdin(), 0
    proc.poll = lambda: code
    return proc


def test_stdio_probe_reports_server_gone_before_handshake(monkeypatch):
    # The server can exit (or close stdin) before the handshake is written: that is a finding,
    # not a BrokenPipeError out of the doctor.
    monkeypatch.setattr(health, "_stop_process_group", lambda proc: None)
    cfg = {"command": "srv"}
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _fake_server(0))
    assert health._probe_stdio(cfg, timeout=1) == "exited with code 0 before reading initialize"
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _fake_server(None))
    assert health._probe_stdio(cfg, timeout=1) == "closed its input before reading initialize"
