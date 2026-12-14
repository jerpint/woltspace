"""First-turn provider error watch for wolf cron sessions (container/lib/wolf_watch.py)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "container"))

import wolf_watch
from wolf_watch import WatchTracker, detect_provider_error, inspect_run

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
    assert detect_provider_error(pane, ignore_lines=run.prompt_lines, ignore_prompt=run.prompt_flat) is None
    assert detect_provider_error(pane + "API Error: 529 overloaded_error\n", ignore_lines=run.prompt_lines,
                                 ignore_prompt=run.prompt_flat)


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


def test_codex_rollout_answer_is_ok_and_error_event_is_error(tmp_path):
    sid = str(uuid.uuid4())
    rollout = tmp_path / "alpha" / ".codex" / "sessions" / "2026" / "12" / f"rollout-2026-12-14-{sid}.jsonl"
    rec = {"harness": "codex", "harness_session_id": sid}
    _jsonl(rollout, {"type": "event_msg", "payload": {"type": "error", "message": "unexpected status 503 Service Unavailable"}})
    assert _inspect(tmp_path, rec)[0] == "error"
    _jsonl(rollout, {"type": "response_item", "payload": {"type": "function_call", "name": "shell"}})
    assert _inspect(tmp_path, rec) == ("ok", "")


def test_pending_boot_prompt_waits_then_expires_and_described_is_ok(tmp_path):
    rec = {"harness": "opencode", "pending_boot_prompt": "Do the daily check."}
    assert _inspect(tmp_path, rec, pane="HTTP 429") == ("waiting", "")
    assert _inspect(tmp_path, rec, now=1000.0 + wolf_watch.BOOT_WAIT_SECONDS) == ("expired", "")
    assert _inspect(tmp_path, {"harness": "pi", "described_at": 5}, pane="HTTP 429") == ("ok", "")


@pytest.mark.parametrize("harness", ["antigravity", "claude", "codex", "opencode", "hermes", "pi"])
def test_pane_error_on_every_harness_then_window_expiry(tmp_path, harness):
    rec = {"harness": harness}
    assert _inspect(tmp_path, rec, pane=f"booting\n{AGY_LINE}\n")[0] == "error"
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


# ── tracker ─────────────────────────────────────────────────────────

def _tick(tracker, now, states, dispatched=("alpha-s2", "http://x/s2"), stop=None):
    calls = MagicMock()
    calls.stop.side_effect = stop
    calls.dispatch.return_value = dispatched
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
