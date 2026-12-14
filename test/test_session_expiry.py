import asyncio
import json
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import ANY, Mock

import httpx
import pytest
from starlette.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "container"))
sys.path.insert(0, str(ROOT / "container" / "lib"))

import server.app as server_app
import session_expiry


@pytest.fixture(autouse=True)
def _vulture_state_in_tmp(tmp_path, monkeypatch):
    """Every vulture write lands in tmp_path, never the developer's live lodge.

    The module computes its log and state paths from WOLTSPACE_WOLTS_DIR at
    import, so a test run from a wolt session used to append to the real log.
    """
    from creatures import vulture
    state = tmp_path / ".vulture-state"
    monkeypatch.setattr(vulture, "STATE_DIR", state)
    monkeypatch.setattr(vulture, "LOG_FILE", state / "vulture.log")
    monkeypatch.setattr(vulture, "LAST_RUN_FILE", state / "last-run")


def _client():
    return TestClient(server_app.app, base_url="http://localhost:7777")


def _registry_mock():
    """A Mock registry whose edit() yields get()'s record and _write()s it if changed; claim() always wins."""
    registry = Mock()

    @contextmanager
    def edit(name, *, wolt=None):
        data = registry.get.return_value
        before = json.dumps(data, sort_keys=True)
        yield data
        if json.dumps(data, sort_keys=True) != before:
            registry._write(data.get("wolt", ""), name, data)

    def claim(name, seen, status, *, wolt=None):
        with edit(name, wolt=wolt) as data:
            data["status"] = status
        return True

    registry.edit = edit
    registry.claim = claim
    return registry


def test_policy_defaults_to_a_day_and_round_trips(tmp_path, monkeypatch):
    path = tmp_path / "woltspace.json"
    monkeypatch.setattr(session_expiry, "_config_path", lambda: path)
    assert session_expiry.get_idle_timeout() == 86400
    path.write_text('{"sessions": {}}')
    assert session_expiry.get_idle_timeout() == 86400
    path.write_text('{"other": 1}')
    assert session_expiry.get_idle_timeout() == 86400
    assert session_expiry.set_idle_timeout(None) is None
    assert session_expiry.get_idle_timeout() is None  # an explicit "Never" sticks
    assert session_expiry.set_idle_timeout(14400) == 14400
    assert session_expiry.get_idle_timeout() == 14400
    assert json.loads(path.read_text())["sessions"]["idle_timeout_seconds"] == 14400


def test_policy_rejects_unknown_duration(tmp_path, monkeypatch):
    monkeypatch.setattr(session_expiry, "_config_path", lambda: tmp_path / "woltspace.json")
    # not whole hours, under an hour, over a year, or not a number at all
    for bad in (12, 0, -3600, 5400, 3600.5, 8761 * 3600, True, "3600", [3600]):
        try:
            session_expiry.set_idle_timeout(bad)
        except ValueError as exc:
            assert "whole number of hours" in str(exc), bad
        else:
            raise AssertionError(f"invalid duration accepted: {bad!r}")


def test_policy_takes_any_whole_number_of_hours(tmp_path, monkeypatch):
    path = tmp_path / "woltspace.json"
    monkeypatch.setattr(session_expiry, "_config_path", lambda: path)
    for hours in (1, 2, 12, 36, 8760):
        assert session_expiry.set_idle_timeout(hours * 3600) == hours * 3600
        assert session_expiry.get_idle_timeout() == hours * 3600
    # written by hand: whole hours are read as they are, anything else is the one-day default
    path.write_text('{"sessions": {"idle_timeout_seconds": 43200}}')
    assert session_expiry.get_idle_timeout() == 43200
    for bad in ("5", "5400", "31539600", "true", '"43200"'):
        path.write_text('{"sessions": {"idle_timeout_seconds": %s}}' % bad)
        assert session_expiry.get_idle_timeout() == 86400, bad


def test_setting_route_is_the_write_authority(monkeypatch):
    saved = Mock(return_value=3600)
    monkeypatch.setattr(server_app, "set_idle_timeout", saved)
    response = _client().post("/settings/session-expiry", json={"idle_timeout_seconds": 3600})
    assert response.status_code == 200
    assert response.json()["idle_timeout_seconds"] == 3600
    saved.assert_called_once_with(3600)


def test_setting_route_rejects_non_object_json():
    response = _client().post("/settings/session-expiry", json=[])
    assert response.status_code == 400
    assert response.json() == {"error": "JSON object body required"}


def test_setting_route_requires_the_timeout_field():
    response = _client().post("/settings/session-expiry", json={})
    assert response.status_code == 400
    assert response.json() == {"error": "idle_timeout_seconds required"}


def test_garbage_config_means_never(tmp_path, monkeypatch):
    path = tmp_path / "woltspace.json"
    monkeypatch.setattr(session_expiry, "_config_path", lambda: path)
    for content in ("[]", '{"sessions": []}', "not-json"):
        path.write_text(content)
        assert session_expiry.get_idle_timeout() is None


def test_last_use_is_the_later_of_the_record_and_tmux():
    """Use moves on every lodge write (last_activity) and on every attach or
    keystroke in tmux (session_activity), keyed by the runtime's tmux name."""
    record = {"name": "friend", "last_activity": 1000, "runtime": {"tmux_session_name": "tmux-friend"}}
    assert session_expiry.last_use(record, {"tmux-friend": 900}) == 1000
    assert session_expiry.last_use(record, {"tmux-friend": 1500}) == 1500
    assert session_expiry.last_use({"name": "friend"}, {"friend": 700}) == 700


def test_last_use_is_unknown_when_tmux_does_not_report_the_session():
    """Unknown is in use: a session tmux does not list is never judged idle."""
    record = {"name": "friend", "last_activity": 1000}
    assert session_expiry.last_use(record, {"someone-else": 5}) is None


def _held(until, status="running"):
    return {"name": "friend", "status": status, "hold": {"until": until, "reason": "npm run dev", "since": 1}}


def test_hold_active_reads_only_the_record():
    now = 1000
    assert session_expiry.hold_active(_held(None), now)  # forever
    assert session_expiry.hold_active(_held(1001), now)
    assert not session_expiry.hold_active(_held(1000), now)  # it ends at until
    assert not session_expiry.hold_active(_held(999), now)
    assert not session_expiry.hold_active({"name": "friend", "status": "running"}, now)


def test_hold_counts_only_on_a_running_session():
    assert not session_expiry.hold_active(_held(None, status="resting"), 1000)
    assert not session_expiry.hold_active(_held(None, status="completed"), 1000)


def test_a_malformed_hold_is_no_hold():
    """Only a well-formed hold keeps a session up; garbage never means forever."""
    for hold in ("yes", {"reason": "no until"}, {"until": "2099"}, {"until": True}, None, []):
        record = {"name": "friend", "status": "running", "hold": hold}
        assert not session_expiry.hold_active(record, 1000), hold


def test_dead_iwcl_session_resumes_with_attribution(monkeypatch):
    monkeypatch.setattr(server_app, "deliver_message", Mock(return_value={"status": "session-dead"}))
    resumed = Mock(return_value={"name": "friend", "status": "resumed"})
    monkeypatch.setattr(server_app, "resume_session", resumed)
    registry = _registry_mock()
    registry.get.return_value = {"name": "friend", "wolt": "pal", "status": "resting"}
    monkeypatch.setattr("sessions.SessionRegistry", Mock(return_value=registry))
    response = _client().post("/sessions/friend/message", json={"text": "hello", "from_wolt": "n00b", "from_session": "n00b-one"})
    assert response.status_code == 200
    assert response.json()["status"] == "resumed"
    prompt = resumed.call_args.args[1]
    assert prompt.startswith("[message from n00b, session=n00b-one]\nhello")


def test_stopped_session_is_not_resumed_on_contact(monkeypatch):
    monkeypatch.setattr(server_app, "deliver_message", Mock(return_value={"status": "session-dead", "session": "friend"}))
    resumed = Mock()
    monkeypatch.setattr(server_app, "resume_session", resumed)
    registry = _registry_mock()
    registry.get.return_value = {"name": "friend", "wolt": "pal", "status": "stopped"}
    monkeypatch.setattr("sessions.SessionRegistry", Mock(return_value=registry))
    response = _client().post("/sessions/friend/message", json={"text": "hello"})
    assert response.status_code == 409
    resumed.assert_not_called()


def test_running_session_with_dead_tmux_is_resumed_on_contact(monkeypatch):
    monkeypatch.setattr(server_app, "deliver_message", Mock(return_value={"status": "session-dead", "session": "friend"}))
    resumed = Mock(return_value={"name": "friend", "status": "resumed"})
    monkeypatch.setattr(server_app, "resume_session", resumed)
    registry = _registry_mock()
    registry.get.return_value = {"name": "friend", "wolt": "pal", "status": "running"}
    monkeypatch.setattr("sessions.SessionRegistry", Mock(return_value=registry))
    response = _client().post("/sessions/friend/message", json={"text": "hello"})
    assert response.status_code == 200
    assert response.json()["status"] == "resumed"
    resumed.assert_called_once()


def test_message_lock_wait_does_not_block_the_event_loop(monkeypatch):
    def held_lock(*_args, **_kwargs):
        time.sleep(0.5)
        return {"status": "delivered", "session": "friend"}

    monkeypatch.setattr(server_app, "deliver_message", held_lock)

    async def scenario():
        transport = httpx.ASGITransport(app=server_app.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost:7777") as client:
            started = time.monotonic()
            delivery = asyncio.create_task(client.post("/sessions/friend/message", json={"text": "hello"}))
            await asyncio.sleep(0.05)
            health = await client.get("/health")
            return time.monotonic() - started, health, await delivery

    answered_in, health, delivery = asyncio.run(scenario())
    assert health.status_code == 200
    assert answered_in < 0.3, f"/health waited {answered_in:.2f}s on a blocked delivery"
    assert delivery.status_code == 200


def test_by_name_message_falls_back_to_latest_resting_session(monkeypatch):
    monkeypatch.setattr(server_app, "resolve_active_session", Mock(return_value=None))
    registry = _registry_mock()
    registry.list.return_value = [
        {"name": "older", "wolt": "pal", "status": "resting", "last_activity": 10},
        {"name": "newer", "wolt": "pal", "status": "resting", "last_activity": 20},
    ]
    registry.get.return_value = registry.list.return_value[1]
    monkeypatch.setattr("sessions.SessionRegistry", Mock(return_value=registry))
    monkeypatch.setattr(server_app, "deliver_message", Mock(return_value={"status": "session-dead", "session": "newer"}))
    resumed = Mock(return_value={"name": "newer", "status": "resumed"})
    monkeypatch.setattr(server_app, "resume_session", resumed)
    response = _client().post("/wolts/pal/message", json={"text": "wake up"})
    assert response.status_code == 200
    assert response.json()["session"] == "newer"
    resumed.assert_called_once()


def test_rest_route_preserves_resume_identity(monkeypatch):
    record = {"name": "friend", "wolt": "pal", "status": "running", "harness_session_id": "fixed-id"}
    registry = _registry_mock()
    registry.get.return_value = record
    registry_type = Mock(return_value=registry)
    monkeypatch.setattr("sessions.SessionRegistry", registry_type)
    runtime = Mock()
    runtime.last_keys.return_value = {"friend": 1000}
    runtime.stop.return_value = True
    monkeypatch.setattr(server_app, "get_runtime", Mock(return_value=runtime))
    monkeypatch.setattr(server_app, "get_idle_timeout", lambda: 3600)
    response = _client().post("/sessions/friend/rest", json={"idle_since": 1000})
    assert response.status_code == 200
    runtime.stop.assert_called_once()
    written = registry._write.call_args.args[2]
    assert written["status"] == "resting"
    assert written["harness_session_id"] == "fixed-id"


def test_a_native_codex_rest_adopts_only_its_engine_reported_thread(monkeypatch):
    native = {"kind": "codex-app-server", "addr": "/x", "attempt": "a1"}
    record = {"name": "friend", "wolt": "pal", "status": "running", "attempt": "a1", "native": native}
    registry = _registry_mock()
    registry.get.return_value = record
    monkeypatch.setattr("sessions.SessionRegistry", Mock(return_value=registry))
    monkeypatch.setattr(server_app, "recover_resume_id", lambda data, taken: "th-1")
    claimed = Mock(return_value="stale")
    monkeypatch.setattr("sessions.claim_native_id", claimed)
    monkeypatch.setattr(server_app, "claim_resume_id", Mock(side_effect=AssertionError("no rollout recovery")))
    response = _client().post("/sessions/friend/rest", json={"idle_since": 1000})
    claimed.assert_called_once_with(registry, "friend", "pal", record, "th-1")
    assert response.status_code == 409  # not adopted: unknown identity still refuses rest
    registry._write.assert_not_called()


def test_main_session_can_never_rest():
    response = _client().post("/sessions/main/rest", json={})
    assert response.status_code == 403
    assert response.json() == {"error": "main session cannot rest"}


def test_rest_aborts_if_someone_typed_after_idle_observation(monkeypatch):
    record = {"name": "friend", "wolt": "pal", "status": "running", "harness_session_id": "conv-1"}
    registry = _registry_mock(); registry.get.return_value = record
    monkeypatch.setattr("sessions.SessionRegistry", Mock(return_value=registry))
    runtime = Mock(); runtime.last_keys.return_value = {"friend": 1001}
    monkeypatch.setattr(server_app, "get_runtime", Mock(return_value=runtime))
    response = _client().post("/sessions/friend/rest", json={"idle_since": 1000})
    assert response.status_code == 409
    runtime.stop.assert_not_called()
    registry._write.assert_not_called()


def test_rest_aborts_if_activity_check_fails(monkeypatch):
    record = {"name": "friend", "wolt": "pal", "status": "running", "harness_session_id": "conv-1"}
    registry = _registry_mock(); registry.get.return_value = record
    monkeypatch.setattr("sessions.SessionRegistry", Mock(return_value=registry))
    runtime = Mock(); runtime.last_keys.side_effect = RuntimeError("tmux unavailable")
    monkeypatch.setattr(server_app, "get_runtime", Mock(return_value=runtime))
    response = _client().post("/sessions/friend/rest", json={"idle_since": 1000})
    assert response.status_code == 409
    runtime.stop.assert_not_called()


def _sweep_fixture(monkeypatch, keys, records, *, outputs=None):
    from creatures import vulture
    runtime = Mock(); runtime.last_keys.return_value = keys
    # Output is not use: a pane that printed a second ago is still idle.
    runtime.last_outputs.return_value = outputs or {}
    monkeypatch.setattr(vulture, "get_runtime", Mock(return_value=runtime))
    rest = Mock(return_value=True); monkeypatch.setattr(vulture, "_rest_via_api", rest)
    registry = Mock(); registry.list.return_value = records
    return vulture, registry, rest


def test_vulture_requires_a_full_quiet_window(monkeypatch):
    vulture, registry, rest = _sweep_fixture(monkeypatch, {"friend": 1000}, [{
        "name": "friend", "wolt": "pal", "status": "running",
        "created_at": 1, "runtime": {"tmux_session_name": "friend"}, "harness_session_id": "conv-1",
    }])

    assert vulture._rest_idle_sessions(registry, {"friend"}, 1000, 3600, False) == []
    assert vulture._rest_idle_sessions(registry, {"friend"}, 4599, 3600, False) == []
    assert vulture._rest_idle_sessions(registry, {"friend"}, 4600, 3600, False) == ["friend"]
    rest.assert_called_once_with("friend", 1000)


def test_quiet_window_counts_from_tmux_not_from_first_look(monkeypatch):
    """A session unused since before the vulture started is idle on its first pass."""
    vulture, registry, rest = _sweep_fixture(monkeypatch, {"friend": 1000}, [
        {"name": "friend", "status": "running", "created_at": 1, "harness_session_id": "conv-1"}])
    assert vulture._rest_idle_sessions(registry, {"friend"}, 1000 + 86400, 86400, False) == ["friend"]


def test_recent_keystrokes_keep_session_open(monkeypatch):
    vulture, registry, rest = _sweep_fixture(monkeypatch, {"friend": 8000}, [
        {"name": "friend", "status": "running", "created_at": 1, "harness_session_id": "conv-1"}])
    assert vulture._rest_idle_sessions(registry, {"friend"}, 8199, 3600, False) == []
    rest.assert_not_called()


def test_output_alone_does_not_keep_a_session_open(monkeypatch):
    """An agent redrawing its prompt, or a dev server logging, is not use."""
    vulture, registry, rest = _sweep_fixture(
        monkeypatch, {"friend": 1000},
        [{"name": "friend", "status": "running", "created_at": 1, "harness_session_id": "conv-1"}],
        outputs={"friend": 8000})
    assert vulture._rest_idle_sessions(registry, {"friend"}, 8001, 3600, False) == ["friend"]
    rest.assert_called_once_with("friend", 1000)


def test_a_lodge_write_keeps_a_session_open(monkeypatch):
    """A message, a notify or a page push stamps last_activity: that is use."""
    vulture, registry, rest = _sweep_fixture(monkeypatch, {"friend": 1000}, [
        {"name": "friend", "status": "running", "created_at": 1, "last_activity": 7000,
         "harness_session_id": "conv-1"}])
    assert vulture._rest_idle_sessions(registry, {"friend"}, 9000, 3600, False) == []
    assert vulture._rest_idle_sessions(registry, {"friend"}, 10600, 3600, False) == ["friend"]
    rest.assert_called_once_with("friend", 7000)


def test_a_held_session_is_never_rested(monkeypatch):
    held = {"name": "friend", "status": "running", "created_at": 1, "harness_session_id": "conv-1",
            "hold": {"until": None, "reason": "npm run dev on :3000", "since": 1}}
    vulture, registry, rest = _sweep_fixture(monkeypatch, {"friend": 1000}, [held])
    assert vulture._rest_idle_sessions(registry, {"friend"}, 1000 + 10 * 86400, 3600, False) == []
    rest.assert_not_called()


def test_an_expired_hold_lets_the_session_rest(monkeypatch):
    held = {"name": "friend", "status": "running", "created_at": 1, "harness_session_id": "conv-1",
            "hold": {"until": 5000, "reason": "build", "since": 1}}
    vulture, registry, rest = _sweep_fixture(monkeypatch, {"friend": 1000}, [held])
    assert vulture._rest_idle_sessions(registry, {"friend"}, 4999, 3600, False) == []
    assert vulture._rest_idle_sessions(registry, {"friend"}, 5000, 3600, False) == ["friend"]


def test_activity_failure_leaves_session_open(monkeypatch):
    from creatures import vulture
    runtime = Mock(); runtime.last_keys.side_effect = RuntimeError("no tmux")
    monkeypatch.setattr(vulture, "get_runtime", Mock(return_value=runtime))
    rest = Mock(return_value=True); monkeypatch.setattr(vulture, "_rest_via_api", rest)
    registry = Mock(); registry.list.return_value = [{"name": "friend", "status": "running", "created_at": 1, "harness_session_id": "conv-1"}]
    assert vulture._rest_idle_sessions(registry, {"friend"}, 5000, 3600, False) == []
    rest.assert_not_called()


def test_rest_requires_idle_since():
    assert _client().post("/sessions/friend/rest", json={}).status_code == 400
    assert _client().post("/sessions/friend/rest", json={"idle_since": "1000"}).status_code == 400
    assert _client().post("/sessions/friend/rest", json={"idle_since": True}).status_code == 400
    future = int(time.time()) + 3600
    assert _client().post("/sessions/friend/rest", json={"idle_since": future}).status_code == 400


def test_rendering_a_resting_session_is_read_only(monkeypatch):
    registry = _registry_mock()
    registry.get.return_value = {"name": "friend", "wolt": "pal", "status": "resting"}
    monkeypatch.setattr("sessions.SessionRegistry", Mock(return_value=registry))
    resumed = Mock(return_value={"name": "friend", "status": "resumed"})
    monkeypatch.setattr(server_app, "resume_session", resumed)
    assert _client().get("/tui?session=friend").status_code == 200
    resumed.assert_not_called()


def test_cross_site_page_cannot_wake_a_resting_session(monkeypatch):
    resumed = Mock(return_value={"name": "friend", "status": "resumed"})
    monkeypatch.setattr(server_app, "resume_session", resumed)
    response = _client().post(
        "/sessions/friend/resume",
        json={"prompt": ""},
        headers={"origin": "https://evil.example"},
    )
    assert response.status_code == 403
    resumed.assert_not_called()


def test_same_origin_page_wakes_a_resting_session_with_post(monkeypatch):
    resumed = Mock(return_value={"name": "friend", "status": "resumed"})
    monkeypatch.setattr(server_app, "resume_session", resumed)
    response = _client().post(
        "/sessions/friend/resume",
        json={"prompt": ""},
        headers={"origin": "http://localhost:7777"},
    )
    assert response.status_code == 200
    resumed.assert_called_once_with("friend", "")


def test_opening_a_running_session_does_not_resume(monkeypatch):
    registry = _registry_mock()
    registry.get.return_value = {"name": "friend", "wolt": "pal", "status": "running"}
    monkeypatch.setattr("sessions.SessionRegistry", Mock(return_value=registry))
    resumed = Mock()
    monkeypatch.setattr(server_app, "resume_session", resumed)
    assert _client().get("/tui?session=friend").status_code == 200
    resumed.assert_not_called()


def test_rest_refuses_a_session_that_could_not_come_back(monkeypatch):
    record = {"name": "friend", "wolt": "pal", "status": "running", "harness": "codex"}
    registry = _registry_mock(); registry.get.return_value = record; registry.list.return_value = [record]
    monkeypatch.setattr("sessions.SessionRegistry", Mock(return_value=registry))
    monkeypatch.setattr(server_app, "claim_resume_id", Mock(return_value=""))
    runtime = Mock()
    monkeypatch.setattr(server_app, "get_runtime", Mock(return_value=runtime))
    response = _client().post("/sessions/friend/rest", json={"idle_since": 1000})
    assert response.status_code == 409
    runtime.stop.assert_not_called()
    registry._write.assert_not_called()


def test_rendering_a_stopped_session_is_read_only(monkeypatch):
    registry = _registry_mock()
    registry.get.return_value = {"name": "friend", "wolt": "pal", "status": "stopped", "harness_session_id": "conv-1"}
    monkeypatch.setattr("sessions.SessionRegistry", Mock(return_value=registry))
    resumed = Mock(return_value={"name": "friend", "status": "resumed"})
    monkeypatch.setattr(server_app, "resume_session", resumed)
    assert _client().get("/tui?session=friend").status_code == 200
    resumed.assert_not_called()


def test_opening_a_session_with_nothing_to_resume_still_renders(monkeypatch):
    registry = _registry_mock()
    registry.get.return_value = {"name": "friend", "wolt": "pal", "status": "failed"}
    monkeypatch.setattr("sessions.SessionRegistry", Mock(return_value=registry))
    monkeypatch.setattr(server_app, "resume_session", Mock(side_effect=server_app.ResumeUnavailable("no id")))
    assert _client().get("/tui?session=friend").status_code == 200


def test_session_tmux_does_not_report_stays_open(monkeypatch):
    vulture, registry, rest = _sweep_fixture(monkeypatch, {"someone-else": 1}, [
        {"name": "friend", "status": "running", "created_at": 1, "harness_session_id": "conv-1"}])
    assert vulture._rest_idle_sessions(registry, {"friend"}, 100000, 3600, False) == []
    rest.assert_not_called()


def test_rest_aborts_when_tmux_does_not_report_the_session(monkeypatch):
    record = {"name": "friend", "wolt": "pal", "status": "running", "harness_session_id": "conv-1"}
    registry = _registry_mock(); registry.get.return_value = record
    monkeypatch.setattr("sessions.SessionRegistry", Mock(return_value=registry))
    runtime = Mock(); runtime.last_keys.return_value = {}
    monkeypatch.setattr(server_app, "get_runtime", Mock(return_value=runtime))
    response = _client().post("/sessions/friend/rest", json={"idle_since": 1000})
    assert response.status_code == 409
    runtime.stop.assert_not_called()


def test_session_list_reports_idle_time_from_tmux(monkeypatch):
    registry = Mock()
    registry.list.return_value = [
        {"name": "friend", "wolt": "pal", "status": "running", "created_at": 1},
        {"name": "done", "wolt": "pal", "status": "stopped", "created_at": 1},
    ]
    monkeypatch.setattr("sessions.SessionRegistry", Mock(return_value=registry))
    monkeypatch.setattr(server_app, "get_idle_timeout", lambda: 3600)
    runtime = Mock(); runtime.last_keys.return_value = {"friend": int(time.time()) - 600, "done": 1}
    monkeypatch.setattr(server_app, "get_runtime", Mock(return_value=runtime))
    rows = {row["name"]: row for row in _client().get("/sessions").json()}
    assert 600 <= rows["friend"]["idle_seconds"] < 660
    assert 2940 < rows["friend"]["closes_in_seconds"] <= 3000
    assert "idle_seconds" not in rows["done"]


def _rest_fixture(monkeypatch, last_output, *, timeout=3600, stopped=True):
    record = {"name": "friend", "wolt": "pal", "status": "running", "harness_session_id": "conv-1"}
    registry = _registry_mock(); registry.get.return_value = record
    monkeypatch.setattr("sessions.SessionRegistry", Mock(return_value=registry))
    runtime = Mock(); runtime.last_keys.return_value = {"friend": last_output}
    runtime.stop.return_value = stopped
    monkeypatch.setattr(server_app, "get_runtime", Mock(return_value=runtime))
    monkeypatch.setattr(server_app, "get_idle_timeout", lambda: timeout)
    return registry, runtime


def test_rest_refuses_output_in_the_same_second_it_was_judged(monkeypatch):
    """tmux stamps whole seconds: a caller that saw "now" and output in that
    same second both read the same stamp. The authority's own quiet-window
    check is what refuses it."""
    now = int(time.time())
    registry, runtime = _rest_fixture(monkeypatch, now)
    response = _client().post("/sessions/friend/rest", json={"idle_since": now})
    assert response.status_code == 409
    runtime.stop.assert_not_called()
    registry._write.assert_not_called()


def test_rest_rechecks_the_configured_window_itself(monkeypatch):
    """A caller cannot shorten the window: quiet for 10 minutes against a 1h setting stays up."""
    quiet_since = int(time.time()) - 600
    registry, runtime = _rest_fixture(monkeypatch, quiet_since)
    response = _client().post("/sessions/friend/rest", json={"idle_since": quiet_since})
    assert response.status_code == 409
    runtime.stop.assert_not_called()


def test_rest_refuses_when_idle_closing_is_off(monkeypatch):
    registry, runtime = _rest_fixture(monkeypatch, 1000, timeout=None)
    response = _client().post("/sessions/friend/rest", json={"idle_since": 1000})
    assert response.status_code == 409
    runtime.stop.assert_not_called()


def test_rest_keeps_the_record_running_when_tmux_refuses_the_stop(monkeypatch):
    registry, runtime = _rest_fixture(monkeypatch, 1000, stopped=False)
    response = _client().post("/sessions/friend/rest", json={"idle_since": 1000})
    assert response.status_code == 409
    runtime.stop.assert_called_once()
    assert not any(c.args[2].get("status") == "resting" for c in registry._write.call_args_list)


def test_rest_refuses_a_held_session(monkeypatch):
    registry, runtime = _rest_fixture(monkeypatch, 1000)
    registry.get.return_value["hold"] = {"until": None, "reason": "npm run dev", "since": 1}
    response = _client().post("/sessions/friend/rest", json={"idle_since": 1000})
    assert response.status_code == 409
    assert "held" in response.json()["error"]
    runtime.stop.assert_not_called()
    registry._write.assert_not_called()


def test_rest_refuses_a_session_used_through_the_lodge_since(monkeypatch):
    """A message landed after the vulture looked: last_activity is newer."""
    registry, runtime = _rest_fixture(monkeypatch, 1000)
    registry.get.return_value["last_activity"] = 1500
    response = _client().post("/sessions/friend/rest", json={"idle_since": 1000})
    assert response.status_code == 409
    runtime.stop.assert_not_called()


def test_rest_ignores_output(monkeypatch):
    """A pane that printed a second ago is idle if nobody used it."""
    registry, runtime = _rest_fixture(monkeypatch, 1000)
    runtime.last_outputs.return_value = {"friend": int(time.time())}
    response = _client().post("/sessions/friend/rest", json={"idle_since": 1000})
    assert response.status_code == 200
    runtime.stop.assert_called_once()


def test_rest_records_why_it_rested(monkeypatch):
    registry, runtime = _rest_fixture(monkeypatch, 1000)
    assert _client().post("/sessions/friend/rest", json={"idle_since": 1000}).status_code == 200
    written = registry._write.call_args.args[2]
    assert written["status"] == "resting"
    assert written["rest_reason"] == "idle"


def _real_registry(tmp_path, monkeypatch, **fields):
    """A real registry on disk, so edit(), raw writes and update() behave as in the lodge."""
    from sessions import SessionRegistry
    registry = SessionRegistry(tmp_path)
    registry.create("friend", wolt="pal", harness="codex")
    data = registry._read("pal", "friend")
    data.update(fields)
    registry._write("pal", "friend", data)
    monkeypatch.setattr("sessions.SessionRegistry", lambda *_a, **_k: registry)
    monkeypatch.setattr(server_app, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(server_app, "get_idle_timeout", lambda: 3600)
    runtime = Mock(); runtime.last_keys.return_value = {"friend": 1000}; runtime.stop.return_value = True
    monkeypatch.setattr(server_app, "get_runtime", Mock(return_value=runtime))
    return registry, runtime


def test_rest_recovers_the_id_before_its_write(tmp_path, monkeypatch):
    """Recovery reads the engine's files: never inside the write that judges
    and stops the session, which every other lodge writer waits on."""
    import sessions
    registry, runtime = _real_registry(tmp_path, monkeypatch, status="running", last_activity=1000)
    held = []
    real_edit = registry.edit

    @contextmanager
    def tracking_edit(*args, **kwargs):
        with real_edit(*args, **kwargs) as data:
            held.append(True)
            try:
                yield data
            finally:
                held.pop()

    registry.edit = tracking_edit
    seen = []

    def recover(data, taken):
        seen.append(bool(held))
        return "conv-recovered"

    monkeypatch.setattr(sessions, "recover_resume_id", recover)
    response = _client().post("/sessions/friend/rest", json={"idle_since": 1000})
    assert seen == [False], "recovery ran inside a registry write"
    assert response.status_code == 200


def test_a_recovered_id_does_not_count_as_use(tmp_path, monkeypatch):
    """The id is stamped raw: update() would move last_activity to now and the
    check inside the write would refuse the rest as "used since"."""
    import sessions
    registry, runtime = _real_registry(tmp_path, monkeypatch, status="running", last_activity=1000)
    monkeypatch.setattr(sessions, "recover_resume_id", lambda data, taken: "conv-recovered")
    response = _client().post("/sessions/friend/rest", json={"idle_since": 1000})
    assert response.status_code == 200, response.json()
    stored = registry._read("pal", "friend")
    assert stored["status"] == "resting"
    assert stored["harness_session_id"] == "conv-recovered"
    runtime.stop.assert_called_once()


def test_session_list_counts_a_lodge_write_as_use(monkeypatch):
    now = int(time.time())
    registry = Mock()
    registry.list.return_value = [
        {"name": "friend", "wolt": "pal", "status": "running", "created_at": 1, "last_activity": now - 60},
    ]
    monkeypatch.setattr("sessions.SessionRegistry", Mock(return_value=registry))
    monkeypatch.setattr(server_app, "get_idle_timeout", lambda: 3600)
    runtime = Mock(); runtime.last_keys.return_value = {"friend": now - 3000}
    runtime.last_outputs.return_value = {"friend": now}
    monkeypatch.setattr(server_app, "get_runtime", Mock(return_value=runtime))
    row = _client().get("/sessions").json()[0]
    assert 60 <= row["idle_seconds"] < 120
    assert 3480 < row["closes_in_seconds"] <= 3540


def test_session_list_shows_a_hold_and_no_closing_time(monkeypatch):
    now = int(time.time())
    hold = {"until": None, "reason": "npm run dev on :3000", "since": now - 100}
    registry = Mock()
    registry.list.return_value = [
        {"name": "friend", "wolt": "pal", "status": "running", "created_at": 1, "hold": hold},
    ]
    monkeypatch.setattr("sessions.SessionRegistry", Mock(return_value=registry))
    monkeypatch.setattr(server_app, "get_idle_timeout", lambda: 3600)
    runtime = Mock(); runtime.last_keys.return_value = {"friend": now - 600}
    monkeypatch.setattr(server_app, "get_runtime", Mock(return_value=runtime))
    row = _client().get("/sessions").json()[0]
    assert row["hold"] == hold
    assert 600 <= row["idle_seconds"] < 660
    assert "closes_in_seconds" not in row


def test_session_list_leaves_idle_out_when_tmux_does_not_list_it(monkeypatch):
    registry = Mock()
    registry.list.return_value = [
        {"name": "friend", "wolt": "pal", "status": "running", "created_at": 1, "last_activity": 5},
    ]
    monkeypatch.setattr("sessions.SessionRegistry", Mock(return_value=registry))
    monkeypatch.setattr(server_app, "get_idle_timeout", lambda: 3600)
    runtime = Mock(); runtime.last_keys.return_value = {}
    monkeypatch.setattr(server_app, "get_runtime", Mock(return_value=runtime))
    row = _client().get("/sessions").json()[0]
    assert "idle_seconds" not in row and "closes_in_seconds" not in row


def test_session_list_drops_a_hold_that_has_ended(monkeypatch):
    now = int(time.time())
    registry = Mock()
    registry.list.return_value = [
        {"name": "friend", "wolt": "pal", "status": "running", "created_at": 1,
         "hold": {"until": now - 5, "reason": "build", "since": now - 100}},
    ]
    monkeypatch.setattr("sessions.SessionRegistry", Mock(return_value=registry))
    monkeypatch.setattr(server_app, "get_idle_timeout", lambda: 3600)
    runtime = Mock(); runtime.last_keys.return_value = {"friend": now - 600}
    monkeypatch.setattr(server_app, "get_runtime", Mock(return_value=runtime))
    row = _client().get("/sessions").json()[0]
    assert "hold" not in row
    assert 2940 < row["closes_in_seconds"] <= 3000
