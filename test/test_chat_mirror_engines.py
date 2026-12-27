"""The chat mirror for engines without Claude's hooks: the shared report, the lodge's own hints, and codex."""

import json
import os
import shutil
import socketserver
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest

import chat_mirror
import native_adapters as na

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "container" / "lib" / "native"))
import launch  # noqa: E402


def _on(wolts):
    (wolts / "woltspace.json").write_text('{"chat_mirror": {"enabled": true}}')


def _connector(wolts, got):
    """A stand-in for the Lodge page's connector on its socket; `got` collects each body."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            got.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *args):
            pass
    path = chat_mirror._socket(wolts)
    path.parent.mkdir(parents=True)
    server = socketserver.UnixStreamServer(str(path), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_report_sends_what_the_claude_hook_sends(tmp_path):
    got = []
    server = _connector(tmp_path, got)
    try:
        assert chat_mirror.report(tmp_path, "pal-x", "Stop", "done") is False  # the switch is off
        _on(tmp_path)
        assert chat_mirror.report(tmp_path, "pal-x", "UserPromptSubmit", "hello") is True
        assert chat_mirror.report(tmp_path, "pal-x", "Stop", "done") is True
        assert chat_mirror.report(tmp_path, "pal-x", "PreToolUse", "x") is False  # not one of the two
        assert chat_mirror.report(tmp_path, "", "Stop", "x") is False
    finally:
        server.shutdown()
        server.server_close()
    assert got == [
        ("/hook/mirror", {"session": "pal-x", "hook_event_name": "UserPromptSubmit", "prompt": "hello"}),
        ("/hook/mirror", {"session": "pal-x", "hook_event_name": "Stop", "last_assistant_message": "done"}),
    ]


def test_report_ignores_a_lodge_that_is_down(tmp_path):
    _on(tmp_path)
    assert chat_mirror.report(tmp_path, "pal-x", "Stop", "done", timeout=1) is False


def test_a_hint_handed_to_an_engine_is_the_lodges_line(tmp_path):
    _on(tmp_path)
    native = {"kind": na.KINDS["codex"], "addr": str(na.attempt_dir(tmp_path, "pal-x", "a1"))}
    na._note({"name": "pal-x"}, native, "You have mail.\nFetch your inbox.")
    assert chat_mirror.lodge_typed(tmp_path, "pal-x", "You have mail. Fetch your inbox.") is True
    assert chat_mirror.lodge_typed(tmp_path, "pal-x", "You have mail. Fetch your inbox.") is False  # forgotten
    claude = {"kind": na.KINDS["claude"], "addr": str(na.attempt_dir(tmp_path, "pal-y", "a1"))}
    na._note({"name": "pal-y"}, claude, "You have mail.")  # its hook wraps the hint: nothing to note
    assert chat_mirror.lodge_typed(tmp_path, "pal-y", "You have mail.") is False
    na._note({}, native, "x")  # a record without a name is left alone


def _user(ident, text):
    return {"type": "userMessage", "id": ident, "content": [{"type": "text", "text": text}, {"type": "localImage"}]}


def _agent(text, phase=None):
    return {"type": "agentMessage", "id": text, "text": text, "phase": phase}


def _mirror(tmp_path, monkeypatch):
    _on(tmp_path)
    sent = []
    monkeypatch.setattr(chat_mirror, "report", lambda wolts, session, event, text: sent.append((session, event, text)))
    return launch.CodexMirror("sock", "t1", session="pal-x", wolts_dir=str(tmp_path)), sent


def test_codex_turns_become_the_two_events(tmp_path, monkeypatch):
    mirror, sent = _mirror(tmp_path, monkeypatch)
    old = {"id": "turn-1", "items": [_user("u1", "before the watch"), _agent("old answer")]}
    mirror.take(old, active=False, quiet=True)  # the first look only notes what is there
    assert sent == []
    turn = {"id": "turn-2", "items": [_user("u2", "what is up")]}
    mirror.take(turn, active=True)
    mirror.take(turn, active=True)  # looked at twice: said once
    assert sent == [("pal-x", "UserPromptSubmit", "what is up")]
    turn["items"] += [_agent("thinking aloud", "commentary"), _user("u3", "and hurry"),
                      _agent("the answer", "final_answer"), _agent("a footnote", "commentary")]
    mirror.take(turn, active=False)
    mirror.take(turn, active=False)  # the same end is not said twice
    assert sent[1:] == [("pal-x", "UserPromptSubmit", "and hurry"), ("pal-x", "Stop", "the answer")]


def test_a_codex_turn_with_no_answer_still_ends(tmp_path, monkeypatch):
    mirror, sent = _mirror(tmp_path, monkeypatch)
    mirror.take({"id": "turn-1", "items": [_user("u1", "hi")]}, active=False)
    assert sent == [("pal-x", "UserPromptSubmit", "hi"), ("pal-x", "Stop", "")]
    mirror.take({}, active=False)  # a thread with no turn yet
    assert len(sent) == 2


def test_codex_mirror_never_breaks_the_watch(tmp_path, monkeypatch):
    mirror, sent = _mirror(tmp_path, monkeypatch)
    monkeypatch.setattr(mirror, "newest", lambda: (_ for _ in ()).throw(RuntimeError("gone")))
    mirror.look(active=False)
    assert sent == []
    (tmp_path / "woltspace.json").write_text("{}")  # switched off: the thread is not even read
    monkeypatch.setattr(mirror, "newest", lambda: sent.append("read"))
    mirror.look(active=True)
    assert sent == []


def test_a_new_codex_turn_waits_briefly_for_its_prompt(tmp_path, monkeypatch):
    mirror, sent = _mirror(tmp_path, monkeypatch)
    looks = [{"id": "turn-1", "items": []}, {"id": "turn-1", "items": []}, {"id": "turn-1", "items": [_user("u1", "hi")]}]
    monkeypatch.setattr(mirror, "newest", lambda: looks.pop(0))
    monkeypatch.setattr(launch.time, "sleep", lambda seconds: None)
    mirror.look(active=True)  # the prompt is listed a moment after the turn began
    assert sent == [("pal-x", "UserPromptSubmit", "hi")] and not looks
    monkeypatch.setattr(mirror, "PROMPT_WAIT", 0)
    monkeypatch.setattr(mirror, "newest", lambda: {"id": "turn-2", "items": []})
    mirror.look(active=True)  # never listed: the look ends, the watch goes on
    assert len(sent) == 1


def test_the_opening_prompt_of_any_engine_is_the_lodges_line(tmp_path, monkeypatch):
    import harnesses
    _on(tmp_path)
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    native = {"kind": na.KINDS["codex"], "addr": str(na.attempt_dir(tmp_path, "pal-x", "a1")), "attempt": "a1"}
    monkeypatch.setattr(harnesses, "_with_native", lambda harness, command, native: command)
    harnesses.build_command("codex", "spawn", native, session_name="pal-x", prompt="[boot]\nhello pal")
    assert chat_mirror.lodge_typed(tmp_path, "pal-x", "[boot] hello pal") is True


def _event(kind, session="ses_1", **data):
    return {"type": kind, "data": {"sessionID": session, **data}}


def test_opencode_events_become_the_two_events(tmp_path, monkeypatch):
    _on(tmp_path)
    sent = []
    monkeypatch.setattr(chat_mirror, "report", lambda wolts, session, event, text: sent.append((event, text)))
    mirror = launch.OpencodeMirror("ses_1", session="pal-x", wolts_dir=str(tmp_path))
    for event in [
        {"type": "server.connected", "data": {"stream": "x"}},
        _event("session.inbox.enqueued", item={"type": "user", "payload": {"text": " what is up "}}),
        _event("session.inbox.enqueued", session="ses_other", item={"type": "user", "payload": {"text": "not ours"}}),
        _event("session.inbox.enqueued", item={"type": "synthetic", "payload": {"text": "not a prompt"}}),
        _event("session.execution.started"),
        _event("session.text.ended", text="let me look"),
        _event("session.text.ended", session="ses_other", text="another session"),
        _event("session.text.ended", text="the answer"),
        _event("session.execution.succeeded"),
        _event("session.execution.started"),
        _event("session.execution.interrupted"),  # a run with no text still ends
        {"type": "session.text.ended"}, {}, {"type": "session.inbox.enqueued", "data": None},  # malformed
    ]:
        mirror.take(event)
    assert sent == [("UserPromptSubmit", "what is up"), ("Stop", "the answer"), ("Stop", "")]


def test_the_opencode_observer_reads_the_stream_only_while_the_mirror_is_on(tmp_path, monkeypatch):
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    monkeypatch.setenv("WOLTSPACE_WOLT_SESSION", "pal-x")
    sent, opened, turns = [], [], iter([True, True, False])
    monkeypatch.setattr(chat_mirror, "report", lambda wolts, session, event, text: sent.append((session, event, text)))
    monkeypatch.setattr(launch.time, "sleep", lambda seconds: None)

    def stream(plan):
        opened.append(plan)
        yield _event("session.inbox.enqueued", item={"type": "user", "payload": {"text": "hi"}})
        raise OSError("the stream dropped")
    monkeypatch.setattr(launch, "_opencode_events", stream)
    launch.observe_opencode({"port": 1}, "ses_1", lambda: next(turns))  # off for the first pass
    assert opened == [] and sent == []
    _on(tmp_path)
    turns = iter([True, False])
    launch.observe_opencode({"port": 1}, "ses_1", lambda: next(turns))
    assert opened == [{"port": 1}] and sent == [("pal-x", "UserPromptSubmit", "hi")]


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_the_pi_extension_hands_over_what_is_typed_and_the_last_words(tmp_path):
    got = []
    server = _connector(tmp_path, got)
    directory = na.attempt_dir(tmp_path, "pal-x", "a1")
    directory.mkdir(parents=True)
    driver = tmp_path / "drive.mjs"
    driver.write_text(f"""import ext from {json.dumps(str(na.ASSETS / 'pi_hint.js'))};
const on = {{}};
ext({{ on: (name, fn) => (on[name] = fn), sendMessage: () => {{}} }});
on.input({{ text: " what is up ", source: "interactive" }});
on.input({{ text: "from another extension", source: "extension" }});
on.agent_start();
on.agent_end({{ messages: [{{ role: "user", content: "what is up" }},
  {{ role: "assistant", content: [{{ type: "thinking", thinking: "hm" }}, {{ type: "text", text: "the answer" }}] }},
  {{ role: "assistant", content: [{{ type: "toolCall" }}] }}] }});
on.agent_settled({{ aborted: false }});
on.agent_start();
on.agent_settled({{ aborted: true }});
setTimeout(() => process.exit(0), 600);
""")
    env = {**os.environ, "WOLTSPACE_NATIVE_DIR": str(directory), "WOLTSPACE_NATIVE_ATTEMPT": "a1",
           "WOLTSPACE_WOLT_SESSION": "pal-x"}
    try:
        subprocess.run(["node", str(driver)], capture_output=True, text=True, timeout=20, env=env)
        assert got == []  # the switch is off
        _on(tmp_path)
        out = subprocess.run(["node", str(driver)], capture_output=True, text=True, timeout=20, env=env)
        assert out.returncode == 0, out.stderr
    finally:
        server.shutdown()
        server.server_close()
    assert [body for _, body in got] == [
        {"session": "pal-x", "hook_event_name": "UserPromptSubmit", "prompt": "what is up"},
        {"session": "pal-x", "hook_event_name": "Stop", "last_assistant_message": "the answer"},
        {"session": "pal-x", "hook_event_name": "Stop", "last_assistant_message": ""},
    ]


def _agy(tmp_path, event, env=None):
    return subprocess.run([sys.executable, str(na.ASSETS / "antigravity_mirror.py"), str(tmp_path)],
                          input=json.dumps(event), capture_output=True, text=True, timeout=20,
                          env={**os.environ, "WOLTSPACE_WOLT_SESSION": "pal-x", **(env or {})})


def test_the_antigravity_hook_hands_over_a_turns_start_and_end(tmp_path):
    got = []
    server = _connector(tmp_path, got)
    _on(tmp_path)
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text("\n".join(json.dumps(step) for step in [
        {"step_index": 0, "type": "USER_INPUT", "content": "earlier"},
        {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "an earlier answer"},
        {"step_index": 2, "type": "USER_INPUT", "content": "what is up"},
        {"step_index": 3, "type": "PLANNER_RESPONSE", "tool_calls": [{}]},
        {"step_index": 4, "type": "GENERIC", "content": "tool output"},
        {"step_index": 5, "type": "PLANNER_RESPONSE", "content": " the answer "},
        {"step_index": 6, "type": "SYSTEM_MESSAGE", "content": "a note"}]) + "\nnot json\n")
    common = {"conversationId": "ABC", "transcriptPath": str(transcript), "lastUserInput": " what is up "}
    try:
        for event in [
            {**common, "hookEventName": "PreInvocation", "invocationNum": 0},
            {**common, "hookEventName": "PreInvocation", "invocationNum": 1},  # a later model call of the same turn
            {**common, "hookEventName": "PreToolUse"},
            {**common, "hookEventName": "Stop", "continuationActive": True},  # a Stop hook kept the agent going
            {**common, "hookEventName": "Stop", "terminationReason": "NO_TOOL_CALL"},
            # a turn a message from outside started: lastUserInput still holds the last typed prompt
            {**common, "hookEventName": "PreInvocation", "invocationNum": 0},
        ]:
            out = _agy(tmp_path, event, {"ANTIGRAVITY_CONVERSATION_ID": "abc"})
            assert out.returncode == 0 and out.stdout.strip() == "{}"
        other = _agy(tmp_path, {**common, "hookEventName": "Stop"}, {"ANTIGRAVITY_CONVERSATION_ID": "another"})
        broken = subprocess.run([sys.executable, str(na.ASSETS / "antigravity_mirror.py"), str(tmp_path)],
                                input="not json", capture_output=True, text=True, timeout=20)
        assert other.stdout.strip() == broken.stdout.strip() == "{}" and broken.returncode == 0
    finally:
        server.shutdown()
        server.server_close()
    assert [body for _, body in got] == [
        {"session": "pal-x", "hook_event_name": "UserPromptSubmit", "prompt": "what is up"},
        {"session": "pal-x", "hook_event_name": "Stop", "last_assistant_message": "the answer"},
    ]


def test_the_antigravity_hooks_follow_the_switch_and_leave_the_owners_alone(tmp_path):
    work = tmp_path / "pal"
    (work / ".agents").mkdir(parents=True)
    hooks = work / ".agents" / "hooks.json"
    na._antigravity_mirror_hooks(work, tmp_path)  # off, nothing there: nothing is written
    assert not hooks.exists()
    hooks.write_text(json.dumps({"mine": {"Stop": [{"command": "./mine.sh"}]}}))
    _on(tmp_path)
    na._antigravity_mirror_hooks(work, tmp_path)
    data = json.loads(hooks.read_text())
    assert data["mine"] == {"Stop": [{"command": "./mine.sh"}]}
    entry = data[na.MIRROR_HOOKS]
    assert set(entry) == {"PreInvocation", "Stop"} and "antigravity_mirror.py" in entry["Stop"][0]["command"]
    before = hooks.stat().st_mtime_ns
    na._antigravity_mirror_hooks(work, tmp_path)  # already right: not rewritten
    assert hooks.stat().st_mtime_ns == before
    (tmp_path / "woltspace.json").write_text("{}")
    na._antigravity_mirror_hooks(work, tmp_path)
    assert json.loads(hooks.read_text()) == {"mine": {"Stop": [{"command": "./mine.sh"}]}}
    hooks.write_text("[1, 2]")  # not an object: left exactly as it is
    _on(tmp_path)
    na._antigravity_mirror_hooks(work, tmp_path)
    assert hooks.read_text() == "[1, 2]"
