"""A cron that is due while the lodge server is down is not lost.

These drive the real check_and_fire / catch_up over real sockets: a closed port,
then a stand-in lodge on it. Nothing in the dispatch path is mocked.
"""

import json
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "container"))

import wolfcore  # noqa: E402
from creatures import wolf  # noqa: E402
from wolf_watch import WatchTracker  # noqa: E402

# Only the loopback stand-in lodge answers it here: nothing reaches a chat app.
NOTIFY_PATH = "/notify"
DIGEST = {"name": "digest", "schedule": "30 10 * * *", "prompt": "write it"}
ONCE = {"name": "once", "at": "2026-03-15T10:30", "prompt": "check it"}


def at(hour, minute, second=0):
    return datetime(2026, 3, 15, hour, minute, second).astimezone()


@pytest.fixture
def lodge(tmp_path, monkeypatch):
    """A throwaway lodge whose server port is closed until `serve` opens it."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    monkeypatch.setattr(wolf, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(wolf, "_watcher", WatchTracker())
    monkeypatch.setattr(wolf, "_held", {}, raising=False)
    monkeypatch.setenv("WOLTSPACE_API", f"http://127.0.0.1:{port}")
    for key in ("no_proxy", "NO_PROXY"):  # loopback: curl must not take a proxy to it
        monkeypatch.setenv(key, "127.0.0.1")
    return tmp_path


def schedule(lodge, *crons):
    path = lodge / "pal" / "wolt" / "wolf.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"crons": list(crons)}))
    return wolf.load_schedule()


def events(lodge):
    return [(e["cron"], e["event"]) for e in reversed(wolfcore.read_journal(lodge))]


@pytest.mark.parametrize("look", [wolf.check_and_fire, wolf.catch_up])
@pytest.mark.parametrize("cron", [DIGEST, ONCE], ids=["recurring", "one-off"])
def test_a_due_cron_is_left_untouched_while_the_server_is_down(lodge, look, cron):
    look(schedule(lodge, cron), at(10, 30))
    assert events(lodge) == []
    assert wolfcore.read_last_run(lodge, "pal", cron["name"]) is None
    assert [c["name"] for c in wolf.load_schedule()] == [cron["name"]]


@pytest.fixture
def serve(lodge):
    """Open the lodge's port. `reply` answers /sessions/new/lodge: a (status, body)
    pair, "drop" (hang up without answering) or "hang". Returns the POSTs it gets."""
    servers = []

    def start(reply=(200, '{"name": "pal-s1", "url": "http://x/s1"}')):
        posts = []

        class Lodge(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def _answer(self, status, body):
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body.encode())

            def do_GET(self):
                self._answer(200, '{"ok": true}')

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                posts.append((self.path, body.get("prompt") or body.get("message")))
                if self.path == NOTIFY_PATH:
                    self._answer(200, '{"ok": true, "adapter": "phone"}')
                elif reply == "hang":
                    time.sleep(2)
                elif reply != "drop":
                    self._answer(*reply)

        port = int(wolf.server_url().rsplit(":", 1)[1])
        server = ThreadingHTTPServer(("127.0.0.1", port), Lodge)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return posts

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def sessions(posts):
    return [text for path, text in posts if path == "/sessions/new/lodge"]


def messages(posts):
    return [text.removeprefix("🐺 *Howl*\n\n") for path, text in posts if path == NOTIFY_PATH]


def test_a_wolf_that_starts_before_the_server_catches_up_once(lodge, serve):
    schedule(lodge, DIGEST, ONCE)
    behind = wolf._BOOT
    for minute in (40, 41):
        behind = wolf.look(at(10, minute), behind)
    assert behind is wolf._BOOT and events(lodge) == []
    posts = serve()
    for minute in (42, 43):
        behind = wolf.look(at(10, minute), behind)
        assert behind is None
    assert sorted(sessions(posts)) == ["check it", "write it"]
    assert events(lodge) == [("digest", "catch-up"), ("digest", "started"), ("digest", "dispatched"),
                             ("once", "started"), ("once", "dispatched")]
    assert wolfcore.read_last_run(lodge, "pal", "digest") == "2026-03-15-10:30"
    assert [c["name"] for c in wolf.load_schedule()] == ["digest"]


def test_a_later_outage_is_caught_up_only_from_where_it_began(lodge, serve):
    """Due at 10:15 but added later: not missed by this outage, so no surprise run."""
    schedule(lodge, DIGEST, {"name": "early", "schedule": "15 10 * * *", "prompt": "too early"})
    behind = wolf.look(at(10, 30, 50), None)
    assert behind == at(10, 30, 50)
    posts = serve()
    assert wolf.look(at(10, 45, 5), behind) is None
    assert sessions(posts) == ["write it"]


def test_catch_up_false_skips_the_missed_run_but_not_the_current_minute(lodge, serve):
    skip = {**DIGEST, "catch_up": False}
    schedule(lodge, skip, {**skip, "name": "now", "schedule": "45 10 * * *", "prompt": "on time"})
    behind = wolf.look(at(10, 30), None)
    assert behind
    posts = serve()
    assert wolf.look(at(10, 45), behind) is None
    assert sessions(posts) == ["on time"]


@pytest.mark.parametrize("reply, reason", [
    ((400, '{"error": "engine missing"}'), "engine missing"),
    ((500, "Internal Server Error"), "Internal Server Error"),
    ((200, "{}"), "the lodge server answered without a session"),
])
def test_an_answer_without_a_session_is_a_failure_told_once(lodge, serve, reply, reason):
    posts = serve(reply)
    schedule(lodge, {**DIGEST, "notify": "slack"}, ONCE)
    for second in (0, 30):
        wolf.look(at(10, 30, second), None)
    assert sorted(sessions(posts)) == ["check it", "write it"]          # no retry
    assert messages(posts) == [f"pal's digest didn't run: {reason}", f"pal's once didn't run: {reason}"]
    assert [e for _, e in events(lodge)] == ["started", "failed"] * 2
    assert {e["reason"] for e in wolfcore.read_journal(lodge) if e["event"] == "failed"} == {reason}
    assert len(wolf.load_schedule()) == 2                               # the one-off's prompt is kept

    schedule(lodge, {**ONCE, "prompt": "check it again"})
    wolf.look(at(10, 31), None)
    assert sessions(posts)[2:] == ["check it again"]                    # an edited one-off is tried again


def test_refused_after_the_check_passed_is_a_failure_that_keeps_the_one_off(lodge, monkeypatch):
    monkeypatch.setattr(wolf, "server_answers", lambda: True)
    schedule(lodge, ONCE)
    for second in (0, 30):
        assert wolf.look(at(10, 30, second), None) is None
    assert events(lodge) == [("once", "started"), ("once", "failed")]
    assert len(wolf.load_schedule()) == 1


@pytest.mark.parametrize("reply", ["drop", "hang"])
def test_no_clear_answer_is_never_retried(lodge, serve, monkeypatch, reply):
    real = subprocess.run
    monkeypatch.setattr(wolf.subprocess, "run", lambda *a, **kw: real(*a, **{**kw, "timeout": 1}))
    posts = serve(reply)
    schedule(lodge, DIGEST, ONCE)
    for second in (0, 30):
        wolf.look(at(10, 30, second), None)
    assert sorted(sessions(posts)) == ["check it", "write it"]
    told = messages(posts)
    assert len(told) == 2 and all("may have started" in m and "didn't run" not in m for m in told)
    assert [e for _, e in events(lodge)] == ["started", "failed"] * 2
    assert [c["name"] for c in wolf.load_schedule()] == ["digest"]      # the one-off is done
