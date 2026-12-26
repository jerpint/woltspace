"""The chat mirror's switch, the hooks a session is launched with, and what they pass on."""

import json
import os
import socketserver
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import chat_mirror
import harnesses


def _hooks(path):
    return json.loads(Path(path).read_text())["hooks"]


def test_hooks_join_the_sessions_own(tmp_path):
    own = tmp_path / "settings.json"
    own.write_text(json.dumps({"model": "x", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "own"}]}]}}))
    for _ in range(2):  # a command built twice adds them once
        chat_mirror.settings_file(tmp_path, own)
    assert json.loads(own.read_text())["model"] == "x"
    assert set(_hooks(own)) == set(chat_mirror.EVENTS)
    assert len(_hooks(own)["Stop"]) == 2 and _hooks(own)["Stop"][0]["hooks"][0]["command"] == "own"
    assert own.stat().st_mode & 0o777 == 0o600


def test_only_a_lodge_with_the_switch_on_gets_them(tmp_path, monkeypatch):
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    assert harnesses._with_chat_mirror("claude --model x", None) == "claude --model x"
    (tmp_path / "woltspace.json").write_text('{"chat_mirror": {"enabled": true}}')
    assert harnesses._with_chat_mirror("claude --model x", None).startswith("claude --settings ")
    assert harnesses._with_chat_mirror("codex", None) == "codex"


def test_permissions_alone_report_nothing_but_requests_and_their_end(tmp_path, monkeypatch):
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    (tmp_path / "woltspace.json").write_text('{"chat_mirror": {"permissions": true}}')
    assert harnesses._with_chat_mirror("claude --model x", None).startswith("claude --settings ")
    own = tmp_path / "settings.json"
    own.write_text("{}")
    chat_mirror.settings_file(tmp_path, own)
    assert set(_hooks(own)) == set(chat_mirror.PERMISSION_EVENTS)
    assert "PreToolUse" not in _hooks(own)


def _run_hook(sock, event):
    return subprocess.run([sys.executable, str(chat_mirror.HOOK), str(sock)], input=json.dumps(event), text=True, timeout=20,
                          capture_output=True, env={**os.environ, "WOLTSPACE_WOLT_SESSION": "w-a-b-1"})


def test_hook_passes_on_what_the_chat_needs(tmp_path):
    got = []

    class Page(BaseHTTPRequestHandler):
        def do_POST(self):
            got.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok": true}')

        def address_string(self):
            return ""

        def log_message(self, *args):
            pass

    sock = tmp_path / "s"
    with socketserver.ThreadingUnixStreamServer(str(sock), Page) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        done = _run_hook(sock, {"hook_event_name": "Stop", "last_assistant_message": "hi", "transcript_path": "/secret"})
        _run_hook(sock, {"hook_event_name": "Stop", "agent_id": "sub"})  # a subagent's turn is not the session's
        server.shutdown()
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    assert got == [("/hook/mirror", {"session": "w-a-b-1", "hook_event_name": "Stop", "last_assistant_message": "hi"})]


def test_a_lodge_that_is_down_does_not_stop_the_engine(tmp_path):
    done = _run_hook(tmp_path / "none", {"hook_event_name": "Stop"})
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
