"""Restarting one connector while the lodge stays up.

The supervisor side runs real child processes (a sleeper standing in for a
connector); the API side checks the route's answers against a supervisor the
test controls.
Usage: uv run pytest test/test_connector_restart.py -v
"""
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "container" / "lib"))

import sessions  # noqa: E402,F401  (this worktree's lib before server.app's)
import server.app as server_app  # noqa: E402
from woltspace import channel_supervisor  # noqa: E402
from woltspace.channel_supervisor import ChannelSupervisor, read_connector_report  # noqa: E402
from woltspace.channels import ConnectorPlan  # noqa: E402
from woltspace.layout import RuntimeLayout  # noqa: E402

MARKER = "woltspace-test-restart-connector"


def _layout(tmp_path):
    return RuntimeLayout(
        wolts_dir=tmp_path / "wolts", install_root=ROOT, host="127.0.0.1", port=18812, isolation="host",
    )


def _plan(name="phone", enabled=True, command=None):
    command = command or (sys.executable, "-c", f"import time; time.sleep(60)  # {MARKER}")
    return ConnectorPlan(name, enabled, "test connector", command, str(ROOT), {}, process_signature=("#", MARKER))


def _record(layout, name):
    return next(c for c in read_connector_report(layout)["connectors"] if c["name"] == name)


def _alive(pid):
    import os
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_a_restart_replaces_the_process_and_leaves_the_others(tmp_path):
    layout = _layout(tmp_path)
    supervisor = ChannelSupervisor(layout, [_plan("phone"), _plan("other")], poll_interval=0.05)
    supervisor.start()
    try:
        assert channel_supervisor.active_supervisor() is supervisor
        before, other = _record(layout, "phone")["pid"], _record(layout, "other")["pid"]
        record = supervisor.restart("phone", timeout=5)
        assert record["state"] == "running"
        assert record["pid"] and record["pid"] != before
        assert record["restarts"] == 0  # an owner's restart is not a crash
        assert _record(layout, "phone")["pid"] == record["pid"]
        assert _record(layout, "other")["pid"] == other  # the lodge and every other connector stay up
        deadline = time.monotonic() + 5
        while _alive(before) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not _alive(before)
        time.sleep(0.3)  # a few watcher ticks: the old exit is not taken for a crash
        assert _record(layout, "phone")["pid"] == record["pid"]
        assert len([s for s in supervisor._children if s == "phone"]) == 1
    finally:
        supervisor.stop()
    assert channel_supervisor.active_supervisor() is None


def test_a_connector_that_gave_up_starts_again_with_a_clean_slate(tmp_path):
    layout = _layout(tmp_path)
    crasher = (sys.executable, "-c", "import sys; sys.exit(7)")
    supervisor = ChannelSupervisor(layout, [_plan("phone", command=crasher)], max_restarts=1, sleep=lambda _s: None)
    supervisor.start(watch=False)
    try:
        for _ in range(20):
            supervisor.poll_once()
            if supervisor.states["phone"].state == "failed":
                break
            time.sleep(0.05)
        assert supervisor.states["phone"].state == "failed"
        # the fix lands on disk; the owner restarts just this connector
        supervisor.states["phone"].plan = _plan("phone")
        record = supervisor.restart("phone", timeout=5)
        assert record["state"] == "running" and record["error"] is None
        assert supervisor.states["phone"].crash_times == []
    finally:
        supervisor.stop()


def test_a_connector_turned_off_or_unknown_is_refused(tmp_path):
    supervisor = ChannelSupervisor(_layout(tmp_path), [_plan("off", enabled=False)])
    supervisor.start(watch=False)
    try:
        with pytest.raises(ValueError, match="lodge restart"):
            supervisor.restart("off")
        with pytest.raises(KeyError):
            supervisor.restart("nope")
    finally:
        supervisor.stop()


@pytest.fixture
def client():
    from starlette.testclient import TestClient
    return TestClient(server_app.app, base_url="http://localhost:7777")


class _Fake:
    def __init__(self):
        self.calls = []

    def restart(self, name):
        self.calls.append(name)
        if name == "nope":
            raise KeyError(name)
        if name == "off":
            raise ValueError("off is turned off; turning it on takes a lodge restart")
        return {"name": name, "state": "running", "pid": 4242}


def test_the_route_restarts_through_the_running_supervisor(client, monkeypatch):
    fake = _Fake()
    monkeypatch.setattr(channel_supervisor, "_ACTIVE", fake)
    r = client.post("/connectors/phone/restart")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "connector": {"name": "phone", "state": "running", "pid": 4242}}
    assert client.post("/connectors/nope/restart").status_code == 404
    off = client.post("/connectors/off/restart")
    assert off.status_code == 409 and "lodge restart" in off.json()["error"]
    assert client.post("/connectors/Bad%20Name/restart").status_code == 400
    assert fake.calls == ["phone", "nope", "off"]


def test_the_route_says_so_when_this_server_runs_no_connectors(client, monkeypatch):
    monkeypatch.setattr(channel_supervisor, "_ACTIVE", None)
    r = client.post("/connectors/phone/restart")
    assert r.status_code == 409
    assert "restart the lodge" in r.json()["error"]
