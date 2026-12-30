from types import SimpleNamespace
"""A chat message typed at the session's prompt."""

import asyncio
import json
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "container" / "connectors" / "phone"))
import phone_connector  # noqa: E402
import typing_in  # noqa: E402
from mirror import VIA_PUSH, Mirror  # noqa: E402
from test_chat_mirror import Chats  # noqa: E402

RULE = "─" * 40
BUSY = "  auto mode on · esc to interrupt"


def at(prompt, below="  auto mode on"):
    return f"● hi\n{RULE}\n❯ {prompt}\n{RULE}\n{below}\n"


DIALOG = f"{RULE}\n Do you want to proceed?\n ❯ 1. Yes\n   2. No\n"


class Screen:
    def __init__(self, *screens, claude=True):
        self.screens, self.did, self.is_claude = list(screens), [], claude

    def colours(self, session):
        return self.screens.pop(0) if len(self.screens) > 1 else self.screens[0]

    __call__ = colours

    def claude(self, session):
        return self.is_claude

    def claude_wolt(self, wolt):
        return self.is_claude

    def paste(self, session, text):
        self.did.append(text)

    def key(self, session, key):
        self.did.append("key:" + key)


def side_with(tmp_path, *screens, heard=True, **more):
    (tmp_path / "woltspace.json").write_text('{"chat_mirror": {"enabled": true}}')
    (tmp_path / "db").unlink(missing_ok=True)
    chats = Chats(tmp_path)
    chats.said = lambda c, text, meta: chats.lines.append((text, meta["via"]))
    side = Mirror(chats, tmp_path, Screen(*screens, **more), sleep=lambda s: None)
    if heard:
        side.mark("s")
    return side


def test_typed_at_an_idle_prompt_and_answered_in_the_chat(tmp_path):
    side = side_with(tmp_path, at(""), "")
    assert side.type_in("s", "hello\nthere")
    assert side.screen.did == ["hello\nthere"]
    stop = {"session": "s", "hook_event_name": "Stop", "last_assistant_message": "hi"}
    side.event({"session": "s", "hook_event_name": "UserPromptSubmit", "prompt": "hello\nthere"})
    assert side.chats.lines == []  # not copied back as a line from the terminal
    side.event(stop)
    side.event({"session": "s", "hook_event_name": "UserPromptSubmit", "prompt": "typed at the desk"})
    side.event(stop)
    assert side.chats.lines == [("hi", VIA_PUSH), ("human", "typed at the desk"), ("hi", "terminal")]


def test_a_suggestion_in_the_input_line_is_not_a_draft():
    assert typing_in.idle(at('\x1b[7mT\x1b[0m\x1b[2mry "fix the tests"\x1b[0m'))
    assert typing_in.idle(at("\x1b[38;5;2mx\x1b[0m").replace("x", ""))  # a colour's numbers are not "dim"
    assert not typing_in.idle(at("half a draft\x1b[7m \x1b[0m"))


def test_enter_again_when_it_came_too_early(tmp_path):
    side = side_with(tmp_path, at(""), at("hello"))
    assert side.type_in("s", "hello")
    assert side.screen.did == ["hello", "key:Enter"]


def test_everything_else_goes_as_mail(tmp_path):
    for text in ("", "/clear", "!rm x", "# note", "&x", "ends \\", "look at @sr", "a\x1bb", "x" * 6001):
        side = side_with(tmp_path, at(""))
        assert not side.type_in("s", text), text[:20]
        assert side.screen.did == []
    for screen in (at("half a draft"), DIALOG, "", at("").replace(RULE, "")):
        side = side_with(tmp_path, screen)
        assert not side.type_in("s", "hello"), screen
        assert side.screen.did == []
    assert not side_with(tmp_path, at(""), claude=False).type_in("s", "hello")  # another engine's screen
    assert not side_with(tmp_path, at(""), heard=False).type_in("s", "hello")  # no hooks to bring the answer back
    assert side_with(tmp_path, at(""), heard=False).type_in("s", "hello", new=True)  # just launched with them
    side = side_with(tmp_path, at(""))
    (tmp_path / "woltspace.json").write_text("{}")
    assert not side.type_in("s", "hello")


def test_only_the_owners_own_plain_words_are_typed():
    sent, typed = [], []
    chat = {"thread": "t", "wolt": "w", "session": "w-1", "chosen": True}

    class Side:
        ok = True

        def type_in(self, session, text, new=False):
            typed.append((session, text))
            if self.ok is None:
                raise OSError
            return self.ok

    async def send(*args):
        sent.append(args)

    side = Side()

    def go(email="me@example.com"):
        sent.clear()
        typed.clear()
        with mock.patch.multiple(phone_connector, send_event=send, mirror=lambda: side, guide_hint=lambda s: "",
                                 member_now=lambda c: True, chat=lambda t: chat, owners=lambda: ["me@example.com"],
                                 CLIENT=mock.Mock(welcome={"features": []})):
            asyncio.run(phone_connector._hand_in(chat, {"id": "i", "email": email, "text": "hello"}))
        return len(typed), len(sent)

    assert go() == (1, 0)
    assert go(email="guest@example.com") == (0, 1)
    side.ok = False
    assert go() == (1, 1)
    side.ok = None
    with mock.patch.object(phone_connector.log, "exception"):
        assert go() == (1, 1)


def test_typed_while_a_turn_runs_and_that_answer_reaches_the_chat(tmp_path):
    side = side_with(tmp_path, at("", BUSY), at("", BUSY))
    side.event({"session": "s", "hook_event_name": "UserPromptSubmit", "prompt": "typed at the desk"})
    assert side.type_in("s", "and this from the phone")
    side.event({"session": "s", "hook_event_name": "Stop", "last_assistant_message": "first"})
    side.event({"session": "s", "hook_event_name": "UserPromptSubmit", "prompt": "and this from the phone"})
    side.event({"session": "s", "hook_event_name": "Stop", "last_assistant_message": "second"})
    assert side.chats.lines == [("human", "typed at the desk"), ("first", VIA_PUSH), ("second", VIA_PUSH)]


def test_a_long_message_claude_reports_in_tags_is_not_copied_back(tmp_path):
    side = side_with(tmp_path, at(""), "")
    text = "many words " * 200
    assert side.type_in("s", text.strip())
    prompt = f'\n\n<pasted_content id="4c97">\n{text.strip()}\n</pasted_content id="4c97">\n'
    side.event({"session": "s", "hook_event_name": "UserPromptSubmit", "prompt": prompt})
    side.event({"session": "s", "hook_event_name": "Stop", "last_assistant_message": "hi"})
    assert side.chats.lines == [("hi", VIA_PUSH)]


def test_a_new_chats_first_message_is_typed_once_its_session_is_up():
    sent, tries = [], []
    chat = {"thread": "t", "wolt": "w"}

    class Side:
        ready = 3

        def would_type(self, wolt, text):
            return True

        def type_in(self, session, text, new=False):
            tries.append((session, text))
            assert new
            return len(tries) == self.ready

    async def send(kind, route, sender, body, eid):
        sent.append((kind, body.get("name"), "fresh_wolt" in body))
        if body.get("name") == "new":
            chat["session"] = "w-1"

    async def no_wait(seconds):
        pass

    side = Side()
    # As the page leaves it: the route was planned when the message was sent, with no session yet.
    with phone_connector.db() as conn:
        conn.execute("delete from delivery_routes where n=990001")
        conn.execute("insert into delivery_routes values(?,?,?)",
                     (990001, "t", json.dumps({"next": None, "session": None, "choices": None})))

    def go():
        sent.clear()
        tries.clear()
        chat.clear()
        chat.update(thread="t", wolt="w")
        with mock.patch.multiple(phone_connector, send_event=send, mirror=lambda: side, guide_hint=lambda s: "",
                                 member_now=lambda c: True, chat=lambda t: chat, keep=lambda t, w, **k: chat.update(k) or chat,
                                 owners=lambda: ["me@example.com"], OPENER_WAIT=5,
                                 CLIENT=mock.Mock(welcome={"features": ["fresh_chat", "session_follow_guard"]})), \
                mock.patch.object(phone_connector.asyncio, "sleep", no_wait):
            token = phone_connector.DELIVERY_N.set(990001)
            try:
                asyncio.run(phone_connector._hand_in(chat, {"id": "i", "email": "me@example.com", "text": "hello"}))
            finally:
                phone_connector.DELIVERY_N.reset(token)

    go()
    assert sent == [("command", "new", False)] and tries == [("w-1", "hello")] * 3
    side.ready = 0  # never takes it: the message still goes, as mail
    go()
    assert sent == [("command", "new", False), ("message", None, False)] and len(tries) == 5


def test_only_a_claude_wolt_gets_a_typed_opener(tmp_path):
    assert side_with(tmp_path, at("")).would_type("w", "hello")
    assert not side_with(tmp_path, at("")).would_type("w", "/clear")
    assert not side_with(tmp_path, at(""), claude=False).would_type("w", "hello")


def test_a_mirrored_new_chat_is_not_told_to_notify(tmp_path, monkeypatch):
    import connector_registry
    import sessions

    spec = SimpleNamespace(title="The Lodge", codec=SimpleNamespace(from_record=lambda d: "r"),
                           reply_args=lambda route: (["notify", "--to", "phone:r"],))
    monkeypatch.setattr(connector_registry, "spec", lambda name: spec)
    monkeypatch.setattr(sessions, "WOLTS_DIR", tmp_path)
    data = {"adapter": "phone", "harness": "claude", "wolt": "pip"}
    assert "YOUR_REPLY" in sessions._adapter_context(data)  # the mirror is off
    (tmp_path / "woltspace.json").write_text('{"chat_mirror": {"enabled": true}}')
    assert "YOUR_REPLY" not in sessions._adapter_context(data)
    assert "YOUR_REPLY" in sessions._adapter_context({**data, "harness": "codex"})
