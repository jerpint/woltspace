"""The lodge tunnel watcher restarts cloudflared with back-off, and stops at shutdown.

No real cloudflared, network or sleeping: the lib start/stop helpers are fakes
and the watcher's waits go through a scripted stop event.
"""

import json
import threading

import pytest

from server import tunnel as st

st._import_lib()
import tunnel as lib  # noqa: E402  (container/lib, on sys.path after _import_lib)


class ScriptedStop:
    """Stands in for the watcher's stop event: records each wait.

    The first `waits` waits return False (keep going); the next one returns True.
    """

    def __init__(self, waits):
        self.left = waits
        self.waited = []
        self.flag = False

    def wait(self, seconds):
        self.waited.append(seconds)
        self.left -= 1
        if self.left < 0:
            self.flag = True
        return self.flag

    def set(self):
        self.flag = True

    def clear(self):
        self.flag = False

    def is_set(self):
        return self.flag


@pytest.fixture
def lodge(tmp_path, monkeypatch):
    monkeypatch.setattr(st, "SPACE_PLATFORM_DIR", tmp_path)
    monkeypatch.setattr(st, "TUNNEL_STATE_FILE", tmp_path / "tunnel.json")
    monkeypatch.setattr(st, "TUNNEL_LOG_FILE", tmp_path / "tunnel.log")
    for name in ("_tunnel_url", "_tunnel_domain", "_tunnel_hostname", "_pid", "_watcher"):
        monkeypatch.setattr(st, name, getattr(st, name))
    monkeypatch.setattr(st, "_stop", threading.Event())
    monkeypatch.setenv("WOLTSPACE_PUBLIC_TUNNEL", "true")
    monkeypatch.delenv("CLOUDFLARE_TUNNEL_TOKEN", raising=False)
    monkeypatch.delenv("CLOUDFLARE_TUNNEL_URL", raising=False)
    monkeypatch.delenv("WOLTSPACE_INSTANCE_ID", raising=False)
    stopped = []
    monkeypatch.setattr(lib, "stop_cloudflared", lambda pid: stopped.append(pid) or True)
    return stopped


def _watcher() -> threading.Thread:
    assert st._watcher is not None
    return st._watcher


def _state():
    return json.loads(st.TUNNEL_STATE_FILE.read_text())


def _quick_starts(monkeypatch, outcomes):
    """Each outcome is a pid (success, url derived from it) or an exception to raise."""
    calls = []

    def fake_start(port, host_header, log_path):
        calls.append(port)
        out = outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return {"pid": out, "url": f"https://q{out}.trycloudflare.com"}

    monkeypatch.setattr(lib, "start_cloudflared", fake_start)
    return calls


def test_dead_tunnel_is_restarted(lodge, monkeypatch):
    _quick_starts(monkeypatch, [101, 102])
    monkeypatch.setattr(lib, "is_cloudflared", lambda pid: pid != 101)
    stop = ScriptedStop(waits=2)
    monkeypatch.setattr(st, "_stop", stop)

    st.start_tunnel()
    _watcher().join(5)

    assert stop.waited == [st._POLL_S, st._BACKOFF_START_S, st._POLL_S]
    assert st.get_tunnel_url() == "https://q102.trycloudflare.com"
    assert _state()["pid"] == 102 and _state()["type"] == "quick"


def test_failed_first_start_is_retried(lodge, monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_TUNNEL_TOKEN", "tok")
    monkeypatch.setenv("CLOUDFLARE_TUNNEL_URL", "https://lodge.example.test")
    outcomes = [RuntimeError("cloudflared exited with code 1"), {"pid": 7}]

    def fake_named(token, host_header, log_path):
        out = outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return out

    monkeypatch.setattr(lib, "start_named_tunnel", fake_named)
    monkeypatch.setattr(lib, "is_cloudflared", lambda pid: True)
    stop = ScriptedStop(waits=1)
    monkeypatch.setattr(st, "_stop", stop)

    st.start_tunnel()
    _watcher().join(5)

    # A back-off wait first means the watcher began with the tunnel down.
    assert stop.waited == [st._BACKOFF_START_S, st._POLL_S]
    assert len(outcomes) == 0
    assert st.get_tunnel_url() == "https://lodge.example.test"
    assert _state()["pid"] == 7 and _state()["type"] == "named"


def test_backoff_doubles_up_to_the_cap(lodge, monkeypatch):
    calls = _quick_starts(monkeypatch, [RuntimeError("no tunnel")] * 9)
    stop = ScriptedStop(waits=9)
    monkeypatch.setattr(st, "_stop", stop)

    st._supervise(up=False)

    assert stop.waited == [5, 10, 20, 40, 80, 160, 300, 300, 300, 300]
    assert len(calls) == 9
    assert _state() == {}


def test_backoff_starts_over_after_the_tunnel_stayed_up(lodge, monkeypatch):
    _quick_starts(monkeypatch, [RuntimeError("x"), RuntimeError("x"), 9, 10])
    alive = iter([True, False])
    monkeypatch.setattr(lib, "is_cloudflared", lambda pid: pid == 9 and next(alive))
    ticks = iter(range(0, 10_000, 400))
    monkeypatch.setattr(st, "_clock", lambda: next(ticks))
    stop = ScriptedStop(waits=6)
    monkeypatch.setattr(st, "_stop", stop)

    st._supervise(up=False)

    # fail 5, fail 10, start at 20; up 400 s -> reset; dies; restart after 5, not 40.
    assert stop.waited == [5, 10, 20, 10, 10, 5, 10]
    assert _state()["pid"] == 10


def test_stop_tunnel_stops_the_watcher_and_nothing_restarts(lodge, monkeypatch):
    calls = _quick_starts(monkeypatch, list(range(200, 100_200)))
    monkeypatch.setattr(lib, "is_cloudflared", lambda pid: False)  # always "dead"
    monkeypatch.setattr(st, "_POLL_S", 0.001)
    monkeypatch.setattr(st, "_BACKOFF_START_S", 0.001)
    monkeypatch.setattr(st, "_BACKOFF_CAP_S", 0.001)

    st.start_tunnel()
    watcher = _watcher()
    st.stop_tunnel()
    watcher.join(5)

    assert not watcher.is_alive()
    started = len(calls)
    assert lodge == [199 + started]  # the last tunnel started is the one stopped
    assert not st.TUNNEL_STATE_FILE.exists()
    assert st._launch() is False  # a launch after shutdown starts nothing
    assert len(calls) == started


def test_unrecorded_child_is_stopped_and_shutdown_stops_the_held_child(lodge, monkeypatch):
    _quick_starts(monkeypatch, [101, 102])
    real_write = st._write_state
    writes = []

    def write(state):  # the first record fails to save
        writes.append(state)
        if len(writes) == 1:
            raise OSError("disk full")
        real_write(state)

    monkeypatch.setattr(st, "_write_state", write)
    monkeypatch.setattr(st, "_stop", ScriptedStop(waits=0))

    st.start_tunnel()  # the write error stays inside supervision
    _watcher().join(5)
    assert lodge == [101]

    st._stop.clear()
    assert st._launch() is True and st._pid == 102
    st.TUNNEL_STATE_FILE.unlink()  # the record is gone; the held child is not
    st.stop_tunnel()
    assert lodge == [101, 102]


def test_retries_reuse_one_log_and_reap_a_timed_out_child(lodge, monkeypatch, tmp_path):
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(lib.tempfile, "tempdir", str(temp))
    monkeypatch.setattr(lib.time, "sleep", lambda s: None)
    children = []

    class Child:  # starts, never prints a URL
        pid = 4242
        returncode = None

        def __init__(self, cmd, stdout, **kw):
            self.log = stdout.name
            self.events = []
            children.append(self)

        def poll(self):
            return None

        def terminate(self):
            self.events.append("terminate")

        def wait(self, timeout=None):
            self.events.append("wait")

    monkeypatch.setattr(lib.subprocess, "Popen", Child)

    assert [st._launch() for _ in range(3)] == [False] * 3

    assert {c.log for c in children} == {str(st.TUNNEL_LOG_FILE)}
    assert all(c.events == ["terminate", "wait"] for c in children)
    assert list(temp.iterdir()) == []


def test_retry_stops_when_another_instance_owns_the_tunnel(lodge, monkeypatch):
    calls = _quick_starts(monkeypatch, [RuntimeError("x")])
    monkeypatch.setenv("WOLTSPACE_INSTANCE_ID", "mine")
    st.TUNNEL_STATE_FILE.write_text(json.dumps({"pid": 5, "instance_id": "other"}))
    stop = ScriptedStop(waits=3)
    monkeypatch.setattr(st, "_stop", stop)

    st._supervise(up=False)  # as after a failed first start

    assert stop.waited == [st._BACKOFF_START_S] and calls == []
    assert _state()["instance_id"] == "other"


def test_a_refused_stop_keeps_the_pid_and_blocks_a_second_tunnel(lodge, monkeypatch):
    calls = _quick_starts(monkeypatch, [101, 102])
    real_write = st._write_state
    writes = []

    def write(state):  # the first record fails to save
        writes.append(state)
        if len(writes) == 1:
            raise OSError("disk full")
        real_write(state)

    stops, refusals = [], [False, False, False]

    def stop(pid):  # the first three stops are refused
        stops.append(pid)
        return refusals.pop(0) if refusals else True

    monkeypatch.setattr(st, "_write_state", write)
    monkeypatch.setattr(lib, "stop_cloudflared", stop)
    monkeypatch.setattr(st.os, "waitpid", lambda pid, flags: (0, 0))  # still running
    monkeypatch.setattr(st, "_stop", ScriptedStop(waits=0))

    st.start_tunnel()
    _watcher().join(5)
    assert st._pid == 101 and stops == [101]

    st._stop.clear()
    assert st._launch() is False  # stop refused again: no second tunnel
    assert calls == [7777] and stops == [101, 101]

    monkeypatch.setattr(st.os, "waitpid", lambda pid, flags: (pid, 0))  # now exited
    assert st._launch() is True and st._pid == 102
    assert stops == [101, 101, 101]

    st.stop_tunnel()  # shutdown stops the tunnel it holds
    assert stops == [101, 101, 101, 102]
