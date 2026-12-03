"""Queue a Lodge team message through the existing terminal inbox provider."""

import hashlib
import re
import time

import inbox
import inbox_wake
import lodge_db

SUBMISSION_ID = re.compile(r"[0-9a-f]{32}")
WAKE_MAX = inbox.TEAM_WAKE_MAX
# A refusal is kept in the batch's keys as its index here, so a retry can name it again.
REASONS = ("keys", "pending", "pending_bytes", "mailbox_pending", "mailbox_bytes",
           "no_mailbox", "mailbox_archived", "mailbox_custody", "conflict")
OUTCOME = re.compile(r"[1-9][0-9]*(?:-[0-9])?(?:\.[1-9][0-9]*(?:-[0-9])?)*")


class TooMany(inbox.Refused):
    """The team has more active members than one send may wake."""

    def __init__(self, members: int):
        super().__init__("too_many_members")
        self.members = members


class NoneQueued(inbox.Refused):
    """No member could take the message; why, member by member."""

    def __init__(self, results: list[dict]):
        super().__init__("none_queued")
        self.results = results


def send(root, payload) -> dict:
    """Queue the message for each active member. {"queued": n, "members": [...]} names
    every member and whether it took the message; a replay returns the same answer
    ({"queued": n} alone for a batch written without its outcome)."""
    if not isinstance(payload, dict) or payload.keys() != {"team_id", "submission_id", "text"}:
        raise inbox.Invalid("invalid team message")
    team_id, submission_id, text = (payload[f] for f in ("team_id", "submission_id", "text"))
    if (type(team_id) is not int or not 0 < team_id < 2**63
            or not isinstance(submission_id, str) or not SUBMISSION_ID.fullmatch(submission_id)
            or not isinstance(text, str) or not text.strip()):
        raise inbox.Invalid("invalid team message")
    body = inbox.team_body(inbox.TEAM_LABEL, text)
    try:  # a batch committed under the old terminal header retries as itself
        encoded = body.encode("utf-8")
        digests = {hashlib.sha256(encoded).digest(),
                   hashlib.sha256(inbox.team_body(inbox.TEAM_SENDER, text).encode("utf-8")).digest()}
    except UnicodeEncodeError:
        raise inbox.Invalid("invalid team message") from None

    store = inbox.Store(root, inbox.LIMITS)
    batch = f"team:{team_id}:{submission_id}"
    with lodge_db.write(root, durable=True, busy_ms=store.limits.busy_ms) as conn:
        # ':' and ';' are adjacent in SQLite's binary key ordering. A receipt
        # carries the full original count even if other receipts have expired.
        prior = conn.execute(
            "SELECT key, digest FROM inbox_messages WHERE sender = ? AND key >= ? AND key < ?"
            " AND (acked_at IS NULL OR acked_at >= ?) ORDER BY key LIMIT 1",
            (inbox.provider_key(inbox.TEAM_SENDER, inbox.TEAM_SCOPE), batch + ":", batch + ";",
             time.time() - inbox.RETAIN_SECONDS),
        ).fetchone()
        if prior is not None:
            receipt = re.fullmatch(r":([1-9][0-9]*):[1-9][0-9]*(?::(.+))?", prior["key"][len(batch):])
            if not receipt or prior["digest"] not in digests:
                raise inbox.Conflict("conflict")
            return {"queued": int(receipt[1]), **replayed(conn, receipt[2])}
        if len(encoded) > inbox.MAX_PAYLOAD_BYTES:
            raise inbox.Invalid("invalid team message")

        if not conn.execute("SELECT 1 FROM teams WHERE id = ?", (team_id,)).fetchone():
            raise inbox.Refused("team_missing")
        members = conn.execute(
            "SELECT b.id, b.wolt FROM team_members m JOIN inbox_mailboxes b ON b.id = m.mailbox_id"
            " WHERE m.team_id = ? AND b.state = 'open' ORDER BY b.id", (team_id,),
        ).fetchall()
        if not members:
            raise inbox.Refused("team_empty")
        if len(members) > WAKE_MAX:  # one press never wakes more wolts than this
            raise TooMany(len(members))

        # Each member is admitted on its own: one refusal (a full mailbox, say) never
        # takes the others down with it, and is reported by name. A trial pass finds
        # who can take it, in order, so the lodge-wide limits count the earlier ones;
        # the batch is then written for exactly those, its key carrying their number,
        # so a retry replays the count that was really queued.
        results, taken, outcome = [], [], []
        conn.execute("SAVEPOINT team_trial")
        for mailbox, wolt in members:
            conn.execute("SAVEPOINT team_member")
            try:
                store.admit_within(conn, inbox.TEAM_SENDER, f"{batch}:trial:{mailbox}", wolt, body,
                                   key_scope=inbox.TEAM_SCOPE, name=inbox.TEAM_LABEL)
            except (inbox.Refused, inbox.Conflict) as exc:
                conn.execute("ROLLBACK TO team_member")
                results.append({"wolt": wolt, "queued": False, "reason": exc.code})
                outcome.append(f"{mailbox}-{REASONS.index(exc.code)}" if exc.code in REASONS else None)
            else:
                taken.append((mailbox, wolt))
                results.append({"wolt": wolt, "queued": True})
                outcome.append(str(mailbox))
            conn.execute("RELEASE team_member")
        conn.execute("ROLLBACK TO team_trial")
        conn.execute("RELEASE team_trial")
        if not taken:
            raise NoneQueued(results)
        # Every key also carries the whole outcome, so a retry answers as the first send
        # did, whatever the roster or the limits are by then. Count only if it can't.
        tail = ":" + ".".join(outcome) if None not in outcome else ""
        if len(f"{batch}:{len(taken)}:{max(m for m, _ in taken)}{tail}") > store.limits.key_chars:
            tail = ""
        admitted = [
            store.admit_within(conn, inbox.TEAM_SENDER, f"{batch}:{len(taken)}:{mailbox}{tail}", wolt, body,
                               key_scope=inbox.TEAM_SCOPE, name=inbox.TEAM_LABEL)
            for mailbox, wolt in taken
        ]

    for status in admitted:
        inbox_wake.notify_admitted(root, status)
    return {"queued": len(taken), "members": results}


def replayed(conn, outcome) -> dict:
    """{"members": [...]} as the first send answered, from the outcome its keys carry."""
    if outcome is None or not OUTCOME.fullmatch(outcome):
        return {}
    entries = [entry.partition("-") for entry in outcome.split(".")]
    names = dict(conn.execute(
        f"SELECT id, wolt FROM inbox_mailboxes WHERE id IN ({','.join('?' * len(entries))})",
        [int(mailbox) for mailbox, _, _ in entries]).fetchall())
    if any(int(mailbox) not in names or code and int(code) >= len(REASONS) for mailbox, _, code in entries):
        return {}
    return {"members": [{"wolt": names[int(mailbox)], "queued": True} if not code else
                        {"wolt": names[int(mailbox)], "queued": False, "reason": REASONS[int(code)]}
                        for mailbox, _, code in entries]}
