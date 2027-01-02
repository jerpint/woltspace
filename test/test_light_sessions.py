"""The lodge's bounded session projection stays fast and semantically exact."""

import sys
import time
from pathlib import Path
from unittest.mock import Mock

import pytest
from starlette.testclient import TestClient


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "container" / "lib"))

import sessions
import server.app as server_app


def _record(root: Path, wolt: str, name: str, **fields) -> None:
    sessions.SessionRegistry(root)._write(wolt, name, {
        "name": name,
        "wolt": wolt,
        "status": "stopped",
        "created_at": fields.get("last_activity", 1),
        "last_activity": fields.get("last_activity", 1),
        "prompt": "must not leave the full registry",
        "prompt_preview": "must not leave either",
        "target": {"canonical_workdir": "/private/full-target"},
        "runtime": fields.pop("runtime", {}),
        **fields,
    })


def test_lodge_view_is_bounded_slim_and_tmux_open_aware(tmp_path, monkeypatch):
    now = int(time.time())
    for index in range(10):
        _record(tmp_path, "n00b", f"old-{index}", last_activity=index + 1)
    _record(tmp_path, "n00b", "recent", last_activity=now - 60, title="Recent")
    _record(
        tmp_path, "n00b", "running", status="running", last_activity=now - 100000,
        runtime={"tmux_session_name": "running-pane"},
    )
    _record(tmp_path, "pixie", "dead-running", status="running", last_activity=1)

    agents = Mock()
    monkeypatch.setattr(sessions, "sessions_with_agent_process", agents)
    tmux = Mock(return_value={"running-pane"})
    monkeypatch.setattr(sessions, "_tmux_sessions", tmux)

    payload = sessions.SessionRegistry(tmp_path).list_lodge_view()
    rows = {row["name"]: row for row in payload["sessions"]}

    assert payload["totals"] == {"n00b": 12, "pixie": 1}
    assert "old-0" not in rows and "old-1" not in rows
    assert {f"old-{index}" for index in range(4, 10)} <= rows.keys()
    assert rows["running"]["alive"] is True
    assert rows["running"]["status"] == "running"
    assert rows["dead-running"]["status"] == "orphaned"
    assert rows["dead-running"]["alive"] is False
    agents.assert_not_called()
    tmux.assert_called_once_with()
    forbidden = {"prompt", "prompt_preview", "target", "runtime", "dir", "workdir"}
    assert all(not forbidden.intersection(row) for row in rows.values())


@pytest.mark.parametrize("ids, resumable", [
    ({"claude_session_id": "0f4c2a10-1111-4222-8333-444455556666"}, True),
    ({"harness_session_id": "ses_any-shape"}, True),
    ({"claude_session_id": "n00b-old-session"}, False),  # never resumable: see stored_resume_id
    ({"claude_session_id": 7}, False),
    ({}, False),
])
def test_the_status_says_openable_only_when_a_resume_has_an_id(ids, resumable):
    record = sessions._lodge_record({"name": "pal", **ids})
    assert (record["openable"], record["auto_resumable"]) == (resumable, resumable)
    failed = sessions._lodge_record({"name": "pal", "resume_failed": True, **ids})
    assert (failed["openable"], failed["auto_resumable"]) == (resumable, False)


def test_lodge_route_is_distinct_from_the_full_sessions_contract(monkeypatch):
    full = [{"name": "full", "prompt": "kept for callers"}]
    light = {"sessions": [{"name": "light", "status": "stopped"}], "totals": {"n00b": 9}}
    monkeypatch.setattr(sessions.SessionRegistry, "list", Mock(return_value=full))
    monkeypatch.setattr(sessions.SessionRegistry, "list_lodge_view", Mock(return_value=light))
    monkeypatch.setattr(server_app, "get_idle_timeout", Mock(return_value=None))
    client = TestClient(
        server_app.app, base_url="http://localhost:7777", client=("127.0.0.1", 50000),
    )

    assert client.get("/sessions").json() == full
    assert client.get("/sessions?view=lodge").json() == light


def test_single_session_route_returns_agent_liveness(monkeypatch):
    record = {"name": "n00b-one", "status": "orphaned", "agent_alive": False}
    lookup = Mock(return_value=record)
    monkeypatch.setattr(sessions.SessionRegistry, "get", lookup)
    client = TestClient(
        server_app.app, base_url="http://localhost:7777", client=("127.0.0.1", 50000),
    )

    assert client.get("/sessions/n00b-one").json() == record
    lookup.assert_called_once_with("n00b-one", check_alive=True)


def test_single_session_route_rejects_unknown_and_unsafe_names(monkeypatch):
    lookup = Mock(return_value=None)
    monkeypatch.setattr(sessions.SessionRegistry, "get", lookup)
    client = TestClient(
        server_app.app, base_url="http://localhost:7777", client=("127.0.0.1", 50000),
    )

    assert client.get("/sessions/missing").status_code == 404
    assert client.get("/sessions/not%20safe").status_code == 404
    lookup.assert_called_once_with("missing", check_alive=True)


def _native(root: Path, name: str, attempt: str = "a1") -> Path:
    import native_adapters as na
    directory = na.attempt_dir(root, name, attempt)
    directory.mkdir(parents=True)
    return directory


def test_lodge_view_carries_each_running_engines_own_turn_state(tmp_path, monkeypatch):
    import native_adapters as na
    monkeypatch.setattr(sessions, "_tmux_sessions", Mock(return_value={"busy", "idle", "quiet", "other", "stale"}))
    rows_in = {}
    for name, kind in (("busy", "claude-rewake"), ("idle", "codex-app-server"), ("quiet", "claude-rewake"),
                       ("other", "opencode-http"), ("stale", "claude-rewake"), ("gone", "claude-rewake"),
                       ("stopped", "claude-rewake")):
        directory = _native(tmp_path, name)
        rows_in[name] = directory
        _record(tmp_path, "n00b", name, status="stopped" if name == "stopped" else "running",
                last_activity=int(time.time()), attempt="a1" if name != "stale" else "a2",
                native={"kind": kind, "addr": str(directory), "attempt": "a1"})
    na.write_state(rows_in["busy"], True, ttl=na.CLAUDE_BUSY_TTL)
    na.write_state(rows_in["idle"], False)
    for name in ("other", "stale", "gone", "stopped"):
        na.write_state(rows_in[name], True)

    rows = {row["name"]: row for row in sessions.SessionRegistry(tmp_path).list_lodge_view()["sessions"]}

    assert rows["busy"]["engine"] == "busy" and rows["busy"]["engine_since"] > time.time() - 60
    assert rows["idle"]["engine"] == "idle"
    assert rows["quiet"]["engine"] == "unknown"  # nothing written yet: never idle
    for name in ("other", "stale", "gone", "stopped"):  # no report, an old attempt, its window gone, not running
        assert "engine" not in rows[name] and "engine_since" not in rows[name], name
    assert rows["gone"]["status"] == "orphaned"


def test_engine_report_reads_only_the_current_attempt_of_a_reporting_engine(tmp_path):
    import native_adapters as na
    directory = _native(tmp_path, "s")
    record = {"status": "running", "attempt": "a1", "native": {"kind": "claude-rewake", "addr": str(directory), "attempt": "a1"}}
    assert na.engine_report(record) == ("unknown", 0.0)
    na.write_state(directory, False)
    state, since = na.engine_report(record)
    assert state == "idle" and abs(since - time.time()) < 60
    (directory / na.STATE).write_text('{"busy": true, "since": 100, "pid": null, "ttl": 300}')
    assert na.engine_report(record) == ("unknown", 100.0)  # a busy older than its ttl no longer counts
    assert na.engine_report({**record, "status": "stopped"}) is None
    assert na.engine_report({**record, "native": {**record["native"], "kind": "pi-extension"}}) is None
    na.retire(record["native"])
    assert na.engine_report(record) is None
