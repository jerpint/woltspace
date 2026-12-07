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


@pytest.fixture
def team(tmp_path):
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
    monkeypatch.setattr(connector_host, "read_lodge_file", lambda _: [
        {"name": "telegram", "owners": ["100"]}, {"name": "slack", "owners": ["U1"]},
    ])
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
    assert not await team_mirrors.connector_event(root, "telegram", telegram, "100", "message",
                                                   {**reply, "private": False}, "m1", out)
    assert await team_mirrors.connector_event(root, "telegram", telegram, "100", "message", reply, "m1", out)
    assert await team_mirrors.connector_event(root, "telegram", telegram, "100", "message", reply, "m1", out)
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        rows = conn.execute("SELECT source, parent_id, text FROM team_posts ORDER BY id").fetchall()
    assert [tuple(row) for row in rows] == [
        ("lodge", None, "Check the compass"), ("telegram", post["id"], "Compass checked"),
    ]
    assert broker.send.await_count == 3
    assert broker.send.await_args.args[0] == "slack"
    store = inbox.Store(root, inbox.LIMITS)
    assert store.fetch(reader(store, "s-lark", "lark")) is None

    archive = backup.create_backup(root, out_dir=root / "out").archive
    restored = backup.restore_backup(archive, to=root / "restored").wolts_dir
    assert team_mirrors.linked(restored, team_id) == [
        {"provider": "telegram", "linked": False}, {"provider": "slack", "linked": False},
    ]
    with closing(lodge_db.connect(restored, readonly=True)) as conn:
        assert conn.execute("SELECT count(*) FROM team_mirror_links").fetchone()[0] == 2
        assert conn.execute("SELECT count(*) FROM team_mirror_deliveries").fetchone()[0] == 3
