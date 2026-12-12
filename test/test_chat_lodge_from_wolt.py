"""A wolt's words in the owner's chat reach the chat's wolt as that wolt's.

A connector that runs a chat with several wolts in it hands one wolt's message
to another with body.from_wolt. The turn then says which wolt wrote it, never
"from human", and such an event can only be a message: it picks no wolt, is
never held, is no command, and is not queued at human priority.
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
import inbox  # noqa: E402

OWNER, CHAT, LIVE = "111", "4242", "pal-live-grove-000001"
HEAD = f"[telegram message from wolt nunu (another wolt in this chat, not your human), chat_id={CHAT}]: "


class Out:
    def __init__(self):
        self.said = []

    async def say(self, reply, photo=None):
        self.said.append(reply.text)


@pytest.fixture(params=[False, True], ids=["inbox-off", "inbox-on"])
def lodge(request, tmp_path, monkeypatch):
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    # Imported here: bot.core makes its log folder under the data root on import.
    import chat_lodge
    import connector_registry
    wolt(tmp_path, "pal")
    wolt(tmp_path, "nunu")
    (tmp_path / "woltspace.json").write_text(json.dumps({"inbox": {"enabled": request.param}}))
    if request.param:
        session(tmp_path, LIVE)  # the chat's conversation: mail names a session the lodge knows
    side = chat_lodge.ChatLodge(connector_registry.spec("telegram"), [OWNER])
    calls = {"pasted": [], "spawned": [], "woken": [], "dog": []}
    for name, value in [
        ("message_session", lambda name, text: calls["pasted"].append((name, text)) or {"ok": True, "url": ""}),
        ("start_claude_session", lambda **kw: calls["spawned"].append(kw) or {"name": LIVE}),
        ("notify_admitted", lambda root, status: calls["woken"].append(status)),
        ("dog_available", lambda: calls["dog"].append(1) or True),
        ("get_tunnel_url", lambda: ""), ("_bot_log", lambda *a: None),
    ]:
        monkeypatch.setattr(chat_lodge, name, value)
    side._save_chat_state(CHAT, {"active_wolt": "pal", "active_session": LIVE})
    side.root, side.calls, side.queues = tmp_path, calls, request.param
    return side


def handle(side, body, event_id="e1", sender=OWNER, kind="message"):
    out = Out()
    event = {"id": event_id, "sender": sender, "kind": kind, "route": {"chat_id": CHAT}, "body": body}
    wire._check_event({"type": "event", **event})  # what the socket would refuse, the test refuses
    asyncio.run(side.handle(event, out))
    return out.said


def read_by_pal(side):
    """What pal's session was given, however it got there."""
    if side.queues:
        return [body.decode() for (body,) in rows(side.root, "SELECT body FROM inbox_messages ORDER BY seq")]
    return [text for _, text in side.calls["pasted"]] + [kw["prompt"] for kw in side.calls["spawned"]]


def test_a_wolts_message_is_read_as_that_wolts_not_the_owners(lodge):
    handle(lodge, {"text": "your turn, pal", "from_wolt": "nunu"})
    [text] = read_by_pal(lodge)
    assert text.startswith(HEAD + "your turn, pal\n")
    assert "from human" not in text
    assert "WOLTSPACE_NOTIFY_" in text  # it answers in the chat, as ever
    assert lodge.calls["dog"] == []  # never the dog's


def test_the_chats_own_record_keeps_whose_words_they_were(lodge):
    handle(lodge, {"text": "your turn, pal", "from_wolt": "nunu"})
    handle(lodge, {"text": "and from me"}, event_id="e2")
    lodge._save_chat_state(CHAT, {"active_wolt": "pal"})  # and when a session is started for it
    handle(lodge, {"text": "wake up, pal", "from_wolt": "nunu"}, event_id="e3")
    said = [json.loads(line) for line in lodge._history_file(CHAT).read_text().splitlines()]
    assert [m["content"] for m in said if m["role"] == "user"] == [
        "[from wolt nunu] your turn, pal", "and from me", "[from wolt nunu] wake up, pal"]


def test_it_is_not_queued_at_human_priority(lodge):
    handle(lodge, {"text": "your turn, pal", "from_wolt": "nunu"})
    if lodge.queues:
        assert rows(lodge.root, "SELECT priority FROM inbox_messages") == [(inbox.AGENT,)]
    handle(lodge, {"text": "and from me"}, event_id="e2")
    if lodge.queues:
        assert rows(lodge.root, "SELECT priority FROM inbox_messages ORDER BY seq") == [(inbox.AGENT,), (inbox.HUMAN,)]
    assert any("message from human" in text for text in read_by_pal(lodge))


def test_a_session_started_for_it_opens_with_whose_words_they_are(lodge):
    lodge._save_chat_state(CHAT, {"active_wolt": "pal"})
    handle(lodge, {"text": "wake up, pal", "from_wolt": "nunu"})
    [text] = read_by_pal(lodge)
    assert HEAD + "wake up, pal" in text and "from human" not in text


def test_it_picks_no_wolt_and_is_never_held(lodge):
    lodge._save_chat_state(CHAT, {})
    assert handle(lodge, {"text": "anyone?", "from_wolt": "nunu"}) == []  # no picker, no "waiting"
    assert read_by_pal(lodge) == [] and lodge.calls["dog"] == []
    assert lodge._load_chat_state(CHAT) == {}


def test_a_wolt_the_lodge_doesnt_have_writes_nothing(lodge):
    assert handle(lodge, {"text": "hi", "from_wolt": "ghost"}) == []
    assert read_by_pal(lodge) == []


def test_the_chat_must_still_be_the_owners(lodge):
    assert handle(lodge, {"text": "hi", "from_wolt": "nunu"}, sender="999") == ["🪵 not sent: this lodge does not know you as an owner."]
    assert read_by_pal(lodge) == []


@pytest.mark.parametrize("kind, body", [
    ("command", {"name": "new", "args": ["pal"], "from_wolt": "nunu"}),
    ("selection", {"action": "wolt:pal", "from_wolt": "nunu"}),
    ("attachment", {"media": "file", "path": "a.txt", "name": "a.txt", "mime": "text/plain", "size": 1,
                    "caption": "", "from_wolt": "nunu"}),
    ("message", {"text": "hi", "from_wolt": ""}),
    ("message", {"text": "hi", "from_wolt": "nunu and pal"}),
    ("message", {"text": "hi", "from_wolt": ["nunu"]}),
    ("message", {"text": "hi", "from_wolt": None}),
    ("message", {"text": "hi", "from_wolt": "n" * 65}),
    ("message", {"text": "hi", "from_wolt": "nunu", "mention": True}),
    ("message", {"text": "hi", "from_wolt": "nunu",
                 "reply_to": {"from_bot": True, "text": "pal: done\n\n---\nhttps://x.invalid/tui?session=pal-a-b-000001"}}),
])
def test_only_a_plain_message_can_be_a_wolts(kind, body):
    with pytest.raises(wire.FrameError):
        wire._check_event({"type": "event", "id": "e1", "kind": kind, "route": {"chat_id": CHAT},
                           "sender": OWNER, "body": body})


def test_the_welcome_says_the_lodge_names_wolts():
    wire._check_welcome({"v": wire.VERSION, "commands": [], "features": list(wire.FEATURES)})
    assert "from_wolt" in wire.FEATURES
    wire._check_welcome({"v": wire.VERSION, "commands": []})  # an older lodge says none
    for bad in ("from_wolt", [1], ["x" * 33], [""]):
        with pytest.raises(wire.FrameError):
            wire._check_welcome({"v": wire.VERSION, "commands": [], "features": bad})
