"""The connector socket: hello and tokens, receipts and dedup, replies, sends, limits."""

import asyncio
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "container" / "lib"))

import connector_broker as broker_mod  # noqa: E402
import connector_client as client_mod  # noqa: E402
import connector_protocol as wire  # noqa: E402
from connector_contract import Ack, Choice, Reply  # noqa: E402

ROUTE = {"chat_id": "42"}


@pytest.fixture
def run_dir():
    # Unix socket paths are short (104 bytes on macOS): not under pytest's tmp_path.
    path = Path(tempfile.mkdtemp(prefix="wsc", dir="/tmp"))
    yield path / "run"
    shutil.rmtree(path, ignore_errors=True)


def _broker(run_dir, handler, seen=None):
    seen = set() if seen is None else seen

    def dedup(name, event_id):
        key = (name, event_id)
        if key in seen:
            return False
        seen.add(key)
        return True

    broker = broker_mod.Broker(run_dir, dedup)
    broker.add("echo", handler, [("wolt", "pick a wolt")])
    return broker


def _client(run_dir, token, **handlers):
    return client_mod.Client("echo", socket_path=str(broker_mod.socket_path(run_dir, "echo")),
                             token=token, **handlers)


async def _echo(event, out):
    body = event["body"]
    if event["kind"] == "selection":
        await out.ack(Ack("done", alert=False))
        await out.edit(Reply("picked " + body["action"]))
        return
    await out.say(Reply("you said " + body.get("text", ""), ((Choice("again", "again"),),),
                        markdown=True))


def test_hello_welcome_event_receipt_and_say(run_dir):
    async def main():
        broker = _broker(run_dir, _echo)
        await broker.start()
        said = []

        async def on_say(frame):
            said.append(wire.reply_from_wire(frame["reply"]))
        client = _client(run_dir, broker_mod.new_token(run_dir, "echo"), on_say=on_say)
        welcome = await client.connect()
        assert welcome["commands"] == [["wolt", "pick a wolt"]]
        assert set(welcome["features"]) == {"from_wolt", "fresh_chat", "session_follow_guard", "no_replace"}  # what a connector may rely on
        assert await client.event("message", ROUTE, "1", {"text": "hi"}, "e1") == "accepted"
        await broker.drain("echo")
        await client.ping()
        assert said == [Reply("you said hi", ((Choice("again", "again"),),), markdown=True)]
        # The same id again is a duplicate and is not dispatched twice.
        assert await client.event("message", ROUTE, "1", {"text": "hi"}, "e1") == "duplicate"
        await broker.drain("echo")
        await client.ping()
        assert len(said) == 1
        await client.close()
        await broker.stop()
    asyncio.run(main())


def test_selection_gets_ack_and_edit(run_dir):
    async def main():
        broker = _broker(run_dir, _echo)
        await broker.start()
        got = []

        async def on_ack(frame):
            got.append(("ack", wire.ack_from_wire(frame["ack"])))

        async def on_edit(frame):
            got.append(("edit", wire.reply_from_wire(frame["reply"]).text))
        client = _client(run_dir, broker_mod.new_token(run_dir, "echo"), on_ack=on_ack, on_edit=on_edit)
        await client.connect()
        await client.event("selection", ROUTE, "1", {"action": "wolt:pal"}, "e2")
        await broker.drain("echo")
        await client.ping()
        assert got == [("ack", Ack("done", False)), ("edit", "picked wolt:pal")]
        await client.close()
        await broker.stop()
    asyncio.run(main())


def test_a_stale_or_wrong_token_is_refused(run_dir):
    async def main():
        broker = _broker(run_dir, _echo)
        await broker.start()
        old = broker_mod.new_token(run_dir, "echo")
        broker_mod.new_token(run_dir, "echo")  # a newer launch
        with pytest.raises(client_mod.Refused):
            await _client(run_dir, old).connect()
        with pytest.raises(client_mod.Refused):
            await _client(run_dir, "nope").connect()
        await broker.stop()
    asyncio.run(main())


def test_socket_and_token_are_private(run_dir):
    async def main():
        broker = _broker(run_dir, _echo)
        await broker.start()
        broker_mod.new_token(run_dir, "echo")
        assert run_dir.stat().st_mode & 0o777 == 0o700
        assert broker_mod.socket_path(run_dir, "echo").stat().st_mode & 0o777 == 0o600
        assert broker_mod.token_path(run_dir, "echo").stat().st_mode & 0o777 == 0o600
        await broker.stop()
    asyncio.run(main())


def test_a_newer_connection_replaces_the_old(run_dir):
    async def main():
        broker = _broker(run_dir, _echo)
        await broker.start()
        token = broker_mod.new_token(run_dir, "echo")
        first = _client(run_dir, token)
        await first.connect()
        second = _client(run_dir, token)
        await second.connect()
        with pytest.raises(client_mod.Refused):
            await first._read_task
        assert broker.connected("echo")
        await second.close()
        await broker.stop()
    asyncio.run(main())


def test_unreceipted_events_are_resent_after_the_lodge_restarts(run_dir):
    async def main():
        seen = set()
        dispatched = []

        async def record(event, out):
            dispatched.append(event["id"])

        broker = _broker(run_dir, record, seen)
        await broker.start()
        token = broker_mod.new_token(run_dir, "echo")
        client = _client(run_dir, token)
        await client.connect()
        assert await client.event("message", ROUTE, "1", {"text": "a"}, "e1") == "accepted"
        await broker.stop()
        # The lodge is down: the event waits, unreceipted.
        assert await client.event("message", ROUTE, "1", {"text": "b"}, "e2", timeout=0.2) == "pending"
        broker = _broker(run_dir, record, seen)
        await broker.start()
        await client.connect()
        await client.ping()
        await broker.drain("echo")
        assert dispatched == ["e1", "e2"]
        assert not client._unreceipted
        await client.close()
        await broker.stop()
    asyncio.run(main())


def test_send_round_trip_and_failures(run_dir):
    async def main():
        broker = _broker(run_dir, _echo)
        await broker.start()
        sent = []

        async def on_send(frame):
            sent.append((frame["method"], frame["route"], frame["text"]))
            if frame["text"] == "refuse me":
                return {"status": "refused", "error": "Bad Request: no"}
            return {"status": "delivered", "message_id": "9"}
        client = _client(run_dir, broker_mod.new_token(run_dir, "echo"), on_send=on_send)
        await client.connect()
        result = await broker.send("echo", ROUTE, "message", "hello")
        assert result["status"] == "delivered" and result["message_id"] == "9"
        with pytest.raises(broker_mod.SendFailed) as failed:
            await broker.send("echo", ROUTE, "message", "refuse me")
        assert failed.value.status == "refused"
        assert sent == [("message", ROUTE, "hello"), ("message", ROUTE, "refuse me")]
        await client.close()
        await asyncio.sleep(0.05)
        with pytest.raises(broker_mod.ConnectorUnavailable):
            await broker.send("echo", ROUTE, "message", "nobody home")
        await broker.stop()
    asyncio.run(main())


def test_a_bad_frame_closes_the_connection(run_dir):
    async def main():
        broker = _broker(run_dir, _echo)
        await broker.start()
        client = _client(run_dir, broker_mod.new_token(run_dir, "echo"))
        await client.connect()
        client._writer.write(b'{"type":"event","id":"x y"}\n')
        await client._writer.drain()
        await asyncio.wait_for(client._read_task, 2)
        await asyncio.sleep(0.05)
        assert not broker.connected("echo")
        await broker.stop()
    asyncio.run(main())


def test_a_full_queue_answers_failed(run_dir, monkeypatch):
    monkeypatch.setattr(broker_mod, "QUEUE_LIMIT", 1)

    async def main():
        gate = asyncio.Event()

        async def slow(event, out):
            while not gate.is_set():
                await asyncio.sleep(0.01)

        broker = _broker(run_dir, slow)
        await broker.start()
        client = _client(run_dir, broker_mod.new_token(run_dir, "echo"))
        await client.connect()
        assert await client.event("message", ROUTE, "1", {"text": "a"}, "e1") == "accepted"
        assert await client.event("message", ROUTE, "1", {"text": "b"}, "e2") == "failed"
        gate.set()
        await client.close()
        await broker.stop()
    asyncio.run(main())


@pytest.mark.parametrize("frame", [
    {"type": "event", "id": "e", "kind": "message", "route": {"chat_id": "1"}, "sender": "1",
     "body": {"text": "x" * (wire.MAX_TEXT + 1)}},
    {"type": "event", "id": "e", "kind": "teleport", "route": {"chat_id": "1"}, "sender": "1", "body": {}},
    {"type": "event", "id": "e", "kind": "message", "route": {"Chat": "1"}, "sender": "1",
     "body": {"text": "x"}},
    {"type": "event", "id": "e", "kind": "attachment", "route": {"chat_id": "1"}, "sender": "1",
     "body": {"media": "image", "path": "/x", "name": "x", "mime": "image/png", "size": True}},
    {"type": "hello", "v": 2, "name": "echo", "token": "t"},
])
def test_frame_checks_refuse(frame):
    with pytest.raises(wire.FrameError):
        wire.decode(wire.encode(frame) if len(str(frame)) < wire.MAX_FRAME_BYTES else b"",
                    wire.FROM_CONNECTOR)


def test_an_oversized_frame_is_refused():
    with pytest.raises(wire.FrameError):
        wire.encode({"type": "say", "reply": {"text": "x" * wire.MAX_FRAME_BYTES}})


def _wolt_frames_on(run_dir, monkeypatch, features, during=None):
    """A wolt's message and a plain one, handed in before the client is connected (so both wait
    to be sent on connect), then one of each once it is. What the lodge's handler got, and the
    client's answers."""
    monkeypatch.setattr(wire, "FEATURES", features)
    got, out = [], {}

    async def handler(event, out_):
        got.append((event["id"], event["body"].get("from_wolt")))

    async def main():
        broker = _broker(run_dir, handler)
        await broker.start()
        client = _client(run_dir, broker_mod.new_token(run_dir, "echo"))
        waiting = [asyncio.create_task(client.event("message", ROUTE, "1", body, eid, timeout=5))
                   for eid, body in (("w1", {"text": "hi", "from_wolt": "nunu"}), ("h1", {"text": "hi"}))]
        await asyncio.sleep(0.05)  # both are queued: nothing is connected yet
        out["welcome"] = (await client.connect()).get("features")
        out["queued"] = await asyncio.gather(*waiting)
        out["live"] = [await client.event("message", ROUTE, "1", {"text": "again", "from_wolt": "nunu"}, "w2"),
                       await client.event("message", ROUTE, "1", {"text": "again"}, "h2")]
        await broker.drain("echo")
        await client.ping()
        out["left"] = list(client._unreceipted)
        await client.close()
        await broker.stop()
    asyncio.run(main())
    return got, out


def test_a_wolts_message_goes_to_a_lodge_that_names_wolts(run_dir, monkeypatch):
    got, out = _wolt_frames_on(run_dir, monkeypatch, ("from_wolt",))
    assert out["welcome"] == ["from_wolt"]
    assert out["queued"] == out["live"] == ["accepted", "accepted"]
    assert sorted(got) == [("h1", None), ("h2", None), ("w1", "nunu"), ("w2", "nunu")]


def test_a_wolts_message_is_never_sent_to_a_lodge_that_would_read_it_as_the_owners(run_dir, monkeypatch):
    """Not when handed in, and not when what was waiting is sent again on connect: the lodge now
    there may be an older one than the lodge the message was meant for."""
    got, out = _wolt_frames_on(run_dir, monkeypatch, ())
    assert out["welcome"] == []
    assert out["queued"] == out["live"] == ["failed", "accepted"]
    assert sorted(got) == [("h1", None), ("h2", None)]  # the owner's own messages still go
    assert out["left"] == []  # and the refused ones are not kept to try again


def test_send_frame_optional_sender_session():
    frame = dict(type="send", id="s1", method="message", route=ROUTE, text="hello")
    def checked(**extra):
        return wire.decode(wire.encode(dict(frame, **extra)), frozenset({"send"}))
    assert "sender_session" not in checked()
    assert checked(sender_session="pal-test-chat-123456")["sender_session"] == "pal-test-chat-123456"
    with pytest.raises(wire.FrameError):
        checked(sender_session="not an id")


def test_fresh_chat_is_not_sent_to_a_lodge_without_the_feature(run_dir, monkeypatch):
    monkeypatch.setattr(wire, "FEATURES", ("from_wolt",))
    seen = []
    async def handler(event, out):
        seen.append(event)
    async def main():
        broker = _broker(run_dir, handler)
        await broker.start()
        client = _client(run_dir, broker_mod.new_token(run_dir, "echo"))
        await client.connect()
        assert await client.event("message", ROUTE, "1", {"text": "hello", "fresh_wolt": "pal"}, "fresh") == "failed"
        await broker.drain("echo")
        assert seen == []
        await client.close()
        await broker.stop()
    asyncio.run(main())


@pytest.mark.parametrize("body", [
    {"text": "hi", "fresh_wolt": "pal", "group": True},
    {"text": "hi", "fresh_wolt": "pal", "from_wolt": "nunu"},
    {"text": "hi", "fresh_wolt": "pal", "reply_to": {"from_bot": True, "text": "reply"}},
    {"text": "hi", "fresh_wolt": "../pal"},
])
def test_fresh_chat_requires_an_owner_direct_message(body):
    frame = {"type": "event", "id": "e", "kind": "message", "route": ROUTE, "sender": "1", "body": body}
    with pytest.raises(wire.FrameError):
        wire.decode(wire.encode(frame), wire.FROM_CONNECTOR)


def test_guarded_message_is_not_sent_to_a_lodge_without_guard_support(run_dir, monkeypatch):
    monkeypatch.setattr(wire, "FEATURES", ("from_wolt", "fresh_chat"))
    seen = []
    async def handler(event, out):
        seen.append(event)
    async def main():
        broker = _broker(run_dir, handler)
        await broker.start()
        client = _client(run_dir, broker_mod.new_token(run_dir, "echo"))
        await client.connect()
        assert await client.event("message", ROUTE, "1", {"text": "hello", "guard_session": True}, "guarded") == "failed"
        await broker.drain("echo")
        assert seen == []
        await client.close()
        await broker.stop()
    asyncio.run(main())


async def _voice(event, out):
    await out.transcribed("heard it")


def test_a_frame_type_an_older_copy_of_this_file_never_heard_of_is_rejected_not_silently_dropped():
    # Why `transcribed` is opt-in (hello.wants), not sent to every connection: a copy of this file
    # from before this frame type existed has it in neither FROM_LODGE nor _CHECKS. Decoding it the
    # way connector_client._read does (wire.decode(line, wire.FROM_LODGE - {"welcome"})) would raise
    # FrameError there too — caught by _read's except, which then closes the connection in its
    # `finally` (see connector_client.py): not a crash, but a dropped, working connector put offline
    # by a frame it never asked for. Gating by hello.wants means that frame is just never sent to it.
    frame = {"type": "transcribed", "event": "echo:1:m1", "text": "hello"}
    old_from_lodge = wire.FROM_LODGE - {"transcribed"}  # this frame type's whole lifetime-before-now
    with pytest.raises(wire.FrameError):
        wire.decode(wire.encode(frame), old_from_lodge)


def _spy_on_wire_writes(monkeypatch):
    """Every frame type actually written to a connector's socket, server-side — the one place
    "nothing sent" can be checked without depending on how (or whether) a client interprets it."""
    sent = []
    real_write = broker_mod.Broker._write

    async def spy(self, name, frame):
        sent.append(frame.get("type"))
        return await real_write(self, name, frame)
    monkeypatch.setattr(broker_mod.Broker, "_write", spy)
    return sent


def test_a_connector_whose_hello_asks_for_transcripts_gets_them(run_dir, monkeypatch):
    sent = _spy_on_wire_writes(monkeypatch)

    async def main():
        broker = _broker(run_dir, _voice)
        await broker.start()
        heard = []

        async def on_transcribed(frame):
            heard.append(frame["text"])
        client = _client(run_dir, broker_mod.new_token(run_dir, "echo"), on_transcribed=on_transcribed)
        await client.connect()
        assert await client.event("message", ROUTE, "1", {"text": "hi"}, "e1") == "accepted"
        await broker.drain("echo")
        await client.ping()
        assert heard == ["heard it"] and "transcribed" in sent
        await client.close()
        await broker.stop()
    asyncio.run(main())


def test_a_connector_that_does_not_ask_is_sent_nothing(run_dir, monkeypatch):
    sent = _spy_on_wire_writes(monkeypatch)

    async def main():
        broker = _broker(run_dir, _voice)
        await broker.start()
        client = _client(run_dir, broker_mod.new_token(run_dir, "echo"))  # no on_transcribed: did not ask
        await client.connect()
        assert await client.event("message", ROUTE, "1", {"text": "hi"}, "e1") == "accepted"
        await broker.drain("echo")
        await client.ping()
        assert "transcribed" not in sent
        await client.close()
        await broker.stop()
    asyncio.run(main())


def test_an_old_style_hello_with_no_wants_field_at_all_is_sent_nothing(run_dir, monkeypatch):
    # Not the Client class (which, asked nothing, already omits `wants`) but a hand-built hello, to
    # prove the gate is the lodge's own doing and does not depend on a well-behaved client library.
    sent = _spy_on_wire_writes(monkeypatch)

    async def main():
        broker = _broker(run_dir, _voice)
        await broker.start()
        token = broker_mod.new_token(run_dir, "echo")
        reader, writer = await asyncio.open_unix_connection(
            str(broker_mod.socket_path(run_dir, "echo")), limit=wire.MAX_FRAME_BYTES + 1)
        writer.write(wire.encode({"type": "hello", "v": wire.VERSION, "name": "echo", "token": token}))
        await writer.drain()
        wire.decode(await reader.readline(), frozenset({"welcome", "bye"}))
        writer.write(wire.encode({"type": "event", "id": "e1", "kind": "message", "route": ROUTE,
                                  "sender": "1", "body": {"text": "hi"}}))
        await writer.drain()
        await reader.readline()  # the receipt
        await broker.drain("echo")
        assert "transcribed" not in sent
        writer.close()
        await broker.stop()
    asyncio.run(main())
