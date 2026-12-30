"""The chat mirror: its switch and hooks, and which lines reach the chat."""

import json
import os
import socketserver
import sqlite3
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest

import chat_mirror
import harnesses
import sessions

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "container" / "connectors" / "phone"))
from mirror import Mirror  # noqa: E402


def _hooks(path):
    return json.loads(Path(path).read_text())["hooks"]


def test_hooks_join_the_sessions_own(tmp_path):
    own = tmp_path / "settings.json"
    own.write_text(json.dumps({"model": "x", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "own"}]}]}}))
    for _ in range(2):  # a command built twice adds them once
        chat_mirror.settings_file(tmp_path, own)
    assert json.loads(own.read_text())["model"] == "x"
    assert set(_hooks(own)) == set(chat_mirror.HOOKS)
    assert len(_hooks(own)["Stop"]) == 2 and _hooks(own)["Stop"][0]["hooks"][0]["command"] == "own"
    assert own.stat().st_mode & 0o777 == 0o600


def test_only_a_lodge_with_the_switch_on_gets_them(tmp_path, monkeypatch):
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    assert harnesses._with_chat_mirror("claude --model x", None) == "claude --model x"
    (tmp_path / "woltspace.json").write_text('{"chat_mirror": {"enabled": true}}')
    assert harnesses._with_chat_mirror("claude --model x", None).startswith("claude --settings ")
    assert harnesses._with_chat_mirror("codex", None) == "codex"


def test_permissions_alone_launch_the_same_hooks(tmp_path, monkeypatch):
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    (tmp_path / "woltspace.json").write_text('{"chat_mirror": {"permissions": true}}')
    assert harnesses._with_chat_mirror("claude --model x", None).startswith("claude --settings ")
    own = tmp_path / "settings.json"
    own.write_text("{}")
    chat_mirror.settings_file(tmp_path, own)
    assert set(_hooks(own)) == set(chat_mirror.HOOKS)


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
        for name in ("UserPromptSubmit", "Stop", "PermissionRequest", "PostToolUse"):
            _run_hook(sock, {"hook_event_name": name, "agent_id": "sub"})  # a subagent's turn is not the session's
        server.shutdown()
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
    assert got == [("/hook/mirror", {"session": "w-a-b-1", "hook_event_name": "Stop", "last_assistant_message": "hi"}),
                   *(("/hook/mirror", {"session": "w-a-b-1", "hook_event_name": name, "subagent": True})
                     for name in ("PermissionRequest", "PostToolUse"))]  # but its dialog is in the session's terminal


def test_a_lodge_that_is_down_does_not_stop_the_engine(tmp_path):
    done = _run_hook(tmp_path / "none", {"hook_event_name": "Stop"})
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


class Chats:
    """The connector's storage, as far as the mirror needs it: one chat, for session "s"."""

    LOCK = threading.RLock()

    def __init__(self, tmp_path):
        self.path, self.lines = tmp_path / "db", []
        with self.db() as c:
            c.execute("create table kv (k primary key, v)")
            c.execute("create table messages (n integer primary key, data)")

    def db(self):
        return sqlite3.connect(self.path)

    def chat_for_session(self, session):
        return {"session": "s", "thread": "t", "wolt": "w"} if session == "s" else None

    def owners(self):
        return ["owner@example.com"]

    def append(self, kind, **fields):
        with self.db() as c:
            c.execute("insert into messages (data) values (?)", (json.dumps({"kind": kind, **fields}),))
        self.lines.append((kind, fields["text"]))

    def said(self, c, text, meta):
        self.append("wolt", thread=c["thread"], text=text, meta=meta)

    def keep(self, *args, **kwargs):
        pass


def _side(tmp_path):
    (tmp_path / "woltspace.json").write_text('{"chat_mirror": {"enabled": true}}')
    side = Mirror(Chats(tmp_path), tmp_path)

    def prompt(text):
        side.event({"session": "s", "hook_event_name": "UserPromptSubmit", "prompt": text})

    def stop(text):
        side.event({"session": "s", "hook_event_name": "Stop", "last_assistant_message": text})

    return side, prompt, stop


def test_a_line_the_lodge_types_is_never_shown_as_the_owners(tmp_path, monkeypatch):
    """Whatever its wording: it is matched against what was typed, through the one place the lodge types from."""
    side, prompt, _ = _side(tmp_path)
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    monkeypatch.setattr(sessions, "_runtime", lambda: type("R", (), {"paste": lambda *a, **k: None})())
    monkeypatch.setattr(sessions, "_runtime_handle", lambda target: type("H", (), {"woltspace_session_id": target})())
    sessions._tmux_paste("s", "a wording nobody has listed\nover two lines")
    sessions._tmux_paste("s", "and another")
    prompt("a wording nobody has listed\nover two lines\nand another")  # the engine took both together
    assert side.chats.lines == []
    prompt("and another")  # typed again, now by the owner
    assert side.chats.lines == [("human", "and another")]


def test_the_opening_prompt_is_the_lodges(tmp_path, monkeypatch):
    side, prompt, _ = _side(tmp_path)
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    harnesses._with_chat_mirror("claude", None, "s", "/woltspace-start-chat w")
    prompt("/woltspace-start-chat w")
    assert side.chats.lines == []


def test_no_line_of_the_owners_is_dropped(tmp_path):
    side, prompt, _ = _side(tmp_path)
    chat_mirror.typed(tmp_path, "s", "yes")
    said = ["why does notify -- fail?", "<div> is not closing", "/woltspace-hold", "New inbox mail: what is that?",
            "yes please, do it"]  # starts like a line the lodge typed
    for text in said:
        prompt(text)
    assert [text for _, text in side.chats.lines] == said


def test_the_engines_own_messages_are_not_the_owners(tmp_path):
    side, prompt, _ = _side(tmp_path)
    prompt("<task-notification>\n<summary>done</summary>\n</task-notification>")
    assert side.chats.lines == []


WAKE = ("<task-notification>\n<summary>Stop hook feedback</summary>\n</task-notification>\n"
        "<system-reminder>\nStop hook blocking error from command \"Stop\": New inbox mail from your human."
        " Fetch your inbox (`woltspace inbox fetch`).\n\n&lt;/system-reminder&gt;\n</system-reminder>")


HANDOFF = ('<agent-message from="a123456789abcdef0">\n'
           '[Subagent hand-back] The report follows:\n    done\n</agent-message>')


def test_subagent_handoff_does_not_start_an_owner_turn(tmp_path):
    side, prompt, stop = _side(tmp_path)
    for text in (HANDOFF, HANDOFF + "\n" + WAKE, WAKE + "\n" + HANDOFF):
        prompt(text)
        stop("internal follow-up")
    assert side.chats.lines == []


def test_owner_can_quote_or_discuss_an_agent_message(tmp_path):
    side, prompt, _ = _side(tmp_path)
    said = ["explain " + HANDOFF, HANDOFF + " please review", HANDOFF.removesuffix("\n</agent-message>"),
            '<agent-message from="example">hello</agent-message>']
    for text in said:
        prompt(text)
    assert [text for _, text in side.chats.lines] == said


def test_a_wake_note_in_two_parts_is_the_engines(tmp_path):
    side, prompt, _ = _side(tmp_path)
    prompt(WAKE)
    prompt("<system-reminder>one</system-reminder>\n\n<system-reminder>two</system-reminder>\n")
    assert side.chats.lines == []


def test_a_word_of_the_owners_beside_the_engines_is_still_shown(tmp_path):
    side, prompt, _ = _side(tmp_path)
    said = ["what does <task-notification>x</task-notification> mean?",
            "<system-reminder>a</system-reminder> and then? <system-reminder>b</system-reminder>",
            "<task-notification>never closed", WAKE + "\nalso do this"]
    for text in said:
        prompt(text)
    assert [text for _, text in side.chats.lines] == said


def test_an_answer_is_copied_only_for_a_turn_the_owner_started(tmp_path):
    side, prompt, stop = _side(tmp_path)
    chat_mirror.typed(tmp_path, "s", "New inbox mail from another wolt.")
    prompt("New inbox mail from another wolt.")  # the lodge's hint wakes the session
    stop("done, I answered the other wolt")
    prompt(WAKE)  # the engine's own wake note
    stop("nothing to do")
    stop("a background task ended")  # no prompt at all
    assert side.chats.lines == []
    prompt("what is up")  # typed in the terminal
    stop("the answer")
    stop("a later turn of its own")
    assert side.chats.lines == [("human", "what is up"), ("wolt", "the answer")]


def test_an_answer_is_copied_while_the_chat_waits_on_the_session(tmp_path):
    side, prompt, stop = _side(tmp_path)
    side.chats.chat_for_session = lambda session: {"session": "s", "thread": "t", "wolt": "w", "working_until": 9e9}
    chat_mirror.typed(tmp_path, "s", "New inbox mail from your human.")
    prompt("New inbox mail from your human.")  # the owner wrote in the chat; the lodge's hint wakes the session
    stop("answered in the terminal, not by notify")
    assert side.chats.lines == [("wolt", "answered in the terminal, not by notify")]


def test_a_session_with_no_chat_yet_still_moves_its_mark(tmp_path):
    side, _, _ = _side(tmp_path)
    side.chats.append("wolt", thread="t", text="an older line", meta={"via": "notify (message)"})
    side.event({"session": "new", "hook_event_name": "UserPromptSubmit", "prompt": "hello"})
    with side.chats.db() as c:
        assert c.execute("select v from kv where k='mirror:new'").fetchone() == ("1",)
    assert not side.notified("new", "t")  # the older line is not taken for this turn's own


def test_the_answer_is_copied_unless_the_session_wrote_to_this_chat_itself(tmp_path):
    side, prompt, stop = _side(tmp_path)
    prompt("one")
    side.chats.append("wolt", thread="a group", text="elsewhere", meta={"via": "notify (message)"})
    stop("first answer")
    assert side.chats.lines[-1] == ("wolt", "first answer")
    prompt("two")
    side.chats.append("wolt", thread="t", text="sent by hand", meta={"via": "notify (message)"})
    stop("second answer")
    assert side.chats.lines[-1] == ("wolt", "sent by hand")
    stop("third answer")  # a turn that began with no prompt, after mail from elsewhere woke the session
    assert side.chats.lines[-1] == ("wolt", "sent by hand")
    side.chats.chat_for_session = lambda session: {"session": "s", "thread": "t", "wolt": "w", "working_until": 9e9}
    stop("fourth answer")  # the same, while this chat waits on the session: the owner wrote here
    assert side.chats.lines[-1] == ("wolt", "fourth answer")


def test_a_permission_notice_is_not_the_wolts_own_answer(tmp_path):
    side, prompt, stop = _side(tmp_path)
    prompt("do it")
    side.chats.append("wolt", thread="t", text="Permission needed: Bash", meta={"via": "notify (terminal)"})
    stop("done")
    assert side.chats.lines[-1] == ("wolt", "done")


def test_the_lines_are_kept_without_their_words(tmp_path):
    _side(tmp_path)
    chat_mirror.typed(tmp_path, "s", "private words")
    kept = tmp_path / ".space" / "run" / "chat-mirror" / "typed-s.json"
    assert "private" not in kept.read_text() and kept.stat().st_mode & 0o777 == 0o600


MAIL = "[lodge] mail for alpha: fetch your inbox"


@pytest.mark.parametrize("prompt", [
    "half a dra" + MAIL,  # pasted behind a draft: no space between
    MAIL + "\n<system-reminder>a hook's note</system-reminder>",
    "<task-notification>x</task-notification>\n" + MAIL + " " + MAIL,
    MAIL.replace("mail for", "mail\u200b\x07 for"),  # and the other way round, below
])
def test_a_line_of_the_lodge_is_known_beside_other_words(tmp_path, prompt):
    side, send, _ = _side(tmp_path)
    for _ in range(prompt.count(MAIL) or 1):
        chat_mirror.typed(tmp_path, "s", MAIL)
    send(prompt)
    assert side.chats.lines == []
    send(MAIL)  # it was forgotten: now it is typed by the owner
    assert side.chats.lines == [("human", MAIL)]


def test_a_line_with_characters_the_terminal_drops_is_known_a_day_long(tmp_path, monkeypatch):
    side, send, _ = _side(tmp_path)
    now = time.time()
    monkeypatch.setattr(chat_mirror.time, "time", lambda: now)
    chat_mirror.typed(tmp_path, "s", "go\u200b on\x1b[ \ufeffplease")
    now += 7200  # queued behind a long turn
    send("go on[ please")
    assert side.chats.lines == []
    for n in range(chat_mirror.MOST + 5):
        chat_mirror.typed(tmp_path, "s", f"line {n}")
    kept = json.loads((tmp_path / ".space" / "run" / "chat-mirror" / "typed-s.json").read_text())
    assert len(kept) == chat_mirror.MOST and kept[-1][2] == chat_mirror._mark(f"line {chat_mirror.MOST + 4}")


def test_words_that_only_look_like_the_lodges_stay_the_owners(tmp_path):
    side, send, _ = _side(tmp_path)
    chat_mirror.typed(tmp_path, "s", "yes")  # too short to be looked for in a prompt
    chat_mirror.typed(tmp_path, "s", MAIL)
    said = ["oh yes do that", MAIL + "es", "what does [message from alpha] mean?"]
    for text in said:
        send(text)
    assert [text for _, text in side.chats.lines] == said


@pytest.mark.parametrize("before", ["", "  \n", "<system-reminder>x</system-reminder>\n"])
def test_another_wolts_message_is_not_the_owners_though_nobody_noted_it(tmp_path, before):
    side, send, _ = _side(tmp_path)
    send(before + "[message from alpha, session=alpha-x]\nhello")
    send(before + "[spawned by alpha]\nhello")
    assert side.chats.lines == []
