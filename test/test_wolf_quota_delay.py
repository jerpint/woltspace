"""Exercise the scheduled wake, with provider payloads and an isolated Codex RPC peer."""

import json
import os
import shlex
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(ROOT / "container")]

import harnesses
import sessions
import wolf_quota
import wolf_wake
import wolfcore
from creatures import wolf
from server import app as lodge


class Schedule:
    def __init__(self, root, home, monkeypatch):
        from starlette.testclient import TestClient

        self.root, self.home, self.monkeypatch = root, home, monkeypatch
        self.time = datetime.now().astimezone().replace(second=0, microsecond=0)
        self.model = self.harness = None
        self.launched = []
        self.client = TestClient(lodge.app, base_url="http://localhost:7777")
        monkeypatch.setattr(wolf, "WOLTS_DIR", root)
        monkeypatch.setattr(lodge, "WOLTS_DIR", root)
        monkeypatch.setattr(sessions, "WOLTS_DIR", root)
        monkeypatch.setattr(lodge, "start_session", self.launch)
        monkeypatch.setattr(wolfcore, "now_local", lambda: self.time)

    def launch(self, **request):
        self.launched.append(request)
        return {"name": request.get("name", "alpha-manual"), "url": None}

    def configure(self, harness, minutes=720, recurring=False, *, model=""):
        self.harness = harness
        config = {"type": "beaver", "harness": harness}
        if model:
            config["model"] = model
        (self.root / "alpha/wolt/wolt.json").write_text(json.dumps(config))
        self.model = sessions.resolve_session_engine("alpha").model
        self.schedule = {"schedule": "* * * * *"} if recurring else {
            "at": (self.time + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M"),
        }
        added = self.client.post("/wolf/crons", json={
            "wolt": "alpha", "name": "digest", "prompt": "Write the digest", "quota_delay_minutes": minutes,
            **self.schedule,
        })
        assert added.status_code == 201, added.text
        self.time += timedelta(minutes=1)

    def collect(self, good=False, reset_minutes=15):
        reset = self.time + timedelta(minutes=reset_minutes)
        if self.harness == "claude":
            payload = {"model": {"id": "claude-sonnet-4-6"}, "rate_limits": {
                "five_hour": {"used_percentage": 5 if good else 100, "resets_at": reset.timestamp()},
                "seven_day": {"used_percentage": 20, "resets_at": reset.timestamp()},
            }}
        else:
            payload = {"model": {"id": self.model}, "agent_state": "idle", "quota": {
                "gemini-weekly": {"remaining_fraction": 0.6 if good else 0, "reset_time": reset.isoformat()},
                "claude-gpt-weekly": {"remaining_fraction": 0, "reset_time": (reset + timedelta(hours=5)).isoformat()},
            }}
        wolf_quota.sample_statusline(self.root, "alpha", self.harness, self.model, payload, self.time.timestamp())
        return reset

    def queue(self, catching_up=False):
        wolf.check_and_fire(wolf.load_schedule(), self.time, catching_up=catching_up)
        return wolf_wake.pending_for(self.root, "alpha", "digest")

    def wake(self, reserved=None):
        pending = wolf_wake.pending_for(self.root, "alpha", "digest")
        response = self.client.post("/wolf/crons/alpha/digest/wake",
                                    json={"session": reserved or pending["session"]})
        assert response.status_code == 200, response.text
        return response.json()

    def cron(self):
        return self.client.get("/wolf/crons").json()["crons"][0]


@pytest.fixture
def schedule(tmp_path, monkeypatch):
    root, home = tmp_path / "wolts", tmp_path / "home"
    home.mkdir()
    (root / "alpha/wolt").mkdir(parents=True)
    (root / "alpha/wolt/wolt.json").write_text('{"type":"beaver"}')
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "host")
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(root))
    monkeypatch.setenv("CODEX_HOME", str(home / ".codex"))
    return Schedule(root, home, monkeypatch)


@pytest.mark.parametrize("harness", ["claude", "antigravity"])
def test_passive_quota_defers_then_releases_once_after_reset(schedule, harness):
    schedule.configure(harness)
    reset = schedule.collect()
    reserved = schedule.queue()["session"]
    assert schedule.wake("wrong-reservation")["state"] == "inactive"
    assert schedule.wake()["state"] == "deferred"
    assert schedule.cron()["quota_wait"]["harness"] == harness
    assert schedule.cron()["last_run"] is None
    assert schedule.launched == []
    assert schedule.queue(catching_up=True)["session"] == reserved

    schedule.time = reset
    assert schedule.wake()["state"] == "deferred"  # still inside the reset grace period
    schedule.time += timedelta(seconds=6)
    assert schedule.wake()["state"] == "dispatched"
    assert schedule.wake()["state"] == "inactive"
    assert schedule.client.get("/wolf/crons").json()["crons"] == []
    assert len(schedule.launched) == 1
    assert schedule.launched[0]["name"] == reserved
    assert schedule.launched[0]["engine"].harness == harness


@pytest.mark.parametrize("harness", ["claude", "antigravity"])
def test_fresh_passive_sample_can_release_earlier(schedule, harness):
    schedule.configure(harness)
    schedule.collect()
    schedule.queue()
    assert schedule.wake()["state"] == "deferred"
    schedule.time += timedelta(minutes=5)
    schedule.collect(good=True)
    assert schedule.wake()["state"] == "dispatched"


@pytest.mark.parametrize("harness", ["claude", "antigravity"])
def test_healthy_passive_samples_stay_fresh_without_writing_every_tick(schedule, harness):
    schedule.configure(harness)
    first = schedule.time
    schedule.collect(good=True)

    def observe(minutes):
        query_time = (first + timedelta(minutes=minutes)).timestamp()
        return wolf_quota.observe(schedule.root, "alpha", harness, schedule.model, query_time)

    schedule.time = first + timedelta(minutes=10)
    schedule.collect(good=True)
    assert observe(35) is None  # a frequent repeat does not refresh the stored timestamp

    schedule.time = first + timedelta(minutes=25)
    schedule.collect(good=True)
    assert observe(35) == 0
    assert observe(56) is None


def test_repeated_recurring_slots_coalesce_and_expire(schedule):
    schedule.configure("claude", minutes=6, recurring=True)
    schedule.collect()
    original = schedule.queue()
    assert schedule.wake()["state"] == "deferred"
    schedule.time += timedelta(minutes=1)
    coalesced = schedule.queue(catching_up=True)
    assert coalesced["slot"] > original["slot"]
    assert coalesced["deadline"] == original["deadline"]
    assert coalesced["session"] == original["session"]
    schedule.time += timedelta(minutes=5)
    assert schedule.wake()["state"] == "quota-expired"
    schedule.time -= timedelta(minutes=5)
    schedule.queue()
    assert schedule.wake()["state"] == "inactive"
    assert schedule.launched == []
    assert schedule.cron()["last_run"] is None
    assert [event["event"] for event in wolfcore.read_journal(schedule.root)] == ["quota-expired", "deferred"]


def test_new_slot_at_expiry_gets_its_own_deadline(schedule):
    schedule.configure("claude", minutes=5, recurring=True)
    schedule.collect()
    first = schedule.queue()
    assert schedule.wake()["state"] == "deferred"
    schedule.time += timedelta(minutes=5)
    second = schedule.queue()
    assert first["session"] != second["session"]
    assert second["deadline"] == first["deadline"] + 300
    assert schedule.wake()["state"] == "deferred"


def test_two_due_requests_claim_the_same_wake_once(schedule):
    schedule.configure("claude")
    reserved = schedule.queue()["session"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        states = list(pool.map(lambda _: schedule.wake(reserved)["state"], range(2)))
    assert sorted(states) == ["dispatched", "inactive"]
    assert len(schedule.launched) == 1


def test_manual_run_still_launches_and_changing_the_cron_cancels_pending(schedule):
    schedule.configure("claude")
    schedule.collect()
    schedule.queue()
    assert schedule.wake()["state"] == "deferred"
    assert schedule.client.post("/wolf/crons/alpha/digest/fire").status_code == 200
    assert len(schedule.launched) == 1
    assert schedule.client.put("/wolf/crons/alpha/digest",
                               json={"prompt": "A newer request"}).status_code == 200
    schedule.time += timedelta(minutes=5)
    assert wolf_wake.pending_for(schedule.root, "alpha", "digest") is None
    assert {event["event"] for event in wolfcore.read_journal(schedule.root)} >= {"quota-cancelled", "manual"}
    assert len(schedule.launched) == 1


def test_new_engine_does_not_inherit_old_quota(schedule):
    schedule.configure("claude")
    schedule.collect()
    schedule.queue()
    assert schedule.wake()["state"] == "deferred"
    (schedule.root / "alpha/wolt/wolt.json").write_text('{"type":"beaver","harness":"antigravity"}')
    schedule.time += timedelta(minutes=5)
    assert schedule.wake()["state"] == "dispatched"
    assert schedule.launched[0]["engine"].harness == "antigravity"


def test_uncertain_attempt_is_reconciled_after_restart(schedule, monkeypatch):
    schedule.configure("claude", recurring=True)
    reserved = schedule.queue()["session"]
    registry = sessions.SessionRegistry(schedule.root)

    def interrupted(**request):
        registry.create(request["name"], wolt="alpha", harness="claude", dir=str(schedule.root / "alpha"))
        registry.update(request["name"], wolt="alpha", runtime={"runtime": "tmux", "session": request["name"]})
        raise KeyboardInterrupt("simulate process stopping after runtime publication")

    monkeypatch.setattr(lodge, "start_session", interrupted)
    with pytest.raises(KeyboardInterrupt):
        wolf_wake.wake(
            schedule.root, "alpha", "digest", reserved, schedule.time,
            resolve=sessions.resolve_session_engine, start=interrupted, lookup=lambda *_: None,
            link_for=lambda _: None,
        )
    monkeypatch.setattr(lodge, "start_session", schedule.launch)
    assert schedule.wake()["state"] == "dispatched"
    assert schedule.wake()["state"] == "inactive"
    assert len(registry.stored("alpha")) == 1
    assert schedule.launched == []


def _fake_codex(schedule):
    bin_dir = schedule.home / "bin"
    bin_dir.mkdir()
    (schedule.home / ".codex").mkdir()
    fake = bin_dir / "codex"
    fake.write_text(f"#!{sys.executable}\n" + """import json, os, sys
from pathlib import Path

assert sys.argv[1:] == ["app-server", "--listen", "stdio://"]
home = Path(os.environ["HOME"])
with (home / "methods").open("a") as trace:
    for line in sys.stdin:
        message = json.loads(line)
        method = message["method"]
        print(method, file=trace, flush=True)
        if method == "initialized":
            continue
        if method == "initialize":
            result = {}
        elif method == "account/read":
            result = {"account": {"type": "chatgpt"}}
        elif method == "account/rateLimits/read":
            result = json.loads((home / "quota.json").read_text())
        else:
            raise AssertionError(method)
        print(json.dumps({"id": message["id"], "result": result}), flush=True)
""")
    fake.chmod(0o755)
    schedule.monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")


def _codex_payload(schedule, *, allowed, short, long):
    main = {
        "limitId": "codex", "rateLimitReachedType": None if allowed else "rate_limit_reached",
        "primary": {"usedPercent": 4 if allowed else 100, "resetsAt": short.timestamp()},
        "secondary": {"usedPercent": 8 if allowed else 100, "resetsAt": long.timestamp()},
    }
    (schedule.home / "quota.json").write_text(json.dumps({
        "ordinaryUsageAllowed": allowed, "rateLimitsByLimitId": {"codex": main},
    }))


def test_codex_waits_for_all_windows_and_rechecks_over_real_stdio(schedule):
    schedule.configure("codex")
    _fake_codex(schedule)
    short = schedule.time + timedelta(minutes=15)
    long = schedule.time + timedelta(minutes=60)
    _codex_payload(schedule, allowed=False, short=short, long=long)
    schedule.queue()
    assert schedule.wake()["state"] == "deferred"
    assert wolf_wake.pending_for(schedule.root, "alpha", "digest")["blocked_until"] == long.timestamp()
    schedule.time = short + timedelta(seconds=6)
    assert schedule.wake()["state"] == "deferred"
    schedule.time = long + timedelta(seconds=6)
    assert schedule.wake()["state"] == "deferred"  # stale exhausted sample cannot confirm recovery
    schedule.time += timedelta(minutes=5)
    _codex_payload(schedule, allowed=True, short=short, long=long)
    assert schedule.wake()["state"] == "dispatched"
    methods = (schedule.home / "methods").read_text().splitlines()
    assert methods == ["initialize", "initialized", "account/rateLimits/read", "account/read"] * 4


@pytest.mark.parametrize(("model", "outcome"), [
    ("gpt-next-codex", "deferred"),
    ("gpt-5.3-codex-spark", "dispatched"),
])
def test_codex_discovered_model_uses_shared_quota_only_when_applicable(schedule, model, outcome):
    harnesses._write_model_cache("codex", [{"id": model, "label": model}])
    schedule.configure("codex", model=model)
    assert schedule.model == model
    _fake_codex(schedule)
    reset = schedule.time + timedelta(minutes=15)
    _codex_payload(schedule, allowed=False, short=reset, long=reset)
    schedule.queue()
    assert schedule.wake()["state"] == outcome


def test_custom_codex_provider_does_not_probe_or_gate(schedule):
    schedule.configure("codex")
    _fake_codex(schedule)
    (schedule.home / ".codex/config.toml").write_text('model_provider = "custom"')
    schedule.queue()
    assert schedule.wake()["state"] == "dispatched"
    assert not (schedule.home / "methods").exists()


def test_codex_null_permission_does_not_confirm_recovery(schedule):
    schedule.configure("codex")
    _fake_codex(schedule)
    reset = schedule.time + timedelta(minutes=15)
    _codex_payload(schedule, allowed=False, short=reset, long=reset)
    schedule.queue()
    assert schedule.wake()["state"] == "deferred"
    schedule.time = reset + timedelta(seconds=6)
    _codex_payload(schedule, allowed=None, short=reset, long=reset)
    path = schedule.home / "quota.json"
    payload = json.loads(path.read_text())
    payload["rateLimitsByLimitId"]["codex"].update(
        primary={"usedPercent": 5, "resetsAt": reset.timestamp()},
        secondary=None, rateLimitReachedType=None,
    )
    path.write_text(json.dumps(payload))
    assert schedule.wake()["state"] == "deferred"
    assert schedule.launched == []


@pytest.mark.parametrize("harness", ["claude", "antigravity"])
def test_launched_statusline_command_feeds_the_scheduler(schedule, harness, monkeypatch):
    schedule.configure(harness)
    monkeypatch.setattr(sessions, "ensure_claude_dir_trusted", lambda *_: None)
    monkeypatch.setattr("lodge_skills.sync_lodge_skills", lambda *_: None)
    reg = sessions.SessionRegistry(schedule.root)
    name = "alpha-test"
    cwd = schedule.root / "alpha"
    reg.create(name, wolt="alpha", harness=harness, model=schedule.model, dir=str(cwd))
    actual = shlex.split(sessions.prepare_session_command(name, "spawn"))
    settings = json.loads(actual[actual.index("--settings") + 1])
    callback = shlex.split(settings["statusLine"]["command"])
    reset = (datetime.now().astimezone() + timedelta(hours=1)).replace(microsecond=0)
    payload = {"cwd": str(cwd), "model": {"id": schedule.model}, "rate_limits": {
        "five_hour": {"used_percentage": 100, "resets_at": reset.timestamp()},
    }, "quota": {"gemini-5h": {"remaining_amount": 0, "reset_time": reset.isoformat()}}}
    subprocess.run(callback, input=json.dumps(payload), cwd=cwd, check=True, text=True, timeout=10)
    schedule.time = max(schedule.time, datetime.now().astimezone())
    schedule.queue()
    assert schedule.wake()["state"] == "deferred"
    assert wolf_wake.pending_for(schedule.root, "alpha", "digest")["blocked_until"] == reset.timestamp()


def test_existing_claude_statusline_is_preserved(schedule):
    config = schedule.home / ".claude"
    config.mkdir()
    (config / "settings.json").write_text('{"statusLine":{"type":"command","command":"mine"}}')
    assert wolf_quota.claude_statusline(schedule.root, "alpha", schedule.root / "alpha", "alpha-test") is None


def test_an_agy_relative_countdown_alone_never_extends_a_block(schedule):
    schedule.configure("antigravity")
    assert wolf_quota.statusline_quota("antigravity", schedule.model, {
        "model": {"id": schedule.model},
        "quota": {"gemini-weekly": {"remaining_amount": 0, "reset_in_seconds": 300}},
    }, schedule.time.timestamp()) is None


@pytest.mark.parametrize("value", [True, -1, 10081, "30"])
def test_quota_delay_settings_are_strict(schedule, value):
    result = schedule.client.post("/wolf/crons", json={
        "wolt": "alpha", "schedule": "* * * * *", "prompt": "test", "quota_delay_minutes": value,
    })
    assert result.status_code == 400
    assert result.json()["field"] == "quota_delay_minutes"
