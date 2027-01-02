"""The inbox flow end to end at its real seams: an owner's Telegram message through
ChatLodge into the Store, the post-commit wake under the agent's lifecycle lock, a
fresh session started with its native locator, a later message hinted to that
session's current attempt, then the agent's own fetch and ack through the real CLI.
Only tmux and the engine's native transport are fake."""

import asyncio
import json
import sys
import types
from pathlib import Path

import pytest

from inbox_support import limits, rows
from test_chat_lodge_inbox import ROOT  # noqa: F401 (puts container/ on the path for chat_lodge)
from test_inbox_api import _cli, client, server, store  # noqa: F401 (fixtures)

import inbox

import inbox_wake
import sessions
from session_runtime import RuntimeHandle

OWNER, CHAT = "111", "4242"


@pytest.fixture
def flow(tmp_path, monkeypatch, store, server):
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "external")  # auto policy, whatever ran before
    import chat_lodge
    import connector_registry
    (tmp_path / ".space").mkdir(exist_ok=True)
    (tmp_path / "woltspace.json").write_text(json.dumps({"inbox": {"enabled": True, "native_hints": True}}))
    monkeypatch.setattr(sessions, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(inbox, "LIMITS", store.limits)
    seen = types.SimpleNamespace(spawned=[], hints=[])

    def spawn(name, cwd, command):
        seen.spawned.append(name)
        return RuntimeHandle(woltspace_session_id=name, tmux_session_name=name, pane_id="%1")

    def live(wolt, registry=None):
        running = [r for r in sessions.SessionRegistry(tmp_path).records(wolt=wolt)
                   if r.get("status") == "running" and r.get("runtime") and not r.get("launching")]
        return running[-1]["name"] if running else None

    def deliver(record, hint):
        seen.hints.append((record["name"], record["attempt"], record["native"]["attempt"], hint))
        return "submitted", "ok"
    for module, name, value in [
        (sessions, "_tmux_spawn", spawn), (sessions, "harness_install_problem", lambda *a, **k: None),
        (sessions, "ensure_site", lambda wolt: None), (sessions, "get_tunnel_url", lambda: ""),
        (sessions, "resolve_active_session", live), (sessions, "_tmux_alive", lambda data: False),
        # the wake's own probe of a session mail is for: a published attempt has its agent
        (inbox_wake, "_gone", lambda registry, wolt, name: False),
        (inbox_wake, "_schedule", inbox_wake._run),  # the wake inline, for a deterministic test
        (chat_lodge, "message_session", lambda *a, **k: pytest.fail("pasted into a session")),
        (chat_lodge, "start_claude_session", lambda **k: pytest.fail("started outside the wake")),
        (chat_lodge, "dog_available", lambda: False), (chat_lodge, "_bot_log", lambda *a: None),
    ]:
        monkeypatch.setattr(module, name, value)
    monkeypatch.setitem(sys.modules, "native_adapters", types.SimpleNamespace(
        prepare=lambda root, name, harness, attempt: {
            "kind": harness, "addr": str(root / ".space" / name / attempt), "attempt": attempt},
        retire=lambda locator: None, deliver=deliver))
    side = chat_lodge.ChatLodge(connector_registry.spec("telegram"), [OWNER])
    side._save_chat_state(CHAT, {"active_wolt": "pal", "active_session": ""})
    return types.SimpleNamespace(side=side, seen=seen, root=tmp_path, store=store, api=server)


def say(flow, event_id, text):
    class Out:
        said = []

        async def say(self, reply, photo=None):
            self.said.append(reply.text)
    out = Out()
    asyncio.run(flow.side.handle({"id": event_id, "sender": OWNER, "kind": "message",
                                  "route": {"chat_id": CHAT}, "body": {"text": text}}, out))
    return out.said


def test_telegram_to_a_woken_session_to_its_own_fetch_and_ack(flow, monkeypatch):
    import inbox_notice
    lines = []  # what the lodge's /notify would get: the owner's one line per message
    monkeypatch.setattr(inbox_notice, "_call", lambda method, path, body=None: (
        lines.append(body) if method == "POST" else None))
    assert say(flow, "e1", "first") == []  # no line at admission: the wake answers
    (name,) = flow.seen.spawned  # no session: exactly one fresh start, by the wake
    to_chat = {"adapter": "telegram", "chat_id": CHAT, "session": ""}
    assert lines == [{**to_chat, "message": f"🪵 {name} notified\n{name}"}]
    record = sessions.SessionRegistry(flow.root).get(name, check_alive=False)
    assert record["prompt"] == inbox_wake.START.format(sender=" from your human")[:500] and record["native"]["attempt"] == record["attempt"]
    assert "launching" not in record

    say(flow, "e2", "second")
    assert flow.seen.spawned == [name]  # the live session is hinted, never a second worker
    assert lines[1:] == [{**to_chat, "message": f"🪵 {name} notified\n{name}"}]  # its own one line
    # one pickup after the fresh session's publication, then one for the new mail
    assert len(flow.seen.hints) == 2
    (hinted, attempt, native_attempt, hint) = flow.seen.hints[-1]
    assert (hinted, attempt) == (name, native_attempt) and "woltspace inbox fetch" in hint
    assert "first" not in hint and "second" not in hint
    assert [s for s, in rows(flow.root, "SELECT state FROM inbox_messages")] == ["queued", "queued"]

    token = inbox.Store(flow.root, limits(name_chars=64)).grant(name, "pal")  # as run-session.sh does
    fetched = _cli(flow.api, "fetch", token=token)
    got = json.loads(fetched.stdout)
    assert fetched.returncode == 0 and "]: first\n" in got["body"]
    assert _cli(flow.api, "ack", str(got["seq"]), str(got["claim"]), token=token).returncode == 0
    assert [s for s, in rows(flow.root, "SELECT state FROM inbox_messages ORDER BY seq")] == [
        "acknowledged", "queued"]


def test_with_the_real_adapters_only_the_current_attempt_gets_the_hint(flow, monkeypatch):
    monkeypatch.delitem(sys.modules, "native_adapters")
    monkeypatch.setattr(inbox_wake, "log", types.SimpleNamespace(
        info=lambda *a: flow.seen.hints.append(a[-2:]), exception=print, warning=print))
    import native_adapters
    say(flow, "e1", "first")
    (name,) = flow.seen.spawned
    old = sessions.SessionRegistry(flow.root).get(name, check_alive=False)["native"]
    native_adapters.write_ready(old["addr"], {"attempt": old["attempt"], "kind": old["kind"],
                                               "armed_at": __import__("time").time()})
    say(flow, "e2", "second")  # the listener is armed but nobody claims: placed, still pending
    assert flow.seen.hints[-1] == ("pending", "placed")
    hint = (Path(old["addr"]) / native_adapters.HINT).read_text()
    assert "woltspace inbox fetch" in hint and "second" not in hint
    sessions.stop_session(name)  # retired before teardown: a late ready write is refused
    assert not native_adapters.write_ready(old["addr"], {"attempt": old["attempt"], "kind": old["kind"]})
    assert native_adapters.deliver({**old, "name": name, "status": "running", "attempt": old["attempt"],
                                    "native": old}, "x") == ("unavailable", "retired")
    assert [s for s, in rows(flow.root, "SELECT state FROM inbox_messages")] == ["queued", "queued"]


def test_fresh_chat_opener_is_waiting_before_its_new_session_starts(flow, monkeypatch):
    import inbox_notice
    calls = []
    monkeypatch.setattr(inbox_notice, "_call", lambda method, path, body=None: calls.append(body) if method == "POST" else None)
    # There is already an active session for this wolt; the fresh chat must not use it.
    say(flow, "existing", "earlier")
    old = flow.seen.spawned[0]
    flow.side._save_chat_state(CHAT, {})
    class Out:
        async def say(self, reply, photo=None):
            pass
    event = {"id": "opener", "sender": OWNER, "kind": "message", "route": {"chat_id": CHAT},
             "body": {"text": "first question", "fresh_wolt": "pal"}}
    asyncio.run(flow.side.handle(event, Out()))
    assert len(flow.seen.spawned) == 2
    new = flow.seen.spawned[-1]
    assert new != old
    row, = rows(flow.root, "SELECT session, state FROM inbox_messages WHERE key=?", "fresh-chat:" + __import__("hashlib").sha256(b"opener").hexdigest()[:28])
    assert row == (new, "queued")
    record = sessions.SessionRegistry(flow.root).get(new, check_alive=False)
    assert "woltspace inbox fetch" in record["prompt"]
    token = inbox.Store(flow.root, limits(name_chars=64)).grant(new, "pal")
    got = json.loads(_cli(flow.api, "fetch", token=token).stdout)
    assert "first question" in got["body"]
    assert _cli(flow.api, "ack", str(got["seq"]), str(got["claim"]), token=token).returncode == 0


def test_ack_rewakes_mail_already_covered_by_an_earlier_hint(flow):
    say(flow, "lag1", "first")
    say(flow, "lag2", "second")
    name = flow.seen.spawned[0]
    token = inbox.Store(flow.root, limits(name_chars=64)).grant(name, "pal")
    got = json.loads(_cli(flow.api, "fetch", token=token).stdout)
    before = len(flow.seen.hints)
    assert _cli(flow.api, "ack", str(got["seq"]), str(got["claim"]), token=token).returncode == 0
    assert len(flow.seen.hints) == before + 1
    assert "until fetch returns nothing (null)" in flow.seen.hints[-1][-1]
    assert _cli(flow.api, "ack", str(got["seq"]), str(got["claim"]), token=token).returncode == 0
    assert len(flow.seen.hints) == before + 1  # a retry does not trigger another hint
    second = json.loads(_cli(flow.api, "fetch", token=token).stdout)
    assert "]: second\n" in second["body"]
    assert _cli(flow.api, "ack", str(second["seq"]), str(second["claim"]), token=token).returncode == 0
    assert len(flow.seen.hints) == before + 1  # empty lanes do not wake
