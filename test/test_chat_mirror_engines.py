"""The chat mirror for engines without Claude's hooks: the shared report, the lodge's own hints, and codex."""

import io
import json
import os
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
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


asks, ends = [], []  # beside what _approvals hands back: each ask's (engine id, whole) and each settled id


def _approvals(tmp_path, monkeypatch, decision, hold=None):
    """CodexApprovals with the chat stood in: ask() answers `decision`, after `hold` is set when one is given."""
    (tmp_path / "woltspace.json").write_text('{"chat_mirror": {"permissions": true}}')
    asked, settled, sent = [], [], []

    def ask(wolts, session, tool, tool_input, request="", whole=True):
        asked.append((tool, tool_input))
        asks.append((request, whole))
        if hold:
            hold.wait(5)
        return decision
    monkeypatch.setattr(chat_mirror, "ask", ask)
    monkeypatch.setattr(chat_mirror, "settled",
                        lambda wolts, session, tool, tool_input, request="": (settled.append((tool, tool_input)),
                                                                              ends.append(request)))
    asks.clear(), ends.clear()
    return launch.CodexApprovals(sent.append, "t1", "pal-x", str(tmp_path)), asked, settled, sent


def _until(check):
    until = time.time() + 5
    while not check() and time.time() < until:
        time.sleep(0.01)
    assert check()


def test_a_codex_approval_is_asked_in_the_chat_and_the_tap_goes_back(tmp_path, monkeypatch):
    for tap, word in (("allow", "accept"), ("deny", "decline")):
        approvals, asked, settled, sent = _approvals(tmp_path, monkeypatch, tap)
        approvals.take({"id": 7, "method": "item/commandExecution/requestApproval",
                        "params": {"threadId": "t1", "command": "touch x", "reason": "why"}})
        _until(lambda: sent)
        assert asked == [("command", {"command": "touch x\nreason: why"})] and asks == [("7:None:", True)]
        assert sent == [{"id": 7, "result": {"decision": word}}] and not settled and not approvals.open


def test_a_codex_request_is_shown_whole_or_left_to_the_terminal(tmp_path, monkeypatch):
    """Everything the request covers is in the chat's text, and one the chat cannot show in full gets no Allow."""
    approvals, asked, _, sent = _approvals(tmp_path, monkeypatch, None)
    ask = "item/commandExecution/requestApproval"
    for n, params in enumerate((
            {"command": "curl x", "cwd": "/w", "networkApprovalContext": {"host": "x.test", "protocol": "https"}},
            {"networkApprovalContext": {"host": "x.test", "protocol": "https"}},
            {"reason": "needs more"},  # no command at all
            {"command": "ls", "kind": "command", "startedAtMs": 5, "commandActions": [{}], "environmentId": "box"},
            {"command": "python3", "kind": "writeStdin"},  # typed into a program that runs: codex does not say what
            {"command": "ls", "additionalPermissions": {"fileSystem": {"write": ["/"]}}},
    )):
        approvals.take({"id": n, "method": ask, "params": {"threadId": "t1", "itemId": "i", **params}})
    approvals.take({"id": 8, "method": "item/fileChange/requestApproval", "params": {"threadId": "t1", "itemId": "f0"}})
    approvals.take({"method": "item/started", "params": {"threadId": "t1", "item": {
        "type": "fileChange", "id": "f1", "changes": [{"path": "/w/a.py"}]}}})
    approvals.take({"id": 9, "method": "item/fileChange/requestApproval",
                    "params": {"threadId": "t1", "itemId": "f1", "grantRoot": "/w"}})
    approvals.take({"method": "item/started", "params": {"threadId": "t1", "item": {
        "type": "fileChange", "id": "f2", "changes": [{"path": "/w/a.py", "diff": "+x", "kind": {"type": "delete"}},
                                                       {"path": "/w/b.py", "kind": {"type": "add"}}]}}})
    approvals.take({"id": 10, "method": "item/fileChange/requestApproval", "params": {"threadId": "t1", "itemId": "f2"}})
    for n, kind in ((11, {"type": "delete"}), (12, {"type": "add"}), (13, None), (14, {"type": "new thing"})):
        approvals.take({"method": "item/started", "params": {"threadId": "t1", "item": {
            "type": "fileChange", "id": f"k{n}", "changes": [{"path": "/w/a.py", "diff": "x", "kind": kind}]}}})
        approvals.take({"id": n, "method": "item/fileChange/requestApproval",
                        "params": {"threadId": "t1", "itemId": f"k{n}"}})
    _until(lambda: len(asked) == 13)
    shown = {request.split(":")[0]: (text, whole) for (_, text), (request, whole) in zip(asked, asks)}
    assert shown["0"] == ({"command": "curl x\nnetwork access: https x.test\nin: /w"}, True)
    assert shown["1"] == ({"command": "network access: https x.test"}, True)
    assert shown["2"] == ({"command": "reason: needs more"}, False)
    assert shown["3"] == ({"command": "ls\nenvironment: box"}, True)
    assert shown["4"][1] is False and shown["5"][1] is False
    assert shown["8"] == ({"file_path": "files"}, False)
    assert shown["9"] == ({"file_path": "/w/a.py\nwrite access to: /w"}, False)
    assert shown["10"] == ({"file_path": "/w/a.py, /w/b.py\ndelete /w/a.py:\n+x"}, False)  # one change is not known
    # the same path and text, another thing done to the file: the chat says which, or offers no Allow
    assert shown["11"] == ({"file_path": "/w/a.py\ndelete /w/a.py:\nx"}, True)
    assert shown["12"] == ({"file_path": "/w/a.py\nadd /w/a.py:\nx"}, True)
    assert shown["13"][1] is False and shown["14"][1] is False
    assert not sent


def test_a_codex_file_change_names_its_files_and_another_threads_request_is_left(tmp_path, monkeypatch):
    approvals, asked, _, sent = _approvals(tmp_path, monkeypatch, "allow")
    approvals.take({"method": "item/started", "params": {"threadId": "t1", "item": {
        "type": "fileChange", "id": "i1", "changes": [
            {"path": "/w/a.py", "diff": "+x = 1", "kind": {"type": "add"}},
            {"path": "/w/b.py", "diff": "-y = 2", "kind": {"type": "update", "move_path": "/w/c.py"}}]}}})
    approvals.take({"id": 1, "method": "item/fileChange/requestApproval", "params": {"threadId": "other", "itemId": "i1"}})
    approvals.take({"id": 2, "method": "item/fileChange/requestApproval", "params": {"threadId": "t1", "itemId": "i1"}})
    _until(lambda: sent)
    assert asked == [("file change", {
        "file_path": "/w/a.py, /w/b.py\nadd /w/a.py:\n+x = 1\nupdate, moved to /w/c.py: /w/b.py:\n-y = 2"})]
    assert sent[0]["id"] == 2 and asks[-1][1] is True  # the change itself is shown: it may be allowed from the chat


def test_a_codex_approval_the_terminal_answered_leaves_the_chat_and_takes_no_tap(tmp_path, monkeypatch):
    hold = threading.Event()
    approvals, asked, settled, sent = _approvals(tmp_path, monkeypatch, "allow", hold)
    approvals.take({"id": 7, "method": "item/commandExecution/requestApproval",
                    "params": {"threadId": "t1", "command": "touch x"}})
    _until(lambda: asked)
    approvals.take({"method": "serverRequest/resolved", "params": {"threadId": "t1", "requestId": 7}})
    _until(lambda: settled)
    assert settled == [("command", {"command": "touch x"})] and ends == ["7:None:"]
    hold.set()  # a tap that crossed the terminal's answer
    time.sleep(0.2)
    assert not sent
    hold.clear()
    approvals.take({"id": 8, "method": "item/commandExecution/requestApproval",
                    "params": {"threadId": "t1", "command": "ls"}})
    _until(lambda: len(asked) == 2)
    approvals.close()  # the connection is over: what was open goes
    _until(lambda: len(settled) == 2)
    assert settled[-1] == ("command", {"command": "ls"})
    hold.set()


def test_a_late_codex_waiter_does_not_take_a_newer_request_with_its_number(tmp_path, monkeypatch):
    approvals, asked, settled, sent = _approvals(tmp_path, monkeypatch, None)
    first, second = threading.Event(), threading.Event()

    def ask(wolts, session, tool, tool_input, request="", whole=True):
        asked.append(request)
        (first if request == "7:None:" else second).wait(5)
    monkeypatch.setattr(chat_mirror, "ask", ask)
    ask_7 = {"id": 7, "method": "item/commandExecution/requestApproval", "params": {"threadId": "t1", "command": "ls"}}
    approvals.take(ask_7)
    _until(lambda: asked)
    approvals.close()
    approvals.take({**ask_7, "params": {**ask_7["params"], "itemId": "again"}})  # the number comes again
    _until(lambda: len(asked) == 2)
    first.set()  # the first waiter comes back with no answer
    time.sleep(0.2)
    assert 7 in approvals.open and approvals.open[7][2] == "7:again:"
    second.set()


def test_codex_approvals_are_off_without_the_switch(tmp_path, monkeypatch):
    approvals, asked, _, sent = _approvals(tmp_path, monkeypatch, "allow")
    (tmp_path / "woltspace.json").write_text("{}")
    approvals.take({"id": 7, "method": "item/commandExecution/requestApproval",
                    "params": {"threadId": "t1", "command": "touch x"}})
    time.sleep(0.1)
    assert not asked and not sent and not approvals.wanted()


def test_the_codex_watch_joins_its_thread_while_a_turn_runs(tmp_path, monkeypatch, request):
    from websockets.exceptions import ConnectionClosed
    short = tempfile.TemporaryDirectory(prefix="na")  # codex puts a socket in the attempt's folder
    request.addfinalizer(short.cleanup)
    directory = Path(na.prepare(Path(short.name), "pal-x", "codex", "a1")["addr"])
    monkeypatch.setattr(launch, "JOIN_AGAIN", 0.05)

    class Conn:
        def __init__(self, frames):
            self.frames, self.sent = list(frames), []
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False
        def send(self, raw):
            self.sent.append(json.loads(raw))
        def recv(self, timeout=None):
            if not self.frames:
                raise ConnectionClosed(None, None)
            frame = self.frames.pop(0)
            if frame is None:  # nothing arrives: the watch's own clock runs
                time.sleep(timeout or 0)
                raise TimeoutError
            return json.dumps(frame)
    active = {"method": "thread/status/changed", "params": {"threadId": "t1", "status": {"type": "active"}}}
    frames = [{"id": 2, "result": {"thread": {"status": {"type": "idle"}}}},
              {"id": 3, "error": {"message": "no rollout found"}}, active, None, {"id": 3, "result": {}}, None]
    joins = lambda conn: [m for m in conn.sent if m.get("method") == "thread/resume"]  # noqa: E731
    conn = Conn(frames)
    launch._watch_codex(conn, "t1", directory, "a1", None, None, launch.CodexApprovals(None, "t1", "", str(tmp_path)))
    assert not joins(conn)  # the switch is off
    (tmp_path / "woltspace.json").write_text('{"chat_mirror": {"permissions": true}}')
    conn = Conn(frames)
    launch._watch_codex(conn, "t1", directory, "a1", None, None, launch.CodexApprovals(None, "t1", "pal-x", str(tmp_path)))
    assert joins(conn) == [{"id": 3, "method": "thread/resume", "params": {"threadId": "t1"}}] * 2


def test_a_codex_request_numbered_like_the_watchs_own_calls_is_still_asked(tmp_path, monkeypatch, request):
    """The server numbers its requests 0, 1, 2, 3...: the fourth is not the answer to the watch's third call."""
    from websockets.exceptions import ConnectionClosed
    short = tempfile.TemporaryDirectory(prefix="na")
    request.addfinalizer(short.cleanup)
    directory = Path(na.prepare(Path(short.name), "pal-x", "codex", "a1")["addr"])
    approvals, asked, _, sent = _approvals(tmp_path, monkeypatch, "allow")

    class Conn:
        def __init__(self, frames):
            self.frames = list(frames)
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False
        def send(self, raw):
            sent.append(json.loads(raw))
        def recv(self, timeout=None):
            if not self.frames:
                time.sleep(0.3)  # the answers go out before the connection ends
                raise ConnectionClosed(None, None)
            return json.dumps(self.frames.pop(0))
    ask = lambda n: {"id": n, "method": "item/commandExecution/requestApproval",  # noqa: E731
                     "params": {"threadId": "t1", "command": f"cmd {n}"}}
    frames = [{"id": 2, "result": {"thread": {"status": {"type": "active"}}}}, {"id": 3, "result": {}}, ask(2), ask(3)]
    launch._watch_codex(Conn(frames), "t1", directory, "a1", None, None, approvals)
    assert sorted(a[1]["command"] for a in asked) == ["cmd 2", "cmd 3"]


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
    monkeypatch.setattr(launch, "_opencode_api", lambda plan, method, path, body=None: [])
    launch.observe_opencode({"port": 1}, "ses_1", lambda: next(turns))  # off for the first pass
    assert opened == [] and sent == []
    _on(tmp_path)
    turns = iter([True, False])
    launch.observe_opencode({"port": 1}, "ses_1", lambda: next(turns))
    assert opened == [{"port": 1}] and sent == [("pal-x", "UserPromptSubmit", "hi")]


def _opencode_asks(tmp_path, monkeypatch, decision, hold=None):
    (tmp_path / "woltspace.json").write_text('{"chat_mirror": {"permissions": true}}')
    asked, settled, replies = [], [], []

    def ask(wolts, session, tool, tool_input, request="", whole=True):
        asked.append((tool, tool_input))
        asks.append((request, whole))
        if hold:
            hold.wait(5)
        return decision
    monkeypatch.setattr(chat_mirror, "ask", ask)
    monkeypatch.setattr(chat_mirror, "settled",
                        lambda wolts, session, tool, tool_input, request="": (settled.append((tool, tool_input)),
                                                                              ends.append(request)))
    asks.clear(), ends.clear()
    mirror = launch.OpencodeMirror("ses_1", "pal-x", str(tmp_path), reply=lambda request, word: replies.append((request, word)))
    return mirror, asked, settled, replies


def test_an_opencode_permission_is_asked_in_the_chat_and_the_tap_goes_back(tmp_path, monkeypatch):
    for tap, word in (("allow", "once"), ("deny", "reject")):
        mirror, asked, settled, replies = _opencode_asks(tmp_path, monkeypatch, tap)
        mirror.take(_event("permission.asked", id="per_1", action="bash", resources=["touch x", "ls"]))
        mirror.take(_event("permission.asked", session="ses_other", id="per_9", action="bash", resources=["no"]))
        _until(lambda: replies)
        assert asked == [("bash", {"command": "touch x\nls"})]
        assert replies == [("per_1", word)] and not settled and not mirror.open


def test_an_opencode_permission_the_terminal_answered_leaves_the_chat(tmp_path, monkeypatch):
    hold = threading.Event()
    mirror, asked, settled, replies = _opencode_asks(tmp_path, monkeypatch, "allow", hold)
    mirror.take(_event("permission.asked", id="per_1", action="edit", resources=["a.py"]))
    mirror.take(_event("permission.asked", id="per_1", action="edit", resources=["a.py"]))  # told twice, asked once
    _until(lambda: asked)
    mirror.take(_event("permission.replied", requestID="per_1", reply="once"))
    _until(lambda: settled)
    assert settled == [("edit", {"command": "a.py"})] and len(asked) == 1 and ends == ["0:per_1"]
    hold.set()
    time.sleep(0.2)
    assert not replies  # the tap that crossed it is not sent


def test_opencode_requests_open_before_the_stream_are_asked_and_a_dropped_stream_lets_them_go(tmp_path, monkeypatch):
    hold = threading.Event()
    mirror, asked, settled, replies = _opencode_asks(tmp_path, monkeypatch, "allow", hold)
    mirror.waiting([{"id": "per_1", "sessionID": "ses_1", "action": "bash", "resources": ["ls"]},
                    {"id": "per_2", "sessionID": "ses_other", "action": "bash", "resources": ["no"]}])
    mirror.waiting({"data": None})
    mirror.waiting(None)
    _until(lambda: asked)
    assert asked == [("bash", {"command": "ls"})]
    mirror.close()
    _until(lambda: settled)
    assert settled == [("bash", {"command": "ls"})] and ends == ["0:per_1"]
    # the stream is back and lists it again: a new request for the chat, which the first waiter must not take
    mirror.waiting([{"id": "per_1", "sessionID": "ses_1", "action": "bash", "resources": ["ls"]}])
    _until(lambda: len(asked) == 2)
    assert asks[-1] == ("1:per_1", True) and mirror.open["per_1"][2] == "1:per_1"
    hold.set()


def test_an_opencode_request_with_nothing_to_read_is_left_to_the_terminal(tmp_path, monkeypatch):
    mirror, asked, _, replies = _opencode_asks(tmp_path, monkeypatch, None)
    mirror.take(_event("permission.asked", id="per_1", action="bash"))
    mirror.take(_event("permission.asked", id="per_2", action="bash", resources=["x" * 9000]))
    _until(lambda: len(asked) == 2)
    assert sorted(asks) == [("0:per_1", False), ("0:per_2", True)]  # the long one whole: the chat decides on its size
    assert ("bash", {"command": "x" * 9000}) in asked and not replies


def test_an_opencode_request_shows_its_change_and_all_else_it_says(tmp_path, monkeypatch):
    """The shapes OpenCode 2.4 sends: one patch for each file, those and a diff, a diff alone, or none."""
    mirror, asked, _, _ = _opencode_asks(tmp_path, monkeypatch, None)
    one, two = {"file": "a.py", "status": "modified", "patch": "+x"}, {"file": "b.py", "status": "deleted", "patch": "-y"}
    for n, (action, metadata) in enumerate((
            ("edit", {"files": [one]}), ("edit", {"filepath": "a.py", "diff": "+x-y", "files": [one, two]}),
            ("edit", {"diff": "+x"}), ("edit", None), ("edit", {"files": [one, {"file": "c", "status": "renamed", "patch": ""}]}),
            ("shell", {"reason": "eval"}))):
        mirror.take(_event("permission.asked", id=f"per_{n}", action=action, resources=["a.py"], metadata=metadata,
                           message="look"))
    _until(lambda: len(asked) == 6)
    shown = {request[-1]: (text, whole) for (_, text), (request, whole) in zip(asked, asks)}
    base = {"command": "a.py", "message": "look"}
    assert shown["0"] == ({**base, "diff": "modified a.py:\n+x"}, True)
    assert shown["1"] == ({**base, "diff": "modified a.py:\n+x\ndeleted b.py:\n-y", "details": {"filepath": "a.py"}}, True)
    assert shown["2"] == ({**base, "diff": "+x"}, True)
    assert shown["3"] == (base, False) and shown["4"][1] is False
    assert shown["5"] == ({**base, "details": {"reason": "eval"}}, True)


def test_opencode_permissions_are_off_without_the_switch(tmp_path, monkeypatch):
    mirror, asked, _, replies = _opencode_asks(tmp_path, monkeypatch, "allow")
    (tmp_path / "woltspace.json").write_text("{}")
    mirror.take(_event("permission.asked", id="per_1", action="bash", resources=["ls"]))
    time.sleep(0.1)
    assert not asked and not replies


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
    asked = "\n".join(json.dumps(step) for step in [
        {"step_index": 0, "type": "USER_INPUT", "content": "earlier"},
        {"step_index": 1, "type": "PLANNER_RESPONSE", "content": "an earlier answer"},
        {"step_index": 2, "type": "USER_INPUT", "content": "what is up"}]) + "\n"
    done = asked + ("\n".join(json.dumps(step) for step in [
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
            transcript.write_text(done if transcript.exists() else asked)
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
        {"session": "pal-x", "hook_event_name": "UserPromptSubmit", "prompt": ""},  # a turn, and not the owner's
    ]


def test_an_antigravity_turn_is_the_owners_only_when_it_is_sure(tmp_path, monkeypatch):
    sys.path.insert(0, str(na.ASSETS))
    import antigravity_mirror
    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    transcript = tmp_path / "transcript.jsonl"

    def typed(steps, conversation="a"):
        transcript.write_text("".join(json.dumps({"step_index": n, "type": kind}) + "\n" for n, kind in enumerate(steps)))
        return antigravity_mirror.typed_now({"conversationId": conversation, "transcriptPath": str(transcript)},
                                            str(tmp_path), "pal-x")
    turn = ["USER_INPUT", "PLANNER_RESPONSE"]
    assert not typed(turn)  # the mirror came on in the middle: this input began an earlier turn
    assert typed([*turn, "USER_INPUT"]) and not typed([*turn, "USER_INPUT"])
    assert typed(["USER_INPUT"], "b")  # another conversation, and back: the first one's place is kept
    assert not typed([*turn, "USER_INPUT"])
    transcript.unlink()
    assert not antigravity_mirror.typed_now({"conversationId": "c", "transcriptPath": str(transcript)}, str(tmp_path), "pal-x")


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


def test_the_antigravity_tool_hooks_come_with_the_permissions_switch(tmp_path):
    work = tmp_path / "pal"
    hooks = work / ".agents" / "hooks.json"
    (tmp_path / "woltspace.json").write_text('{"chat_mirror": {"permissions": true}}')
    na._antigravity_mirror_hooks(work, tmp_path)
    entry = json.loads(hooks.read_text())[na.MIRROR_HOOKS]
    assert set(entry) == {"PreToolUse", "PostToolUse"} and entry["PreToolUse"][0]["matcher"] == "*"
    (tmp_path / "woltspace.json").write_text('{"chat_mirror": {"enabled": true, "permissions": true}}')
    na._antigravity_mirror_hooks(work, tmp_path)
    assert set(json.loads(hooks.read_text())[na.MIRROR_HOOKS]) == {"PreInvocation", "Stop", "PreToolUse", "PostToolUse"}


def test_the_antigravity_hook_tells_of_a_tool_and_never_decides(tmp_path, monkeypatch):
    (tmp_path / "woltspace.json").write_text('{"chat_mirror": {"permissions": true}}')
    sys.path.insert(0, str(na.ASSETS))
    import antigravity_mirror
    sent = []
    monkeypatch.setattr(chat_mirror, "_post", lambda wolts, body, timeout: sent.append(body) or {})
    monkeypatch.setenv("WOLTSPACE_WOLT_SESSION", "pal-x")
    monkeypatch.setattr(sys, "argv", ["antigravity_mirror.py", str(tmp_path)])
    for event in ({"hookEventName": "PreToolUse", "toolCall": {"id": "c1", "name": "run_command", "args": {"CommandLine": "touch x"}}},
                  {"hookEventName": "PostToolUse", "toolCall": {"id": "c1", "name": "run_command"}},
                  {"hookEventName": "PreToolUse", "toolCall": None}):
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event)))
        antigravity_mirror.main()
    assert sent[0] == {"session": "pal-x", "hook_event_name": "PermissionNotice", "tool_name": "run_command",
                       "tool_input": {}, "waits": antigravity_mirror.DIALOG}
    assert sent[1]["hook_event_name"] == "PostToolUse" and sent[2]["tool_name"] == "a tool"
    out = _agy(tmp_path, {"hookEventName": "PreToolUse", "toolCall": {"name": "run_command", "args": {"CommandLine": "ls"}}})
    assert out.stdout.strip() == "{}" and out.returncode == 0  # no decision: Antigravity's own dialog decides


def test_claudes_settings_get_only_hook_events_claude_knows(tmp_path):
    """An event of ours in Claude's settings stops the session at a settings error before its first turn."""
    hooks = chat_mirror.settings_with_hooks(tmp_path, {})["hooks"]
    assert set(hooks) == {"UserPromptSubmit", "PermissionRequest", "PostToolUse", "Stop"}
    assert "PermissionNotice" in chat_mirror.EVENTS
