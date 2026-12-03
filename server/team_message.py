"""Queue a Lodge team message through the existing terminal inbox provider."""

import hashlib
import re
import time

import inbox
import inbox_wake
import lodge_db

SENDER = "terminal"
KEY_SCOPE = "team"
SUBMISSION_ID = re.compile(r"[0-9a-f]{32}")


def send(root, payload) -> int:
    if not isinstance(payload, dict) or payload.keys() != {"team_id", "submission_id", "text"}:
        raise inbox.Invalid("invalid team message")
    team_id, submission_id, text = (payload[f] for f in ("team_id", "submission_id", "text"))
    if (type(team_id) is not int or not 0 < team_id < 2**63
            or not isinstance(submission_id, str) or not SUBMISSION_ID.fullmatch(submission_id)
            or not isinstance(text, str) or not text.strip()):
        raise inbox.Invalid("invalid team message")
    body = f"[message from {SENDER}]\n{text}"
    try:
        encoded = body.encode("utf-8")
    except UnicodeEncodeError:
        raise inbox.Invalid("invalid team message") from None
    if len(encoded) > inbox.MAX_PAYLOAD_BYTES:
        raise inbox.Invalid("invalid team message")

    store = inbox.Store(root, inbox.LIMITS)
    batch = f"team:{team_id}:{submission_id}"
    digest = hashlib.sha256(encoded).digest()
    with lodge_db.write(root, durable=True, busy_ms=store.limits.busy_ms) as conn:
        # ':' and ';' are adjacent in SQLite's binary key ordering. A receipt
        # carries the full original count even if other receipts have expired.
        prior = conn.execute(
            "SELECT key, digest FROM inbox_messages WHERE sender = ? AND key >= ? AND key < ?"
            " AND (acked_at IS NULL OR acked_at >= ?) ORDER BY key LIMIT 1",
            (inbox.provider_key(SENDER, KEY_SCOPE), batch + ":", batch + ";",
             time.time() - inbox.RETAIN_SECONDS),
        ).fetchone()
        if prior is not None:
            receipt = re.fullmatch(r":([1-9][0-9]*):[1-9][0-9]*", prior["key"][len(batch):])
            if not receipt or prior["digest"] != digest:
                raise inbox.Conflict("conflict")
            return int(receipt[1])

        if not conn.execute("SELECT 1 FROM teams WHERE id = ?", (team_id,)).fetchone():
            raise inbox.Refused("team_missing")
        members = conn.execute(
            "SELECT b.id, b.wolt FROM team_members m JOIN inbox_mailboxes b ON b.id = m.mailbox_id"
            " WHERE m.team_id = ? AND b.state = 'open' ORDER BY b.id", (team_id,),
        ).fetchall()
        count = len(members)
        if not count:
            raise inbox.Refused("team_empty")
        admitted = [
            store.admit_within(conn, SENDER, f"{batch}:{count}:{mailbox}", wolt, body, key_scope=KEY_SCOPE)
            for mailbox, wolt in members
        ]

    for status in admitted:
        inbox_wake.notify_admitted(root, status)
    return count
