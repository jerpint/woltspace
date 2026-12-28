"""A permission button carries its request's code where nobody sees it, and a tap answers only that request."""

import sqlite3
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "container" / "connectors" / "phone"))
from mirror import HIDDEN, PERMISSION_REPLY, TERMINAL_ONLY, WAITING, Mirror, hidden, shows_dialog  # noqa: E402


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
