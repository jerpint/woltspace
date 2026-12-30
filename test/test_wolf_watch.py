"""First-turn provider error watch for wolf cron sessions (container/lib/wolf_watch.py)."""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "container"))

import lodge_db
import wolf_watch
from wolf_watch import (
    DispatchError,
    WatchTracker,
    detect_provider_error,
    inspect_pane,
    inspect_run,
    wolt_uses_phone,
)

AGY_LINE = (
    "E1214 07:42:54.595251 899 errorreport.go:287] agent executor error: generating and executing: "
    "transport error (ResourceExhausted, HTTP 429): Individual quota reached. Please upgrade your "
    "subscription to increase your limits. Resets in 36h55m14s.: RESOURCE_EXHAUSTED (code 429): "
    "Individual quota reached. Please upgrade your subscription to increase your limits. Resets in 36h55m14s."
)
# The lodge route the wolf posts a notification to. Only the loopback stand-in
# lodge of the end-to-end test answers it here: nothing reaches a chat app.
NOTIFY_PATH = "/notify"
CONV = "0f1e2d3c-4b5a-4968-8776-655443322110"


# ── classifier ──────────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    AGY_LINE,
    'API Error: 529 {"type":"error","error":{"type":"overloaded_error","message":"Overloaded"}}',
    "You've hit your 5-hour limit · resets 5pm",
    "stream error: unexpected status 503 Service Unavailable",
    "HTTP/1.1 502 Bad Gateway",
    "\x1b[31mError: 500 Internal Server Error\x1b[0m",
    "429 Too Many Requests",
    "upstream_error: provider returned an error",
    'API Error: 429 {"error": {"message": "slow down"}}',
])
def test_detects_provider_errors(text):
    assert detect_provider_error(text)


@pytest.mark.parametrize("text", [
    "Processed 429 files in 500 ms, 503 lines changed",
    "test/test_x.py:503: AssertionError",
    "12:05:03 run started at 2026-12-14T04:29:00",
    'API Error: 401 {"type":"error","error":{"type":"authentication_error"}}',
    "HTTP 403 Forbidden: permission denied",
    "Error: 400 Bad Request: invalid model",
])
def test_ignores_prose_counts_and_auth_errors(text):
    assert detect_provider_error(text) is None


def test_reason_drops_log_prefix_and_repeat_and_is_capped():
    reason = detect_provider_error(AGY_LINE)
    assert reason is not None
    assert reason.startswith("transport error (ResourceExhausted, HTTP 429): Individual quota reached.")
    assert "errorreport" not in reason and "code 429" not in reason
    short = "transport error (Unavailable, HTTP 503): try later.: UNAVAILABLE (code 503): try later."
    assert detect_provider_error(short) == "transport error (Unavailable, HTTP 503): try later."
    long = detect_provider_error("HTTP 503 " + "x" * 400)
    assert long is not None
    assert len(long) == wolf_watch.REASON_MAX_CHARS and long.endswith("…")


def test_the_crons_own_prompt_never_trips_it():
    prompt = "Check the API.\nIf it answers HTTP 429 Too Many Requests, write it down for the 500 Internal Server Error report."
    run = WatchTracker().add({"name": "daily-check", "_owner": "alpha", "prompt": prompt}, "s1", now=0)
    pane = "│ > Check the API.\n│ If it answers HTTP 429 Too Many Requests, write it down\n│ for the 500 Internal Server Error report. │\n"
    echo = pane + "│ API Error: 429 is what the 500 Internal Server Error report calls it │\n"
    prompt = prompt + "\nAPI Error: 429 is what the 500 Internal Server Error report calls it"
    run = WatchTracker().add({"name": "daily-check", "_owner": "alpha", "prompt": prompt}, "s1", now=0)
    assert inspect_pane(echo, "claude", ignore_lines=run.prompt_lines, ignore_prompt=run.prompt_flat) == ("waiting", "")
    assert inspect_pane(echo + "  ⎿  API Error: 529 overloaded_error\n", "claude", ignore_lines=run.prompt_lines,
                        ignore_prompt=run.prompt_flat) == ("error", "API Error: 529 overloaded_error")


TOOL_OUTPUT = [
    "503 Service Unavailable",
    "HTTP/1.1 503 Service Unavailable",
    "Error: 500 Internal Server Error",
    "429 Too Many Requests",
    "curl: (22) The requested URL returned error: 503",
    "proxy.log: upstream API Error: 429 Too Many Requests, retried",
    AGY_LINE.replace("transport error", "tranport err").replace("RESOURCE_EXHAUSTED", "X").replace(
        "Individual quota", "Individual"),
]


@pytest.mark.parametrize("harness", ["claude", "codex", "antigravity", "opencode"])
@pytest.mark.parametrize("output", TOOL_OUTPUT)
def test_tool_output_in_the_pane_never_stops_a_cron(tmp_path, harness, output):
    """A tool printing an HTTP error is not the engine failing: no transcript yet, still no error."""
    pane = f"> Do the daily check.\n{output}\nworking…\n"
    assert _inspect(tmp_path, {"harness": harness}, pane=pane) == ("waiting", "")


@pytest.mark.parametrize("harness, chrome", [
    ("claude", "⏺ Bash(curl -si https://example.test/health)"),
    ("claude", "  ⎿  HTTP/1.1 503 Service Unavailable"),
    ("antigravity", "⚙ tool: run_command"),
    ("antigravity", "▾ Thought Process"),
    ("codex", "• Ran curl -si https://example.test/health"),
    ("codex", "• Explored"),
])
def test_engine_progress_in_the_pane_is_ok_even_beside_an_error_banner(tmp_path, harness, chrome):
    pane = f"> Do the daily check.\n{chrome}\nHTTP/1.1 503 Service Unavailable\nAPI Error: 429 x\n"
    assert _inspect(tmp_path, {"harness": harness}, pane=pane) == ("ok", "")


@pytest.mark.parametrize("harness, banner, reason", [
    ("claude", '  ⎿  API Error: 429 {"error": {"message": "slow down"}}', 'API Error: 429 {"error": {"message": "slow down"}}'),
    ("claude", "⏺ API Error: 529 Overloaded", "API Error: 529 Overloaded"),
    ("claude", "  ⎿  You've hit your 5-hour limit · resets 5pm", "You've hit your 5-hour limit · resets 5pm"),
    ("claude", "  ⎿  overloaded_error: Overloaded", "overloaded_error: Overloaded"),
    ("antigravity", AGY_LINE, None),
    ("codex", "■ stream error: unexpected status 503 Service Unavailable; retrying 1/5",
     "stream error: unexpected status 503 Service Unavailable; retrying 1/5"),
    ("codex", "■ You've hit your usage limit. Try again later.", "You've hit your usage limit. Try again later."),
    ("opencode", "ProviderError: 503 Service Unavailable", "ProviderError: 503 Service Unavailable"),
    ("hermes", AGY_LINE, None),
])
def test_engine_error_banners_in_the_pane_are_errors(tmp_path, harness, banner, reason):
    state, found = _inspect(tmp_path, {"harness": harness}, pane=f"> Do the daily check.\n{banner}\n")
    assert state == "error"
    assert found == (reason or "transport error (ResourceExhausted, HTTP 429): Individual quota reached. Please "
                     "upgrade your subscription to increase your limits. Resets in 36h55m14s.")


def test_a_wrapped_banner_is_read_whole():
    """tmux wraps a long line at the pane's width; the banner may straddle two rows."""
    line = ("E1214 07:42:54.595251 899 errorreport.go:287] agent executor error: generating and executing: "
            "transport error (Unavailable, HTTP 503): try later.")
    rows = [line[i:i + 100] for i in range(0, len(line), 100)]
    assert len(rows) == 2 and not any("transport error (" in row for row in rows)
    assert inspect_pane("booting\n" + "\n".join(rows) + "\n", "antigravity") == (
        "error", "transport error (Unavailable, HTTP 503): try later.")


# ── inspector ───────────────────────────────────────────────────────

class Registry:
    def __init__(self, record):
        self.record = record

    def get(self, name, *, wolt=None, check_alive=True):
        return self.record


class Runtime:
    def __init__(self, pane=""):
        self.pane = pane

    def capture(self, handle, start="-30"):
        if isinstance(self.pane, Exception):
            raise self.pane
        return self.pane


def _run(prompt="Do the daily check."):
    return WatchTracker().add({"name": "daily-check", "_owner": "alpha", "prompt": prompt}, "alpha-s1", now=1000.0)


def _inspect(tmp_path, record, pane="", run=None, now=1010.0):
    base = {"name": "alpha-s1", "wolt": "alpha", "status": "running"}
    run = run or _run()
    return inspect_run(run, tmp_path, registry=Registry(record and {**base, **record}),
                       runtime=Runtime(pane), now=now, host_home=tmp_path / "home")


def _jsonl(path, *records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records))


def test_claude_transcript_answer_is_ok_and_api_error_is_error(tmp_path):
    sid = str(uuid.uuid4())
    transcript = tmp_path / "alpha" / ".claude" / "projects" / "-p" / f"{sid}.jsonl"
    rec = {"harness": "claude", "harness_session_id": sid}
    _jsonl(transcript, {"type": "assistant", "isApiErrorMessage": True, "error": "rate_limit",
                        "message": {"content": [{"type": "text", "text": "You've hit your 5-hour limit"}]}})
    assert _inspect(tmp_path, rec) == ("error", "You've hit your 5-hour limit")
    _jsonl(transcript, {"type": "assistant", "message": {"content": [{"type": "text", "text": "HTTP 503 seen"}]}})
    assert _inspect(tmp_path, rec, pane="HTTP 503 Service Unavailable") == ("ok", "")


def test_claude_tool_use_marker_is_ok(tmp_path):
    native = tmp_path / "native"
    native.mkdir()
    (native / wolf_watch.STILL).write_text("1")
    rec = {"harness": "claude", "native": {"addr": str(native)}}
    assert _inspect(tmp_path, rec, pane="HTTP 503 Service Unavailable") == ("ok", "")


def test_antigravity_planner_response_is_ok_and_own_log_error_is_error(tmp_path):
    rec = {"harness": "antigravity", "harness_session_id": CONV}
    logs = tmp_path / "home" / ".gemini" / "antigravity-cli" / "log"
    logs.mkdir(parents=True)
    (logs / "cli-other.log").write_text(f"{AGY_LINE}\n")  # another conversation's log
    assert _inspect(tmp_path, rec) == ("waiting", "")
    (logs / "cli-mine.log").write_text(f"{AGY_LINE}\nI1214 started conversation {CONV}\n{AGY_LINE}\n")
    state, reason = _inspect(tmp_path, rec)
    assert state == "error" and "Individual quota reached" in reason
    brain = tmp_path / "alpha" / ".gemini/antigravity-cli/brain" / CONV / ".system_generated/logs/transcript.jsonl"
    _jsonl(brain, {"type": "PLANNER_RESPONSE"})
    assert _inspect(tmp_path, rec) == ("ok", "")


DEC14 = datetime(2026, 12, 14, 12, tzinfo=UTC).timestamp()


def test_codex_rollout_answer_is_ok_and_error_event_is_error(tmp_path):
    sid = str(uuid.uuid4())
    rollout = tmp_path / "alpha" / ".codex" / "sessions" / "2026" / "12" / "14" / f"rollout-2026-12-14-{sid}.jsonl"
    rec = {"harness": "codex", "harness_session_id": sid}
    run = WatchTracker().add({"name": "daily-check", "_owner": "alpha", "prompt": "x"}, "alpha-s1", now=DEC14)
    _jsonl(rollout, {"type": "event_msg", "payload": {"type": "error", "message": "unexpected status 503 Service Unavailable"}})
    assert _inspect(tmp_path, rec, run=run, now=DEC14 + 10)[0] == "error"
    _jsonl(rollout, {"type": "response_item", "payload": {"type": "function_call", "name": "shell"}})
    assert _inspect(tmp_path, rec, run=run, now=DEC14 + 10) == ("ok", "")


def test_codex_reads_only_the_rollout_folders_around_the_dispatch(tmp_path):
    sid = str(uuid.uuid4())
    sessions = tmp_path / "alpha" / ".codex" / "sessions"
    rec = {"harness": "codex", "harness_session_id": sid}
    run = WatchTracker().add({"name": "daily-check", "_owner": "alpha", "prompt": "x"}, "alpha-s1", now=DEC14)
    _jsonl(sessions / "2026" / "08" / "02" / f"rollout-{sid}.jsonl",
           {"type": "event_msg", "payload": {"type": "error", "message": "unexpected status 503"}})
    assert _inspect(tmp_path, rec, run=run, now=DEC14 + 10) == ("waiting", "")
    assert set(wolf_watch._codex_days(DEC14)) <= {"2026/12/13", "2026/12/14", "2026/12/15"}
    _jsonl(sessions / "2026" / "12" / "15" / f"rollout-{sid}.jsonl",
           {"type": "event_msg", "payload": {"type": "error", "message": "unexpected status 503"}})
    assert _inspect(tmp_path, rec, run=run, now=DEC14 + 10)[0] == "error"


def test_pending_boot_prompt_waits_then_expires_and_described_is_ok(tmp_path):
    rec = {"harness": "opencode", "pending_boot_prompt": "Do the daily check."}
    assert _inspect(tmp_path, rec, pane="HTTP 429") == ("waiting", "")
    assert _inspect(tmp_path, rec, now=1000.0 + wolf_watch.BOOT_WAIT_SECONDS) == ("expired", "")
    assert _inspect(tmp_path, {"harness": "pi", "described_at": 5}, pane="HTTP 429") == ("ok", "")


@pytest.mark.parametrize("harness, banner", [
    ("antigravity", AGY_LINE), ("claude", "API Error: 500 Internal server error"),
    ("codex", "unexpected status 429 Too Many Requests"), ("opencode", "RateLimitError: rate_limit exceeded"),
    ("hermes", "APIConnectionError(503)"), ("pi", "You've hit your daily limit"),
])
def test_pane_error_on_every_harness_then_window_expiry(tmp_path, harness, banner):
    rec = {"harness": harness}
    assert _inspect(tmp_path, rec, pane=f"booting\n{banner}\n")[0] == "error"
    run = _run()
    assert _inspect(tmp_path, rec, pane="working…", run=run) == ("waiting", "")
    later = run.delivered_at + wolf_watch.FIRST_TURN_WINDOW_SECONDS
    assert _inspect(tmp_path, rec, pane="working…", run=run, now=later) == ("expired", "")


def test_missing_record_and_dead_session_and_capture_failure(tmp_path):
    assert _inspect(tmp_path, None) == ("waiting", "")
    assert _inspect(tmp_path, None, now=1000.0 + wolf_watch.FIRST_TURN_WINDOW_SECONDS) == ("expired", "")
    assert _inspect(tmp_path, {"status": "failed"}) == ("expired", "")
    assert inspect_run(_run(), tmp_path, registry=Registry({"name": "x", "status": "running"}),
                       runtime=Runtime(OSError("no server")), now=1010.0) == ("waiting", "")


# ── phone route ─────────────────────────────────────────────────────

def _lodge(wolts, *sql):
    with lodge_db.write(wolts) as conn:
        for statement, args in sql:
            conn.execute(statement, args)


CHAT_STATE = "INSERT INTO chat_state(adapter, chat_id, active_wolt, updated_at) VALUES (?, 'c1', ?, 0)"
SESSION = ("INSERT INTO sessions(name, wolt, status, created_at, updated_at, record)"
           " VALUES ('s1', ?, 'stopped', 0, 0, ?)")
NOTIFY_LOG = ("INSERT INTO conversation_log(at, kind, sender_name, recipient_name, human, body, size, original_size)"
              " VALUES (0, ?, ?, ?, 0, 'hi', 2, 2)")


@pytest.mark.parametrize("used, args", [
    (CHAT_STATE, ("phone", "alpha")),
    (SESSION, ("alpha", json.dumps({"adapter": "phone"}))),
    (NOTIFY_LOG, ("notify", "alpha", "phone")),
])
def test_wolt_uses_phone_from_any_of_three_signs(tmp_path, used, args):
    assert wolt_uses_phone(tmp_path, "alpha") is False
    assert not lodge_db.path(tmp_path).exists()  # reading never makes a lodge
    _lodge(tmp_path, (used, args))
    assert wolt_uses_phone(tmp_path, "alpha") is True
    assert wolt_uses_phone(tmp_path, "beta") is False


@pytest.mark.parametrize("used, args", [
    (CHAT_STATE, ("telegram", "alpha")),
    (SESSION, ("alpha", json.dumps({"adapter": "telegram"}))),
    (NOTIFY_LOG, ("notify", "alpha", "telegram")),
    (NOTIFY_LOG, ("message", "alpha", "phone")),
])
def test_wolt_uses_phone_ignores_other_channels(tmp_path, used, args):
    _lodge(tmp_path, (used, args))
    assert wolt_uses_phone(tmp_path, "alpha") is False


def test_wolt_uses_phone_fails_safe_on_an_older_lodge(tmp_path):
    db = lodge_db.path(tmp_path)
    db.parent.mkdir(parents=True)
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE conversation_log (kind, sender_name, recipient_name)")
        conn.execute("INSERT INTO conversation_log VALUES ('notify', 'alpha', 'phone')")
    assert wolt_uses_phone(tmp_path, "alpha") is True
    with sqlite3.connect(db) as conn:  # read only: the old lodge's schema is left as it was
        assert [r[0] for r in conn.execute("SELECT name FROM sqlite_master")] == ["conversation_log"]
    db.write_bytes(b"not a database")
    assert wolt_uses_phone(tmp_path, "alpha") is False


# ── tracker ─────────────────────────────────────────────────────────

def _tick(tracker, now, states, dispatched=("alpha-s2", "http://x/s2"), stop=None, error=None):
    calls = MagicMock()
    calls.stop.side_effect = stop
    calls.dispatch.return_value = dispatched
    calls.dispatch.side_effect = error
    events = tracker.tick(now, wolts_dir=Path("/nonexistent"),
                          inspect_fn=lambda run, wd, now: states.pop(0),
                          stop_fn=calls.stop, dispatch_fn=calls.dispatch,
                          notify_fn=calls.notify, log_fn=calls.log)
    return events, calls


def test_error_retries_once_then_notifies():
    t = WatchTracker(retry_delay=30)
    entry = {"name": "daily-check", "_owner": "alpha", "prompt": "p"}
    t.add(entry, "alpha-s1", now=0)
    events, c = _tick(t, 10, [("error", "HTTP 429: quota")], stop=RuntimeError("gone"))
    assert events == ["error"] and c.stop.call_args.args == ("alpha-s1",) and not c.dispatch.called
    assert _tick(t, 39, [])[0] == []                       # not yet
    events, c = _tick(t, 40, [])
    assert events == ["retrying"] and c.dispatch.call_args.args == (entry,)
    assert t.runs[0].session == "alpha-s2" and t.runs[0].attempt == 2
    events, c = _tick(t, 50, [("error", "HTTP 429: still")])
    assert events == ["failed"] and not t.has_active()
    c.stop.assert_called_once_with("alpha-s2")
    c.notify.assert_called_once_with("alpha", "daily-check", "HTTP 429: still", entry)


def test_retry_success_and_retry_dispatch_failure():
    t = WatchTracker(retry_delay=0)
    t.add({"name": "daily-check", "_owner": "alpha"}, "alpha-s1", now=0)
    _tick(t, 1, [("error", "r1")])
    _tick(t, 2, [])
    events, c = _tick(t, 3, [("ok", "")])
    assert events == ["ok"] and c.log.call_args.args[:2] == ("daily-check", "retry_ok")
    t.add({"name": "daily-check", "_owner": "alpha"}, "alpha-s3", now=0)
    _tick(t, 1, [("error", "r1")])
    events, c = _tick(t, 2, [], dispatched=(None, None))
    assert events == ["failed"] and c.notify.call_args.args[:3] == ("alpha", "daily-check", "r1")


@pytest.mark.parametrize("maybe_started", [False, True])
def test_a_retry_without_a_session_gives_one_message(maybe_started):
    t = WatchTracker(retry_delay=0)
    entry = {"name": "daily-check", "_owner": "alpha"}
    t.add(entry, "alpha-s1", now=0)
    _tick(t, 1, [("error", "HTTP 429: quota")])
    error = DispatchError("no answer", maybe_started=maybe_started)
    events, c = _tick(t, 2, [], error=error)
    assert events == ["failed"] and not t.has_active()
    c.notify.assert_called_once_with("alpha", "daily-check", "HTTP 429: quota; retry: no answer", entry,
                                     maybe_started=maybe_started)


def test_first_attempt_ok_or_expired_drops_quietly():
    t = WatchTracker()
    t.add({"name": "a", "_owner": "alpha"}, "s1", now=0)
    t.add({"name": "b", "_owner": "alpha"}, "s2", now=0)
    events, c = _tick(t, 1, [("ok", ""), ("expired", "")])
    assert events == ["ok", "expired"] and not t.has_active() and not c.log.called and not c.notify.called


# ── end to end: real registry, real tmux pane, loopback lodge ───────

@pytest.fixture
def scratch():
    path = tempfile.mkdtemp(prefix="ww-", dir="/tmp")  # short: tmux socket paths are capped
    print(f"scratch: {path}")
    yield Path(path)
    subprocess.run(["tmux", "-S", f"{path}/tmux.sock", "kill-server"], env={"PATH": os.environ.get("PATH", "")},
                   capture_output=True, check=False)
    shutil.rmtree(path)
    assert not os.path.exists(path)


@pytest.mark.skipif(not (shutil.which("tmux") and shutil.which("curl")), reason="needs tmux and curl")
def test_end_to_end_quota_error_retries_then_notifies_phone(scratch, tmp_path, monkeypatch):
    from creatures import wolf
    from session_runtime import RuntimeContext, TmuxSessionRuntime, set_runtime
    from sessions import SessionRegistry

    wolts = tmp_path / "wolts"
    (wolts / "alpha" / "wolt").mkdir(parents=True)
    tmux_bin = scratch / "tmux"
    tmux_bin.write_text(f'#!/bin/sh\nexec env -u TMUX {shutil.which("tmux")} -S {scratch}/tmux.sock "$@"\n')
    tmux_bin.chmod(0o755)
    error_file = scratch / "err.txt"
    error_file.write_text(AGY_LINE + "\n")
    registry = SessionRegistry(wolts)
    _lodge(wolts, (CHAT_STATE, ("phone", "alpha")))  # alpha talks in the Lodge app: failures go there
    calls = []

    class Lodge(BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # noqa: A002 - the base class names it
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            calls.append((self.path, body))
            answer = {}
            try:
                self._handle(body, answer)
            except Exception as e:  # noqa: BLE001 - surfaced in the test's assertion
                calls.append(("error", repr(e)))
            data = json.dumps(answer).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _handle(self, body, answer):
            if self.path == "/sessions/new/lodge":
                name = f"alpha-run{len([c for c in calls if c[0] == self.path])}"
                registry.create(name, wolt="alpha", harness="antigravity", prompt=body["prompt"])
                registry.update(name, wolt="alpha", harness_session_id=str(uuid.uuid4()))
                subprocess.run([str(tmux_bin), "new-session", "-d", "-s", name,
                                f"echo '{body['prompt']}'; cat {error_file}; sleep 60"], check=True)
                answer["name"] = name
            elif self.path.endswith("/stop"):
                name = self.path.split("/")[2]
                subprocess.run([str(tmux_bin), "kill-session", "-t", f"={name}"], capture_output=True, check=False)
                registry.update(name, wolt="alpha", status="stopped")
                answer.update(session=name, status="stopped")
            elif self.path == NOTIFY_PATH:
                answer.update(ok=True, adapter=body.get("adapter"))

    server = ThreadingHTTPServer(("127.0.0.1", 0), Lodge)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("WOLTSPACE_API", f"http://127.0.0.1:{server.server_port}")
    for key in ("no_proxy", "NO_PROXY"):  # the lodge is loopback: curl must not take a proxy to it
        monkeypatch.setenv(key, "127.0.0.1")
    monkeypatch.setattr(wolf, "WOLTS_DIR", wolts)
    monkeypatch.setattr(wolf, "_watcher", WatchTracker(retry_delay=0))
    monkeypatch.setattr(wolf, "_get_tunnel_url", lambda: None)
    set_runtime(TmuxSessionRuntime(RuntimeContext(tmux_bin=str(tmux_bin))))
    entry = {"name": "daily-check", "_owner": "alpha", "prompt": "Run the daily check (HTTP 429 is fine to mention)."}
    try:
        wolf.fire_cron(entry)
        events, deadline = [], time.time() + 20
        while wolf._watcher.has_active() and time.time() < deadline:
            time.sleep(0.3)
            events += wolf.tick_watches()
    finally:
        set_runtime(None)
        server.shutdown()

    assert events == ["error", "retrying", "failed"], (events, calls)
    paths = [p for p, _ in calls]
    assert paths == ["/sessions/new/lodge", "/sessions/alpha-run1/stop", "/sessions/new/lodge",
                     "/sessions/alpha-run2/stop", NOTIFY_PATH]
    notify = calls[-1][1]
    assert notify["adapter"] == "phone" and notify["route"] == "alpha"
    assert notify["message"].startswith(
        "🐺 *Howl*\n\nalpha's daily-check didn't run: transport error (ResourceExhausted, HTTP 429): Individual quota reached.")
    journal = [e["event"] for e in reversed(wolf.wolfcore.read_journal(wolts))]
    assert journal == ["started", "dispatched", "first_turn_error", "retrying", "first_turn_error", "failed"]
