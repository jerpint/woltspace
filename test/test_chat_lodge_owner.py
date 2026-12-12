"""Who counts as the owner of a connector's chats.

Names compare without case ("Ana" in the config, "ana" from the connector), and
a sender the lodge does not know hears that the message was not sent, in the
chat, instead of waiting on an answer that never comes.
"""

import asyncio
import json
import sys
from pathlib import Path

import pytest

from inbox_support import rows, session, wolt

ROOT = Path(__file__).resolve().parents[1]
for part in ("container", "container/lib"):
    sys.path.insert(0, str(ROOT / part))

import connector_protocol as wire  # noqa: E402

CHAT, LIVE = "4242", "pal-live-grove-000001"


class Out:
    def __init__(self):
        self.said = []

    async def say(self, reply, photo=None):
        self.said.append(reply.text)


@pytest.fixture(params=[False, True], ids=["inbox-off", "inbox-on"])
def lodge(request, tmp_path, monkeypatch):
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    import chat_lodge
    import connector_registry
    wolt(tmp_path, "pal")
    (tmp_path / "woltspace.json").write_text(json.dumps({"inbox": {"enabled": request.param}}))
    if request.param:
        session(tmp_path, LIVE)
    side = chat_lodge.ChatLodge(connector_registry.spec("telegram"), ["Ana"])
    calls = {"pasted": [], "spawned": []}
    for name, value in [
        ("message_session", lambda name, text: calls["pasted"].append((name, text)) or {"ok": True, "url": ""}),
        ("start_claude_session", lambda **kw: calls["spawned"].append(kw) or {"name": LIVE}),
        ("notify_admitted", lambda root, status: None),
        ("dog_available", lambda: False),
        ("get_tunnel_url", lambda: ""), ("_bot_log", lambda *a: None),
    ]:
        monkeypatch.setattr(chat_lodge, name, value)
    side._save_chat_state(CHAT, {"active_wolt": "pal", "active_session": LIVE})
    side.root, side.calls, side.queues = tmp_path, calls, request.param
    return side


def handle(side, text, sender):
    out = Out()
    event = {"id": "e1", "sender": sender, "kind": "message", "route": {"chat_id": CHAT}, "body": {"text": text}}
    wire._check_event({"type": "event", **event})
    asyncio.run(side.handle(event, out))
    return out.said


def reached_pal(side):
    if side.queues:
        return [body.decode() for (body,) in rows(side.root, "SELECT body FROM inbox_messages")]
    return [t for _, t in side.calls["pasted"]] + [kw["prompt"] for kw in side.calls["spawned"]]


@pytest.mark.parametrize("sender", ["Ana", "ana", "ANA", " ana "])
def test_the_owner_is_known_whatever_the_case(lodge, sender):
    handle(lodge, "hello pal", sender)
    [text] = reached_pal(lodge)
    assert "hello pal" in text


def test_a_stranger_is_told_and_nothing_is_passed_on(lodge):
    said = handle(lodge, "hello pal", "mallory")
    assert reached_pal(lodge) == []
    assert said == ["🪵 not sent: this lodge does not know you as an owner."]
