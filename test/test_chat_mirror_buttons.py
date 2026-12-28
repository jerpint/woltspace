"""A permission button carries its request's code where nobody sees it, and a tap answers only that request."""

import sqlite3
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "container" / "connectors" / "phone"))
from mirror import (HELD, HIDDEN, PERMISSION_REPLY, SETTLED, TERMINAL_ONLY, WAITING, WHOLE, Mirror, hidden,  # noqa: E402
                    operation, shows_dialog)


def test_the_code_does_not_show_and_comes_back_with_the_tap():
    assert len(hidden("d040")) == 8 and set(hidden("d040")) <= set(HIDDEN)
    assert hidden("d040") != hidden("d041")
    assert PERMISSION_REPLY.fullmatch("Allow" + hidden("d040"))[2] == hidden("d040")
    for typed in ("Allow", "deny", "Allow (d040)"):  # words of the owner's own, not a tap
        assert not PERMISSION_REPLY.fullmatch(typed)


class Chats:
    """The connector's storage, as far as a permission needs it."""

    LOCK = threading.RLock()

    def __init__(self, tmp_path):
        self.path, self.lines = tmp_path / "db", []
        with self.db() as c:
            c.execute("create table kv (k primary key, v)")

    def db(self):
        return sqlite3.connect(self.path)

    def chat_for_session(self, session):
        return {"session": "s", "thread": "t", "wolt": "w"} if session == "s" else None

    def said(self, c, text, meta):
        self.lines.append(text)

    def keep(self, *args, **kwargs):
        pass


def screen(session):
    return "─" * 40 + "\n Do you want to proceed?"


def _ask(tmp_path, gone=lambda: False):
    """A permission request held open in its own thread, as the page server holds it."""
    side, got = Mirror(Chats(tmp_path), tmp_path, screen), []
    request = {"session": "s", "hook_event_name": "PermissionRequest", "tool_name": "Bash", "tool_input": {"command": "ls"}}
    thread = threading.Thread(target=lambda: got.append(side.event(request, gone)), daemon=True)
    thread.start()
    until = time.time() + 5
    while not side.chats.lines and time.time() < until:
        time.sleep(0.01)
    allow, deny = side.chats.lines[0].rsplit("buttons: ", 1)[1].split(" | ")
    return side, thread, got, allow, deny


def test_a_tap_answers_the_request_that_asked(tmp_path):
    side, thread, got, allow, deny = _ask(tmp_path)
    chat = side.chats.chat_for_session("s")
    assert side.answer(chat, "s", "go on") and thread.is_alive()  # held back, not typed into the dialog
    assert side.answer(chat, "s", deny)
    thread.join(5)
    assert got == ["deny"]
    assert side.answer(chat, "s", allow) and side.chats.lines[-1] == "That request is no longer open."


def test_a_request_the_terminal_ended_takes_no_tap(tmp_path):
    for end in ({"hook_event_name": "Stop"}, {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"}}):
        (tmp_path / end["hook_event_name"]).mkdir()
        side, thread, got, allow, _ = _ask(tmp_path / end["hook_event_name"])
        side.event({"session": "s", **end})
        thread.join(5)
        assert got == [None]
        side.answer(side.chats.chat_for_session("s"), "s", allow)
        assert side.chats.lines[-1] == "That request is no longer open."
    (tmp_path / "no").mkdir()
    side, thread, got, _, _ = _ask(tmp_path / "no", gone=lambda: True)  # refused in the terminal: the hook was stopped
    thread.join(5)
    assert got == [None] and not WAITING


def test_with_no_hook_waiting_the_chat_says_only_the_terminal_can_answer(tmp_path):
    """A restarted connector: the dialog is still up, and no tap or message can reach it."""
    side, thread, got, allow, _ = _ask(tmp_path, gone=lambda: True)
    thread.join(5)
    side.screen = lambda session: "\u2500" * 30 + "\n Do you want to proceed?\n \u276f 1. Yes"
    chat = side.chats.chat_for_session("s")
    assert side.answer(chat, "s", allow) and side.chats.lines[-1] == TERMINAL_ONLY
    assert side.answer(chat, "s", "go on") and side.chats.lines[-1].startswith("Your message was not sent.")


def test_with_permissions_alone_the_terminal_is_not_copied_into_the_chat(tmp_path):
    (tmp_path / "woltspace.json").write_text('{"chat_mirror": {"permissions": true}}')
    side = Mirror(Chats(tmp_path), tmp_path, screen)
    side.event({"session": "s", "hook_event_name": "Stop", "last_assistant_message": "done"})
    side.event({"session": "s", "hook_event_name": "UserPromptSubmit", "prompt": "typed there"})
    assert side.chats.lines == []


# The bottom of a dialog whose command is longer than the screen: its rule and "Do you want to" are gone.
SCROLLED = """   echo line 58 of a very long command
   echo line 59 of a very long command

 ❯ 1. Yes
   2. Yes, and don't ask again
   3. No

 Esc to cancel · Tab to amend
"""


@pytest.mark.parametrize("screen_text", [SCROLLED, SCROLLED.replace("Esc to cancel", "Esc to\n cancel")])
def test_a_dialog_is_known_by_its_choices_when_its_question_has_scrolled_away(screen_text):
    assert shows_dialog(screen_text)


def test_an_answered_dialog_is_not_seen():
    assert not shows_dialog("● Done.\n" + "─" * 40 + "\n❯ \n" + "─" * 40 + "\n  ? for shortcuts")


def test_an_engine_that_says_when_its_terminal_answered_is_not_checked_on_screen(tmp_path):
    """Codex and its kind: the request is open until the engine says otherwise, whatever the screen shows."""
    side, got = Mirror(Chats(tmp_path), tmp_path, lambda session: "nothing like a dialog"), []
    request = {"session": "s", "hook_event_name": "PermissionRequest", "tool_name": "command",
               "tool_input": {"command": "ls"}, "engine_settles": True}
    thread = threading.Thread(target=lambda: got.append(side.event(request)), daemon=True)
    thread.start()
    until = time.time() + 5
    while not side.chats.lines and time.time() < until:
        time.sleep(0.01)
    allow = side.chats.lines[0].rsplit("buttons: ", 1)[1].split(" | ")[0]
    assert side.answer(side.chats.chat_for_session("s"), "s", allow)
    thread.join(5)
    assert got == ["allow"] and len(side.chats.lines) == 1  # no "check the terminal" line


def _asked(tmp_path, *requests):
    """Requests held open, each in its own thread; the Mirror, and what each got, in order."""
    side, got = Mirror(Chats(tmp_path), tmp_path, screen), [[] for _ in requests]
    base = {"session": "s", "hook_event_name": "PermissionRequest", "tool_name": "command", "engine_settles": True}
    threads = [threading.Thread(target=lambda r=r, g=g: g.append(side.event({**base, **r})), daemon=True)
               for r, g in zip(requests, got)]
    WAITING.clear(), SETTLED.clear(), HELD.clear()  # the module keeps them: nothing of another test's
    for thread in threads:
        lines = len(side.chats.lines)
        thread.start()
        until = time.time() + 5
        while len(side.chats.lines) == lines and thread.is_alive() and time.time() < until:
            time.sleep(0.01)
    return side, threads, got


def test_a_request_the_chat_cannot_show_whole_gets_no_buttons(tmp_path):
    """Never a cut text with Allow under it: the owner would approve what they did not read."""
    long = {"tool_input": {"command": "echo " + "x" * WHOLE}}
    partial = {"tool_input": {"command": "reason: needs more"}, "terminal_only": True}
    whole = {"tool_input": {"command": "echo " + "y" * 3000}}
    side, threads, got = _asked(tmp_path, long, partial, whole)
    for line in side.chats.lines[:2]:
        assert "buttons:" not in line and line.endswith("answer it in the terminal.")
    assert "[... cut]" in side.chats.lines[0] and "[... cut]" not in side.chats.lines[1]
    threads[0].join(5), threads[1].join(5)
    assert got[:2] == [[None], [None]] and len(WAITING) == 1
    assert "y" * 3000 in side.chats.lines[2] and "buttons: Allow" in side.chats.lines[2]
    side.event({"session": "s", "hook_event_name": "Stop"})
    threads[2].join(5)
    assert not WAITING


def test_a_request_shows_all_it_asks_to_do(tmp_path):
    """The decision covers a file's content and an edit's two texts, so they are shown, and count for the limit."""
    write = {"tool_name": "Write", "tool_input": {"file_path": "/w/a.py", "content": "import os\nos.remove('x')\n"}}
    edit = {"tool_name": "Edit", "tool_input": {"file_path": "/w/a.py", "old_string": "safe()", "new_string": "rm()"}}
    big = {"tool_name": "Write", "tool_input": {"file_path": "/w/a.py", "content": "z" * (WHOLE + 1)}}
    side, threads, got = _asked(tmp_path, write, edit, big)
    assert "/w/a.py\ncontent:\nimport os\nos.remove('x')" in side.chats.lines[0] and "buttons: Allow" in side.chats.lines[0]
    assert "old_string: safe()\nnew_string: rm()" in side.chats.lines[1] and "buttons: Allow" in side.chats.lines[1]
    assert "buttons:" not in side.chats.lines[2] and side.chats.lines[2].endswith("answer it in the terminal.")
    side.event({"session": "s", "hook_event_name": "Stop"})
    # an empty value is a thing done too: a file emptied, a text deleted. And nothing of the request is left out.
    assert operation({"file_path": "/w/a.py", "content": ""}) == "/w/a.py\ncontent: (empty)"
    assert operation({"file_path": "/w/a.py", "old_string": "safe()", "new_string": "", "replace_all": False}) == (
        "/w/a.py\nold_string: safe()\nnew_string: (empty)\nreplace_all: false")
    assert operation({"command": "ls", "description": "list", "timeout": 0}) == "ls\ndescription: list\ntimeout: 0"


def test_a_chat_message_is_held_while_only_the_terminal_can_answer(tmp_path):
    """A fresh session, a request too long for buttons, its dialog up: an ordinary message would be its Enter."""
    side, threads, got = _asked(tmp_path, {"tool_input": {"command": "echo " + "x" * WHOLE}, "engine_settles": False})
    threads[0].join(5)
    chat = side.chats.chat_for_session("s")
    side.screen = lambda session: "\u2500" * 30 + "\n Do you want to proceed?\n \u276f 1. Yes"
    assert side.answer(chat, "s", "go on") and side.chats.lines[-1].startswith("Your message was not sent.")
    side.screen = lambda session: "\u276f "  # answered in the terminal
    assert not side.answer(chat, "s", "go on")
    # an engine that tells the end of each request: held by its id, whatever the screen shows
    (tmp_path / "e").mkdir()
    side, threads, got = _asked(tmp_path / "e", {"tool_input": {"command": "why"}, "terminal_only": True, "request_id": "r1"})
    threads[0].join(5)
    chat = side.chats.chat_for_session("s")
    assert side.answer(chat, "s", "go on") and side.chats.lines[-1].startswith("Your message was not sent.")
    side.event({"session": "s", "hook_event_name": "PostToolUse", "tool_name": "command", "request_id": "r1"})
    assert not side.answer(chat, "s", "go on")


def test_the_end_of_one_request_leaves_its_twin_open(tmp_path):
    """Two requests that ask the same thing: the engine's id says which one the terminal answered."""
    same = {"tool_input": {"command": "ls"}}
    side, threads, got = _asked(tmp_path, {**same, "request_id": "a"}, {**same, "request_id": "b"})
    end = {"session": "s", "hook_event_name": "PostToolUse", "tool_name": "command", **same}
    side.event({**end, "request_id": "a"})
    threads[0].join(5)
    assert got[0] == [None] and threads[1].is_alive() and len(WAITING) == 1
    allow = side.chats.lines[1].rsplit("buttons: ", 1)[1].split(" | ")[0]
    assert side.answer(side.chats.chat_for_session("s"), "s", allow)
    threads[1].join(5)
    assert got[1] == ["allow"]


def test_a_request_that_ended_before_it_was_shown_is_not_shown(tmp_path):
    """Its end can overtake it. Buttons put up after that would hold back the owner's messages for a day."""
    WAITING.clear(), SETTLED.clear()
    side = Mirror(Chats(tmp_path), tmp_path, screen)
    same = {"session": "s", "tool_name": "command", "tool_input": {"command": "ls"}, "request_id": "early"}
    side.event({**same, "hook_event_name": "PostToolUse"})
    assert side.event({**same, "hook_event_name": "PermissionRequest", "engine_settles": True}) is None
    assert not side.chats.lines and not WAITING
    assert not side.answer(side.chats.chat_for_session("s"), "s", "hello")  # a message goes through as usual
def test_a_button_left_in_the_chat_can_not_answer_a_later_request(tmp_path, monkeypatch):
    """The code is long, and never one that an open request has. With the same code twice in a row from the
    source of chance, the second request still gets its own, and the first one's old Allow answers nothing."""
    import mirror
    codes = iter(["aaaaaaaaaaaaaaaa", "aaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbb", "aaaaaaaaaaaaaaaa", "cccccccccccccccc"])
    monkeypatch.setattr(mirror.secrets, "token_hex", lambda n: next(codes))
    WAITING.clear()
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    first, thread_a, got_a, allow_a, deny_a = _ask(tmp_path / "a")
    second, thread_b, got_b, allow_b, _ = _ask(tmp_path / "b")  # open at the same time: it is not given the first's code
    assert allow_a != allow_b and len(WAITING) == 2 and len(allow_a) == len("Allow") + 32 <= 40
    chat = first.chats.chat_for_session("s")
    assert first.answer(chat, "s", deny_a)
    thread_a.join(5)
    assert got_a == ["deny"] and thread_b.is_alive()
    assert first.answer(chat, "s", allow_a) and thread_b.is_alive()  # the old Allow: the open request is not answered
    assert first.chats.lines[-1] == "That request is no longer open."
    assert second.answer(chat, "s", allow_b)
    thread_b.join(5)
    assert got_b == ["allow"] and not WAITING
    old = "Allow" + hidden("d040")  # a button of a lodge from before the code grew
    assert PERMISSION_REPLY.fullmatch(old) and first.answer(chat, "s", old)
    assert first.chats.lines[-1] == "That request is no longer open."
