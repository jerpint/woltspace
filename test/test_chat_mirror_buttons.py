"""A permission button carries its request's code where nobody sees it, and a tap answers only that request."""

import sqlite3
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "container" / "connectors" / "phone"))
from mirror import (HIDDEN, HOLDING, PERMISSION_REPLY, SETTLED, TAPPED, TERMINAL_ONLY, VIA_PUSH, WAITING, WHOLE,  # noqa: E402
                    Mirror, hidden, operation, shows_dialog, visible, waiting_dialog)


@pytest.fixture(autouse=True)
def drawn_at_once(monkeypatch):
    monkeypatch.setattr("mirror.DRAWN", 0)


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
        self.path, self.lines, self.metas, self.closed = tmp_path / "db", [], [], []
        with self.db() as c:
            c.execute("create table kv (k primary key, v)")

    def db(self):
        return sqlite3.connect(self.path)

    def chat_for_session(self, session):
        return {"session": "s", "thread": "t", "wolt": "w"} if session == "s" else None

    def said(self, c, text, meta):
        self.lines.append(text)
        self.metas.append(meta)
        return {"id": len(self.lines) - 1}

    def retext(self, line, text):
        self.closed.append((line, text))

    def keep(self, *args, **kwargs):
        pass


DIALOG, NO_DIALOG = "\u2500" * 40 + "\n Do you want to proceed?\n 1. Yes\n Esc to cancel", "\u276f "


def screen(session):
    return "─" * 40 + "\n Do you want to proceed?"


def _ask(tmp_path, gone=lambda: False):
    """A permission request held open in its own thread, as the page server holds it."""
    side, got = Mirror(Chats(tmp_path), tmp_path, screen), []
    HOLDING.clear()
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
    assert not side.answer(chat, "s", "go on") and side.held(chat, "s")  # held back, not typed into the dialog
    assert side.held(chat, "s") and len(side.chats.lines) == 2 and thread.is_alive()  # and the chat is told once
    assert "open in the terminal. Tap Allow or Deny, or answer there, and" in side.chats.lines[1]
    assert side.answer(chat, "s", deny)
    thread.join(5)
    assert got == ["deny"]
    side.screen = lambda session: NO_DIALOG
    assert side.answer(chat, "s", allow) and side.chats.lines[-1] == "That request is no longer open."


def test_a_request_the_terminal_ended_takes_no_tap(tmp_path):
    for end in ({"hook_event_name": "Stop"}, {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"}}):
        (tmp_path / end["hook_event_name"]).mkdir()
        side, thread, got, allow, _ = _ask(tmp_path / end["hook_event_name"])
        side.event({"session": "s", **end})
        thread.join(5)
        assert got == [None]
        side.screen = lambda session: NO_DIALOG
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
    assert side.held(chat, "s") and side.chats.lines[-1].startswith("Your message waits: ")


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


RULE_LINE = "─" * 40
AGY = "\n".join(["● Ran (touch x)", "Command", RULE_LINE, "Requesting permission for:", "   touch x", "Run this command?",
                 "> 1. Yes, run command", "  2. Yes, and always allow in this conversation", "  4. No, cancel",
                 "  ↑/↓ Navigate · tab Amend", "esc to cancel            Gemini · high · ⚑ 1 needs you"])
AGY_FILE = "\n".join(["  12  +    },", "Allow creation of this file?", "> 1. Yes, allow creation", "  2. No, deny creation",
                      "  ↑/↓ Navigate · f full diff", "esc to cancel     Gemini · high · ⚑ 1 needs you · alt+[ agents"])
QUIET = "● Running (touch x)\n⣷ Running command... 3s\n>\nesc to cancel      Gemini"


def test_a_waiting_dialog_is_read_from_the_bottom_of_the_screen():
    assert waiting_dialog(AGY, "needs you") == "Requesting permission for:\ntouch x\nRun this command?"
    assert waiting_dialog(AGY_FILE, "Needs You").endswith("Allow creation of this file?")
    assert waiting_dialog(QUIET, "needs you") is None and waiting_dialog(AGY, "") is None
    assert waiting_dialog("we said: nobody needs you\n" + "x\n" * 9 + "> 1. Yes", "needs you") is None  # not the status line
    assert waiting_dialog("no choices here\n⚑ 1 needs you", "needs you") is None


def _notice(tmp_path, screens, switch='{"chat_mirror": {"permissions": true}}', session="s"):
    import mirror
    for kept in (mirror.TOOLS, mirror.MARKS, mirror.TOLD):
        kept.clear()
    (tmp_path / "woltspace.json").write_text(switch)
    shown = iter(screens)
    side = Mirror(Chats(tmp_path), tmp_path, lambda session: next(shown, screens[-1]))
    side.event({"session": session, "hook_event_name": "PermissionNotice", "tool_name": "run_command",
                "tool_input": {}, "waits": "needs you"})
    return side


def _settle(side, lines=1):
    until = time.time() + 5
    while len(side.chats.lines) < lines and time.time() < until:
        time.sleep(0.01)
    time.sleep(0.15)


def test_a_dialog_that_only_the_terminal_can_answer_is_told_in_the_chat_once(tmp_path, monkeypatch):
    monkeypatch.setattr("mirror.LOOKS", (0.01, 0.02, 0.03, 0.04))
    side = _notice(tmp_path, [QUIET, AGY, AGY])
    _settle(side)
    told = "Waiting for your approval in the terminal:\n```\nRequesting permission for:\ntouch x\nRun this command?\n```"
    assert side.chats.lines == [told] and "buttons:" not in told
    # tools that run side by side each tell of a tool, and the one dialog is still up: it is not told again
    for _ in range(3):
        side.event({"session": "s", "hook_event_name": "PermissionNotice", "tool_name": "read_file", "waits": "needs you"})
    _settle(side)
    assert side.chats.lines == [told]
    side = Mirror(side.chats, tmp_path, side.screen)  # the page server makes a new one for each request
    side.event({"session": "s", "hook_event_name": "PermissionNotice", "tool_name": "read_file", "waits": "needs you"})
    _settle(side)
    assert side.chats.lines == [told]
    # it was answered; the next tool's dialog comes up after the first one ran
    flicker = iter([QUIET, AGY])  # one screen caught while it was drawn: the dialog that is still up is not told again
    side.screen = lambda session: next(flicker, AGY)
    side.event({"session": "s", "hook_event_name": "PostToolUse", "tool_name": "", "tool_input": {}})
    _settle(side)
    assert side.chats.lines == [told]
    after = iter([QUIET, QUIET, AGY_FILE])
    side.screen = lambda session: next(after, AGY_FILE)
    side.event({"session": "s", "hook_event_name": "PostToolUse", "tool_name": "", "tool_input": {}})
    _settle(side, 2)
    assert len(side.chats.lines) == 2 and "Allow creation of this file?" in side.chats.lines[1]


@pytest.mark.parametrize("dialog", [AGY, "> 1. Yes\n  2. No\n\u2691 1 needs you"])  # the second: no words above its choices
def test_a_dialog_the_chat_was_told_of_holds_its_messages_until_it_is_gone(tmp_path, monkeypatch, dialog):
    import mirror
    monkeypatch.setattr("mirror.LOOKS", (0.01,))
    HOLDING.clear()
    side = _notice(tmp_path, [dialog])
    _settle(side)
    chat = side.chats.chat_for_session("s")
    assert side.held(chat, "s") and side.chats.lines[-1].startswith("Your message waits: ")
    side.event({"session": "s", "hook_event_name": "PostToolUse", "tool_name": "", "tool_input": {}})  # another tool's end
    assert side.held(chat, "s")
    for kept in (mirror.TOOLS, mirror.MARKS, mirror.TOLD, HOLDING):  # the connector starts again
        kept.clear()
    side = Mirror(side.chats, tmp_path, lambda session: dialog)
    assert side.held(chat, "s")
    side.screen = lambda session: QUIET  # answered there, whichever way
    assert not side.held(chat, "s") and not side.pending("s")
    side.screen = lambda session: dialog  # nothing is remembered of it
    assert not side.held(chat, "s")


def test_a_dialog_nobody_has_told_of_yet_holds_the_chat_too(tmp_path, monkeypatch):
    monkeypatch.setattr("mirror.LOOKS", (9,))
    HOLDING.clear()
    side = _notice(tmp_path, [AGY])
    assert side.held(side.chats.chat_for_session("s"), "s") and not side.pending("s")
    side.screen = lambda session: QUIET
    assert not side.held(side.chats.chat_for_session("s"), "s")


def test_a_tool_that_ran_without_a_dialog_says_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr("mirror.LOOKS", (0.01, 0.02, 0.03))
    side = _notice(tmp_path, [QUIET])
    _settle(side)
    assert side.chats.lines == []
    monkeypatch.setattr("mirror.LOOKS", (0.2, 0.3))  # the turn ends before the look: the look gives up
    side.screen = lambda session: AGY
    side.event({"session": "s", "hook_event_name": "PermissionNotice", "tool_name": "run_command", "waits": "needs you"})
    side.event({"session": "s", "hook_event_name": "Stop"})
    time.sleep(0.5)
    assert side.chats.lines == []


def test_the_terminal_is_not_looked_at_without_the_permissions_switch_or_a_mark(tmp_path, monkeypatch):
    monkeypatch.setattr("mirror.LOOKS", (0.01,))
    side = _notice(tmp_path, [AGY], '{"chat_mirror": {"enabled": true}}')
    assert side.tools == {}
    (tmp_path / "woltspace.json").write_text('{"chat_mirror": {"permissions": true}}')
    side.event({"session": "s", "hook_event_name": "PermissionNotice", "tool_name": "run_command"})
    side.event({"session": "s", "hook_event_name": "PostToolUse", "tool_name": "", "tool_input": {}})  # no mark known: no look
    time.sleep(0.1)
    assert side.marks == {} and side.chats.lines == []
def _asked(tmp_path, *requests):
    """Requests held open, each in its own thread; the Mirror, and what each got, in order."""
    side, got = Mirror(Chats(tmp_path), tmp_path, screen), [[] for _ in requests]
    base = {"session": "s", "hook_event_name": "PermissionRequest", "tool_name": "command", "engine_settles": True}
    threads = [threading.Thread(target=lambda r=r, g=g: g.append(side.event({**base, **r})), daemon=True)
               for r, g in zip(requests, got)]
    WAITING.clear(), SETTLED.clear(), HOLDING.clear(), TAPPED.clear()  # the module keeps them: nothing of another test's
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
    assert side.held(chat, "s") and side.chats.lines[-1].startswith("Your message waits: ")
    side.screen = lambda session: "\u276f "  # answered in the terminal
    assert not side.held(chat, "s")
    # an engine that tells the end of each request: held by its id, whatever the screen shows
    (tmp_path / "e").mkdir()
    side, threads, got = _asked(tmp_path / "e", {"tool_input": {"command": "why"}, "terminal_only": True, "request_id": "r1"})
    side.screen = lambda session: ""
    chat = side.chats.chat_for_session("s")
    assert side.held(chat, "s") and "Tap Allow" not in side.chats.lines[-1]
    side.event({"session": "s", "hook_event_name": "PostToolUse", "tool_name": "command", "request_id": "r1"})
    threads[0].join(5)
    assert got == [[None]] and not side.held(chat, "s")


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
    assert not side.held(side.chats.chat_for_session("s"), "s")  # a message goes through as usual


def _button(line, word="Allow"):
    return next(b for b in line.rsplit("buttons: ", 1)[1].split(" | ") if b.startswith(word))


def test_another_tool_that_ends_does_not_end_the_hold(tmp_path):
    """Claude, a request too long for buttons: its dialog is still up when a parallel Read is done."""
    side, threads, got = _asked(tmp_path, {"tool_input": {"command": "x" * (WHOLE + 1)}, "engine_settles": False})
    threads[0].join(5)
    chat, side.screen = side.chats.chat_for_session("s"), lambda session: DIALOG
    side.event({"session": "s", "hook_event_name": "PostToolUse", "tool_name": "Read", "tool_input": {"file_path": "/a"}})
    assert side.held(chat, "s")
    flicker = iter(["", DIALOG])  # a screen caught while it is drawn is not an answered dialog
    side.screen = lambda session: next(flicker)
    assert side.held(chat, "s")
    side.screen = lambda session: NO_DIALOG
    assert not side.held(chat, "s")


def test_a_screen_that_shows_nothing_yet_does_not_end_the_hold(tmp_path, monkeypatch):
    """A request without buttons and id: its dialog is not drawn yet, then the screen cannot be read."""
    monkeypatch.setattr("mirror.DRAWN", 0.5)
    side, threads, _ = _asked(tmp_path, {"tool_input": {"command": "x" * (WHOLE + 1)}, "engine_settles": False})
    chat, side.screen, start = side.chats.chat_for_session("s"), lambda session: NO_DIALOG, time.monotonic()
    assert side.held(chat, "s") and len(side.chats.lines) == 1  # nor is the chat told anything yet
    time.sleep(max(0, start + 0.6 - time.monotonic()))
    side.screen = lambda session: None
    assert side.held(chat, "s") and side.held(chat, "s") and side.pending("s")
    side.screen = lambda session: NO_DIALOG
    assert not side.held(chat, "s")


def test_the_dialog_after_an_answered_one_has_time_to_come_up(tmp_path, monkeypatch):
    monkeypatch.setattr("mirror.DRAWN", 0.5)
    side, threads, got = _asked(tmp_path, {"tool_input": {"command": "x" * (WHOLE + 1)}, "engine_settles": False},
                                {"tool_input": {"command": "ls"}, "engine_settles": False})
    chat = side.chats.chat_for_session("s")
    time.sleep(0.6)
    side.answer(chat, "s", _button(side.chats.lines[1]))
    side.screen = lambda session: NO_DIALOG  # the first is gone, the second is not drawn
    assert side.held(chat, "s")
    time.sleep(0.6)
    side.screen = lambda session: DIALOG
    assert side.held(chat, "s")


def test_a_screen_that_cannot_be_read_is_told_from_a_session_that_is_gone(tmp_path, monkeypatch):
    import mirror
    import session_runtime
    import sessions

    class Runtime:
        shows, exists, panes = "\n", True, ["%1"]

        def capture(self, handle, start):
            if self.shows is None:
                raise OSError("tmux")
            return self.shows

        def session_exists(self, handle):
            return self.exists

        def panes_for_session(self, name):
            return [type("Pane", (), {"pane_id": pane}) for pane in self.panes]
    runtime, record = Runtime(), {"name": "s", "runtime": {"pane_id": "%1"}}
    monkeypatch.setattr(session_runtime, "get_runtime", lambda: runtime)
    monkeypatch.setattr(sessions.SessionRegistry, "get", lambda self, name, check_alive: record)
    look = mirror.TmuxScreen(tmp_path)
    assert look("s") is None  # nothing drawn yet
    runtime.shows = "text"
    assert look("s") == "text"
    runtime.shows, runtime.panes = None, []
    assert look("s") is None
    runtime.exists = None  # tmux did not answer
    assert look("s") is None
    runtime.exists = False
    assert look("s") == ""
    runtime.exists, runtime.panes = True, ["%2"]  # its pane closed, another one is left
    assert look("s") == ""
    record = None
    assert look("s") == ""


def test_an_answer_to_one_of_two_requests_keeps_the_hold(tmp_path):
    side, threads, got = _asked(tmp_path, {"tool_input": {"command": "one"}}, {"tool_input": {"command": "two"}})
    chat = side.chats.chat_for_session("s")
    assert side.answer(chat, "s", _button(side.chats.lines[0]))
    threads[0].join(5)
    assert got[0] == ["allow"] and side.held(chat, "s")
    assert side.answer(chat, "s", _button(side.chats.lines[1], "Deny"))
    threads[1].join(5)
    side.screen = lambda session: DIALOG  # the tap is on its way: a message now would still be this dialog's yes
    assert side.held(chat, "s")
    side.screen = lambda session: NO_DIALOG
    assert got[1] == ["deny"] and not side.held(chat, "s")


@pytest.mark.parametrize("tapped", [True, False])
def test_the_end_of_one_claude_call_leaves_the_same_call_asked_again_open(tmp_path, tapped):
    """Claude gives no id: the call that ended is the one that was tapped, else the one asked first."""
    same = {"tool_input": {"command": "ls"}, "engine_settles": False}
    side, threads, got = _asked(tmp_path, same, same)
    chat, end = side.chats.chat_for_session("s"), {"session": "s", "hook_event_name": "PostToolUse", "tool_name": "command",
                                                   "tool_input": {"command": "ls"}}
    if tapped:
        side.answer(chat, "s", _button(side.chats.lines[0]))
    side.event(end)
    threads[0].join(5)
    assert got == [["allow" if tapped else None], []] and threads[1].is_alive() and side.held(chat, "s")
    side.answer(chat, "s", _button(side.chats.lines[1]))
    threads[1].join(5)
    side.event(end)
    assert got[1] == ["allow"] and not WAITING and not TAPPED.get("s")


def test_a_request_that_ended_elsewhere_loses_its_buttons(tmp_path):
    side, threads, got = _asked(tmp_path, {"tool_input": {"command": "ls"}, "request_id": "r"}, {"tool_input": {"command": "pwd"}})
    side.answer(side.chats.chat_for_session("s"), "s", _button(side.chats.lines[1]))
    side.event({"session": "s", "hook_event_name": "PostToolUse", "tool_name": "command", "request_id": "r"})
    [thread.join(5) for thread in threads]
    assert side.chats.closed == [(0, "Permission needed: command\n```\nls\n```\nThis request is no longer open here.")]


def test_what_would_disguise_a_request_is_written_out(tmp_path):
    odd = "echo \u202e\u2066 rm\u200b x\ry\u00a0z\u3164\ufe0f\U000e0041"
    assert visible(odd) == ("echo <U+202E><U+2066> rm<U+200B> x<U+000D>y<U+00A0>z<U+3164><U+FE0F><U+E0041>")
    assert visible("caf\u00e9 \u4f60\u597d\n\tok \U0001f98a") == "caf\u00e9 \u4f60\u597d\n\tok \U0001f98a"
    side, threads, _ = _asked(tmp_path, {"tool_name": "Ba`sh\n```\nfake\u202e", "tool_input": {"command": odd}},
                              {"tool_name": "t" * 101, "tool_input": {"command": "ls"}, "engine_settles": False},
                              {"tool_input": {"command": "\u200b" * (WHOLE // 2)}, "engine_settles": False})
    assert side.chats.lines[0].startswith("Permission needed: Ba'sh ''' fake<U+202E>\n```\n" + visible(odd) + "\n```\nbuttons:")
    assert "buttons:" not in side.chats.lines[1] and "buttons:" not in side.chats.lines[2]  # too long once written out
    side.event({"session": "s", "hook_event_name": "Stop"})
    [thread.join(5) for thread in threads]


@pytest.mark.parametrize("ends", ["terminal", "watcher"])
def test_a_codex_request_for_the_terminal_holds_the_chat_until_it_is_over(tmp_path, monkeypatch, ends):
    """With permission requests alone, where no end of a turn is told. Codex's own messages, through the real parts."""
    import chat_mirror
    sys.path.insert(0, str(Path(chat_mirror.__file__).parent / "native"))
    import launch
    (tmp_path / "woltspace.json").write_text('{"chat_mirror": {"permissions": true}}')
    side, gone = Mirror(Chats(tmp_path), tmp_path, lambda session: ""), threading.Event()
    WAITING.clear(), SETTLED.clear(), HOLDING.clear()
    monkeypatch.setattr(chat_mirror, "_post", lambda wolts, body, timeout: {"decision": side.event(body, gone.is_set)})
    approvals = launch.CodexApprovals(lambda message: None, "t1", "s", str(tmp_path))
    approvals.take({"id": 7, "method": "item/commandExecution/requestApproval",
                    "params": {"threadId": "t1", "itemId": "i", "kind": "writeStdin", "command": "python3"}})
    until, chat = time.time() + 5, side.chats.chat_for_session("s")
    while not side.chats.lines and time.time() < until:
        time.sleep(0.01)
    assert "buttons:" not in side.chats.lines[0]
    time.sleep(0.1)
    assert side.held(chat, "s")
    if ends == "terminal":
        approvals.take({"method": "serverRequest/resolved", "params": {"threadId": "t1", "requestId": 7}})
    else:
        gone.set()  # its process went away, and the connection with it
    while WAITING and time.time() < until:
        time.sleep(0.01)
    assert not side.held(chat, "s")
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
    first.screen = lambda session: NO_DIALOG
    assert first.answer(chat, "s", allow_a) and thread_b.is_alive()  # the old Allow: the open request is not answered
    assert first.chats.lines[-1] == "That request is no longer open."
    assert second.answer(chat, "s", allow_b)
    thread_b.join(5)
    assert got_b == ["allow"] and not WAITING
    old = "Allow" + hidden("d040")  # a button of a lodge from before the code grew
    assert PERMISSION_REPLY.fullmatch(old) and first.answer(chat, "s", old)
    assert first.chats.lines[-1] == "That request is no longer open."


QUESTION = """ Which one?

\u276f 1. Alpha
     The first one
  2. Beta
     The second one
  3. Type something.
\u2191/\u2193 to navigate \u00b7 enter to select \u00b7 esc to cancel"""
MANY = QUESTION.replace("  3.", "".join(f"  {n}. Other {n}\n     And why\n" for n in range(3, 8)) + "  8.")
PLAN = """ Would you like to proceed?

 \u276f 1. Yes, and use auto mode
   2. Yes, manually approve edits
   3. No, keep planning
 ctrl+g to edit \u00b7 esc to cancel"""
IDLE = "\u25cf 1. Alpha\n  2. Beta\n" + "\u2500" * 40 + "\n\u276f \n" + "\u2500" * 40 + "\n  ? for shortcuts \u00b7 esc to interrupt"
GROUP = {"thread": "slot", "parent": "g", "wolt": "w"}


def test_claudes_question_and_plan_are_dialogs_and_an_idle_prompt_is_not():
    assert shows_dialog(QUESTION) and shows_dialog(MANY) and shows_dialog(PLAN)
    assert not shows_dialog(IDLE) and not shows_dialog("Press enter to select, esc to cancel")


@pytest.mark.parametrize("session, asks, up", [
    ("s", {"tool_name": "AskUserQuestion"}, QUESTION), ("s", {"tool_name": "ExitPlanMode"}, PLAN),
    ("s", {"tool_name": "Bash", "subagent": True}, DIALOG), ("grouped", {"tool_name": "Bash"}, DIALOG)])
def test_a_dialog_for_the_terminal_alone_holds_every_chat_of_its_session(tmp_path, session, asks, up):
    """A question, a plan, a subagent's request, and a session with no chat of its own: no buttons, nobody waits."""
    HOLDING.clear(), WAITING.clear()
    side = Mirror(Chats(tmp_path), tmp_path, lambda session: up)
    asked = {"session": session, "hook_event_name": "PermissionRequest", "tool_input": {}, **asks}
    assert side.event(asked, lambda: not side.chats.closed.append("waited")) is None
    assert not side.chats.closed  # it was never waited on
    told = {"AskUserQuestion": "A question is waiting in the terminal.", "ExitPlanMode": "A plan is waiting in the terminal."}
    line = told.get(asks["tool_name"], "Permission needed: Bash" if "subagent" in asks else None)
    assert not WAITING and [x.split("\n")[0] for x in side.chats.lines] == [line] * (session == "s")
    assert "buttons:" not in str(side.chats.lines)
    push_key = {"AskUserQuestion": "question", "ExitPlanMode": "plan"}.get(asks["tool_name"])
    expected_meta = {"via": VIA_PUSH, "session": "s", **({"push": push_key} if push_key else {})}
    assert side.chats.metas == [expected_meta] * (session == "s")  # a push that shows no words of it
    side.chats.lines.clear()
    for c in (GROUP, {"thread": "t", "wolt": "w"}) * 2:
        assert side.held(c, session)
    assert side.chats.lines == ["Your message waits: a question is open in the terminal. Answer it there, "
                                "and the message is sent after that."] * 2  # each chat is told once
    side.screen = lambda session: IDLE
    assert not side.held(GROUP, session) and not HOLDING


def test_a_subagents_call_does_not_end_the_same_call_of_the_session(tmp_path):
    side, threads, _ = _asked(tmp_path, {"tool_input": {"command": "ls"}, "engine_settles": False})
    end = {"session": "s", "hook_event_name": "PostToolUse", "tool_name": "command", "tool_input": {"command": "ls"}}
    side.event({**end, "subagent": True})
    assert len(WAITING) == 1
    side.event(end)
    threads[0].join(5)
    assert not WAITING


def test_an_antigravity_dialog_holds_a_group_whose_session_has_no_chat(tmp_path, monkeypatch):
    monkeypatch.setattr("mirror.LOOKS", (0.01,))
    HOLDING.clear()
    side = _notice(tmp_path, [AGY], session="grouped")
    until = time.time() + 5
    while not side.pending("grouped") and time.time() < until:
        time.sleep(0.01)
    assert side.pending("grouped") == "needs you" and side.chats.lines == []
    assert side.held(GROUP, "grouped")


def above_box(footer, typed, up=" Bash command\n touch x\n Do you want to proceed?\n   1. Yes\n   2. Yes, and don't ask again\n   3. No"):
    """Claude 2.1.358 with text in its input box, and for a moment after Enter: the dialog is above the box."""
    return "\n".join(["\u2500" * 60, up, "", footer, "  tmux focus-events off \u00b7 add 'set -g focus-events on'",
                      "\u2500" * 40 + " alpha-a-b-1 \u2500", "\u276f\u00a0" + typed, "\u2500" * 60, "  \u23f8 manual mode on"])


DRAFT, LATER = "  Send or clear your message to answer \u00b7 ctrl+s to stash", "  You can answer in a moment"
QUEUED = "Press up to edit queued messages"


@pytest.mark.parametrize("up", [
    above_box(DRAFT, "queued note"), above_box(LATER, QUEUED), above_box(DRAFT, "\n  ".join(["a line"] * 14)),
    above_box(DRAFT, "a line\n  " + "\u2500" * 40 + "\n  another"),  # a rule in the draft is not the box's border
    above_box("  Send or clear your message\n  to answer \u00b7 ctrl+s to\n  stash", "x"),
    above_box(DRAFT, "x").replace(" alpha-a-b-1 ", "\u2500" * 13),  # a session without a name: both borders are plain
    "\u2500" * 60 + "\n Would you like to proceed?\n \u276f 1. Yes\n   2. No\n another footer"])
def test_a_dialog_above_the_input_box_is_seen(up):
    assert shows_dialog(up)


@pytest.mark.parametrize("above", ["\u25cf Do you want to proceed?\n  1. Yes\n  2. No", "\u25cf 1. Yes\n" + LATER])
@pytest.mark.parametrize("typed", ["", "1. Yes\n" + LATER, "1. Yes\n" + LATER + "\n  " + "\u2500" * 40 + "\n  x"])
def test_words_of_a_dialog_in_the_box_or_the_scrollback_are_none(above, typed):
    assert not shows_dialog(above_box("\u273b Crunched for 1s", typed, above))
    assert not shows_dialog(above_box(LATER, typed, "\u25cf Done."))  # the footer's words, and nothing to choose


def test_a_half_typed_draft_does_not_end_the_hold_of_a_dialog_without_buttons(tmp_path):
    HOLDING.clear(), WAITING.clear()
    side = Mirror(Chats(tmp_path), tmp_path, lambda session: above_box(DRAFT, "half a li", QUESTION.rsplit("\n", 1)[0]))
    side.event({"session": "s", "hook_event_name": "PermissionRequest", "tool_name": "AskUserQuestion", "tool_input": {}})
    chat = side.chats.chat_for_session("s")
    assert side.held(chat, "s") and side.pending("s")
    side.screen = lambda session: above_box("\u273b Crunched for 1s", "half a li", "\u25cf Done.")
    assert not side.held(chat, "s")


@pytest.mark.parametrize("up, settles, kept", [
    (DIALOG, False, True), (above_box(LATER, QUEUED), False, True), (None, False, True), (NO_DIALOG, True, True),
    (NO_DIALOG, False, False)])
def test_a_prompt_queued_under_an_open_dialog_keeps_its_buttons(tmp_path, up, settles, kept):
    side, threads, got = _asked(tmp_path, {"tool_input": {"command": "ls"}, "engine_settles": settles})
    side.screen, side.told["s"] = lambda session: up, "a dialog"
    side.event({"session": "s", "hook_event_name": "UserPromptSubmit", "prompt": "and then?"})
    assert (len(WAITING) == 1, side.pending("s"), "s" in side.told) == (kept, kept, kept)
    if kept:
        time.sleep(0.6)
        assert threads[0].is_alive() and not side.chats.closed
    side.event({"session": "s", "hook_event_name": "Stop"})  # the end of the turn ends it whatever the screen shows
    threads[0].join(5)
    assert got == [[None]] and not WAITING and not side.pending("s") and "s" not in side.told


def test_a_prompt_queued_under_a_dialog_without_buttons_keeps_the_hold(tmp_path):
    HOLDING.clear(), WAITING.clear()
    side = Mirror(Chats(tmp_path), tmp_path, lambda session: AGY)
    side.pending("s", "needs you")
    side.event({"session": "s", "hook_event_name": "UserPromptSubmit", "prompt": "x"})
    assert side.pending("s") == "needs you"
    side.screen = lambda session: QUIET
    side.event({"session": "s", "hook_event_name": "UserPromptSubmit", "prompt": "x"})
    assert not side.pending("s")
