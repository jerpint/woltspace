"""Private team mirrors bound from verified owner connector DMs."""

import asyncio
import hashlib
import sqlite3
from contextlib import closing

import connector_broker
import connector_host
import inbox
import lodge_db
import team_roster
from connector_contract import Reply

PROVIDERS = ("telegram", "slack")


def linked_within(conn, team_id):
    providers = {row["provider"] for row in conn.execute(
        "SELECT provider FROM team_mirror_links WHERE team_id=? AND active=1", (team_id,)
    )}
    return [{"provider": name, "linked": name in providers} for name in PROVIDERS]


def linked(root, team_id):
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        return linked_within(conn, team_id)


def bind(root, team_id, provider, chat, owner):
    with lodge_db.write(root, durable=True) as conn:
        if not conn.execute("SELECT 1 FROM teams WHERE id=?", (team_id,)).fetchone():
            return False
        current = conn.execute(
            "SELECT chat, owner FROM team_mirror_links WHERE team_id=? AND provider=? AND active=1",
            (team_id, provider),
        ).fetchone()
        if current and tuple(current) == (chat, owner):
            return True
        conn.execute(
            "UPDATE team_mirror_links SET active=0 WHERE team_id=? AND provider=? AND active=1",
            (team_id, provider),
        )
        conn.execute(
            "INSERT INTO team_mirror_links(team_id,provider,chat,owner,active) VALUES(?,?,?,?,1)",
            (team_id, provider, chat, owner),
        )
    return True


def unlink(root, team_id, provider):
    with lodge_db.write(root, durable=True) as conn:
        conn.execute(
            "UPDATE team_mirror_links SET active=0 WHERE team_id=? AND provider=? AND active=1",
            (team_id, provider),
        )
    return linked(root, team_id)


def _reserve(root, team_id, post_id, source):
    owners = {entry["name"]: set(map(str, entry.get("owners") or []))
              for entry in connector_host.read_lodge_file(root)}
    with lodge_db.write(root, durable=True) as conn:
        links = conn.execute(
            "SELECT id, provider, chat, owner FROM team_mirror_links WHERE team_id=? AND active=1 AND provider<>?",
            (team_id, source),
        ).fetchall()
        targets = []
        for link in links:
            if link["owner"] not in owners.get(link["provider"], set()):
                continue
            inserted = conn.execute(
                "INSERT INTO team_mirror_deliveries(link_id, post_id) VALUES(?,?) ON CONFLICT DO NOTHING",
                (link["id"], post_id),
            )
            if inserted.rowcount:
                targets.append(tuple(link)[:3])
        return targets


def _record(root, link_id, post_id, message_id):
    with lodge_db.write(root, durable=True) as conn:
        conn.execute(
            "UPDATE team_mirror_deliveries SET message_id=? WHERE link_id=? AND post_id=?",
            (message_id, link_id, post_id),
        )


async def deliver(root, team_id, post):
    """Send each fresh post once per approved link. An ambiguous send stays reserved."""
    broker = connector_broker.current()
    if broker is None:
        return
    targets = await asyncio.to_thread(_reserve, root, team_id, post["id"], post["source"])
    text = f"Team {team_id} · {post['author']}\n{post['text']}"
    if len(text) > 1900:
        text = text[:1900] + "\n… Read the full post in Lodge Teams."
    for link_id, provider, chat in targets:
        rendered = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;") if provider == "slack" else text
        try:
            receipt = await broker.send(provider, {"chat_id": chat}, "message", rendered, timeout=5)
        except (connector_broker.SendFailed, connector_broker.ConnectorUnavailable):
            continue
        if receipt.get("message_id"):
            await asyncio.to_thread(_record, root, link_id, post["id"], receipt["message_id"])


async def connector_event(root, provider, route, sender, kind, body, event_id, out):
    """Called after ChatLodge verifies the event sender against connector owners."""
    if provider not in PROVIDERS or not team_roster.discovery_enabled(root):
        return False
    private = body.get("private") is True
    chat = route.get("chat_id")
    if chat is None:
        return False
    if kind == "command" and body["name"] == "team_room":
        args = body.get("args") or []
        if not private or (provider == "telegram" and chat != sender):
            await out.say(Reply("Open your private chat with the lodge bot to link a team."))
        elif len(args) != 1 or not args[0].isascii() or not args[0].isdecimal() or len(args[0]) > 18:
            await out.say(Reply("Use the team ID shown in its Teams settings."))
        elif await asyncio.to_thread(bind, root, int(args[0]), provider, chat, sender):
            await out.say(Reply("Team linked. Reply to a mirrored post to add a room reply."))
        else:
            await out.say(Reply("That team is unavailable."))
        return True
    parent = body.get("reply_to") if kind == "message" else None
    if not private or not event_id or not parent or not parent.get("from_bot") or not parent.get("message_id"):
        return False
    try:
        result = await asyncio.to_thread(
            _submit_reply, root, provider, chat, sender, parent["message_id"], event_id, body["text"],
        )
    except (OSError, sqlite3.Error, ValueError, inbox.InboxError):
        await out.say(Reply("The team room could not take that reply."))
        return True
    if result is None:
        return False
    team_id, post, created = result
    if created:
        await deliver(root, team_id, post)
    await out.say(Reply("Reply saved to the team room."))
    return True


def _submit_reply(root, provider, chat, owner, parent_message, event_id, text):
    import team_room

    store = inbox.Store(root, inbox.LIMITS)
    with lodge_db.write(root, durable=True) as conn:
        parent = conn.execute(
            "SELECT l.team_id, d.post_id FROM team_mirror_links l"
            " JOIN team_mirror_deliveries d ON d.link_id=l.id"
            " WHERE l.provider=? AND l.chat=? AND l.owner=? AND l.active=1 AND d.message_id=?",
            (provider, chat, owner, parent_message),
        ).fetchone()
        if parent is None:
            return None
        team_id, post_id = parent
        submission = hashlib.sha256(f"{chat}\0{event_id}".encode()).hexdigest()[:32]
        post, created, _ = team_room.submit_within(conn, store, {
            "team_id": team_id, "submission_id": submission, "text": text,
            "mode": "quiet", "parent_id": post_id, "selected": [],
        }, source=provider, author="owner")
    return team_id, post, created
