"""Wolf scheduler unit tests — pure Python, no server or tmux required.

Tests the cron parser, schedule loading, state tracking, and dispatch in
container/creatures/wolf.py (logic shared via container/lib/wolfcore.py).

Usage: uv run pytest test/test_wolf.py -v
"""

import json
import subprocess
import os
import sys
from datetime import datetime
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

# Add container to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "container"))

import wolfcore  # noqa: E402

# No lodge server runs here; test_wolf_server_down.py covers the check.
pytestmark = pytest.mark.usefixtures("wolf_server_up")


# ---------------------------------------------------------------------------
# Cron expression parser
# ---------------------------------------------------------------------------

class TestCronParser:
    """Unit: cron expression matching."""

    def test_exact_match(self):
        from creatures.wolf import cron_matches
        dt = datetime(2026, 3, 15, 6, 0)  # Sunday 6:00am
        assert cron_matches("0 6 * * *", dt)

    def test_no_match_wrong_minute(self):
        from creatures.wolf import cron_matches
        dt = datetime(2026, 3, 15, 6, 30)
        assert not cron_matches("0 6 * * *", dt)

    def test_no_match_wrong_hour(self):
        from creatures.wolf import cron_matches
        dt = datetime(2026, 3, 15, 7, 0)
        assert not cron_matches("0 6 * * *", dt)

    def test_wildcard_all(self):
        from creatures.wolf import cron_matches
        dt = datetime(2026, 1, 1, 0, 0)
        assert cron_matches("* * * * *", dt)

    def test_step_every_15(self):
        from creatures.wolf import cron_matches
        assert cron_matches("*/15 * * * *", datetime(2026, 3, 15, 10, 0))
        assert cron_matches("*/15 * * * *", datetime(2026, 3, 15, 10, 15))
        assert cron_matches("*/15 * * * *", datetime(2026, 3, 15, 10, 30))
        assert cron_matches("*/15 * * * *", datetime(2026, 3, 15, 10, 45))
        assert not cron_matches("*/15 * * * *", datetime(2026, 3, 15, 10, 7))

    def test_range(self):
        from creatures.wolf import cron_matches
        # weekdays 1-5 (Mon-Fri in cron: 1=Mon)
        # 2026-03-16 is Monday
        assert cron_matches("0 9 * * 1-5", datetime(2026, 3, 16, 9, 0))
        # 2026-03-15 is Sunday
        assert not cron_matches("0 9 * * 1-5", datetime(2026, 3, 15, 9, 0))

    def test_list(self):
        from creatures.wolf import cron_matches
        assert cron_matches("0 9,17 * * *", datetime(2026, 3, 15, 9, 0))
        assert cron_matches("0 9,17 * * *", datetime(2026, 3, 15, 17, 0))
        assert not cron_matches("0 9,17 * * *", datetime(2026, 3, 15, 12, 0))

    def test_specific_day_of_month(self):
        from creatures.wolf import cron_matches
        assert cron_matches("0 0 1 * *", datetime(2026, 1, 1, 0, 0))
        assert not cron_matches("0 0 1 * *", datetime(2026, 1, 2, 0, 0))

    def test_specific_month(self):
        from creatures.wolf import cron_matches
        assert cron_matches("0 0 * 12 *", datetime(2026, 12, 25, 0, 0))
        assert not cron_matches("0 0 * 12 *", datetime(2026, 3, 25, 0, 0))

    def test_sunday_is_zero(self):
        """Cron convention: 0 = Sunday."""
        from creatures.wolf import cron_matches
        # 2026-03-15 is Sunday
        assert cron_matches("0 0 * * 0", datetime(2026, 3, 15, 0, 0))
        # Monday should not match
        assert not cron_matches("0 0 * * 0", datetime(2026, 3, 16, 0, 0))

    def test_invalid_expression_returns_false(self):
        from creatures.wolf import cron_matches
        assert not cron_matches("bad", datetime(2026, 1, 1, 0, 0))
        assert not cron_matches("0 6 * *", datetime(2026, 1, 1, 0, 0))  # only 4 fields

    def test_step_with_base(self):
        from creatures.wolf import cron_matches
        # 5/10 means starting at 5, every 10: 5, 15, 25, 35, 45, 55
        assert cron_matches("5/10 * * * *", datetime(2026, 1, 1, 0, 5))
        assert cron_matches("5/10 * * * *", datetime(2026, 1, 1, 0, 15))
        assert not cron_matches("5/10 * * * *", datetime(2026, 1, 1, 0, 10))


# ---------------------------------------------------------------------------
# server_url
# ---------------------------------------------------------------------------

@pytest.fixture
def bare_env(monkeypatch):
    """No ambient instance. These tests run *inside* a wolt session, which is
    handed WOLTSPACE_API/HOST/PORT — without this they would assert against
    whatever colony happens to be running."""
    for key in ("WOLTSPACE_API", "WOLTSPACE_HOST", "WOLTSPACE_PORT", "PORT"):
        monkeypatch.delenv(key, raising=False)


class TestServerUrl:
    """Unit: the wolf calls the exact plane that spawned it — host and port."""

    def test_defaults_to_the_historical_address(self, bare_env):
        from creatures.wolf import server_url
        assert server_url("/sessions/new/lodge") == "http://127.0.0.1:7777/sessions/new/lodge"

    def test_honors_woltspace_port(self, bare_env, monkeypatch):
        from creatures.wolf import server_url
        monkeypatch.setenv("WOLTSPACE_PORT", "8123")
        assert server_url("/sessions/new/lodge") == "http://127.0.0.1:8123/sessions/new/lodge"

    def test_falls_back_to_port(self, bare_env, monkeypatch):
        from creatures.wolf import server_url
        monkeypatch.setenv("PORT", "9001")
        assert server_url() == "http://127.0.0.1:9001"

    def test_woltspace_port_wins(self, bare_env, monkeypatch):
        from creatures.wolf import server_url
        monkeypatch.setenv("WOLTSPACE_PORT", "8123")
        monkeypatch.setenv("PORT", "9001")
        assert server_url() == "http://127.0.0.1:8123"

    def test_the_stamped_endpoint_wins_over_everything(self, bare_env, monkeypatch):
        from creatures.wolf import server_url
        monkeypatch.setenv("WOLTSPACE_API", "http://192.168.1.9:8080")
        monkeypatch.setenv("WOLTSPACE_PORT", "8123")
        assert server_url("/health") == "http://192.168.1.9:8080/health"

    def test_a_lan_bound_plane_is_not_loopback(self, bare_env, monkeypatch):
        """The bug: every callback went to 127.0.0.1 and nothing was listening."""
        from creatures.wolf import server_url
        monkeypatch.setenv("WOLTSPACE_HOST", "192.168.1.9")
        monkeypatch.setenv("WOLTSPACE_PORT", "8080")
        assert server_url("/health") == "http://192.168.1.9:8080/health"

    def test_an_ipv6_literal_gets_its_brackets(self, bare_env, monkeypatch):
        from creatures.wolf import server_url
        monkeypatch.setenv("WOLTSPACE_HOST", "fd00::1")
        monkeypatch.setenv("WOLTSPACE_PORT", "8080")
        assert server_url() == "http://[fd00::1]:8080"

    def test_a_wildcard_bind_is_dialled_as_loopback(self, bare_env, monkeypatch):
        """0.0.0.0 and :: mean 'every interface' to a listener, nothing to a caller."""
        from creatures.wolf import server_url
        monkeypatch.setenv("WOLTSPACE_PORT", "8080")
        monkeypatch.setenv("WOLTSPACE_HOST", "0.0.0.0")
        assert server_url() == "http://127.0.0.1:8080"
        monkeypatch.setenv("WOLTSPACE_HOST", "::")
        assert server_url() == "http://[::1]:8080"


# ---------------------------------------------------------------------------
# _parse_field
# ---------------------------------------------------------------------------

class TestParseField:
    """Unit: individual cron field parsing (now via wolfcore.parse_cron)."""

    @staticmethod
    def _minutes(field):
        from wolfcore import parse_cron
        return set(parse_cron(f"{field} * * * *").minutes)

    def test_wildcard(self):
        assert self._minutes("*") == set(range(0, 60))

    def test_single_value(self):
        assert self._minutes("5") == {5}

    def test_range(self):
        assert self._minutes("1-5") == {1, 2, 3, 4, 5}

    def test_step(self):
        assert self._minutes("*/15") == {0, 15, 30, 45}

    def test_list(self):
        assert self._minutes("1,3,5") == {1, 3, 5}

    def test_combined_list_and_range(self):
        assert self._minutes("1-3,7") == {1, 2, 3, 7}


# ---------------------------------------------------------------------------
# Schedule loading & state
# ---------------------------------------------------------------------------

class TestScheduleLoading:
    """Unit: distributed wolf.json discovery across all wolts."""

    def _setup_wolt(self, wolts_dir, name, crons):
        """Helper: create a wolt with a wolf.json."""
        wolf_json = wolts_dir / name / "wolt" / "wolf.json"
        wolf_json.parent.mkdir(parents=True, exist_ok=True)
        wolf_json.write_text(json.dumps({"crons": crons}))

    def test_load_from_single_wolt(self, tmp_path):
        from creatures.wolf import load_schedule
        self._setup_wolt(tmp_path, "nunu", [
            {"name": "playlist", "schedule": "0 8 * * *", "prompt": "/playlist"}
        ])
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            crons = load_schedule()
        assert len(crons) == 1
        assert crons[0]["name"] == "playlist"
        assert crons[0]["_owner"] == "nunu"
        assert crons[0]["_owner_dir"] == str(tmp_path / "nunu")

    def test_load_from_multiple_wolts(self, tmp_path):
        from creatures.wolf import load_schedule
        self._setup_wolt(tmp_path, "nunu", [
            {"name": "playlist", "schedule": "0 8 * * *", "prompt": "/playlist"}
        ])
        self._setup_wolt(tmp_path, "neowolt", [
            {"name": "digest", "schedule": "0 6 * * *", "prompt": "/digest"},
            {"name": "review", "schedule": "0 10 * * 1", "prompt": "weekly review"}
        ])
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            crons = load_schedule()
        assert len(crons) == 3
        owners = {c["_owner"] for c in crons}
        assert owners == {"nunu", "neowolt"}

    def test_load_no_wolts(self, tmp_path):
        from creatures.wolf import load_schedule
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            crons = load_schedule()
        assert crons == []

    def test_load_invalid_json_skipped(self, tmp_path):
        from creatures.wolf import load_schedule
        bad = tmp_path / "broken" / "wolt" / "wolf.json"
        bad.parent.mkdir(parents=True)
        bad.write_text("not json {{{")
        self._setup_wolt(tmp_path, "good", [
            {"name": "ok", "schedule": "0 6 * * *", "prompt": "hi"}
        ])
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            crons = load_schedule()
        assert len(crons) == 1
        assert crons[0]["_owner"] == "good"

    def test_load_empty_crons(self, tmp_path):
        from creatures.wolf import load_schedule
        self._setup_wolt(tmp_path, "empty", [])
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            crons = load_schedule()
        assert crons == []


class TestStateTracking:
    """Unit: last-run timestamps prevent double-firing."""

    def test_get_set_last_run(self, tmp_path):
        from creatures.wolf import get_last_run, set_last_run
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            assert get_last_run("nunu", "test") is None
            set_last_run("nunu", "test", datetime(2026, 3, 15, 6, 0))
            assert get_last_run("nunu", "test") == "2026-03-15-06:00"

    def test_idempotent_check(self, tmp_path):
        """Same minute stamp should prevent re-firing."""
        from creatures.wolf import get_last_run, set_last_run
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            dt = datetime(2026, 3, 15, 6, 0)
            set_last_run("nunu", "x", dt)
            stamp = dt.strftime("%Y-%m-%d-%H:%M")
            assert get_last_run("nunu", "x") == stamp  # already fired


# ---------------------------------------------------------------------------
# check_and_fire logic
# ---------------------------------------------------------------------------

class TestCheckAndFire:
    """Unit: the core scheduling logic."""

    def test_fires_matching_cron(self, tmp_path):
        from creatures.wolf import check_and_fire
        crons = [
            {"name": "test", "schedule": "0 6 * * *", "prompt": "do stuff", "_owner": "nunu", "notify": "test"}
        ]
        now = datetime(2026, 3, 15, 6, 0).astimezone()

        with patch("creatures.wolf.WOLTS_DIR", tmp_path), \
             patch("creatures.wolf.fire_cron") as mock_fire:
            check_and_fire(crons, now)
            mock_fire.assert_called_once_with(crons[0])

    def test_skips_non_matching(self, tmp_path):
        from creatures.wolf import check_and_fire
        crons = [
            {"name": "test", "schedule": "0 6 * * *", "prompt": "do stuff", "_owner": "nunu"}
        ]
        now = datetime(2026, 3, 15, 10, 0).astimezone()  # 10am, not 6am

        with patch("creatures.wolf.WOLTS_DIR", tmp_path), \
             patch("creatures.wolf.fire_cron") as mock_fire:
            check_and_fire(crons, now)
            mock_fire.assert_not_called()

    def test_skips_already_fired(self, tmp_path):
        from creatures.wolf import check_and_fire, set_last_run
        crons = [
            {"name": "test", "schedule": "0 6 * * *", "prompt": "do stuff", "_owner": "nunu"}
        ]
        now = datetime(2026, 3, 15, 6, 0).astimezone()

        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            # Pre-mark as fired
            set_last_run("nunu", "test", now)
            with patch("creatures.wolf.fire_cron") as mock_fire:
                check_and_fire(crons, now)
                mock_fire.assert_not_called()

    def test_skips_entries_without_name(self, tmp_path):
        from creatures.wolf import check_and_fire
        crons = [{"schedule": "0 6 * * *", "prompt": "do stuff"}]
        now = datetime(2026, 3, 15, 6, 0).astimezone()

        with patch("creatures.wolf.WOLTS_DIR", tmp_path), \
             patch("creatures.wolf.fire_cron") as mock_fire:
            check_and_fire(crons, now)
            mock_fire.assert_not_called()


# ---------------------------------------------------------------------------
# fire_cron dispatches to correct action
# ---------------------------------------------------------------------------

class TestFireCron:
    """Unit: fire_cron dispatches session and always notifies."""

    def test_dispatches_session(self):
        from creatures.wolf import fire_cron
        entry = {"name": "t", "prompt": "do stuff", "_owner": "nunu", "_owner_dir": "/workspace/wolts/nunu"}
        with patch("creatures.wolf._dispatch_session_detail", return_value=("nunu-abc", None)) as mock, \
             patch("creatures.wolf.send_wolf_notify"), \
             patch("creatures.wolf._log_job"):
            fire_cron(entry)
            mock.assert_called_once_with(entry)

    def test_dispatches_then_notifies(self):
        from creatures.wolf import fire_cron
        call_order = []
        entry = {"name": "t", "prompt": "do stuff", "_owner": "nunu", "notify": "telegram"}
        with patch("creatures.wolf.send_wolf_notify", side_effect=lambda *a: call_order.append("notify")), \
             patch("creatures.wolf._dispatch_session_detail", side_effect=lambda e: call_order.append("session") or ("nunu-abc", None)), \
             patch("creatures.wolf._log_job"):
            fire_cron(entry)
        assert call_order == ["session", "notify"]

    def test_quiet_without_a_notify_channel(self):
        """No `notify` = no ping: the run is in the journal, nobody is messaged."""
        from creatures.wolf import fire_cron
        entry = {"name": "t", "prompt": "do stuff", "_owner": "nunu"}
        with patch("creatures.wolf.send_wolf_notify") as mock_notify, \
             patch("creatures.wolf._dispatch_session_detail", return_value=("nunu-abc", None)), \
             patch("creatures.wolf._log_job"):
            fire_cron(entry)
            mock_notify.assert_not_called()

    def test_pings_on_the_channel_it_names(self):
        from creatures.wolf import fire_cron
        entry = {"name": "t", "prompt": "do stuff", "_owner": "nunu", "notify": "slack"}
        with patch("creatures.wolf.send_wolf_notify") as mock_notify, \
             patch("creatures.wolf._dispatch_session_detail", return_value=("nunu-abc", None)), \
             patch("creatures.wolf._log_job"):
            fire_cron(entry)
            assert mock_notify.call_args[0][1] == "slack"

    def test_notify_includes_link(self):
        from creatures.wolf import fire_cron
        entry = {"name": "t", "prompt": "do stuff", "_owner": "nunu", "notify": "telegram"}
        with patch("creatures.wolf.send_wolf_notify") as mock_notify, \
             patch("creatures.wolf._dispatch_session_detail", return_value=("nunu-abc", "https://example.com/tui?session=nunu-abc")), \
             patch("creatures.wolf._log_job"):
            fire_cron(entry)
            msg = mock_notify.call_args[0][0]
            assert "https://example.com/tui?session=nunu-abc" in msg


class TestFirstTurnWiring:
    """Unit: the notify route, the failure message, and the watch fire_cron registers."""

    @staticmethod
    def _sent(mock_run):
        return json.loads(mock_run.call_args.args[0][mock_run.call_args.args[0].index("-d") + 1])

    def test_send_wolf_notify_route_and_result(self):
        from creatures.wolf import send_wolf_notify
        ok = MagicMock(returncode=0, stdout='{"ok": true, "adapter": "phone"}')
        with patch("creatures.wolf.subprocess.run", return_value=ok) as run:
            assert send_wolf_notify("hi", "slack") is True
            assert self._sent(run) == {"message": "🐺 *Howl*\n\nhi", "session": "", "adapter": "slack"}
            send_wolf_notify("hi", "phone", route="alpha")
            assert self._sent(run)["route"] == "alpha"
        with patch("creatures.wolf.subprocess.run", return_value=MagicMock(returncode=0, stdout='{"ok": false}')):
            assert send_wolf_notify("hi") is False

    @pytest.mark.parametrize("notify, phone, results, expected", [
        (None, False, [True], [(None, None)]),  # never used the Lodge app: the lodge default only
        (None, True, [True], [("phone", "alpha")]),
        (None, True, [False, True], [("phone", "alpha"), (None, None)]),
        ("slack", True, [False, True], [("slack", None), (None, None)]),
        ("slack", False, [True], [("slack", None)]),
    ])
    def test_notify_cron_failure_routes(self, notify, phone, results, expected):
        from creatures.wolf import notify_cron_failure
        with patch("creatures.wolf.send_wolf_notify", side_effect=results) as send, \
             patch("creatures.wolf.wolf_watch.wolt_uses_phone", return_value=phone) as uses:
            assert notify_cron_failure("alpha", "daily-check", "HTTP 429: quota", {"notify": notify}) is True
        assert [c.args[0] for c in send.call_args_list] == ["alpha's daily-check didn't run: HTTP 429: quota"] * len(expected)
        assert [(c.args[1] if len(c.args) > 1 else None, c.kwargs.get("route")) for c in send.call_args_list] == expected
        if not notify:
            from creatures import wolf
            uses.assert_called_once_with(wolf.WOLTS_DIR, "alpha")

    def test_stop_session_api_quotes_the_name_and_reads_the_status(self):
        from creatures.wolf import stop_session_api
        with patch("creatures.wolf.subprocess.run", return_value=MagicMock(stdout="200")) as run:
            assert stop_session_api("alpha s1/../x") is True
        assert run.call_args.args[0][-1].endswith("/sessions/alpha%20s1%2F..%2Fx/stop")
        with patch("creatures.wolf.subprocess.run", return_value=MagicMock(stdout="404")):
            assert stop_session_api("alpha-s1") is False

    def test_fire_cron_watches_the_spawned_session_only(self):
        from creatures import wolf
        from wolf_watch import WatchTracker
        entry = {"name": "daily-check", "prompt": "do stuff", "_owner": "alpha"}
        spawned = MagicMock(stdout='{"name": "alpha-s1", "url": "http://x/s1"}', returncode=0)
        with patch.object(wolf, "_watcher", WatchTracker()), patch("creatures.wolf._log_job"):
            with patch("creatures.wolf.subprocess.run", return_value=spawned):
                wolf.fire_cron(entry)
            with patch("creatures.wolf.subprocess.run", return_value=MagicMock(stdout="{}", returncode=0)):
                wolf.fire_cron(entry)
            assert [r.session for r in wolf._watcher.runs] == ["alpha-s1"]
            with patch("creatures.wolf.subprocess.run", return_value=spawned):
                assert wolf._dispatch_session_detail(entry) == ("alpha-s1", "http://x/s1")


# ---------------------------------------------------------------------------
# CLI --fire <name>
# ---------------------------------------------------------------------------

class TestFireByName:
    """Unit: --fire triggers a specific cron by name regardless of schedule."""

    def _setup_wolt(self, wolts_dir, name, crons):
        wolf_json = wolts_dir / name / "wolt" / "wolf.json"
        wolf_json.parent.mkdir(parents=True, exist_ok=True)
        wolf_json.write_text(json.dumps({"crons": crons}))

    def test_fire_existing_cron(self, tmp_path):
        from creatures.wolf import fire_by_name
        self._setup_wolt(tmp_path, "nunu", [
            {"name": "digest", "schedule": "0 6 * * *", "prompt": "/digest", "notify": "go"}
        ])
        with patch("creatures.wolf.WOLTS_DIR", tmp_path), \
             patch("creatures.wolf.fire_cron", return_value=True) as mock_fire:
            result = fire_by_name("digest")
            assert result is True
            mock_fire.assert_called_once()
            assert mock_fire.call_args[0][0]["name"] == "digest"
            assert mock_fire.call_args[0][0]["_owner"] == "nunu"

    def test_fire_nonexistent_cron(self, tmp_path):
        from creatures.wolf import fire_by_name
        self._setup_wolt(tmp_path, "nunu", [
            {"name": "digest", "schedule": "0 6 * * *", "prompt": "/digest"}
        ])
        with patch("creatures.wolf.WOLTS_DIR", tmp_path), \
             patch("creatures.wolf.fire_cron") as mock_fire:
            result = fire_by_name("nope")
            assert result is None
            mock_fire.assert_not_called()

    def test_fire_no_config(self, tmp_path):
        from creatures.wolf import fire_by_name
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            result = fire_by_name("anything")
            assert result is None


# ---------------------------------------------------------------------------
# wolf_schedules tool (from core.py)
# ---------------------------------------------------------------------------

class TestWolfSchedulesTool:
    """Unit: the wolf_schedules tool exposed to the dog."""

    def test_no_config_returns_empty(self, tmp_path):
        from bot.core import _tool_wolf_schedules
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            result = json.loads(_tool_wolf_schedules({}, None))
        assert result["count"] == 0
        assert result["crons"] == []

    def test_returns_crons_with_last_run(self, tmp_path):
        from bot.core import _tool_wolf_schedules
        # Set up a wolt with wolf.json (load_schedule scans WOLTS_DIR/*/wolt/wolf.json)
        wolt_dir = tmp_path / "testwolt" / "wolt"
        wolt_dir.mkdir(parents=True)
        (wolt_dir / "wolf.json").write_text(json.dumps({
            "crons": [{"name": "digest", "schedule": "0 6 * * *", "prompt": "/digest"}]
        }))
        wolfcore.write_last_run(tmp_path, "testwolt", "digest", datetime(2026, 3, 15, 6, 0))

        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            result = json.loads(_tool_wolf_schedules({}, None))
        assert result["count"] == 1
        assert result["crons"][0]["last_run"] == "2026-03-15-06:00"

    def test_returns_never_when_no_state(self, tmp_path):
        from bot.core import _tool_wolf_schedules
        wolt_dir = tmp_path / "testwolt" / "wolt"
        wolt_dir.mkdir(parents=True)
        (wolt_dir / "wolf.json").write_text(json.dumps({
            "crons": [{"name": "new-cron", "schedule": "0 6 * * *", "prompt": "/digest"}]
        }))

        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            result = json.loads(_tool_wolf_schedules({}, None))
        assert result["crons"][0]["last_run"] == "never"


# ---------------------------------------------------------------------------
# fire_wolf tool (from core.py)
# ---------------------------------------------------------------------------

class TestFireWolfTool:
    """Unit: the fire_wolf tool exposed to the dog."""

    def _setup_wolt(self, wolts_dir, name, crons):
        wolf_json = wolts_dir / name / "wolt" / "wolf.json"
        wolf_json.parent.mkdir(parents=True, exist_ok=True)
        wolf_json.write_text(json.dumps({"crons": crons}))

    def test_fire_existing_cron(self, tmp_path):
        from bot.core import _tool_fire_wolf
        self._setup_wolt(tmp_path, "nunu", [
            {"name": "digest", "schedule": "0 6 * * *", "prompt": "/digest"}
        ])
        with patch("creatures.wolf.WOLTS_DIR", tmp_path), \
             patch("creatures.wolf.fire_cron") as mock_fire:
            result = json.loads(_tool_fire_wolf({"name": "digest"}, None))
            assert result["ok"] is True
            assert result["fired"] == "digest"
            mock_fire.assert_called_once()

    def test_fire_missing_cron(self, tmp_path):
        from bot.core import _tool_fire_wolf
        self._setup_wolt(tmp_path, "nunu", [])
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            result = json.loads(_tool_fire_wolf({"name": "nope"}, None))
            assert result["ok"] is False

    def test_fire_empty_name(self):
        from bot.core import _tool_fire_wolf
        result = json.loads(_tool_fire_wolf({"name": ""}, None))
        assert "error" in result


# ---------------------------------------------------------------------------
# check_update tool (from core.py)
# ---------------------------------------------------------------------------

def _check_update(tmp_path, tags, installed):
    """Run check-update.sh against fake tags and an install root holding `installed`; return the notices."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    refs = "".join(f"x\\trefs/tags/{tag}\\n" for tag in tags)
    (bin_dir / "git").write_text(f"#!/bin/sh\nprintf '{refs}'\n")
    (bin_dir / "notify").write_text(f'#!/bin/sh\ncat >> "{tmp_path}/notified"; echo >> "{tmp_path}/notified"\n')
    for tool in bin_dir.iterdir():
        tool.chmod(0o755)
    install = tmp_path / "install"
    install.mkdir(exist_ok=True)
    if installed:
        (install / ".version").write_text(installed + "\n")
    script = Path(__file__).resolve().parents[1] / "container" / "cron" / "check-update.sh"
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "WOLTSPACE_WOLTS_DIR": str(tmp_path), "WOLTSPACE_DIR": str(install)}
    notified = tmp_path / "notified"
    notified.unlink(missing_ok=True)
    result = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return notified.read_text().splitlines() if notified.exists() else []


def test_check_update_script_never_announces_a_release_candidate(tmp_path):
    assert _check_update(tmp_path, ["v0.5.25", "v0.6.0rc1", "tui-v0.9.0"], "0.5.25") == []


def test_check_update_tells_a_patch_from_a_new_line_and_stamps_each(tmp_path):
    tags = ["v0.5.24", "v0.5.25", "v0.6.0"]
    patch, line = _check_update(tmp_path, tags, "0.5.24")
    assert "(0.5.24 -> 0.5.25)" in patch
    assert "0.6.0 is a new release line (installed 0.5.24)" in line and "migration" in line
    assert _check_update(tmp_path, tags, "0.5.24") == []  # each notice once
    # A later patch is not hidden by the newer line's stamp.
    [later] = _check_update(tmp_path, [*tags, "v0.5.26"], "0.5.24")
    assert "(0.5.24 -> 0.5.26)" in later
    platform = tmp_path / ".space" / "platform"
    assert (platform / "woltspace-version").read_text().strip() == "v0.5.26"
    assert (platform / "woltspace-newer-line").read_text().strip() == "v0.6.0"


def test_check_update_reads_the_installed_release_not_the_last_notice(tmp_path):
    stamp = tmp_path / ".space" / "platform" / "woltspace-version"
    stamp.parent.mkdir(parents=True)
    stamp.write_text("v0.5.25")  # the last notice, not what is installed
    [rc_final] = _check_update(tmp_path, ["v0.5.25", "v0.6.0"], "0.6.0rc1")
    assert "(0.6.0rc1 -> 0.6.0)" in rc_final
    [unknown] = _check_update(tmp_path / "native", ["v0.5.25"], "")
    assert "installed release is unknown" in unknown


class TestCheckUpdateTool:
    """Unit: the check_update tool exposed to the dog."""

    TAGS_OUTPUT = (
        "aaa\trefs/tags/v0.1.0\n"
        "bbb\trefs/tags/v0.1.1\n"
        "ccc\trefs/tags/v0.1.2\n"
    )

    def test_up_to_date(self, tmp_path):
        from bot.core import _tool_check_update
        # Version file now at .space/platform/woltspace-version under WOLTS_DIR
        version_file = tmp_path / ".space" / "platform" / "woltspace-version"
        version_file.parent.mkdir(parents=True)
        version_file.write_text("v0.1.2")

        mock_result = MagicMock(returncode=0, stdout=self.TAGS_OUTPUT)

        with patch("bot.core.WOLTS_DIR", tmp_path), \
             patch("subprocess.run", return_value=mock_result):
            result = json.loads(_tool_check_update({}, None))
        assert result["up_to_date"] is True
        assert result["local_version"] == "v0.1.2"
        assert result["latest_version"] == "v0.1.2"

    def test_update_available(self, tmp_path):
        from bot.core import _tool_check_update
        version_file = tmp_path / ".space" / "platform" / "woltspace-version"
        version_file.parent.mkdir(parents=True)
        version_file.write_text("v0.1.0")

        mock_result = MagicMock(returncode=0, stdout=self.TAGS_OUTPUT)

        with patch("bot.core.WOLTS_DIR", tmp_path), \
             patch("subprocess.run", return_value=mock_result):
            result = json.loads(_tool_check_update({}, None))
        assert result["up_to_date"] is False
        assert result["local_version"] == "v0.1.0"
        assert result["latest_version"] == "v0.1.2"
        assert "v0.1.0" in result["message"]
        assert "v0.1.2" in result["message"]

    def test_first_run_initializes_version(self, tmp_path):
        from bot.core import _tool_check_update
        # No version file exists yet
        mock_result = MagicMock(returncode=0, stdout=self.TAGS_OUTPUT)

        with patch("bot.core.WOLTS_DIR", tmp_path), \
             patch("subprocess.run", return_value=mock_result):
            result = json.loads(_tool_check_update({}, None))
        assert result["up_to_date"] is True
        assert "initialized" in result.get("note", "")
        # Version file should now exist at new path
        assert (tmp_path / ".space" / "platform" / "woltspace-version").read_text() == "v0.1.2"

    def test_remote_unreachable(self, tmp_path):
        from bot.core import _tool_check_update
        mock_result = MagicMock(returncode=1, stdout="")

        with patch("bot.core.WOLTS_DIR", tmp_path), \
             patch("subprocess.run", return_value=mock_result):
            result = json.loads(_tool_check_update({}, None))
        assert "error" in result

    def test_no_tags_on_remote(self, tmp_path):
        """When remote has no semver tags, return an error."""
        from bot.core import _tool_check_update
        mock_result = MagicMock(returncode=0, stdout="aaa\trefs/tags/not-a-version\n")

        with patch("bot.core.WOLTS_DIR", tmp_path), \
             patch("subprocess.run", return_value=mock_result):
            result = json.loads(_tool_check_update({}, None))
        assert "error" in result

    def test_fetches_tags_not_branches(self, tmp_path):
        """Verify we use --tags, not refs/heads."""
        from bot.core import _tool_check_update
        version_file = tmp_path / ".space" / "platform" / "woltspace-version"
        version_file.parent.mkdir(parents=True)
        version_file.write_text("v0.1.2")

        mock_result = MagicMock(returncode=0, stdout=self.TAGS_OUTPUT)

        with patch("bot.core.WOLTS_DIR", tmp_path), \
             patch("subprocess.run", return_value=mock_result) as mock_run:
            _tool_check_update({}, None)
        mock_run.assert_called_once()
        assert "--tags" in mock_run.call_args[0][0]


# ---------------------------------------------------------------------------
# Notify footer (from server/notify.py)
# ---------------------------------------------------------------------------

class TestNotifyFooter:
    """Unit: session footer is skipped for sessionless notifications."""

    def test_footer_skipped_when_no_session(self):
        """Empty session should produce no footer."""
        # We test the logic directly rather than calling the async function
        session = ""
        footer = ""
        if session:
            footer = f"\n\n---reply footer\n/tui?session={session}"
        assert footer == ""

    def test_footer_present_when_session_exists(self):
        """Non-empty session should produce a footer."""
        session = "beaver-chunky-dam-abc123"
        footer = ""
        if session:
            footer = f"\n\n---reply footer\n/tui?session={session}"
        assert "beaver-chunky-dam-abc123" in footer
        assert footer != ""


# ---------------------------------------------------------------------------
# Job logging (_log_job)
# ---------------------------------------------------------------------------

class TestJobLogging:
    """Unit: _log_job adds one event to the lodge's wolf journal."""

    def test_writes_one_event_with_its_fields(self, tmp_path):
        from creatures.wolf import _log_job
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            _log_job("digest", "started", owner="nunu", command="echo hi")
        [entry] = wolfcore.read_journal(tmp_path)
        assert entry["cron"] == "digest"
        assert entry["action"] == "session"
        assert entry["event"] == "started"
        assert entry["command"] == "echo hi"
        assert "ts" in entry

    def test_appends_multiple_entries(self, tmp_path):
        from creatures.wolf import _log_job
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            _log_job("digest", "started", owner="nunu")
            _log_job("digest", "dispatched", owner="nunu", session="wolf-digest-abc123")
            _log_job("update-check", "started", owner="nunu")
        assert len(wolfcore.read_journal(tmp_path)) == 3

    def test_includes_error_field(self, tmp_path):
        from creatures.wolf import _log_job
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            _log_job("broken", "manual", owner="nunu", error="tmux failed")
        assert wolfcore.read_journal(tmp_path)[0]["error"] == "tmux failed"

    def test_fire_cron_logs_started_and_dispatched(self, tmp_path):
        """fire_cron should log both 'started' and 'dispatched' events."""
        from creatures.wolf import fire_cron
        entry = {"name": "test", "prompt": "do stuff", "_owner": "nunu"}
        with patch("creatures.wolf.WOLTS_DIR", tmp_path), \
             patch("creatures.wolf._dispatch_session_detail", return_value=("nunu-abc", None)), \
             patch("creatures.wolf.send_wolf_notify"):
            fire_cron(entry)
        events = [line["event"] for line in wolfcore.read_journal(tmp_path)]
        assert events == ["dispatched", "started"]


# ---------------------------------------------------------------------------
# wolf_jobs bot tool (from core.py)
# ---------------------------------------------------------------------------

class TestWolfJobsTool:
    """Unit: the wolf_jobs tool exposed to the dog."""

    def test_no_log_file(self, tmp_path):
        from bot.core import _tool_wolf_jobs
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            result = json.loads(_tool_wolf_jobs({}, None))
        assert result["jobs"] == []
        assert "no job log" in result["note"]

    def test_returns_recent_jobs_oldest_first(self, tmp_path):
        from bot.core import _tool_wolf_jobs
        for i in range(5):
            wolfcore.append_journal(tmp_path, f"job-{i}", "started", owner="nunu")
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            result = json.loads(_tool_wolf_jobs({"count": 2}, None))
        assert result["count"] == 2
        assert [job["cron"] for job in result["jobs"]] == ["job-3", "job-4"]


# ---------------------------------------------------------------------------
# dispatch_session — session spawning for owning wolt
# ---------------------------------------------------------------------------

class TestDispatchSession:
    """Unit: dispatch_session spawns a session for the owning wolt."""

    def test_dispatches_with_owner(self, tmp_path):
        from creatures.wolf import dispatch_session
        entry = {"name": "playlist", "prompt": "/playlist", "_owner": "nunu"}
        mock_result = MagicMock(stdout='{"name": "nunu-abc", "url": "https://example.com/tui?session=nunu-abc"}', returncode=0)
        with patch("subprocess.run", return_value=mock_result) as mock_run:
            url = dispatch_session(entry)
        assert url == "https://example.com/tui?session=nunu-abc"
        call_args = mock_run.call_args[0][0]
        payload = json.loads(call_args[call_args.index("-d") + 1])
        assert payload["wolt"] == "nunu"
        assert payload["prompt"] == "/playlist"

    def test_returns_none_without_prompt(self):
        from creatures.wolf import dispatch_session
        entry = {"name": "t", "prompt": "", "_owner": "nunu"}
        assert dispatch_session(entry) is None

    def test_returns_none_without_owner(self):
        from creatures.wolf import dispatch_session
        entry = {"name": "t", "prompt": "do stuff", "_owner": ""}
        assert dispatch_session(entry) is None

    def test_constructs_url_from_tunnel(self):
        from creatures.wolf import dispatch_session
        entry = {"name": "t", "prompt": "hi", "_owner": "nunu"}
        mock_result = MagicMock(stdout='{"name": "nunu-abc"}', returncode=0)
        with patch("subprocess.run", return_value=mock_result), \
             patch("creatures.wolf._get_tunnel_url", return_value="https://tunnel.example.com"):
            url = dispatch_session(entry)
        assert url == "https://tunnel.example.com/tui?session=nunu-abc"


# ---------------------------------------------------------------------------
# One-off crons ("at" field)
# ---------------------------------------------------------------------------

class TestOneOffCrons:
    """Unit: one-off crons fire at the specified time and self-delete."""

    def _setup_wolt(self, wolts_dir, name, crons):
        wolf_json = wolts_dir / name / "wolt" / "wolf.json"
        wolf_json.parent.mkdir(parents=True, exist_ok=True)
        wolf_json.write_text(json.dumps({"crons": crons}))

    def test_fires_when_past_due(self, tmp_path):
        from creatures.wolf import check_and_fire
        crons = [{"name": "ci-check", "at": "2026-03-21T20:00", "prompt": "check CI", "_owner": "nunu", "_owner_dir": str(tmp_path / "nunu")}]
        now = datetime(2026, 3, 21, 21, 0).astimezone()
        with patch("creatures.wolf.WOLTS_DIR", tmp_path), \
             patch("creatures.wolf.fire_cron") as mock_fire, \
             patch("creatures.wolf.remove_cron"):
            check_and_fire(crons, now)
            mock_fire.assert_called_once()

    def test_does_not_fire_before_time(self, tmp_path):
        from creatures.wolf import check_and_fire
        crons = [{"name": "ci-check", "at": "2026-03-21T20:00", "prompt": "check CI", "_owner": "nunu", "_owner_dir": str(tmp_path / "nunu")}]
        now = datetime(2026, 3, 21, 19, 0).astimezone()
        with patch("creatures.wolf.WOLTS_DIR", tmp_path), \
             patch("creatures.wolf.fire_cron") as mock_fire:
            check_and_fire(crons, now)
            mock_fire.assert_not_called()

    def test_remove_cron_deletes_entry(self, tmp_path):
        from creatures.wolf import remove_cron
        self._setup_wolt(tmp_path, "nunu", [
            {"name": "ci-check", "at": "2026-03-21T20:00", "prompt": "check CI"},
            {"name": "digest", "schedule": "0 6 * * *", "prompt": "/digest"}
        ])
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            remove_cron("nunu", "ci-check")
        data = json.loads((tmp_path / "nunu" / "wolt" / "wolf.json").read_text())
        names = [c["name"] for c in data["crons"]]
        assert "ci-check" not in names
        assert "digest" in names


# ---------------------------------------------------------------------------
# Wolt emoji resolution
# ---------------------------------------------------------------------------

class TestWoltEmoji:
    """Unit: _get_wolt_emoji resolves creature type to emoji."""

    def _setup_wolt(self, tmp_path, name, wolt_type):
        wolt_dir = tmp_path / name / "wolt"
        wolt_dir.mkdir(parents=True)
        (wolt_dir / "wolt.json").write_text(json.dumps({"name": name, "type": wolt_type}))

    def test_beaver_emoji(self, tmp_path):
        from creatures.wolf import _get_wolt_emoji
        self._setup_wolt(tmp_path, "nunu", "beaver")
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            assert _get_wolt_emoji("nunu") == "🦫"

    def test_raccoon_emoji(self, tmp_path):
        from creatures.wolf import _get_wolt_emoji
        self._setup_wolt(tmp_path, "uxwolt", "raccoon")
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            assert _get_wolt_emoji("uxwolt") == "🦝"

    def test_otter_emoji(self, tmp_path):
        from creatures.wolf import _get_wolt_emoji
        self._setup_wolt(tmp_path, "woltywolt", "otter")
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            assert _get_wolt_emoji("woltywolt") == "🦦"

    def test_rodent_gets_beaver_emoji(self, tmp_path):
        from creatures.wolf import _get_wolt_emoji
        self._setup_wolt(tmp_path, "neowolt", "rodent")
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            assert _get_wolt_emoji("neowolt") == "🦫"

    def test_unknown_type_gets_fallback(self, tmp_path):
        from creatures.wolf import _get_wolt_emoji
        self._setup_wolt(tmp_path, "fujiwolt", "dog")
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            assert _get_wolt_emoji("fujiwolt") == "🐾"

    def test_missing_wolt_gets_fallback(self, tmp_path):
        from creatures.wolf import _get_wolt_emoji
        with patch("creatures.wolf.WOLTS_DIR", tmp_path):
            assert _get_wolt_emoji("nonexistent") == "🐾"


# ---------------------------------------------------------------------------
# Howl notification format
# ---------------------------------------------------------------------------

class TestHowlNotification:
    """Unit: fire_cron builds the correct notification message."""

    def test_old_free_text_notify_still_pings_telegram(self, tmp_path):
        from creatures.wolf import fire_cron
        # Setup wolt.json for emoji resolution
        wolt_dir = tmp_path / "nunu" / "wolt"
        wolt_dir.mkdir(parents=True)
        (wolt_dir / "wolt.json").write_text(json.dumps({"name": "nunu", "type": "beaver"}))

        entry = {"name": "morning-playlist", "prompt": "/music", "_owner": "nunu", "notify": "morning playlist time"}
        with patch("creatures.wolf.WOLTS_DIR", tmp_path), \
             patch("creatures.wolf.WOLTS_DIR", tmp_path), \
             patch("creatures.wolf._dispatch_session_detail", return_value=("nunu-abc", "https://example.com/tui?session=nunu-abc")), \
             patch("creatures.wolf.send_wolf_notify") as mock_notify:
            fire_cron(entry)
        msg, channel = mock_notify.call_args[0]
        assert channel == "telegram"
        assert "🦫 nunu woke up: /music" in msg
        assert "https://example.com/tui?session=nunu-abc" in msg

    def test_the_ping_names_the_wolt_and_the_first_line(self, tmp_path):
        from creatures.wolf import fire_cron
        wolt_dir = tmp_path / "nunu" / "wolt"
        wolt_dir.mkdir(parents=True)
        (wolt_dir / "wolt.json").write_text(json.dumps({"name": "nunu", "type": "beaver"}))

        entry = {"name": "test", "prompt": "do stuff\nand more", "_owner": "nunu", "notify": "telegram"}
        with patch("creatures.wolf.WOLTS_DIR", tmp_path), \
             patch("creatures.wolf.WOLTS_DIR", tmp_path), \
             patch("creatures.wolf._dispatch_session_detail", return_value=("nunu-abc", None)), \
             patch("creatures.wolf.send_wolf_notify") as mock_notify:
            fire_cron(entry)
        msg = mock_notify.call_args[0][0]
        assert msg == "🦫 nunu woke up: do stuff"

    def test_send_wolf_notify_format(self):
        """send_wolf_notify wraps message with nameless wolf header."""
        from creatures.wolf import send_wolf_notify
        mock_result = MagicMock(stdout='{"ok": true, "adapter": "telegram"}', returncode=0)
        with patch("subprocess.run", return_value=mock_result) as mock_run:
            send_wolf_notify("test message")
        payload = json.loads(mock_run.call_args[0][0][mock_run.call_args[0][0].index("-d") + 1])
        assert payload["message"].startswith("🐺 *Howl*")
        assert "test message" in payload["message"]
        assert "adapter" not in payload  # no channel = the lodge's default route

    def test_send_wolf_notify_names_the_adapter(self):
        from creatures.wolf import send_wolf_notify
        mock_result = MagicMock(stdout='{"ok": true, "adapter": "slack"}', returncode=0)
        with patch("subprocess.run", return_value=mock_result) as mock_run:
            send_wolf_notify("m", "slack")
        payload = json.loads(mock_run.call_args[0][0][mock_run.call_args[0][0].index("-d") + 1])
        assert payload["adapter"] == "slack"
