"""Durable Teams posts and inbox admission in the same lodge transaction."""

import hashlib
import json
import re
import time
from contextlib import closing

import inbox
import inbox_wake
import lodge_db

SUBMISSION_ID = re.compile(r"[0-9a-f]{32}")

_AUTHOR = "owner"
_SOURCE = "lodge"
_KEY_SCOPE = "team-room"
_FIELDS = "id, parent_id, author, created_at, source, text, mode, queued"
_MODES = ("quiet", "lead", "team", "selected")
_WAKE_SOURCES = (_SOURCE, "telegram", "slack", "whatsapp")  # the owner-verified paths (team_mirrors)


def _is_id(value):
    return type(value) is int and 0 < value < 2**63


def _check_team(conn, team_id):
    if not conn.execute("SELECT 1 FROM teams WHERE id = ?", (team_id,)).fetchone():
        raise inbox.Refused("team_missing")


def _members(conn, team_id):
    return conn.execute(
        """SELECT b.id AS mailbox_id, b.wolt,
                  CASE WHEN b.id = t.lead_mailbox THEN 'lead' ELSE 'member' END AS role
           FROM teams t JOIN team_members m ON m.team_id = t.id
           JOIN inbox_mailboxes b ON b.id = m.mailbox_id
           WHERE t.id = ? AND b.state = 'open' ORDER BY role, b.id""",
        (team_id,),
    ).fetchall()


def read(root, team_id):
    if not _is_id(team_id):
        raise inbox.Invalid("invalid team id")
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        conn.execute("BEGIN")
        _check_team(conn, team_id)
        posts = conn.execute(
            f"SELECT {_FIELDS} FROM team_posts WHERE team_id = ? ORDER BY created_at, id",
            (team_id,),
        ).fetchall()
        members = _members(conn, team_id)
        received = {}
        for post_id, name in conn.execute(
            "SELECT p.id, b.wolt FROM team_posts p JOIN inbox_messages m ON m.sender=?"
            " AND m.key >= CAST(p.id AS TEXT) || ':' AND m.key < CAST(p.id AS TEXT) || ';'"
            " JOIN inbox_mailboxes b ON m.mailbox=b.id"
            " WHERE p.team_id=? AND m.state='acknowledged' ORDER BY p.id, b.wolt",
            (inbox.provider_key(_AUTHOR, _KEY_SCOPE), team_id),
        ):
            received.setdefault(post_id, []).append(name)
    return {"posts": [dict(post) | ({"received": received[post["id"]]} if post["id"] in received else {})
                      for post in posts], "members": [dict(member) for member in members]}


def _recipients(conn, team_id, mode, selected):
    if mode == "quiet":
        return []
    members = _members(conn, team_id)
    if mode == "lead":
        recipients = [member for member in members if member["role"] == "lead"]
    elif mode == "selected":
        recipients = [member for member in members if member["mailbox_id"] in selected]
        if len(recipients) != len(selected):
            raise inbox.Refused("selection_unavailable")
    else:
        recipients = members
    if not recipients:
        raise inbox.Refused("team_empty")
    if len(recipients) > inbox.TEAM_WAKE_MAX:  # one post never wakes more wolts than this
        raise inbox.Refused("too_many_members")
    return recipients


def submit_within(conn, store, payload, *, source, author):
    """Return (post, created, admitted) to a trusted caller holding the write lock.

    Connector callers commit provider receipts and reply bindings in this same
    transaction. Inbox delivery is for the verified owner only: the browser page,
    or the owner's private connector chat (team_mirrors checks link and chat).
    Wake notifications belong after commit.
    """
    required = {"team_id", "submission_id", "text", "mode"}
    if (not isinstance(payload, dict) or not required <= payload.keys()
            or payload.keys() - required - {"parent_id", "selected"}):
        raise inbox.Invalid("invalid room post")
    team_id, submission_id, text, mode = (payload[field] for field in ("team_id", "submission_id", "text", "mode"))
    parent = payload.get("parent_id")
    selected = payload.get("selected", [])
    if (not _is_id(team_id) or (parent is not None and not _is_id(parent))
            or not isinstance(submission_id, str) or not SUBMISSION_ID.fullmatch(submission_id)
            or not isinstance(text, str) or not text.strip() or mode not in _MODES
            or not isinstance(selected, list) or not all(map(_is_id, selected))
            or (source not in _WAKE_SOURCES and mode != "quiet")
            or bool(selected) != (mode == "selected") or len(set(selected)) != len(selected)):
        raise inbox.Invalid("invalid room post")
    body = inbox.team_body(inbox.TEAM_LABEL, text)
    try:
        encoded = body.encode("utf-8")
    except UnicodeEncodeError:
        raise inbox.Invalid("invalid room post") from None
    if len(encoded) > inbox.MAX_PAYLOAD_BYTES:
        raise inbox.Invalid("invalid room post")
    selection = set(selected)
    fingerprint = hashlib.sha256(json.dumps([text, mode, parent, sorted(selection)]).encode()).digest()

    prior = conn.execute(
        f"SELECT {_FIELDS}, fingerprint FROM team_posts WHERE team_id = ? AND source = ? AND submission_id = ?",
        (team_id, source, submission_id),
    ).fetchone()
    if prior is not None:
        post = dict(prior)
        if post.pop("fingerprint") != fingerprint:
            raise inbox.Conflict("conflict")
        return post, False, []
    _check_team(conn, team_id)
    if parent is not None and not conn.execute(
        "SELECT 1 FROM team_posts WHERE team_id = ? AND id = ?", (team_id, parent),
    ).fetchone():
        raise inbox.Refused("parent_missing")
    recipients = _recipients(conn, team_id, mode, selection)
    post = conn.execute(
        "INSERT INTO team_posts(team_id, submission_id, parent_id, author, created_at,"
        " source, text, mode, queued, fingerprint) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        f" RETURNING {_FIELDS}",
        (team_id, submission_id, parent, author, time.time(), source, text, mode,
         len(recipients), fingerprint),
    ).fetchone()
    admitted = [
        store.admit_within(conn, author, f"{post['id']}:{member['mailbox_id']}", member["wolt"],
                           body, human=True, key_scope=_KEY_SCOPE, name=inbox.TEAM_LABEL)
        for member in recipients
    ]
    return dict(post), True, admitted


def send(root, payload):
    store = inbox.Store(root, inbox.LIMITS)
    with lodge_db.write(root, durable=True, busy_ms=store.limits.busy_ms) as conn:
        post, created, admitted = submit_within(conn, store, payload, source=_SOURCE, author=_AUTHOR)
    for status in admitted:
        inbox_wake.notify_admitted(root, status)
    return post, created
