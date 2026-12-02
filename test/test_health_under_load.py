"""A busy lodge stays stoppable, and listing sessions never holds its event loop.

On a lodge with a thousand sessions, a burst of session lists kept the server
busy past the half-second health probe. `woltspace stop` then read the live
lodge as "starting" and refused, so `woltspace restart` failed. These tests pin
the three parts of the fix: a patient health read before refusing, one shared
process snapshot for bursts of lists, and liveness work kept off the loop.
Usage: uv run pytest test/test_health_under_load.py -v
"""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "container" / "lib"))

import sessions  # noqa: E402  (this worktree's lib before server.app's)
import session_runtime  # noqa: E402
import server.app as server_app  # noqa: E402
from session_runtime import TmuxSessionRuntime  # noqa: E402
from woltspace.instance import InstanceOwner, inspect_instance, write_owner  # noqa: E402
from woltspace.layout import RuntimeLayout, installation_root  # noqa: E402
from woltspace.lifecycle import stop  # noqa: E402


# --- a lodge that answers health, slowly ------------------------------------

@pytest.fixture
def slow_lodge():
    """A /health endpoint that takes a second to answer, like a lodge mid-scan."""
    state = {"delay": 1.0, "instance_id": "busy-one"}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            time.sleep(state["delay"])
            body = json.dumps({"ok": True, "instance_id": state["instance_id"]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    state["endpoint"] = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()


def _layout(tmp_path, endpoint):
    port = int(endpoint.rsplit(":", 1)[1])
    return RuntimeLayout(
        wolts_dir=tmp_path / "wolts", install_root=installation_root(),
        host="127.0.0.1", port=port, isolation="host",
    )


def _own(layout, lodge):
    owner = InstanceOwner(
        instance_id=lodge["instance_id"], pid=os.getpid(), started_at=1,
        endpoint=lodge["endpoint"], isolation="host", hostname="test-host",
    )
    write_owner(layout, owner)
    return owner


def test_a_slow_but_live_lodge_reads_healthy_not_starting(tmp_path, slow_lodge):
    layout = _layout(tmp_path, slow_lodge["endpoint"])
    _own(layout, slow_lodge)
    assert inspect_instance(layout)["state"] == "healthy"


def test_a_lodge_that_never_answers_still_reads_starting(tmp_path, slow_lodge, monkeypatch):
    monkeypatch.setattr("woltspace.instance.PATIENT_HEALTH_TIMEOUT", 0.2)
    layout = _layout(tmp_path, slow_lodge["endpoint"])
    _own(layout, slow_lodge)
    assert inspect_instance(layout)["state"] == "starting"


def test_stop_signals_a_slow_lodge_instead_of_refusing(tmp_path, slow_lodge):
    layout = _layout(tmp_path, slow_lodge["endpoint"])
    owner = _own(layout, slow_lodge)
    with (
        patch("woltspace.lifecycle.os.kill") as kill,
        patch("woltspace.lifecycle.pid_alive", return_value=False),
    ):
        code, result = stop(layout)
    assert code == 0, result
    assert result["state"] == "stopped"
    # os.kill(pid, 0) is how pid_alive asks; only SIGTERM is a signal sent
    assert [c.args for c in kill.call_args_list if c.args[1] != 0] == [(owner.pid, 15)]


def test_stop_still_refuses_a_slow_lodge_that_is_someone_else(tmp_path, slow_lodge):
    layout = _layout(tmp_path, slow_lodge["endpoint"])
    _own(layout, slow_lodge)
    slow_lodge["instance_id"] = "another-lodge"
    with patch("woltspace.lifecycle.os.kill") as kill:
        code, result = stop(layout)
    assert code == 1
    assert result["state"] == "conflict"
    assert all(c.args[1] == 0 for c in kill.call_args_list)  # only pid_alive's probe, never a signal


# --- one process snapshot for a burst of lists -------------------------------

class _Host:
    """tmux and ps as a fake runner: panes and processes the test controls."""

    def __init__(self, delay=0.0):
        self.panes = {"s1": "100"}
        self.procs = {"100": ("1", "bash"), "101": ("100", "claude")}
        self.ps_calls = 0
        self.delay = delay
        self.lock = threading.Lock()

    def __call__(self, argv, **_kw):
        class Result:
            returncode = 0
            stdout = ""
        result = Result()
        if "list-panes" in argv:
            result.stdout = "".join(f"{s}\t%{pid}\t{pid}\t1\n" for s, pid in self.panes.items())
        elif "-axo" in argv:
            with self.lock:
                self.ps_calls += 1
            time.sleep(self.delay)
            if argv[-1] == "pid=,ppid=,comm=":
                result.stdout = "".join(f"{pid} {ppid} {comm}\n" for pid, (ppid, comm) in self.procs.items())
            else:
                result.stdout = "".join(f"{pid} {comm}\n" for pid, (_ppid, comm) in self.procs.items())
        return result


@pytest.fixture(autouse=True)
def _fresh_snapshot(monkeypatch):
    monkeypatch.setattr(session_runtime, "_snapshot", None)


def test_lists_in_a_burst_share_one_process_snapshot():
    host = _Host()
    runtime = TmuxSessionRuntime(runner=host)
    for _ in range(5):
        assert runtime.sessions_with_process({"claude"}) == {"s1"}
    assert host.ps_calls == 2  # one snapshot (two ps columns), not five


def test_a_session_started_after_the_snapshot_is_never_read_as_orphaned():
    host = _Host()
    runtime = TmuxSessionRuntime(runner=host)
    assert runtime.sessions_with_process({"claude"}) == {"s1"}
    host.panes["s2"] = "200"
    host.procs.update({"200": ("1", "bash"), "201": ("200", "claude")})
    assert runtime.sessions_with_process({"claude"}) == {"s1", "s2"}
    assert host.ps_calls == 4


def test_an_old_snapshot_is_not_reused(monkeypatch):
    monkeypatch.setattr(session_runtime, "PROCESS_SNAPSHOT_MAX_AGE", 0.0)
    host = _Host()
    runtime = TmuxSessionRuntime(runner=host)
    runtime.sessions_with_process({"claude"})
    del host.procs["101"]  # the agent exited
    assert runtime.sessions_with_process({"claude"}) == set()


def test_callers_that_arrive_together_wait_for_one_snapshot():
    host = _Host(delay=0.2)
    runtime = TmuxSessionRuntime(runner=host)
    answers = []
    threads = [
        threading.Thread(target=lambda: answers.append(runtime.sessions_with_process({"claude"})))
        for _ in range(6)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert answers == [{"s1"}] * 6
    assert host.ps_calls == 2


def test_a_different_runner_never_sees_another_runners_snapshot():
    first, second = _Host(), _Host()
    second.procs["101"] = ("100", "vim")
    assert TmuxSessionRuntime(runner=first).sessions_with_process({"claude"}) == {"s1"}
    assert TmuxSessionRuntime(runner=second).sessions_with_process({"claude"}) == set()


def test_a_per_session_check_still_takes_its_own_snapshot():
    """Delivery and reaping ask about one session; they never get a cached answer."""
    host = _Host()
    runtime = TmuxSessionRuntime(runner=host)
    runtime.sessions_with_process({"claude"})
    handle = session_runtime.RuntimeHandle.from_record({"name": "s1"})
    assert runtime.has_descendant_process(handle, {"claude"}) is True
    assert host.ps_calls == 4


# --- liveness work stays off the event loop ----------------------------------

@pytest.fixture
def client():
    from starlette.testclient import TestClient
    return TestClient(server_app.app, base_url="http://localhost:7777")


def test_listing_sessions_runs_liveness_off_the_event_loop(client, monkeypatch):
    seen = {}

    def on_loop():
        seen["loop"] = threading.get_ident()
        return None

    def listing(self, **_kw):
        seen["list"] = threading.get_ident()
        return []

    monkeypatch.setattr(server_app, "get_idle_timeout", on_loop)
    monkeypatch.setattr(sessions.SessionRegistry, "list", listing)
    assert client.get("/sessions").json() == []
    assert seen["list"] != seen["loop"]


def test_messaging_a_wolt_finds_its_session_off_the_event_loop(client, monkeypatch):
    seen = {}

    def inbox_off(_wolts_dir):
        seen["loop"] = threading.get_ident()
        return False

    def resolve(_wolt, registry=None):
        seen["resolve"] = threading.get_ident()
        return None

    monkeypatch.setattr(server_app.inbox, "enabled", inbox_off)
    monkeypatch.setattr(server_app, "resolve_active_session", resolve)
    monkeypatch.setattr(sessions.SessionRegistry, "list", lambda self, **_kw: [])
    r = client.post("/wolts/nobody/message", json={"text": "hi"})
    assert r.status_code == 404
    assert seen["resolve"] != seen["loop"]
