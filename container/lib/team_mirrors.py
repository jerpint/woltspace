"""Private team mirrors bound from verified owner connector DMs."""

import asyncio
import hashlib
import re
import sqlite3
from contextlib import closing

import connector_broker
import connector_host
import inbox
import inbox_wake
import lodge_db
import team_roster
from connector_contract import Reply

PROVIDERS = ("telegram", "slack")  # chats that can link a team and get its posts (lodge_db CHECK)
# WhatsApp has no team links (no schema change): its one chat is the verified creator's, so
# "team ID: text" there posts to any team without a link. Nothing is mirrored back to it.
POST_ONLY = ("whatsapp",)
# "team 4: text" at the very start of a message starts a new post in team 4's room.
TEAM_POST = re.compile(r"team\s+(\d{1,18})\s*:\s*(\S.*)", re.IGNORECASE | re.DOTALL | re.ASCII)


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


def _owners(root):
    return {entry["name"]: set(map(str, entry.get("owners") or []))
            for entry in connector_host.read_lodge_file(root)}


def _reserve(root, team_id, post_id, source):
    owners = _owners(root)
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
    """Team links and posts, for the connector's owner only.

    The sender's ID must be one of the owners this connector is set up with. A
    connector's "private" flag is a hint about the chat, never who sent it: it
    only keeps /team_room links in a private chat.
    """
    if provider not in PROVIDERS + POST_ONLY or not team_roster.discovery_enabled(root):
        return False
    if str(sender) not in (await asyncio.to_thread(_owners, root)).get(provider, set()):
        return False
    private = body.get("private") is True
    chat = route.get("chat_id")
    if chat is None:
        return False
    if kind == "command" and body["name"] == "team_room":
        args = body.get("args") or []
        if provider in POST_ONLY:
            await out.say(Reply("Teams can't be linked here; send \"team ID: your message\" instead."))
        elif not private or (provider == "telegram" and chat != sender):
            await out.say(Reply("Open your private chat with the lodge bot to link a team."))
        elif len(args) != 1 or not args[0].isascii() or not args[0].isdecimal() or len(args[0]) > 18:
            await out.say(Reply("Use the team ID shown in its Teams settings."))
        elif await asyncio.to_thread(bind, root, int(args[0]), provider, chat, sender):
            await out.say(Reply(
                "Team linked. Send \"team ID: your message\" or reply to a mirrored post to post in the room."))
        else:
            await out.say(Reply("That team is unavailable."))
        return True
    if kind != "message" or not event_id or (provider == "telegram" and chat != sender):
        return False
    parent = body.get("reply_to") or {}
    # The connector strips a bot mention from the text, so a mentioned message never counts as "team N:".
    match = None if body.get("mention") else TEAM_POST.fullmatch(body.get("text") or "")
    if match:  # an explicit "team N:" wins over the post it replies to
        target, text = ("team", int(match.group(1))), match.group(2).strip()
    elif parent.get("from_bot") and parent.get("message_id") and body.get("text"):
        target, text = ("reply", parent["message_id"]), body["text"]
    else:
        return False
    try:
        result = await asyncio.to_thread(_submit, root, provider, chat, sender, target, event_id, text)
    except (OSError, sqlite3.Error, ValueError, inbox.InboxError):
        await out.say(Reply("The team room could not take that message."))
        return True
    if result is None:
        if match:
            team = match.group(1)
            exists = await asyncio.to_thread(_team_exists, root, int(team))
            command = "!team_room" if provider == "slack" else "/team_room"
            await out.say(Reply(f"There is no team {team}; check its ID in Lodge Teams." if not exists
                                else f"Link team {team} in this chat first: {command} {team}"))
            return True
        team = await asyncio.to_thread(_unlinked_team, root, provider, chat, sender, target[1])
        if team is not None:  # a reply to a copy from a link that is off now: say so, don't pass it to a wolt
            command = "!team_room" if provider == "slack" else "/team_room"
            await out.say(Reply(f"Team {team} isn't linked in this chat anymore; link it again with {command} {team}"))
            return True
        return False
    team_id, post, created, admitted = result
    if created:
        for status in admitted:
            inbox_wake.notify_admitted(root, status)
        await deliver(root, team_id, post)
    await out.say(Reply(f"Sent to team {team_id}'s room; {post['queued']} wolts woken."))
    return True


def _unlinked_team(root, provider, chat, owner, message_id):
    """The team of a copy this chat got from a link that is no longer active, else None."""
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        row = conn.execute(
            "SELECT l.team_id FROM team_mirror_links l JOIN team_mirror_deliveries d ON d.link_id=l.id"
            " WHERE l.provider=? AND l.chat=? AND l.owner=? AND d.message_id=?",
            (provider, chat, owner, message_id),
        ).fetchone()
    return None if row is None else row[0]


def _team_exists(root, team_id):
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        return conn.execute("SELECT 1 FROM teams WHERE id=?", (team_id,)).fetchone() is not None


def _submit(root, provider, chat, owner, target, event_id, text):
    """Post the owner's message to a team room it is linked to; None when it is not.

    target is ("reply", provider message id of a mirrored post) or ("team", team id).
    """
    import team_room

    store = inbox.Store(root, inbox.LIMITS)
    with lodge_db.write(root, durable=True) as conn:
        if target[0] == "reply":
            found = conn.execute(
                "SELECT l.team_id, d.post_id FROM team_mirror_links l"
                " JOIN team_mirror_deliveries d ON d.link_id=l.id"
                " WHERE l.provider=? AND l.chat=? AND l.owner=? AND l.active=1 AND d.message_id=?",
                (provider, chat, owner, target[1]),
            ).fetchone()
        elif provider in POST_ONLY:
            found = conn.execute("SELECT id, NULL FROM teams WHERE id=?", (target[1],)).fetchone()
        else:
            found = conn.execute(
                "SELECT team_id, NULL FROM team_mirror_links"
                " WHERE team_id=? AND provider=? AND chat=? AND owner=? AND active=1",
                (target[1], provider, chat, owner),
            ).fetchone()
        if found is None:
            return None
        team_id, parent_id = found
        submission = hashlib.sha256(f"{chat}\0{event_id}".encode()).hexdigest()[:32]
        post, created, admitted = team_room.submit_within(conn, store, {
            "team_id": team_id, "submission_id": submission, "text": text,
            "mode": "team", "parent_id": parent_id, "selected": [],
        }, source=provider, author="owner")
    return team_id, post, created, admitted
