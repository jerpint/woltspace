"""The lodge tunnel watcher restarts cloudflared with back-off, and stops at shutdown.

No real cloudflared, network or sleeping: the lib start/stop helpers are fakes
and the watcher's waits go through a scripted stop event.
"""

import json
import os
import signal
import subprocess
import threading
from pathlib import Path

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
def lodge(tmp_path, tmp_path_factory, monkeypatch):
    monkeypatch.setattr(st, "SPACE_PLATFORM_DIR", tmp_path)
    monkeypatch.setattr(st, "TUNNEL_STATE_FILE", tmp_path / "tunnel.json")
    for name in ("_tunnel_url", "_tunnel_domain", "_tunnel_hostname", "_pid", "_watcher",
                 "_retry_at", "_stood_down"):
        monkeypatch.setattr(st, name, getattr(st, name))
    monkeypatch.setattr(st, "_log_dir", None)
    monkeypatch.setattr(st.tempfile, "tempdir", str(tmp_path_factory.mktemp("tmp")))  # beside the data root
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
    monkeypatch.setattr(lib, "is_cloudflared", lambda pid: True)
    exits = iter([(0, 0), (9, 0)])  # pid 9 runs one poll, then exits; fakes are no children

    def fake_waitpid(pid, options):
        if pid == 9 and (got := next(exits, None)):
            return got
        raise ChildProcessError

    monkeypatch.setattr(st.os, "waitpid", fake_waitpid)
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

    let_go, real_let_go = [], st._let_go
    monkeypatch.setattr(st, "_let_go", lambda pid: let_go.append(pid) or real_let_go(pid))

    st.start_tunnel()
    watcher = _watcher()
    st.stop_tunnel()
    watcher.join(5)

    assert not watcher.is_alive()
    started = len(calls)
    assert let_go[-1] == 199 + started  # the last tunnel started is the one stopped,
    assert lodge == []  # as our own child, never by its bare number
    assert not st.TUNNEL_STATE_FILE.exists()
    assert st._launch() is False  # a launch after shutdown starts nothing
    assert len(calls) == started


def test_retries_reuse_one_log_and_reap_a_timed_out_child(lodge, monkeypatch, tmp_path):
    monkeypatch.delenv("WOLTSPACE_TEST", raising=False)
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

    assert {c.log for c in children} == {st._log_path()}
    assert all(c.events == ["terminate", "wait"] for c in children)
    assert list(temp.iterdir()) == [Path(st._log_path()).parent]  # no other temp log


def test_retry_stops_when_another_instance_owns_the_tunnel(lodge, monkeypatch):
    calls = _quick_starts(monkeypatch, [RuntimeError("x")])
    monkeypatch.setenv("WOLTSPACE_INSTANCE_ID", "mine")
    st.TUNNEL_STATE_FILE.write_text(json.dumps({"pid": 5, "instance_id": "other"}))
    stop = ScriptedStop(waits=3)
    monkeypatch.setattr(st, "_stop", stop)

    st._supervise(up=False)  # as after a failed first start

    assert stop.waited == [st._BACKOFF_START_S] and calls == []
    assert _state()["instance_id"] == "other"
    assert st.tunnel_watch() == {"state": "stood down", "reason": "another instance owns it"}


def test_an_unrecorded_child_is_reaped_before_another_starts(lodge, monkeypatch, request):
    children = []

    def start(port, host_header, log_path):  # real children; the first ignores SIGTERM
        if children:  # the first child is reaped before a second one starts
            with pytest.raises(ChildProcessError):
                os.waitpid(children[0].pid, os.WNOHANG)
        trap = "" if children else "trap '' TERM; "
        child = subprocess.Popen(["sh", "-c", trap + "echo up; exec sleep 60"], stdout=subprocess.PIPE)
        assert child.stdout and child.stdout.readline() == b"up\n"  # the trap is set before any signal
        children.append(child)
        return {"pid": children[-1].pid, "url": "https://q.trycloudflare.com"}

    request.addfinalizer(lambda: [c.kill() for c in children])
    monkeypatch.setattr(lib, "start_cloudflared", start)
    real_write, writes = st._write_state, []

    def write(state):  # the first record fails to save
        writes.append(state)
        if len(writes) == 1:
            raise OSError("disk full")
        real_write(state)

    monkeypatch.setattr(st, "_write_state", write)
    monkeypatch.setattr(st, "_REAP_S", 0.3)
    real_kill, sent = os.kill, []

    def refuse(pid, sig):
        raise PermissionError("refused")

    monkeypatch.setattr(st.os, "kill", refuse)
    monkeypatch.setattr(st, "_stop", ScriptedStop(waits=0))

    st.start_tunnel()  # the kill fails: the pid is held, the error stays inside
    _watcher().join(5)
    first = children[0].pid
    assert st._pid == first
    st._stop.clear()
    assert st._launch() is False and len(children) == 1  # no second tunnel

    monkeypatch.setattr(st.os, "kill", lambda pid, sig: sent.append(sig) or real_kill(pid, sig))
    assert st._launch() is True  # SIGTERM ignored -> SIGKILL, reaped, then a new start
    assert sent == [signal.SIGTERM, signal.SIGKILL] and len(children) == 2

    st.TUNNEL_STATE_FILE.unlink()  # the record is gone; the held child is not
    st.stop_tunnel()
    with pytest.raises(ChildProcessError):
        os.waitpid(children[1].pid, os.WNOHANG)


def test_a_child_that_will_not_stop_at_shutdown_stays_recorded(lodge, monkeypatch, request):
    child, real_kill = subprocess.Popen(["sleep", "60"]), os.kill
    request.addfinalizer(lambda: (real_kill(child.pid, signal.SIGKILL), child.wait()))
    monkeypatch.setattr(lib, "start_cloudflared", lambda port, host_header, log_path: {
        "pid": child.pid, "url": "https://q.trycloudflare.com"})
    assert st._launch() is True
    st.TUNNEL_STATE_FILE.unlink()  # no record left: shutdown must write one

    def refuse(pid, sig):
        raise PermissionError("refused")

    monkeypatch.setattr(st.os, "kill", refuse)
    st.stop_tunnel()
    assert os.waitpid(child.pid, os.WNOHANG) == (0, 0)  # still running
    assert _state()["pid"] == child.pid  # the next boot finds and stops it


def test_an_exited_child_is_dead_even_though_kill_0_still_answers(lodge, monkeypatch, request):
    child = subprocess.Popen(["sleep", "0.1"])
    request.addfinalizer(lambda: child.poll())  # reaps it if the code under test did not
    monkeypatch.setattr(lib, "is_cloudflared", lambda pid: True)  # a zombie looks alive to ps/kill
    monkeypatch.setattr(st, "_pid", child.pid)
    os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT)  # wait for the exit, leave the zombie
    os.kill(child.pid, 0)  # still answers: this is why is_cloudflared cannot be trusted
    assert st._alive() is False
    with pytest.raises(ChildProcessError):  # _alive reaped it
        os.waitpid(child.pid, os.WNOHANG)


def test_shutdown_leaves_a_reaped_childs_recycled_pid_alone(lodge, monkeypatch):
    child = subprocess.Popen(["true"])
    monkeypatch.setattr(lib, "start_cloudflared", lambda port, host_header, log_path: {
        "pid": child.pid, "url": "https://q.trycloudflare.com"})
    assert st._launch() is True
    child.wait()  # exited and reaped, as _alive() leaves it: the number is free for reuse
    st.stop_tunnel()
    assert lodge == []  # stop_cloudflared never saw the stale number
    assert not st.TUNNEL_STATE_FILE.exists()


def test_the_watcher_says_restarting_then_up_without_touching_the_record(lodge, monkeypatch):
    _quick_starts(monkeypatch, [RuntimeError("x"), 7])
    seen = []

    class Watched(ScriptedStop):
        def wait(self, seconds):
            seen.append(st.tunnel_watch())
            return super().wait(seconds)

    monkeypatch.setattr(st, "_stop", Watched(waits=2))
    st.TUNNEL_STATE_FILE.write_text(json.dumps({"pid": 5, "instance_id": ""}))
    records = []
    monkeypatch.setattr(st, "_write_state", lambda state: records.append(state))

    st._supervise(up=False)

    assert seen == [{"state": "restarting", "retry_in": 5}, {"state": "restarting", "retry_in": 10},
                    {"state": "up"}]
    assert records == [{}, {"pid": 7, "url": "https://q7.trycloudflare.com", "type": "quick"}]
    assert st.tunnel_watch() == {"state": "stood down", "reason": "the lodge is stopping"}


def test_retry_countdown_ignores_wall_clock_jumps(lodge, monkeypatch):
    elapsed, wall = 100, 10_000
    monkeypatch.setattr(st, "_clock", lambda: elapsed)
    monkeypatch.setattr(st.time, "time", lambda: wall)

    class Watched(ScriptedStop):
        def wait(self, seconds):
            nonlocal elapsed, wall
            assert st.tunnel_watch() == {"state": "restarting", "retry_in": seconds}
            elapsed += 1
            for wall in (7_000, 13_000):
                assert st.tunnel_watch() == {"state": "restarting", "retry_in": seconds - 1}
            return super().wait(seconds)

    monkeypatch.setattr(st, "_stop", Watched(waits=0))
    st._supervise(up=False)


def test_the_tunnel_log_is_private_and_outside_the_data_root(lodge, monkeypatch):
    monkeypatch.delenv("WOLTSPACE_TEST", raising=False)
    monkeypatch.setenv("CLOUDFLARE_TUNNEL_TOKEN", "t")
    monkeypatch.setenv("CLOUDFLARE_TUNNEL_URL", "https://lodge.example.test")
    monkeypatch.setattr(lib.time, "sleep", lambda s: None)
    logs = []

    class Child:  # cloudflared exits at once; the log is already open
        pid, returncode = 4242, 1

        def __init__(self, cmd, stdout, **kw):
            logs.append(stdout.name)

        def poll(self):
            return 1

    monkeypatch.setattr(lib.subprocess, "Popen", Child)
    assert st._launch() is False
    log = Path(logs[0])
    assert log.stat().st_mode & 0o777 == 0o600
    assert log.parent.stat().st_mode & 0o777 == 0o700
    for root in (st.SPACE_PLATFORM_DIR, st.WOLTS_DIR):
        assert not log.resolve().is_relative_to(Path(root).resolve())
