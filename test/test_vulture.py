"""Vulture session reaper tests — pure Python, no server or tmux required.

Tests the reaping logic in container/creatures/vulture.py with mocked
tmux and filesystem operations.

Sessions live in the lodge's registry (lodge.db under the wolts dir); the
tests seed and read them through it.

Usage: uv run pytest test/test_vulture.py -v
"""

import json
import sys
import time
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "container"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "container" / "lib"))


@pytest.fixture(autouse=True)
def _idle_closing_off():
    """These tests cover reaping; idle closing (on by default, 24h) has its own tests."""
    with patch("creatures.vulture.get_idle_timeout", return_value=None):
        yield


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


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_wolt_session(wolts_dir: Path, wolt: str, name: str,
                       status: str = "running", created_at: int = None,
                       finished_at: int = None) -> dict:
    """Store a session record in the wolts dir's registry."""
    now = int(time.time())
    data = {
        "name": name,
        "wolt": wolt,
        "creature": "beaver",
        "status": status,
        "created_at": created_at or (now - 600),  # 10 min ago by default
        "finished_at": finished_at,
        "exit_code": None,
        "last_activity": now - 300,
    }
    _write_wolt_session(wolts_dir, wolt, name, data)
    return data


def _write_wolt_session(wolts_dir: Path, wolt: str, name: str, data: dict) -> None:
    from sessions import SessionRegistry
    SessionRegistry(wolts_dir)._write(wolt, name, data)


def _read_wolt_session(wolts_dir: Path, wolt: str, name: str) -> dict:
    from sessions import SessionRegistry
    return SessionRegistry(wolts_dir)._read(wolt, name)


# ---------------------------------------------------------------------------
# Registry reaping (Pass 1)
# ---------------------------------------------------------------------------

class TestRegistryReaping:
    """Pass 1: marking dead registry entries as reaped."""

    def test_reaps_running_session_with_dead_tmux(self, tmp_path):
        from creatures.vulture import reap

        _make_wolt_session(tmp_path, "testwolt", "dead-session", status="running")

        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value=set()), \
             patch("creatures.vulture.STATE_DIR", tmp_path / ".space" / "vulture"), \
             patch("creatures.vulture.LAST_RUN_FILE", tmp_path / "last-run"), \
             patch("creatures.vulture.LOG_FILE", tmp_path / "vulture.log"):
            stats = reap()

        assert "dead-session" in stats["registry_reaped"]
        data = _read_wolt_session(tmp_path, "testwolt", "dead-session")
        assert data["status"] == "reaped"

    def test_a_dead_session_that_can_resume_rests_instead(self, tmp_path):
        """A reaped session refuses messages; a resting one wakes on them."""
        from creatures.vulture import reap

        data = _make_wolt_session(tmp_path, "testwolt", "can-resume", status="running")
        data["harness_session_id"] = "abc"
        _write_wolt_session(tmp_path, "testwolt", "can-resume", data)

        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value=set()):
            stats = reap()

        assert "can-resume" in stats["registry_reaped"]
        after = _read_wolt_session(tmp_path, "testwolt", "can-resume")
        assert after["status"] == "resting"
        assert after["rested_at"]

    def test_skips_already_completed_sessions(self, tmp_path):
        from creatures.vulture import reap

        _make_wolt_session(tmp_path, "testwolt", "done-session", status="completed")

        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value=set()), \
             patch("creatures.vulture.STATE_DIR", tmp_path / ".space" / "vulture"), \
             patch("creatures.vulture.LAST_RUN_FILE", tmp_path / "last-run"), \
             patch("creatures.vulture.LOG_FILE", tmp_path / "vulture.log"):
            stats = reap()

        assert stats["registry_reaped"] == []

    def test_skips_sessions_still_alive_in_tmux(self, tmp_path):
        from creatures.vulture import reap

        _make_wolt_session(tmp_path, "testwolt", "alive-session", status="running")

        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value={"alive-session"}), \
             patch("creatures.vulture.session_has_agent_process", return_value=True), \
             patch("creatures.vulture.STATE_DIR", tmp_path / ".space" / "vulture"), \
             patch("creatures.vulture.LAST_RUN_FILE", tmp_path / "last-run"), \
             patch("creatures.vulture.LOG_FILE", tmp_path / "vulture.log"):
            stats = reap()

        assert stats["registry_reaped"] == []
        assert stats["tmux_killed"] == []

    def test_reaps_across_multiple_wolts(self, tmp_path):
        from creatures.vulture import reap

        _make_wolt_session(tmp_path, "woltA", "sess-a", status="running")
        _make_wolt_session(tmp_path, "woltB", "sess-b", status="running")

        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value=set()), \
             patch("creatures.vulture.STATE_DIR", tmp_path / ".space" / "vulture"), \
             patch("creatures.vulture.LAST_RUN_FILE", tmp_path / "last-run"), \
             patch("creatures.vulture.LOG_FILE", tmp_path / "vulture.log"):
            stats = reap()

        assert "sess-a" in stats["registry_reaped"]
        assert "sess-b" in stats["registry_reaped"]


# ---------------------------------------------------------------------------
# Grace period
# ---------------------------------------------------------------------------

class TestGracePeriod:
    """Sessions younger than GRACE_PERIOD_SECONDS are never reaped."""

    def test_skips_fresh_sessions(self, tmp_path):
        from creatures.vulture import reap

        # Created 30 seconds ago — within grace period
        _make_wolt_session(tmp_path, "testwolt", "fresh-session",
                          status="running", created_at=int(time.time()) - 30)

        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value=set()), \
             patch("creatures.vulture.STATE_DIR", tmp_path / ".space" / "vulture"), \
             patch("creatures.vulture.LAST_RUN_FILE", tmp_path / "last-run"), \
             patch("creatures.vulture.LOG_FILE", tmp_path / "vulture.log"):
            stats = reap()

        assert stats["registry_reaped"] == []


# ---------------------------------------------------------------------------
# Protected sessions
# ---------------------------------------------------------------------------

class TestProtectedSessions:
    """The 'main' tmux session is never killed."""

    def test_main_session_never_killed(self, tmp_path):
        from creatures.vulture import reap

        # Create at least one wolt dir so iteration works
        (tmp_path / "testwolt" / ".state" / "sessions").mkdir(parents=True)

        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value={"main"}), \
             patch("creatures.vulture.session_has_agent_process", return_value=False), \
             patch("creatures.vulture._kill_tmux_session") as mock_kill, \
             patch("creatures.vulture.STATE_DIR", tmp_path / ".space" / "vulture"), \
             patch("creatures.vulture.LAST_RUN_FILE", tmp_path / "last-run"), \
             patch("creatures.vulture.LOG_FILE", tmp_path / "vulture.log"):
            stats = reap()

        mock_kill.assert_not_called()
        assert stats["tmux_killed"] == []


# ---------------------------------------------------------------------------
# Zombie tmux cleanup (Pass 2)
# ---------------------------------------------------------------------------

class TestZombieTmuxCleanup:
    """Pass 2: killing tmux sessions with no claude process inside."""

    def test_kills_zombie_tmux_with_running_registry(self, tmp_path):
        from creatures.vulture import reap

        _make_wolt_session(tmp_path, "testwolt", "zombie-session", status="running")

        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value={"zombie-session"}), \
             patch("creatures.vulture.session_has_agent_process", return_value=False), \
             patch("creatures.vulture._kill_tmux_session", return_value=True) as mock_kill, \
             patch("creatures.vulture.STATE_DIR", tmp_path / ".space" / "vulture"), \
             patch("creatures.vulture.LAST_RUN_FILE", tmp_path / "last-run"), \
             patch("creatures.vulture.LOG_FILE", tmp_path / "vulture.log"):
            stats = reap()

        assert "zombie-session" in stats["tmux_killed"]
        assert [call.args[0]["name"] for call in mock_kill.call_args_list] == ["zombie-session"]
        data = _read_wolt_session(tmp_path, "testwolt", "zombie-session")
        assert data["status"] == "reaped"

    def test_kills_tmux_for_already_reaped_registry(self, tmp_path):
        from creatures.vulture import reap

        _make_wolt_session(tmp_path, "testwolt", "leftover-session", status="reaped")

        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value={"leftover-session"}), \
             patch("creatures.vulture.session_has_agent_process", return_value=False), \
             patch("creatures.vulture._kill_tmux_session", return_value=True) as mock_kill, \
             patch("creatures.vulture.STATE_DIR", tmp_path / ".space" / "vulture"), \
             patch("creatures.vulture.LAST_RUN_FILE", tmp_path / "last-run"), \
             patch("creatures.vulture.LOG_FILE", tmp_path / "vulture.log"):
            stats = reap()

        assert "leftover-session" in stats["tmux_killed"]

    def test_never_touches_a_tmux_session_the_lodge_did_not_register(self, tmp_path):
        """Natively the lodge shares the owner's tmux server: these are their terminals."""
        from creatures.vulture import reap

        (tmp_path / "testwolt" / ".state" / "sessions").mkdir(parents=True)

        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value={"145", "my-shell"}), \
             patch("creatures.vulture.session_has_agent_process", return_value=False), \
             patch("creatures.vulture._kill_tmux_session", return_value=True) as mock_kill, \
             patch("creatures.vulture.STATE_DIR", tmp_path / ".space" / "vulture"), \
             patch("creatures.vulture.LAST_RUN_FILE", tmp_path / "last-run"), \
             patch("creatures.vulture.LOG_FILE", tmp_path / "vulture.log"):
            stats = reap()

        assert stats["tmux_killed"] == []
        mock_kill.assert_not_called()


# ---------------------------------------------------------------------------
# Deaths settle inside one registry write
# ---------------------------------------------------------------------------

class TestDeathsAreReCheckedUnderTheLock:
    """The passes work from a snapshot taken at their start. A message can wake
    a session in between (resume_session spawns a new tmux and writes running),
    so each settle reads the record again inside its write and asks the
    runtime again: a woken session is never written resting while it runs."""

    def test_a_session_woken_since_the_snapshot_is_not_settled(self, tmp_path):
        from creatures.vulture import reap

        _make_wolt_session(tmp_path, "testwolt", "woken", status="running")
        runtime = MagicMock(); runtime.is_alive.return_value = True
        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value=set()), \
             patch("creatures.vulture.get_runtime", return_value=runtime):
            stats = reap()

        assert stats["registry_reaped"] == []
        assert _read_wolt_session(tmp_path, "testwolt", "woken")["status"] == "running"

    def test_an_agent_revived_since_the_look_is_not_killed(self, tmp_path):
        from creatures.vulture import reap

        _make_wolt_session(tmp_path, "testwolt", "revived", status="running")
        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value={"revived"}), \
             patch("creatures.vulture.session_has_agent_process", side_effect=[False, True]), \
             patch("creatures.vulture._kill_tmux_session", return_value=True) as kill:
            stats = reap()

        kill.assert_not_called()
        assert stats["tmux_killed"] == []
        assert _read_wolt_session(tmp_path, "testwolt", "revived")["status"] == "running"

    def test_a_leftover_resumed_since_the_look_is_not_killed(self, tmp_path):
        from creatures.vulture import reap

        _make_wolt_session(tmp_path, "testwolt", "back", status="reaped")

        def resumed_meanwhile(_record):
            data = _read_wolt_session(tmp_path, "testwolt", "back")
            data["status"] = "running"
            _write_wolt_session(tmp_path, "testwolt", "back", data)
            return False

        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value={"back"}), \
             patch("creatures.vulture.session_has_agent_process", side_effect=resumed_meanwhile), \
             patch("creatures.vulture._kill_tmux_session", return_value=True) as kill:
            reap()

        kill.assert_not_called()

    def test_a_message_right_after_the_settle_keeps_its_agent(self, tmp_path, monkeypatch):
        """Pass 2 used to write resting, end the write, then kill tmux. A
        message in that gap read resting, revived the agent in the lingering
        pane, and the kill took it down. The kill happens inside the write now,
        before the record changes: a message that reads resting finds tmux
        gone and wakes the session in a fresh one."""
        import sessions
        from contextlib import contextmanager
        from creatures.vulture import reap

        data = _make_wolt_session(tmp_path, "testwolt", "gap", status="running")
        data["harness_session_id"] = "abc"
        _write_wolt_session(tmp_path, "testwolt", "gap", data)
        world = {"tmux": "old", "agent": None, "killed": [], "messaged": False}

        def message_arrives():
            # resume_session wakes a resting record in its lingering tmux if
            # there is one, else in a new tmux.
            current = _read_wolt_session(tmp_path, "testwolt", "gap")
            if current["status"] != "resting":
                return
            world["messaged"] = True
            if world["tmux"] == "old":
                world["agent"] = "revived in the old tmux"
            else:
                world["tmux"], world["agent"] = "new", "fresh in a new tmux"
            current["status"] = "running"
            _write_wolt_session(tmp_path, "testwolt", "gap", current)

        real_edit = sessions.SessionRegistry.edit

        @contextmanager
        def edit_then_message(self, name, **kwargs):
            with real_edit(self, name, **kwargs) as data:
                yield data
            if name == "gap" and not world["messaged"]:
                message_arrives()

        def kill(name):
            world["killed"].append(world["agent"])
            if world["tmux"] == "old":
                world["tmux"] = None
            return True

        monkeypatch.setattr(sessions.SessionRegistry, "edit", edit_then_message)
        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value={"gap"}), \
             patch("creatures.vulture.session_has_agent_process", return_value=False), \
             patch("creatures.vulture._kill_tmux_session", side_effect=kill):
            reap()

        assert world["messaged"]
        assert world["killed"] == [None], f"the kill took down {world['killed']}"
        assert world["agent"] == "fresh in a new tmux"
        assert _read_wolt_session(tmp_path, "testwolt", "gap")["status"] == "running"

    def test_a_zombie_whose_tmux_will_not_die_stays_running(self, tmp_path):
        """As /rest: a failed stop is not a settle; the next pass tries again."""
        from creatures.vulture import reap

        _make_wolt_session(tmp_path, "testwolt", "stubborn", status="running")
        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value={"stubborn"}), \
             patch("creatures.vulture.session_has_agent_process", return_value=False), \
             patch("creatures.vulture._kill_tmux_session", return_value=False) as kill:
            stats = reap()

        assert [call.args[0]["name"] for call in kill.call_args_list] == ["stubborn"]
        assert stats["tmux_killed"] == []
        assert _read_wolt_session(tmp_path, "testwolt", "stubborn")["status"] == "running"

    def test_a_dead_held_session_settles_and_loses_its_hold(self, tmp_path):
        """The hold gates idle rests only: the task it covered died with tmux."""
        from creatures.vulture import reap

        data = _make_wolt_session(tmp_path, "testwolt", "held-dead", status="running")
        data.update(harness_session_id="abc", hold={"until": None, "reason": "dev server", "since": 1})
        _write_wolt_session(tmp_path, "testwolt", "held-dead", data)
        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value=set()):
            stats = reap()

        assert "held-dead" in stats["registry_reaped"]
        after = _read_wolt_session(tmp_path, "testwolt", "held-dead")
        assert after["status"] == "resting"
        assert "hold" not in after
        assert after["rest_reason"] == "tmux-session-missing"


# ---------------------------------------------------------------------------
# Conversation ids never stamped (codex, opencode, hermes pick their own)
# ---------------------------------------------------------------------------

CODEX_ID = "01a0e464-dc51-7053-a4b5-0afe1fed6bb9"
CODEX_START = 1790523810  # 2026-09-27T15:43:30Z
CODEX_START_ISO = "2026-09-27T15:43:30Z"


def _codex_session_without_id(wolts_dir: Path, monkeypatch, name: str, *,
                              rollout: bool = True) -> None:
    """A running codex session whose spawn-time discovery missed its id and,
    unless told otherwise, the rollout codex wrote for it in the wolt's own
    CODEX_HOME. No codex binary: recovery only reads these files."""
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(wolts_dir))
    monkeypatch.setenv("CODEX_HOME", str(wolts_dir / "no-host-codex"))
    data = _make_wolt_session(wolts_dir, "testwolt", name, status="running",
                              created_at=CODEX_START)
    data.update(harness="codex", dir=str(wolts_dir / "testwolt"))
    _write_wolt_session(wolts_dir, "testwolt", name, data)
    if rollout:
        day = wolts_dir / "testwolt" / ".codex" / "sessions" / "2026" / "09" / "27"
        day.mkdir(parents=True)
        meta = {"type": "session_meta",
                "payload": {"id": CODEX_ID, "timestamp": CODEX_START_ISO, "cwd": data["dir"]}}
        (day / f"rollout-2026-09-27T15-43-30-{CODEX_ID}.jsonl").write_text(json.dumps(meta) + "\n")


class TestRecoveredConversationIds:
    """A dead session whose id was never stamped gets it recovered from the
    engine's files first, as an idle rest does, so it rests instead of being
    reaped: a message can still wake it."""

    def test_tmux_gone_rests_with_the_recovered_id(self, tmp_path, monkeypatch):
        from creatures.vulture import reap

        _codex_session_without_id(tmp_path, monkeypatch, "codex-dead")
        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value=set()):
            stats = reap()

        assert "codex-dead" in stats["registry_reaped"]
        after = _read_wolt_session(tmp_path, "testwolt", "codex-dead")
        assert after["status"] == "resting"
        assert after["harness_session_id"] == CODEX_ID
        assert after["rest_reason"] == "tmux-session-missing"

    def test_agent_gone_rests_with_the_recovered_id(self, tmp_path, monkeypatch):
        from creatures.vulture import reap

        _codex_session_without_id(tmp_path, monkeypatch, "codex-zombie")
        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value={"codex-zombie"}), \
             patch("creatures.vulture.session_has_agent_process", return_value=False), \
             patch("creatures.vulture._kill_tmux_session", return_value=True) as kill:
            reap()

        assert [call.args[0]["name"] for call in kill.call_args_list] == ["codex-zombie"]
        after = _read_wolt_session(tmp_path, "testwolt", "codex-zombie")
        assert after["status"] == "resting"
        assert after["harness_session_id"] == CODEX_ID
        assert after["rest_reason"] == "agent-process-missing"

    def test_nothing_to_recover_is_still_reaped(self, tmp_path, monkeypatch):
        from creatures.vulture import reap

        _codex_session_without_id(tmp_path, monkeypatch, "codex-empty", rollout=False)
        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value=set()):
            reap()

        after = _read_wolt_session(tmp_path, "testwolt", "codex-empty")
        assert after["status"] == "reaped"
        assert not after.get("harness_session_id")

    def test_recovery_runs_before_the_settling_write(self, tmp_path, monkeypatch):
        """Recovery reads the engine's files: never inside the write that
        settles the session, which every other lodge writer waits on."""
        import sessions
        from creatures import vulture
        from contextlib import contextmanager

        _codex_session_without_id(tmp_path, monkeypatch, "codex-order")
        held = []
        real_edit = sessions.SessionRegistry.edit

        @contextmanager
        def tracking_edit(self, *args, **kwargs):
            with real_edit(self, *args, **kwargs) as data:
                held.append(True)
                try:
                    yield data
                finally:
                    held.pop()

        seen = []
        real_recover = sessions.recover_resume_id

        def recover(data, taken):
            seen.append(bool(held))
            return real_recover(data, taken)

        monkeypatch.setattr(sessions.SessionRegistry, "edit", tracking_edit)
        monkeypatch.setattr(sessions, "recover_resume_id", recover)
        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value=set()):
            vulture.reap()

        assert seen and not any(seen), "recovery ran inside the settling write"
        assert _read_wolt_session(tmp_path, "testwolt", "codex-order")["status"] == "resting"


class TestTheCleanupPing:
    """Resting is routine and reversible, a dead session that rests included:
    only what is gone for good is worth a ping to the owner."""

    def test_a_dead_session_that_rests_is_not_counted_as_cleaned(self, tmp_path, monkeypatch):
        from creatures.vulture import reap

        data = _make_wolt_session(tmp_path, "testwolt", "can-wake")
        _write_wolt_session(tmp_path, "testwolt", "can-wake", data | {"harness_session_id": "conv-1"})
        _codex_session_without_id(tmp_path, monkeypatch, "gone", rollout=False)
        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value=set()):
            stats = reap()

        assert sorted(stats["registry_reaped"]) == ["can-wake", "gone"]
        assert stats["cleaned"] == ["gone"]

    def test_the_ping_counts_only_what_is_gone_for_good(self, monkeypatch):
        from creatures import vulture
        pings = []
        passes = iter([
            {"registry_reaped": ["can-wake"], "tmux_killed": [], "sessions_rested": [], "cleaned": []},
            {"registry_reaped": ["can-wake", "gone"], "tmux_killed": [], "sessions_rested": [], "cleaned": ["gone"]},
        ])
        monkeypatch.setattr(vulture, "_wait_for_api", lambda: True)
        monkeypatch.setattr(vulture, "_send_notify", pings.append)
        monkeypatch.setattr(vulture, "reap", lambda dry_run=False: next(passes))
        naps = []

        def nap(_seconds):
            naps.append(_seconds)
            if len(naps) == 2:
                raise _Stop

        monkeypatch.setattr(vulture.time, "sleep", nap)
        with pytest.raises(_Stop):
            vulture.run_loop(interval=600)
        assert pings == ["cleaned up 1 dead sessions — keep on wolting"]


# ---------------------------------------------------------------------------
# The first pass waits for the lodge API
# ---------------------------------------------------------------------------

class _Stop(BaseException):
    """Ends run_loop's endless loop in a test (it catches Exception only)."""


class TestWaitsForTheApi:
    """Idle rests go through the lodge's /rest. At a lodge restart the vulture
    starts before the API answers, and every rest of its first pass failed."""

    def test_the_first_pass_waits_for_health(self, monkeypatch):
        from creatures import vulture
        order = []
        monkeypatch.setattr(vulture, "_wait_for_api", lambda: order.append("wait") or True)
        monkeypatch.setattr(vulture, "reap", lambda dry_run=False: order.append("reap") or
                            {"registry_reaped": [], "tmux_killed": [], "sessions_rested": []})

        def stop(_seconds):
            raise _Stop

        monkeypatch.setattr(vulture.time, "sleep", stop)
        with pytest.raises(_Stop):
            vulture.run_loop(interval=600)
        assert order == ["wait", "reap"]

    def test_wait_gives_up_after_a_minute_and_says_so(self, monkeypatch):
        from creatures import vulture
        now = [0.0]
        monkeypatch.setattr(vulture, "_api_ready", lambda: False)
        assert vulture._wait_for_api(clock=lambda: now[0],
                                     sleep=lambda s: now.__setitem__(0, now[0] + s)) is False
        assert 60 <= now[0] <= 62
        assert "not answering" in vulture.LOG_FILE.read_text()

    def test_health_is_asked_of_the_configured_api(self, monkeypatch):
        from creatures import vulture
        from urllib import error as urlerror
        asked = []

        class Answer:
            status = 200
            def __enter__(self):
                return self
            def __exit__(self, *exc):
                return False

        def urlopen(url, timeout=None):
            asked.append(url)
            return Answer()

        monkeypatch.setenv("WOLTSPACE_API", "http://127.0.0.1:7794/")
        monkeypatch.setattr(vulture.urlrequest, "urlopen", urlopen)
        assert vulture._api_ready() is True
        assert asked == ["http://127.0.0.1:7794/health"]

        def refused(url, timeout=None):
            raise urlerror.URLError("connection refused")

        monkeypatch.setattr(vulture.urlrequest, "urlopen", refused)
        assert vulture._api_ready() is False


# ---------------------------------------------------------------------------
# Dry run
# ---------------------------------------------------------------------------

class TestDryRun:
    """Dry run mode identifies but doesn't mutate anything."""

    def test_dry_run_does_not_write(self, tmp_path):
        from creatures.vulture import reap

        _make_wolt_session(tmp_path, "testwolt", "victim-session", status="running")

        with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
             patch("creatures.vulture._tmux_sessions", return_value=set()), \
             patch("creatures.vulture._kill_tmux_session") as mock_kill, \
             patch("creatures.vulture.STATE_DIR", tmp_path / ".space" / "vulture"), \
             patch("creatures.vulture.LAST_RUN_FILE", tmp_path / "last-run"), \
             patch("creatures.vulture.LOG_FILE", tmp_path / "vulture.log"):
            stats = reap(dry_run=True)

        assert "victim-session" in stats["registry_reaped"]
        mock_kill.assert_not_called()
        # Original file should still say "running"
        data = _read_wolt_session(tmp_path, "testwolt", "victim-session")
        assert data["status"] == "running"


def test_idle_closing_skips_sessions_that_cannot_resume(tmp_path):
    """A codex session with no stamped conversation id must never be rested: it could not come back."""
    import creatures.vulture as vulture
    reg = MagicMock()
    old = int(time.time()) - 10 * 86400
    reg.list.return_value = [
        {"name": "no-id", "wolt": "w", "status": "running", "created_at": old},
        {"name": "has-id", "wolt": "w", "status": "running", "created_at": old, "harness_session_id": "abc"},
    ]
    runtime = MagicMock()
    runtime.last_keys.return_value = {"no-id": old, "has-id": old}
    with patch.object(vulture, "get_runtime", return_value=runtime), \
         patch.object(vulture, "_rest_via_api", return_value=True) as rest:
        rested = vulture._rest_idle_sessions(reg, {"no-id", "has-id"}, int(time.time()), 86400, dry_run=False)
    assert rested == ["has-id"]
    rest.assert_called_once()


class TestUnresumableIdleCap:
    """A session idle past a day with no conversation id is reaped, after a second look."""

    @pytest.fixture(autouse=True)
    def _tmux(self, live_runtime):
        live_runtime.live.add("lost")  # its tmux lives: list() leaves it running
        self.runtime = live_runtime

    def _run(self, tmp_path, monkeypatch, *, keys=None, dry_run=False, rollout=False, **patches):
        from creatures import vulture
        from sessions import SessionRegistry
        _codex_session_without_id(tmp_path, monkeypatch, "lost", rollout=rollout)
        reg = SessionRegistry(tmp_path)
        seeded = reg.get("lost", wolt="testwolt", check_alive=False)
        assert seeded is not None
        _write_wolt_session(tmp_path, "testwolt", "lost", {**seeded, "last_activity": CODEX_START})
        self.runtime.last_keys = MagicMock(side_effect=keys or [{"lost": CODEX_START}] * 2)
        stats = {"tmux_killed": [], "cleaned": []}
        now = CODEX_START + vulture.UNRESUMABLE_IDLE_CAP + 60
        with patch.object(vulture, "WOLTS_DIR", tmp_path), \
             patch.object(vulture, "recover_resume_id", return_value=""), \
             patch.object(vulture, "_kill_tmux_session", return_value=True) as kill, \
             patch.object(vulture, "_schedule_pickup") as pickup, \
             patch.multiple(vulture, **(patches or {"UNRESUMABLE_IDLE_CAP": vulture.UNRESUMABLE_IDLE_CAP})):
            vulture._rest_idle_sessions(reg, {"lost"}, now, 3600, dry_run, stats)
        return reg.get("lost", wolt="testwolt", check_alive=False), stats, kill, pickup

    def test_a_day_idle_without_an_id_is_reaped_logged_and_counted(self, tmp_path, monkeypatch):
        from creatures import vulture
        record, stats, kill, pickup = self._run(tmp_path, monkeypatch)
        assert record["status"] == "reaped" and record["finished_at"]
        assert stats == {"tmux_killed": ["lost"], "cleaned": ["lost"]}
        assert [call.args[0]["name"] for call in kill.call_args_list] == ["lost"]
        pickup.assert_called_once_with("testwolt")
        assert "codex, no conversation id, idle-unresumable" in vulture.LOG_FILE.read_text()

    @pytest.mark.parametrize("case", ["keystroke", "hold", "late_id", "dry_run"])
    def test_the_second_look_keeps_it(self, tmp_path, monkeypatch, case):
        kw = {"keystroke": {"keys": [{"lost": CODEX_START}, {"lost": CODEX_START + 86400}]},
              "hold": {"hold_active": MagicMock(side_effect=[False, True])},
              "late_id": {"rollout": True},  # the first look missed the id; claim_resume_id finds it
              "dry_run": {"dry_run": True}}[case]
        record, stats, kill, pickup = self._run(tmp_path, monkeypatch, **kw)
        assert record["status"] == "running"
        kill.assert_not_called()
        pickup.assert_not_called()
        if case == "late_id":
            assert record["harness_session_id"] == CODEX_ID
        if case != "dry_run":
            assert stats == {"tmux_killed": [], "cleaned": []}


@pytest.mark.parametrize("status", ["stopped", "archived"])
def test_a_stopped_or_archived_leftover_loses_its_tmux_and_keeps_its_record(tmp_path, status):
    from creatures.vulture import reap
    data = _make_wolt_session(tmp_path, "testwolt", "ended", status=status)
    data.update(wake_inhibit=True, stop="stop-id-1")
    _write_wolt_session(tmp_path, "testwolt", "ended", data)
    with patch("creatures.vulture.WOLTS_DIR", tmp_path), \
         patch("creatures.vulture._tmux_sessions", return_value={"ended"}), \
         patch("creatures.vulture.session_has_agent_process", return_value=False), \
         patch("creatures.vulture._kill_tmux_session", return_value=True) as kill:
        stats = reap()
    assert [call.args[0]["name"] for call in kill.call_args_list] == ["ended"]
    assert "ended" in stats["tmux_killed"] and "ended" in stats["cleaned"]
    after = _read_wolt_session(tmp_path, "testwolt", "ended")
    assert (after["status"], after["wake_inhibit"], after["stop"]) == (status, True, "stop-id-1")


@pytest.mark.parametrize("runtime", [{"tmux_session_name": "pal"}, {}, None])
@pytest.mark.parametrize("path", ["zombie", "leftover", "unresumable"])
def test_a_stop_ends_the_sessions_own_terminal(tmp_path, monkeypatch, live_runtime, runtime, path):
    from creatures import vulture
    from sessions import SessionRegistry
    from session_runtime import RuntimeHandle
    data = _make_wolt_session(tmp_path, "testwolt", "pal", status="reaped" if path == "leftover" else "running")
    old = int(time.time()) - 2 * vulture.UNRESUMABLE_IDLE_CAP
    data.update(created_at=old, last_activity=old, **({} if runtime is None else {"runtime": runtime}))
    _write_wolt_session(tmp_path, "testwolt", "pal", data)
    live_runtime.live.add("pal")
    live_runtime.stop = MagicMock(return_value=True)
    live_runtime.last_keys = MagicMock(return_value={"pal": old})
    monkeypatch.setattr(vulture, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(vulture, "_schedule_pickup", lambda wolt: None)
    monkeypatch.setattr(vulture, "_tmux_sessions", lambda: {"pal"})
    monkeypatch.setattr(vulture, "session_has_agent_process", lambda record: False)
    if path == "unresumable":
        stats = {"tmux_killed": [], "cleaned": []}
        vulture._rest_idle_sessions(SessionRegistry(tmp_path), {"pal"}, int(time.time()), 3600, False, stats)
    else:
        vulture.reap()
    live_runtime.stop.assert_called_once_with(RuntimeHandle("pal", "pal"))


@pytest.mark.parametrize("runtime", [
    {"woltspace_session_id": "pal", "tmux_session_name": "main"},
    {"woltspace_session_id": "pal", "tmux_session_name": "other"},  # another session's
    {"woltspace_session_id": "pal", "tmux_session_name": "my-shell"},  # no session's
    {"tmux_session_name": "my-shell"},
])
@pytest.mark.parametrize("path", ["zombie", "leftover", "rest", "stop", "delete", "kill", "restart", "archive"])
def test_a_wrong_record_never_stops_a_terminal_that_is_not_its_own(
        tmp_path, monkeypatch, live_runtime, capsys, runtime, path):
    import server.app as server_app
    import sessions
    import wolt_archive
    from bot import core
    from creatures import vulture
    (tmp_path / "testwolt").mkdir()
    _make_wolt_session(tmp_path, "otherwolt", "other")
    status = {"leftover": "reaped", "restart": "stopping"}.get(path, "running")
    data = _make_wolt_session(tmp_path, "testwolt", "pal", status=status)
    old = int(time.time()) - 90000
    data.update(created_at=old, last_activity=old, harness_session_id="conv-1", runtime=runtime)
    _write_wolt_session(tmp_path, "testwolt", "pal", data)
    live = {"pal", "main", "other", "my-shell"}
    live_runtime.live.update(live)
    live_runtime.last_keys = MagicMock(return_value=dict.fromkeys(live, old))
    for module in (sessions, vulture, server_app):
        monkeypatch.setattr(module, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(vulture, "_tmux_sessions", lambda: {"pal"})
    monkeypatch.setattr(vulture, "session_has_agent_process", lambda record: False)
    monkeypatch.setattr(server_app, "get_idle_timeout", lambda: 3600)
    if path in ("zombie", "leftover"):
        vulture.reap()
    elif path == "rest":
        assert server_app._rest_session_locked("pal", old).status_code == 409
    elif path in ("stop", "delete"):
        getattr(sessions, f"{path}_session")("pal")
    elif path == "kill":
        # bot.core took its own reference on first import, maybe while another test's fake was in place.
        monkeypatch.setattr(core, "_tmux_stop", sessions._tmux_stop)
        assert core.kill_session("pal") is False
    elif path == "restart":
        sessions.SessionRegistry(tmp_path).adopt_runtime_sessions()
    else:
        with pytest.raises(wolt_archive.ArchiveError, match="could not be stopped"):
            wolt_archive._end_session(sessions.SessionRegistry(tmp_path), "pal", "testwolt", int(time.time()))
    assert live_runtime.live == live
    assert "not stopping terminal" in capsys.readouterr().err
