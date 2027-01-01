"""A permission request in a group chat: shown there as the asking wolt's, and answered by the tap in that chat."""

import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "container" / "connectors" / "phone"))
from mirror import HOLDING, TAPPED, WAITING  # noqa: E402
from test_phone_group_controls import ME, group_env  # noqa: E402,F401

DIALOG = "\u2500" * 40 + "\n Do you want to proceed?\n \u276f 1. Yes\n Esc to cancel"


@pytest.fixture
def lodge(group_env, monkeypatch):
    mod, request, _ = group_env
    monkeypatch.setattr("mirror.DRAWN", 0)
    monkeypatch.setattr(mod, "lodge_root", lambda: mod.DATA)
    monkeypatch.setattr("mirror.TmuxScreen.__call__", lambda self, session: DIALOG)
    (mod.DATA / "woltspace.json").write_text('{"chat_mirror": {"enabled": true}}')
    for seen in (WAITING, TAPPED):
        seen.clear()
    HOLDING.clear()
    mod.keep("g1", "alpha", members=["alpha", "beta"], lead="alpha", gid="g1")
    mod.keep("g1:alpha", "alpha", parent="g1", session="alpha-s")
    mod.keep("g1:beta", "beta", parent="g1", session="beta-s")
    yield {"mod": mod, "request": request}
    for code in list(WAITING):
        WAITING.pop(code).done.set()


def lines(mod, thread="g1"):
    with mod.db() as c:
        import json

        rows = [json.loads(r[0]) for r in c.execute("select data from messages order by n")]
    return [m for m in rows if m.get("thread") == thread]


def ask(mod, session="beta-s", tool="Bash", tool_input=None):
    got = []
    event = {"session": session, "hook_event_name": "PermissionRequest", "tool_name": tool,
             "tool_input": tool_input or {"command": "ls"}}
    thread = threading.Thread(target=lambda: got.append(mod.mirror().event(event)), daemon=True)
    thread.start()
    until = time.time() + 5
    while not lines(mod) and thread.is_alive() and time.time() < until:
        time.sleep(0.02)
    return thread, got


def buttons(mod):
    return lines(mod)[0]["text"].rsplit("buttons: ", 1)[1].split(" | ")


def tap(env, text, thread="g1"):
    return env["request"]("POST", "/api/messages", {"text": text, "thread": thread, "cid": f"c{time.time_ns()}"})


def test_a_members_request_shows_in_the_group_as_its_own(lodge):
    mod = lodge["mod"]
    ask(mod)
    [line] = lines(mod)
    assert line["wolt"] == "beta" and line["text"].startswith("Permission needed: Bash") and "buttons:" in line["text"]


@pytest.mark.parametrize("which,decision", [(0, "allow"), (1, "deny")])
def test_a_tap_in_the_group_answers_the_one_who_asked_and_wakes_nobody(lodge, which, decision):
    mod = lodge["mod"]
    thread, got = ask(mod)
    assert tap(lodge, buttons(mod)[which])[0] == 200
    thread.join(5)
    assert got == [decision] and mod.CLIENT.events == []


def test_a_tap_from_another_chat_answers_nothing(lodge):
    mod = lodge["mod"]
    mod.keep("g2", "alpha", members=["alpha", "beta"], lead="alpha", gid="g2")
    thread, got = ask(mod)
    assert tap(lodge, buttons(mod)[0], thread="g2")[0] == 200
    thread.join(1)
    assert got == [] and thread.is_alive()


def test_a_one_wolt_chat_of_the_same_session_comes_first(lodge):
    mod = lodge["mod"]
    mod.keep("t1", "beta", session="beta-s")
    event = {"session": "beta-s", "hook_event_name": "PermissionRequest", "tool_name": "Bash", "tool_input": {}}
    assert mod.mirror().event(event, lambda: True) is None
    assert lines(mod) == [] and lines(mod, "t1")


def test_a_wolt_no_longer_in_the_group_says_nothing_there(lodge):
    mod = lodge["mod"]
    mod.keep("g1", "alpha", members=["alpha"])
    event = {"session": "beta-s", "hook_event_name": "PermissionRequest", "tool_name": "Bash", "tool_input": {}}
    assert mod.mirror().event(event) is None and lines(mod) == []


def test_a_question_has_no_card_in_a_group_only_a_line(lodge):
    mod = lodge["mod"]
    asked = {"questions": [{"question": "Which?", "header": "h", "multiSelect": False,
                            "options": [{"label": "a", "description": "x"}, {"label": "b", "description": "y"}]}]}
    event = {"session": "beta-s", "hook_event_name": "PermissionRequest", "tool_name": "AskUserQuestion",
             "tool_input": asked}
    assert mod.mirror().event(event) is None
    [line] = lines(mod)
    assert line["text"] == "A question is waiting in the terminal." and "question" not in line


def test_a_held_group_message_points_to_the_buttons(lodge):
    mod = lodge["mod"]
    ask(mod)
    assert mod.mirror().held(mod.chat("g1:beta"), "beta-s")
    assert "Tap Allow or Deny" in lines(mod)[-1]["text"]


def test_the_other_wolts_are_not_told_about_requests_and_taps(lodge):
    mod = lodge["mod"]
    thread, _ = ask(mod)
    tap(lodge, buttons(mod)[0])
    thread.join(5)
    context = mod.group_context(mod.chat("g1"), mod.chat("g1:alpha"), 10**9)
    assert "Permission needed" not in context and "Allow" not in context


def turn(side, prompt, answer, session="beta-s"):
    side.event({"session": session, "hook_event_name": "UserPromptSubmit", "prompt": prompt})
    side.event({"session": session, "hook_event_name": "Stop", "last_assistant_message": answer})


def test_what_is_typed_in_a_members_terminal_shows_in_the_group(lodge):
    mod = lodge["mod"]
    turn(mod.mirror(), "typed there", "done")
    typed, answer = lines(mod)
    assert typed["kind"] == "human" and typed["text"] == "typed there"
    assert typed["meta"] == {"via": "terminal", "wolt": "beta"}  # the page says whose terminal
    assert answer["wolt"] == "beta" and answer["text"] == "done"
    assert mod.CLIENT.events == []  # it is shown, never delivered: nobody is woken by it
    assert "you (typed to beta in its terminal): typed there" in mod.group_context(mod.chat("g1"), mod.chat("g1:alpha"), 10**9)


def test_a_turn_the_owner_did_not_type_copies_nothing_into_a_group(lodge):
    mod = lodge["mod"]
    mod.keep("g1:beta", "beta", working_until=time.time() + 300)  # handed a group message, by mail
    turn(mod.mirror(), "<task-notification>mail</task-notification>", "nothing to add")
    assert lines(mod) == []
    assert not mod.chat("g1:beta").get("working_until")  # the turn ended: it no longer shows as working


def test_a_wolt_that_posted_to_the_group_itself_is_not_repeated(lodge):
    mod = lodge["mod"]
    side = mod.mirror()
    side.event({"session": "beta-s", "hook_event_name": "UserPromptSubmit", "prompt": "typed there"})
    mod.said(mod.chat("g1:beta"), "my own words", {"via": "notify (message)"})
    side.event({"session": "beta-s", "hook_event_name": "Stop", "last_assistant_message": "done"})
    assert [m["text"] for m in lines(mod)] == ["typed there", "my own words"]
