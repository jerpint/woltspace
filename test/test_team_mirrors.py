import json
from contextlib import closing
from unittest.mock import AsyncMock

import connector_broker
import connector_host
import inbox
import lodge_db
import pytest
import team_mirrors
import team_room
import team_roster
from inbox_support import reader, wolt  # ty: ignore[import-not-found]

from woltspace import backup

OWNERS = [{"name": "telegram", "owners": ["100"]}, {"name": "slack", "owners": ["U1"]},
          {"name": "whatsapp", "owners": ["15550001"]}]


@pytest.fixture
def team(tmp_path, monkeypatch):
    monkeypatch.setattr(connector_host, "read_lodge_file", lambda _: OWNERS)
    (tmp_path / "woltspace.json").write_text(json.dumps({"teams": {"discovery": True}, "inbox": {"enabled": True}}))
    wolt(tmp_path, "lark")
    return tmp_path, team_roster.Store(tmp_path).create("Survey", lead="lark")


@pytest.mark.asyncio
async def test_private_bind_mirror_reply_and_restore(team, monkeypatch):
    root, team_id = team
    payload = {"team_id": team_id, "submission_id": "a" * 32, "text": "Check the compass",
               "mode": "quiet", "parent_id": None, "selected": []}
    telegram = {"chat_id": "100"}
    slack = {"chat_id": "D1"}
    command = {"name": "team_room", "args": [str(team_id)]}
    out = AsyncMock()

    def active(provider):
        return any(row["provider"] == provider and row["linked"] for row in team_mirrors.linked(root, team_id))

    assert await team_mirrors.connector_event(root, "telegram", telegram, "100", "command", command, "x", out)
    assert not active("telegram")
    await team_mirrors.connector_event(root, "telegram", telegram, "100", "command",
                                       {**command, "private": True}, "y", out)
    await team_mirrors.connector_event(root, "slack", slack, "U1", "command",
                                       {**command, "private": True}, "z", out)
    assert active("telegram") and active("slack")

    async def send(provider, route, method, text, **kwargs):
        assert method == "message" and provider in ("telegram", "slack")
        assert route == (telegram if provider == "telegram" else slack)
        assert text
        return {"message_id": f"{provider}-{broker.send.await_count}"}

    broker = AsyncMock()
    broker.send.side_effect = send
    monkeypatch.setattr(connector_broker, "current", lambda: broker)
    post, created = team_room.send(root, payload)
    assert created
    await team_mirrors.deliver(root, team_id, post)
    await team_mirrors.deliver(root, team_id, post)
    assert broker.send.await_count == 2

    telegram_delivery = next(i for i, call in enumerate(broker.send.await_args_list, 1)
                             if call.args[0] == "telegram")
    reply = {"private": True, "text": "Compass checked", "reply_to": {
        "from_bot": True, "message_id": f"telegram-{telegram_delivery}",
    }}
    assert not await team_mirrors.connector_event(root, "telegram", telegram, "999", "message", reply, "m1", out)
    assert await team_mirrors.connector_event(root, "telegram", telegram, "100", "message",
                                               {**reply, "private": False}, "m1", out)  # the flag is a hint
    # "team N:" in a reply goes to team N, not the replied-to post's team; an unknown N is answered.
    assert await team_mirrors.connector_event(root, "telegram", telegram, "100", "message",
                                              {**reply, "text": "team 999: elsewhere"}, "m2", out)
    assert _said(out) == "There is no team 999; check its ID in Lodge Teams."
    assert await team_mirrors.connector_event(root, "telegram", telegram, "100", "message", reply, "m1", out)
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        rows = conn.execute("SELECT source, parent_id, text FROM team_posts ORDER BY id").fetchall()
    assert [tuple(row) for row in rows] == [
        ("lodge", None, "Check the compass"), ("telegram", post["id"], "Compass checked"),
    ]
    assert broker.send.await_count == 3
    assert broker.send.await_args.args[0] == "slack"
    store = inbox.Store(root, inbox.LIMITS)
    woken = store.fetch(reader(store, "s-lark", "lark"))  # the owner's reply wakes the team
    assert woken is not None and woken.body.endswith("Compass checked")

    team_mirrors.unlink(root, team_id, "telegram")  # a reply to an old copy is answered, not passed to a wolt
    assert await team_mirrors.connector_event(root, "telegram", telegram, "100", "message", reply, "m3", out)
    assert _said(out) == f"Team {team_id} isn't linked in this chat anymore; link it again with /team_room {team_id}"
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        assert conn.execute("SELECT count(*) FROM team_posts").fetchone()[0] == 2
    archive = backup.create_backup(root, out_dir=root / "out").archive
    restored = backup.restore_backup(archive, to=root / "restored").wolts_dir
    assert team_mirrors.linked(restored, team_id) == [
        {"provider": "telegram", "linked": False}, {"provider": "slack", "linked": False},
    ]
    with closing(lodge_db.connect(restored, readonly=True)) as conn:
        assert conn.execute("SELECT count(*) FROM team_mirror_links").fetchone()[0] == 2
        assert conn.execute("SELECT count(*) FROM team_mirror_deliveries").fetchone()[0] == 3


def _said(out):
    return out.say.await_args.args[0].text


@pytest.mark.asyncio
async def test_team_post_from_linked_private_chat_wakes_the_team(team, monkeypatch):
    root, team_id = team
    chat, out = {"chat_id": "100"}, AsyncMock()
    message = {"private": True, "text": f"Team {team_id}:  Map the river"}
    monkeypatch.setattr(connector_broker, "current", lambda: None)

    assert await team_mirrors.connector_event(root, "telegram", chat, "100", "message", message, "e1", out)
    assert _said(out) == f"Link team {team_id} in this chat first: /team_room {team_id}"
    await team_mirrors.connector_event(root, "telegram", chat, "100", "command",
                                       {"name": "team_room", "args": [str(team_id)], "private": True}, "e2", out)
    assert not await team_mirrors.connector_event(root, "telegram", chat, "100", "message",
                                                  {"private": True, "text": "Map the river"}, "e3", out)
    assert not await team_mirrors.connector_event(root, "telegram", {"chat_id": "-5"}, "100", "message",
                                                  message, "e5", out)
    for _ in range(2):  # a redelivered event posts once
        assert await team_mirrors.connector_event(root, "telegram", chat, "100", "message", message, "e6", out)
    assert _said(out) == f"Sent to team {team_id}'s room; 1 wolts woken."
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        rows = conn.execute("SELECT source, parent_id, text, mode FROM team_posts").fetchall()
    assert [tuple(row) for row in rows] == [("telegram", None, "Map the river", "team")]
    store = inbox.Store(root, inbox.LIMITS)
    woken = store.fetch(reader(store, "s-lark", "lark"))
    assert woken is not None and woken.body.endswith("Map the river")


@pytest.mark.asyncio
async def test_whatsapp_posts_by_team_id_without_a_link(team, monkeypatch):
    root, team_id = team
    chat, out = {"chat_id": "acct.15550001"}, AsyncMock()
    monkeypatch.setattr(connector_broker, "current", lambda: None)

    assert await team_mirrors.connector_event(root, "whatsapp", chat, "15550001", "command",
                                              {"name": "team_room", "args": [str(team_id)], "private": True}, "w1", out)
    assert "can't be linked" in _said(out)
    assert await team_mirrors.connector_event(root, "whatsapp", chat, "15550001", "message",
                                              {"private": True, "text": "team 999: hello"}, "w2", out)
    assert _said(out) == "There is no team 999; check its ID in Lodge Teams."
    assert await team_mirrors.connector_event(root, "whatsapp", chat, "15550001", "message",
                                              {"private": True, "text": f"team {team_id}: hello"}, "w3", out)
    assert _said(out) == f"Sent to team {team_id}'s room; 1 wolts woken."
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        assert [tuple(r) for r in conn.execute("SELECT source, text FROM team_posts")] == [("whatsapp", "hello")]
        assert conn.execute("SELECT count(*) FROM team_mirror_links").fetchone()[0] == 0


@pytest.mark.asyncio
async def test_only_the_connectors_owner_can_post_to_a_team(team, monkeypatch):
    # A bot added to a channel, or a guest's DM, can mark a message private: the sender ID decides.
    root, team_id = team
    slack, out = {"chat_id": "D1"}, AsyncMock()
    monkeypatch.setattr(connector_broker, "current", lambda: None)
    link = {"name": "team_room", "args": [str(team_id)], "private": True}
    assert not await team_mirrors.connector_event(root, "slack", slack, "U2", "command", link, "s1", out)
    assert await team_mirrors.connector_event(root, "slack", slack, "U1", "command", link, "s2", out)
    post = {"private": True, "text": f"team {team_id}: hello"}
    assert not await team_mirrors.connector_event(root, "slack", slack, "U2", "message", post, "s3", out)
    assert not await team_mirrors.connector_event(root, "whatsapp", {"chat_id": "acct.15550002"}, "15550002",
                                                  "message", post, "s4", out)
    out.say.reset_mock()
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        assert conn.execute("SELECT count(*) FROM team_posts").fetchone()[0] == 0
    store = inbox.Store(root, inbox.LIMITS)
    assert store.fetch(reader(store, "s-lark", "lark")) is None
    assert await team_mirrors.connector_event(root, "slack", slack, "U1", "message",
                                              {"text": f"team {team_id}: hello"}, "s5", out)  # no flag needed
    assert _said(out) == f"Sent to team {team_id}'s room; 1 wolts woken."


@pytest.mark.asyncio
async def test_team_prefix_counts_only_at_the_start_and_an_unknown_team_is_answered(team, monkeypatch):
    root, team_id = team
    chat, out = {"chat_id": "100"}, AsyncMock()
    monkeypatch.setattr(connector_broker, "current", lambda: None)
    await team_mirrors.connector_event(root, "telegram", chat, "100", "command",
                                       {"name": "team_room", "args": [str(team_id)], "private": True}, "t1", out)
    out.say.reset_mock()
    for text in (f"note for team {team_id}: later", f"Re team {team_id}: hi"):
        assert not await team_mirrors.connector_event(root, "telegram", chat, "100", "message",
                                                      {"text": text}, "t2", out)  # goes to the wolt as before
    assert not await team_mirrors.connector_event(root, "telegram", chat, "100", "message",
                                                  {"text": f"team {team_id}: hi", "mention": True}, "t2", out)
    out.say.assert_not_called()  # a bot mention was stripped from the front: not "team N:" as typed
    assert await team_mirrors.connector_event(root, "slack", {"chat_id": "D1"}, "U1", "message",
                                              {"text": f"team {team_id}: hi"}, "t4", out)
    assert _said(out) == f"Link team {team_id} in this chat first: !team_room {team_id}"
    assert await team_mirrors.connector_event(root, "telegram", chat, "100", "message",
                                              {"text": "team 999: hi"}, "t3", out)
    assert _said(out) == "There is no team 999; check its ID in Lodge Teams."
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        assert conn.execute("SELECT count(*) FROM team_posts").fetchone()[0] == 0
