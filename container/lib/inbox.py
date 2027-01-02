"""
The lodge inbox: a mailbox for each agent, which its sessions pull from.

Off unless woltspace.json says `"inbox": {"enabled": true}`; importing this
module opens nothing. Once on, a session hears of new mail by a pasted hint, or
through its engine's native hooks with `"native_hints": true` (native_hints). Callers hand it a wolts dir and explicit Limits.

A message is queued only once its row, its usage and its event have committed
together, in a durable (synchronous=FULL) write. The sender's key makes a
retry safe: the same key with the same body and destination returns the
original message; anything else under that key is a Conflict. Keys belong to
the sending mailbox's id, and a destination is a mailbox id: ids are never
reused, so a recreated wolt neither inherits nor receives an old one's mail.

A session reads through a reader: a token the launcher grants it, of which only
the SHA-256 is stored. A reader is valid while it is not revoked, its session
is running and its mailbox is open, checked inside every transaction. Every
agent and app here runs as the same OS user: readers stop mistakes and stale
sessions, not a misbehaving local program, which can open lodge.db directly.

fetch claims the next queued message, verified human mail first, then oldest.
A fresh chat's session-bound opener is first among that session's human mail,
so older wolt-wide mail cannot make it greet past the message that started it.
It returns the message; until that claim is acknowledged or released, fetch returns it
again, marked repeated. ack means "received", not "done": it drops the body in
the same commit. A claim whose reader is no longer valid is held: it is never
reassigned, and other mail keeps moving. Acknowledged metadata stays 30 days
after the first ack, then goes; a key is free again after that.

States: queued -> claimed -> acknowledged (body gone), or claimed -> queued
on release. "held" is derived, never stored.

A message may name a session. That name is its destination: only a reader of
that session can fetch it, and it is never handed to another session of the
wolt. Admission takes a name only for a session that can read the mail: one
that is running, or resting and resumable. Any other is refused (_destination
lists the codes). A provider's retry under the same key is the message already
queued, with the destination it was first admitted with, whatever the retry
names; a reader's own send that names another session under a used key is a
DestinationConflict carrying that receipt. Mail that names no session is the wolt's: any of its
sessions may fetch it. History (history) stays mailbox-wide: every reader of
the wolt reads the same archive, whichever session a message was for.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, replace
from pathlib import Path

import conversation_log
import lodge_db
from resume_ids import stop_seen, stored_resume_id

MAX_PAYLOAD_BYTES = 32 * 1024  # of UTF-8
RETAIN_SECONDS = 30 * 86400    # acknowledged metadata, from the first ack
WHOLE = object()               # wake_facts: every lane's mail at once
HUMAN, AGENT = 0, 1            # priority: lower is fetched first
MESSAGE_PAGE = 50              # rows per page of the owner's viewer (Store.messages)
_MAX_INT = 2**63 - 1  # SQLite's INTEGER
# A reader that may act now; binds ? to its hash.
# Acknowledged metadata past its 30 days; binds ? to the cutoff. Absent to every read.
_EXPIRED = "m.state = 'acknowledged' AND m.acked_at < ?"
_VALID = ("SELECT r.mailbox, b.wolt FROM inbox_readers r JOIN inbox_mailboxes b ON b.id = r.mailbox"
          " JOIN sessions s ON s.name = r.session WHERE r.hash = ? AND r.revoked = 0"
          " AND b.state = 'open' AND s.status = 'running' AND s.wolt = b.wolt")


def enabled(wolts_dir) -> bool:
    """The lodge's switch: woltspace.json `inbox.enabled`, off when unreadable."""
    try:
        config = json.loads((Path(wolts_dir) / "woltspace.json").read_text())
        return config.get("inbox", {}).get("enabled") is True
    except (OSError, ValueError, AttributeError):
        return False


def native_hints(wolts_dir) -> bool:
    """woltspace.json `inbox.native_hints`: True for native hooks, missing or false for a
    pasted hint. Any other value is Invalid (a launch refuses before its effects)."""
    try:
        value = json.loads((Path(wolts_dir) / "woltspace.json").read_text()).get("inbox", {}).get("native_hints", False)
    except (OSError, ValueError, AttributeError):
        return False
    if isinstance(value, bool):
        return value
    raise Invalid("inbox.native_hints must be true or false")


class InboxError(Exception):
    code = "inbox_error"


class Invalid(InboxError, ValueError):
    """Malformed input; nothing was written."""
    code = "invalid"


class Conflict(InboxError):
    """The key holds a different body or destination."""
    code = "conflict"


class DestinationConflict(Conflict):
    """The key already holds this message for another session than the one this send names.
    `status` is the original receipt: the first destination stands."""
    code = "destination_conflict"

    def __init__(self, status):
        super().__init__(self.code)
        self.status = status


class Refused(InboxError):
    """Not allowed or a limit is reached; nothing was written. `code` names it."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class Unavailable(InboxError):
    """The store could not be read or written. After a write, whether it
    committed is unknown: retry the same call, or read again later.

    Its text is a fixed code: SQLite's own message (which may quote a body
    or a path) is dropped, never chained."""

    def __init__(self, code: str):
        super().__init__(f"inbox store unavailable ({code})")
        self.code = code


def _unavailable(exc: BaseException) -> Unavailable:
    busy = isinstance(exc, sqlite3.OperationalError) and "locked" in str(exc)
    return Unavailable("store_busy" if busy else "store_failed")


@dataclass(frozen=True)
class Limits:
    """Every bound the inbox keeps, supplied by the caller: there are no defaults."""
    pending: int            # unacknowledged messages, lodge-wide
    pending_bytes: int
    mailbox_pending: int
    mailbox_bytes: int
    keys: int               # messages retained, acknowledged ones included
    key_chars: int
    name_chars: int         # wolt, sender and session names
    events: int             # ring size
    page: int               # events per read
    busy_ms: int            # how long a write or read waits for another writer

    def __post_init__(self):
        for name, value in vars(self).items():
            if type(value) is not int or value < 1:
                raise Invalid(f"limit {name} must be a positive int")
        if self.page > self.events:
            raise Invalid("limit page exceeds events")


# What the lodge's own service uses.
LIMITS = Limits(pending=10_000, pending_bytes=64 * 2**20, mailbox_pending=1_000,
                mailbox_bytes=16 * 2**20, keys=100_000, key_chars=200, name_chars=200,
                events=10_000, page=500, busy_ms=5000)


@dataclass(frozen=True)
class Status:
    seq: int
    sender: str     # the sending wolt's or provider's name, for display
    key: str
    to: str
    priority: int
    state: str      # queued, claimed, held or acknowledged
    session: str | None = None  # the session it is for; None: the wolt's
    # On the admission that decided it only, never on a resend: the owner's message brought
    # its conversation back, "resume" (the stopped session it names) or "start" (a fresh one).
    revive: str | None = None


@dataclass(frozen=True)
class Delivery:
    seq: int
    sender: str
    priority: int
    body: str
    claim: int
    repeated: bool


@dataclass(frozen=True)
class Event:
    cursor: int
    seq: int
    state: str
    reason: str | None
    repeats: int


@dataclass(frozen=True)
class Page:
    events: list[Event]
    next: int       # pass back as `after`
    gap: bool       # events after `after` were pruned before this read
    oldest: int     # the ring's first and last cursor (0, 0 when empty)
    newest: int


def _text(value, cap: int, what: str, shortest: int = 1) -> str:
    """A string of shortest to cap characters that encodes as UTF-8."""
    if type(value) is not str or not shortest <= len(value) <= cap:
        raise Invalid(f"{what} must be a string of {shortest} to {cap} characters")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise Invalid(f"{what} is not valid UTF-8") from None
    return value


def _count(value, what: str, low: int) -> int:
    if type(value) is not int or not low <= value <= _MAX_INT:
        raise Invalid(f"{what} must be an int from {low}")
    return value


def _hash(token) -> bytes:
    if type(token) is not str or not 20 <= len(token) <= 200:
        raise Refused("reader_invalid")
    return hashlib.sha256(token.encode("utf-8", "replace")).digest()


def provider_key(sender: str, scope: str | None = None) -> str:
    """Internal idempotency namespace, independent of displayed attribution."""
    return f"provider:{sender}" if scope is None else f"provider-scope:{scope}:{sender}"


# The Lodge Teams page's mail is agent traffic shown under its own label; its
# receipts keep the namespace they were first written under (terminal, team).
TEAM_SENDER, TEAM_SCOPE, TEAM_LABEL = "terminal", "team", "Lodge Teams page"
# The most wolts one Teams press may wake (the Message team box, a room post to the team).
# Above it the send is refused before anything is queued.
TEAM_WAKE_MAX = 8


def team_body(label: str, text: str) -> str:
    return f"[message from {label}]\n{text}"


def open_mailbox(conn, root, wolt) -> int:
    """The wolt's open mailbox; a new one for a wolt the lodge knows."""
    row = conn.execute("SELECT id, state FROM inbox_mailboxes WHERE wolt=? AND state != 'closed'",
                       (wolt,)).fetchone()
    if row is not None:
        if row["state"] != "open":
            raise Refused("mailbox_archived")
        return row["id"]
    if not (wolt not in ("", ".", "..") and "/" not in wolt
            and (Path(root) / wolt / "wolt" / "wolt.json").is_file()):
        raise Refused("no_mailbox")
    return conn.execute("INSERT INTO inbox_mailboxes(wolt, state, created_at) VALUES (?, 'open', ?)",
                        (wolt, time.time())).lastrowid


class Store:
    def __init__(self, wolts_dir, limits: Limits):
        self.root = wolts_dir
        self.limits = limits
        # Conversation history: each new admission is archived in its own write.
        self.archive = conversation_log.enabled(wolts_dir)

    # -- readers and mailboxes, for the launcher and the lodge -----------------

    def grant(self, session: str, wolt: str) -> str | None:
        """Revoke the session's earlier readers and mint a new one on the
        wolt's mailbox, in one write. The token is returned once, never stored.
        None for a wolt that cannot have a mailbox: the revocation still holds."""
        _text(session, self.limits.name_chars, "session")
        _text(wolt, self.limits.name_chars, "wolt", 0)
        token = secrets.token_urlsafe(32)
        with self._write() as conn:
            conn.execute("UPDATE inbox_readers SET revoked=1 WHERE session=?", (session,))
            try:
                mailbox = open_mailbox(conn, self.root, wolt)
            except Refused as exc:
                if exc.code != "no_mailbox":
                    raise
                return None
            conn.execute("INSERT INTO inbox_readers(hash, mailbox, session, created_at) VALUES (?, ?, ?, ?)",
                         (_hash(token), mailbox, session, time.time()))
        return token

    def set_state(self, wolt: str, state: str) -> None:
        """archived blocks admission and claims; open undoes that; closed
        retires the mailbox for good, refused while it holds unacknowledged
        mail. A wolt with no mailbox has nothing to change."""
        if state not in ("open", "archived", "closed"):
            raise Invalid("state")
        with self._write() as conn:
            row = conn.execute("SELECT id FROM inbox_mailboxes WHERE wolt=? AND state != 'closed'",
                               (wolt,)).fetchone()
            if row is None:
                return
            if state == "closed" and conn.execute(
                    "SELECT 1 FROM inbox_messages WHERE mailbox=? AND state != 'acknowledged' LIMIT 1",
                    (row[0],)).fetchone():
                raise Refused("mailbox_custody")
            conn.execute("UPDATE inbox_mailboxes SET state=? WHERE id=?", (state, row[0]))
            if state == "closed":
                conn.execute("UPDATE inbox_readers SET revoked=1 WHERE mailbox=?", (row[0],))

    # -- the waker's (inbox_wake.py), under the agent's lifecycle lock ------------

    def wake_facts(self, wolt: str, session=WHOLE) -> dict | None:
        """The open mailbox's queued counts, its wake state and the mail no wake answered
        yet, in one snapshot. session: one lane of it, the mail for that session and that
        lane's own state (None: the wolt's lane, mail that names no session); left out, the
        whole mailbox against the wolt lane's state, as a caller that only reads the shared
        outcomes wants it."""
        with self._read() as conn:
            row = conn.execute("SELECT id, state, wake FROM inbox_mailboxes WHERE wolt=?"
                               " AND state != 'closed'", (wolt,)).fetchone()
            if row is None:
                return None
            stored = json.loads(row["wake"] or "{}")
            wake = {k: v for k, v in stored.items() if k != "lanes"}
            lane, lane_args = "", ()
            if session is not WHOLE:
                lane, lane_args = " AND m.session IS ?", (session,)
                if session is not None:  # its own cursor, reservation and hint; the rest is shared
                    wake = {**{k: v for k, v in wake.items() if k in ("outcomes", "chats")},
                            **stored.get("lanes", {}).get(session, {})}
            # mail after the last one a wake answered, in any state (before any answer: the
            # queued only); a reader's session once one has taken it
            since, args = (("m.seq > ?", (wake["answered"],)) if "answered" in wake
                           else ("m.state = 'queued'", ()))
            queued = f"FROM inbox_messages m WHERE m.mailbox=? AND m.state='queued'{lane}"
            return {"open": row["state"] == "open", "wake": wake,
                    "queued": conn.execute(f"SELECT count(*) {queued}", (row["id"], *lane_args)).fetchone()[0],
                    "human": conn.execute(f"SELECT count(*) {queued} AND m.priority=?",
                                          (row["id"], *lane_args, HUMAN)).fetchone()[0],
                    "human_seq": conn.execute(f"SELECT max(m.seq) {queued} AND m.priority=?",
                                              (row["id"], *lane_args, HUMAN)).fetchone()[0],
                    "prefer_queued": conn.execute(  # the preference's own message, still for its session
                        "SELECT 1 FROM inbox_messages WHERE seq=? AND state='queued'",
                        ((wake.get("prefer") or {}).get("seq"),)).fetchone() is not None,
                    "senders": list(dict.fromkeys(  # who the queued agent mail is from, oldest first
                        name for name, in conn.execute(
                            f"SELECT m.sender_name {queued} AND m.priority != ? ORDER BY m.seq",
                            (row["id"], *lane_args, HUMAN)))),
                    "waiting": [{"seq": seq, "human": priority == HUMAN, "session": None}  # still queued
                                for seq, priority in conn.execute(
                        f"SELECT m.seq, m.priority {queued} ORDER BY m.seq", (row["id"], *lane_args))],
                    "unanswered": [{"seq": seq, "human": priority == HUMAN, "session": taker}
                                   for seq, priority, taker in conn.execute(
                        "SELECT m.seq, m.priority, CASE WHEN m.state != 'queued' THEN r.session END"
                        " FROM inbox_messages m LEFT JOIN inbox_readers r ON r.hash = m.reader"
                        f" WHERE m.mailbox=? AND {since}{lane} ORDER BY m.seq", (row["id"], *args, *lane_args))]}

    def lanes(self, wolt: str) -> list[str | None]:
        """The destinations a wake has work for: every session (None: the wolt itself) with
        mail queued, or with mail past its lane's answered cursor. Sessions first, by name."""
        with self._read() as conn:
            row = conn.execute("SELECT id, wake FROM inbox_mailboxes WHERE wolt=? AND state != 'closed'",
                               (wolt,)).fetchone()
            if row is None:
                return []
            stored = json.loads(row["wake"] or "{}")
            found = {name for name, in conn.execute(
                "SELECT DISTINCT session FROM inbox_messages WHERE mailbox=? AND state='queued'", (row["id"],))}
            cursors = {None: stored.get("answered"),
                       **{name: lane.get("answered") for name, lane in stored.get("lanes", {}).items()}}
            for name, cursor in cursors.items():
                if cursor is not None and name not in found and conn.execute(
                        "SELECT 1 FROM inbox_messages WHERE mailbox=? AND session IS ? AND seq > ? LIMIT 1",
                        (row["id"], name, cursor)).fetchone():
                    found.add(name)
            return sorted(found - {None}) + ([None] if None in found else [])

    def reader_session(self, token: str) -> tuple[str, str] | None:
        """(session, wolt) of a valid reader, or None."""
        with self._read() as conn:
            row = conn.execute(_VALID.replace("SELECT r.mailbox, b.wolt", "SELECT r.session, b.wolt"),
                               (_hash(token),)).fetchone()
            return (row[0], row[1]) if row else None

    def queued_wolts(self) -> list[str]:
        with self._read() as conn:
            return [row[0] for row in conn.execute(
                "SELECT DISTINCT b.wolt FROM inbox_mailboxes b JOIN inbox_messages m ON m.mailbox = b.id"
                " WHERE b.state = 'open' AND m.state = 'queued'")]

    def high_water(self, wolt: str) -> int:
        """The highest seq committed to the wolt's mailbox so far (-1: none). A wake's bound."""
        with self._read() as conn:
            row = conn.execute("SELECT max(m.seq) FROM inbox_messages m JOIN inbox_mailboxes b ON b.id = m.mailbox"
                               " WHERE b.wolt=? AND b.state != 'closed'", (wolt,)).fetchone()
            return -1 if row is None or row[0] is None else row[0]

    def wake_wolts(self) -> list[str]:
        """Every wolt a wake has work for: mail queued, or mail no wake answered yet."""
        with self._read() as conn:
            wolts = [row[0] for row in conn.execute("SELECT wolt FROM inbox_mailboxes WHERE state = 'open'")]
        return [wolt for wolt in wolts if self.lanes(wolt)]

    def set_wake(self, wolt: str, wake: dict, session: str | None = None, *, reset: bool = False) -> None:
        """The waker's write, to one lane's state (session; None: the wolt's lane, the top
        level). What admission records in the same field (_note) is kept from the stored
        state, never from the waker's copy: the baseline once set, the preferred session,
        and the routes of the mail not answered yet. A lane's cursor never moves back. The
        outcomes are one ring for every lane. A lane with nothing past its cursor and
        nothing queued is dropped. reset (the operator's rearm): every other lane keeps
        only its cursor."""
        with self._write() as conn:
            row = conn.execute("SELECT id, wake FROM inbox_mailboxes WHERE wolt=? AND state != 'closed'",
                               (wolt,)).fetchone()
            if row is None:
                return
            stored, wake = json.loads(row["wake"] or "{}"), dict(wake or {})
            lanes = {name: dict(lane) for name, lane in stored.get("lanes", {}).items()}
            if session is None:
                top = {k: v for k, v in wake.items() if k not in ("prefer", "chats", "lanes")}
            else:
                top = {k: v for k, v in stored.items() if k not in ("prefer", "chats", "lanes", "outcomes")}
                if "outcomes" in wake or "outcomes" in stored:
                    top["outcomes"] = wake.get("outcomes", stored.get("outcomes"))
                lane, old = {k: wake[k] for k in ("answered", "reserved", "hinted", "stuck") if k in wake}, lanes.get(session, {})
                if "answered" in old:
                    lane["answered"] = max(lane.get("answered", old["answered"]), old["answered"])
                if "revive" in old and not ("revive" in wake and wake["revive"] is None):
                    lane["revive"] = old["revive"]  # admission's; only an explicit None clears it
                    if "seen" in old:
                        lane["seen"] = old["seen"]
                lanes[session] = lane
            if "answered" in stored:
                top["answered"] = max(top.get("answered", stored["answered"]), stored["answered"])
            if reset:
                lanes = {name: {k: lane[k] for k in ("answered", "revive", "seen") if k in lane}
                         for name, lane in lanes.items() if "answered" in lane or "revive" in lane}
            mail = conn.execute(
                "SELECT seq, session, state FROM inbox_messages WHERE mailbox=? AND (state='queued' OR seq > ?)",
                (row["id"], min([top.get("answered", -1)] + [lane.get("answered", -1) for lane in lanes.values()]))
            ).fetchall()
            sessions = {str(seq): name for seq, name, _ in mail}
            held = {str(seq) for seq, name, state in mail if name is not None and state == "queued"}

            def cursor(name):
                return (top if name is None else lanes.get(name, {})).get("answered", -1)
            lanes = {name: lane for name, lane in lanes.items() if lane and (
                "reserved" in lane or "stuck" in lane or "revive" in lane or any(n == name and int(k) > cursor(name) for k, n in sessions.items())
                or conn.execute("SELECT 1 FROM inbox_messages WHERE mailbox=? AND session=? AND state='queued' LIMIT 1",
                                (row["id"], name)).fetchone())}
            if "prefer" in stored:
                top["prefer"] = stored["prefer"]
            # a route is kept until its own message's lane has answered it, and while mail for
            # one session still waits there: a later stop of that session is told on its chat
            chats = {k: v for k, v in stored.get("chats", {}).items()
                     if k in held or int(k) > cursor(sessions.get(k) if k in sessions else None)}
            if chats:
                top["chats"] = chats
            if lanes:
                top["lanes"] = lanes
            conn.execute("UPDATE inbox_mailboxes SET wake=? WHERE wolt=? AND state != 'closed'",
                         (json.dumps(top) if top else None, wolt))

    # -- the reader's -----------------------------------------------------------

    def send(self, token: str, to: str, key: str, body: str, session: str | None = None) -> Status:
        """Mail from the reader's own wolt, always at agent priority. session: the one the
        sender named, its destination (_admit refuses one that cannot take mail)."""
        reader = _hash(token)
        if session is not None:
            _text(session, self.limits.name_chars, "session")

        def sender(conn):
            mailbox, wolt = self._reader(conn, reader)
            return f"mailbox:{mailbox}", wolt
        return self._admit(sender, key, to, body, AGENT, route={"session": session}, explicit=True)

    def admit(self, sender: str, key: str, to: str, body: str, *, human: bool = False,
              mailbox: int | None = None, route: dict | None = None, explicit: bool = False,
              revive: str | None = None, start_fresh: bool = False, allow_replace: bool = True) -> Status:
        """Library admission for a trusted provider that has verified its
        sender itself; only it may say human. route: {"session", "chat"}, the
        session the message is for (its destination) and the chat its answer
        goes to, recorded with the message (_note). explicit: the sender chose
        the session itself (a terminal's send), so naming another under a used
        key is a DestinationConflict; a connector's resend of an event is not.
        revive: only for the owner's own message, verified by the caller: a name
        no session has yet. When the named session can take no mail, the message
        brings its conversation back instead of being refused, decided in this
        same write (_revival) and carried out by the waker; Status.revive says
        which. start_fresh is reserved for an owner-verified direct chat opener:
        its new, unused session name and the queued message commit together, and
        the wake starts that session only after admission. A reader's send can
        never ask for either."""
        _text(sender, self.limits.name_chars, "sender")
        return self._admit(lambda conn: (provider_key(sender), sender), key, to, body, HUMAN if human else AGENT,
                           mailbox, route, explicit=explicit, revive=revive, start_fresh=start_fresh,
                           allow_replace=allow_replace)

    def admit_within(self, conn, sender: str, key: str, to: str, body: str, *, human: bool = False,
                     route: dict | None = None, revive: str | None = None,
                     key_scope: str | None = None, name: str | None = None) -> Status:
        """admit, inside the caller's open lodge_db write: the caller's own changes commit
        with the message or not at all. Never call admit there: it opens a write of its
        own and waits on this one."""
        _text(sender, self.limits.name_chars, "sender")
        name = sender if name is None else _text(name, self.limits.name_chars, "name")
        self._prune(conn, time.time())
        return self._admit(lambda conn: (provider_key(sender, key_scope), name), key, to, body,
                           HUMAN if human else AGENT, route=route, within=conn, revive=revive)

    def fetch(self, token: str) -> Delivery | None:
        """The reader's open claim again, or a claim on the next queued
        message it may take (human first, then oldest), or None when there is
        none: mail for its own session, and mail that names no session."""
        reader = _hash(token)
        with self._write() as conn:
            mailbox, _ = self._reader(conn, reader)
            session = conn.execute("SELECT session FROM inbox_readers WHERE hash=?", (reader,)).fetchone()[0]
            row = conn.execute("SELECT * FROM inbox_messages WHERE reader=? AND state='claimed'",
                               (reader,)).fetchone()
            repeated = row is not None
            if row is None:
                # The reserved fresh-chat key is session-bound; put that opener first
                # without changing ordinary FIFO or human-before-agent priority.
                row = conn.execute("SELECT * FROM inbox_messages WHERE mailbox=? AND state='queued'"
                                   " AND (session IS NULL OR session = ?)"
                                   " ORDER BY priority, CASE WHEN session = ? AND priority = 0"
                                   " AND sender LIKE 'provider:connector:%' AND key LIKE 'fresh-chat:%'"
                                   " THEN 0 ELSE 1 END, seq LIMIT 1", (mailbox, session, session)).fetchone()
                if row is None:
                    return None
                conn.execute("UPDATE inbox_messages SET state='claimed', reader=?, claim=claim+1"
                             " WHERE seq=?", (reader, row["seq"]))
                self._event(conn, row["seq"], "claimed", None)
            claim = row["claim"] + (0 if repeated else 1)
        sender, body = row["sender_name"], row["body"].decode("utf-8")
        if row["sender"] == provider_key(TEAM_SENDER, TEAM_SCOPE) and sender == TEAM_SENDER:
            # Queued before the label: shown under it, stored and archived as written.
            sender, legacy = TEAM_LABEL, team_body(TEAM_SENDER, "")
            if body.startswith(legacy):
                body = team_body(TEAM_LABEL, body[len(legacy):])
        return Delivery(row["seq"], sender, row["priority"], body, claim, repeated)

    def ack(self, token: str, seq: int, claim: int) -> Status:
        return self.ack_for_wake(token, seq, claim)[0]

    def ack_for_wake(self, token: str, seq: int, claim: int) -> tuple[Status, str | None]:
        """Receipt, by the claiming reader only: the body goes, its usage is
        freed and the event written, in one commit. Again: no change."""
        reader, now = _hash(token), time.time()
        with self._write() as conn:
            row = self._claimed(conn, reader, seq, claim, ("claimed", "acknowledged"))
            changed = row["state"] == "claimed"
            if changed:
                conn.execute("UPDATE inbox_messages SET state='acknowledged', body=NULL, acked_at=?"
                             " WHERE seq=?", (now, seq))
                conn.execute("UPDATE inbox_readers SET acks=acks+1 WHERE hash=?", (reader,))
                self._charge(conn, row["mailbox"], -1, -row["size"], 0)
                self._event(conn, seq, "acknowledged", None)
            status = self._status(conn, "m.seq=?", (seq,))
            session = conn.execute("SELECT session FROM inbox_readers WHERE hash=?", (reader,)).fetchone()[0]
            return status, session if changed else None

    def release(self, token: str, seq: int, claim: int) -> Status:
        """Give an unhandled claim back: queued again, for any reader."""
        reader = _hash(token)
        with self._write() as conn:
            self._claimed(conn, reader, seq, claim, ("claimed",))
            conn.execute("UPDATE inbox_messages SET state='queued', reader=NULL WHERE seq=?", (seq,))
            self._event(conn, seq, "queued", "released")
            return self._status(conn, "m.seq=?", (seq,))

    def status(self, token: str, key: str | None = None) -> Status | dict | None:
        """With key: a message this reader's wolt sent (None when not retained).
        Without: how many messages its mailbox holds in each state. Reads only."""
        reader, cutoff = _hash(token), time.time() - RETAIN_SECONDS
        if key is not None:
            _text(key, self.limits.key_chars, "key")
        with self._read() as conn:
            conn.execute("BEGIN")  # one snapshot: the reader is checked in the read it allows
            mailbox, _ = self._reader(conn, reader)
            if key is not None:
                return self._status(conn, f"m.sender=? AND m.key=? AND NOT ({_EXPIRED})",
                                    (f"mailbox:{mailbox}", key, cutoff))
            rows = conn.execute(
                "SELECT state, count(*) FROM (SELECT CASE WHEN m.state='claimed' AND NOT EXISTS ("
                + _VALID.replace("r.hash = ?", "r.hash = m.reader") + ") THEN 'held' ELSE m.state END state"
                f" FROM inbox_messages m WHERE m.mailbox=? AND NOT ({_EXPIRED})) GROUP BY state",
                (mailbox, cutoff)).fetchall()
        return {state: 0 for state in ("queued", "claimed", "held", "acknowledged")} | dict(rows)

    def history(self, token: str, before: int | None = None, limit: int = 20,
                max_bytes: int = 64 * 1024) -> dict:
        """The archived conversation this reader's mailbox sent or received
        (conversation_log.history), newest first; before: the previous page's next.
        Reads only: nothing is claimed, acknowledged, pruned or woken."""
        reader = _hash(token)
        if before is not None:
            _count(before, "before", 1)
        if type(limit) is not int or not 1 <= limit <= conversation_log.MAX_LIMIT:
            raise Invalid(f"limit must be an int from 1 to {conversation_log.MAX_LIMIT}")
        if type(max_bytes) is not int or not 4096 <= max_bytes <= conversation_log.MAX_BYTES:
            raise Invalid(f"max_bytes must be an int from 4096 to {conversation_log.MAX_BYTES}")
        with self._read() as conn:
            conn.execute("BEGIN")  # one snapshot: the reader is checked in the read it allows
            mailbox, _ = self._reader(conn, reader)
            page = conversation_log.history(conn, mailbox, before, limit, max_bytes, self.archive)
            conn.execute("COMMIT")
        return page

    def teams(self, token: str) -> list[dict]:
        """The current teams of this reader's mailbox (team_roster.memberships), when the lodge
        turns team discovery on; Refused("unsupported") otherwise. Reads only."""
        import team_roster  # it imports this module
        if not team_roster.discovery_enabled(self.root):
            raise Refused("unsupported")
        reader = _hash(token)
        with self._read() as conn:
            conn.execute("BEGIN")  # one snapshot: the reader is checked in the read it allows
            mailbox, _ = self._reader(conn, reader)
            teams = team_roster.memberships(conn, mailbox)
            conn.execute("COMMIT")
        slugs = team_roster.team_folders.index(self.root)  # each team's folder: <wolts_dir>/teams/<slug>/
        return [{**team, "slug": slugs.get(team["team_id"])} for team in teams]

    def events(self, after: int = 0, limit: int | None = None) -> Page:
        _count(after, "after", 0)
        limit = self.limits.page if limit is None else min(_count(limit, "limit", 1), self.limits.page)
        with self._read() as conn:
            conn.execute("BEGIN")  # one snapshot: a prune between the reads cannot fake a gap
            oldest, newest = conn.execute(
                "SELECT coalesce(min(cursor), 0), coalesce(max(cursor), 0) FROM inbox_events").fetchone()
            rows = conn.execute(
                "SELECT * FROM inbox_events WHERE cursor > ? ORDER BY cursor LIMIT ?",
                (after, limit)).fetchall()
            conn.execute("COMMIT")
        events = [Event(r["cursor"], r["seq"], r["state"], r["reason"], r["repeats"]) for r in rows]
        return Page(events, events[-1].cursor if events else after, oldest > after + 1,
                    oldest, newest)

    # -- inside a write ---------------------------------------------------------

    def _admit(self, sender_of, key, to, body, priority, expected=None, route=None, within=None,
               explicit=False, revive=None, start_fresh=False, allow_replace=True) -> Status:
        _text(key, self.limits.key_chars, "key")
        _text(to, self.limits.name_chars, "to")
        payload = _text(body, MAX_PAYLOAD_BYTES, "body", 0).encode("utf-8")
        if len(payload) > MAX_PAYLOAD_BYTES:
            raise Invalid(f"body exceeds {MAX_PAYLOAD_BYTES} bytes of UTF-8")
        digest, now = hashlib.sha256(payload).digest(), time.time()
        session = (route or {}).get("session")  # None: the wolt's. Anything else must be a name
        if session is not None and (type(session) is not str or not session):
            raise Invalid("session must be a non-empty string")  # its length is the registry's: it must be a row there
        if revive is not None and (type(revive) is not str or not revive):
            raise Invalid("revive must be a non-empty string")  # a session's name, as the launcher makes them
        if start_fresh and (priority != HUMAN or not key.startswith("fresh-chat:") or not session or not session.startswith(to + "-") or revive is not None):
            raise Invalid("fresh session requires human mail and a new session name")
        plan = seen = None
        with nullcontext(within) if within is not None else self._write() as conn:
            sender, name = sender_of(conn)
            row = conn.execute("SELECT * FROM inbox_messages WHERE sender=? AND key=?", (sender, key)).fetchone()
            if row is not None:
                current = conn.execute("SELECT id FROM inbox_mailboxes WHERE wolt=? AND state != 'closed'",
                                       (to,)).fetchone()
                if ((row["mailbox"], row["priority"], row["size"], row["digest"])
                        != (current and current[0], priority, len(payload), digest)
                        or row["body"] is not None and row["body"] != payload):
                    raise Conflict("conflict")  # fixed: the key is the caller's text
                # A resend is the message already queued, and its first destination stands
                # (Status.session says which): a chat that moved on since never moves its mail.
                # A sender that chose another session itself is told so, with that receipt.
                if explicit and session is not None and row["session"] != session:
                    raise DestinationConflict(self._status(conn, "m.seq=?", (row["seq"],)))
                return self._status(conn, "m.seq=?", (row["seq"],))
            mailbox = open_mailbox(conn, self.root, to)
            if expected is not None and mailbox != expected:  # bound to that very mailbox: its wolt was recreated
                raise Refused("no_mailbox")
            if start_fresh:
                if conn.execute("SELECT 1 FROM sessions WHERE name=?", (session,)).fetchone():
                    raise Invalid("fresh session name is already in use")
                plan = "start"
            elif session is not None:
                try:
                    self._destination(conn, to, session)
                except Refused as refused:
                    plan, session, seen = self._revival(
                        conn, session, revive, refused, allow_replace=allow_replace,
                    )
            lodge, mine = self._usage(conn, ""), self._usage(conn, str(mailbox))
            limits = self.limits
            for code, over in (
                ("keys", lodge["keys"] >= limits.keys),
                ("pending", lodge["pending"] >= limits.pending),
                ("pending_bytes", lodge["bytes"] + len(payload) > limits.pending_bytes),
                ("mailbox_pending", mine["pending"] >= limits.mailbox_pending),
                ("mailbox_bytes", mine["bytes"] + len(payload) > limits.mailbox_bytes),
            ):
                if over:
                    raise Refused(code)
            seq = conn.execute(
                "INSERT INTO inbox_messages(sender, sender_name, key, mailbox, priority, body, size, digest,"
                " state, created_at, session) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?)",
                (sender, name, key, mailbox, priority, payload, len(payload), digest, now, session)).lastrowid
            self._charge(conn, mailbox, 1, len(payload), 1)
            self._event(conn, seq, "queued", None)
            self._note(conn, mailbox, seq, priority, {**(route or {}), "session": session, "revive": plan, "seen": seen}, now)
            if self.archive:  # the admitted text as it is queued, in this same commit
                conversation_log.append(
                    conn, kind="inbox", text=body, at=now, human=priority == HUMAN, sender_name=name,
                    sender_mailbox=int(sender[8:]) if sender.startswith("mailbox:") else None,
                    recipient_mailbox=mailbox, recipient_name=to)
            status = self._status(conn, "m.seq=?", (seq,))
            return replace(status, revive=plan) if plan else status

    @staticmethod
    def _revival(conn, session: str, fresh: str | None, refused: Refused, *,
                 allow_replace: bool = True) -> tuple[str, str, dict | None]:
        """The owner's message for a session that can take no mail (refused), when its
        caller allows a revival (fresh). Returns (plan, destination, seen):
        ("resume", that session, the stop it saw) when the owner had stopped it, or it was
        orphaned (its runtime went away under it), and its conversation can be resumed,
        since their message to it is their word to bring it back, as it stood then and
        under no later stop (resume_ids.stop_seen); ("start", fresh, None) when
        it ended, has nothing to resume, failed to resume, is archived or is gone and
        `allow_replace` is true: a new session under that name, which only this mail's
        lane will start. When `allow_replace` is false (1:1 session-bound chats), an
        unresumable session raises `refused` instead of silently spawning a replacement.
        Never an existing sibling. A session still being stopped, or another wolt's, is
        refused as ever."""
        if not fresh or refused.code in ("session_stopping", "session_not_wolts"):
            raise refused
        row = conn.execute("SELECT status, finished_at, record FROM sessions WHERE name=?", (session,)).fetchone()
        stopped = refused.code == "session_stopped" and row is not None and row["status"] != "archived"
        # lost with its runtime (a restart, a crash): nobody ended it, and its conversation is on disk
        orphaned = refused.code == "session_ended" and row is not None and row["status"] == "orphaned"
        if stopped or orphaned:
            try:
                record = json.loads(row["record"] or "{}")
            except ValueError:
                record = {}
            if stored_resume_id(record) and not record.get("resume_failed"):
                return "resume", session, stop_seen({**record, "finished_at": row["finished_at"]})
        if not allow_replace:
            raise refused
        if conn.execute("SELECT 1 FROM sessions WHERE name=?", (fresh,)).fetchone():
            raise Invalid("revive must name no existing session")
        return "start", fresh, None

    @staticmethod
    def _destination(conn, wolt: str, session: str) -> None:
        """Take a named session only if it can read the mail, judged in the admission's own
        write: running, or resting with a conversation the waker may resume. Refused:
        session_unknown (no such row), session_not_wolts (another wolt's), session_stopping
        (a stop is under way: retry), session_stopped (stopped, archived, or resting under
        the owner's stop mark), session_unresumable (resting with nothing to resume, or
        whose resume failed), session_ended (completed, failed, or any other state)."""
        row = conn.execute("SELECT wolt, status, record FROM sessions WHERE name=?", (session,)).fetchone()
        if row is None:
            raise Refused("session_unknown")
        if row["wolt"] != wolt:
            raise Refused("session_not_wolts")
        status = row["status"]
        if status == "running":
            return
        if status == "stopping":
            raise Refused("session_stopping")
        if status in ("stopped", "archived"):
            raise Refused("session_stopped")
        if status != "resting":
            raise Refused("session_ended")
        try:
            record = json.loads(row["record"] or "{}")
        except ValueError:
            record = {}
        if record.get("wake_inhibit"):
            raise Refused("session_stopped")
        if record.get("resume_failed") or not stored_resume_id(record):
            raise Refused("session_unresumable")

    @staticmethod
    def _note(conn, mailbox: int, seq: int, priority: int, route: dict, now: float) -> None:
        """The waker's accounting, in the admission's own write (inbox_wake answers human mail
        only once its route is here): on the mailbox's first admission since accounting
        began, the answered baseline just below the queued mail, whose human messages take
        the default route; the preferred session; and a human message's route (None: the
        default channel). A duplicate admission never gets here."""
        wake = json.loads(conn.execute("SELECT wake FROM inbox_mailboxes WHERE id=?", (mailbox,)).fetchone()[0]
                          or "{}")
        chats = wake.setdefault("chats", {})
        if "answered" not in wake:  # older mail already handled is never answered again
            queued = conn.execute("SELECT seq, priority FROM inbox_messages WHERE mailbox=? AND state='queued'"
                                  " ORDER BY seq", (mailbox,)).fetchall()
            wake["answered"] = queued[0][0] - 1
            chats.update({str(q): None for q, p in queued if p == HUMAN})
        if route.get("session"):
            wake["prefer"] = {"session": route["session"], "seq": seq, "at": int(now)}
            lane = wake.setdefault("lanes", {}).setdefault(route["session"], {})
            if route.get("revive"):  # the waker's order to bring it back, kept until it has
                lane["revive"] = route["revive"]
                lane.pop("seen", None)  # the stop this message saw, and no earlier message's
                if route.get("seen"):
                    lane["seen"] = route["seen"]
            if "answered" not in lane:  # the session's own baseline, just below its queued mail
                lane["answered"] = conn.execute(
                    "SELECT min(seq) FROM inbox_messages WHERE mailbox=? AND session=? AND state='queued'",
                    (mailbox, route["session"])).fetchone()[0] - 1
        if priority == HUMAN:
            chats[str(seq)] = route.get("chat")
        conn.execute("UPDATE inbox_mailboxes SET wake=? WHERE id=?", (json.dumps(wake), mailbox))

    @staticmethod
    def _reader(conn, reader: bytes) -> tuple[int, str]:
        row = conn.execute(_VALID, (reader,)).fetchone()
        if row is None:
            raise Refused("reader_invalid")
        return row[0], row[1]

    def _claimed(self, conn, reader, seq, claim, states):
        """The message this valid reader holds under exactly this claim."""
        _count(seq, "seq", 1)
        _count(claim, "claim", 1)
        self._reader(conn, reader)
        row = conn.execute("SELECT * FROM inbox_messages WHERE seq=? AND reader=? AND claim=?",
                           (seq, reader, claim)).fetchone()
        if row is None or row["state"] not in states:
            raise Refused("stale_claim")
        return row

    @staticmethod
    def _status(conn, where, args) -> Status | None:
        row = conn.execute(
            "SELECT m.seq, m.sender_name, m.key, b.wolt, m.priority, CASE WHEN m.state='claimed' AND NOT EXISTS ("
            + _VALID.replace("r.hash = ?", "r.hash = m.reader") + ") THEN 'held' ELSE m.state END, m.session"
            " FROM inbox_messages m JOIN inbox_mailboxes b ON b.id = m.mailbox WHERE " + where,
            args).fetchone()
        return None if row is None else Status(*row)

    def _prune(self, conn, now) -> None:
        """Acknowledged metadata past its 30 days, never anything else."""
        cutoff = now - RETAIN_SECONDS
        for mailbox, count in conn.execute(
                f"SELECT mailbox, count(*) FROM inbox_messages m WHERE {_EXPIRED} GROUP BY mailbox",
                (cutoff,)).fetchall():
            self._charge(conn, mailbox, 0, 0, -count)
        conn.execute(f"DELETE FROM inbox_messages AS m WHERE {_EXPIRED}", (cutoff,))
        conn.execute("DELETE FROM inbox_readers WHERE revoked=1 AND created_at < ? AND hash NOT IN"
                     " (SELECT reader FROM inbox_messages WHERE reader IS NOT NULL)", (cutoff,))

    # -- storage --------------------------------------------------------------

    @contextmanager
    def _write(self):
        """Every durable write first drops what has expired: an expired
        receipt is unknown from then on, never acknowledged again."""
        try:
            with lodge_db.write(self.root, durable=True, busy_ms=self.limits.busy_ms) as conn:
                self._prune(conn, time.time())
                yield conn
        except (sqlite3.Error, OSError) as exc:
            raise _unavailable(exc) from None

    @contextmanager
    def _read(self):
        try:
            conn = lodge_db.connect(self.root, readonly=True, busy_ms=self.limits.busy_ms)
            try:
                yield conn
            finally:
                conn.close()
        except (sqlite3.Error, OSError) as exc:
            raise _unavailable(exc) from None

    @staticmethod
    def _usage(conn, scope):
        row = conn.execute("SELECT * FROM inbox_usage WHERE scope=?", (scope,)).fetchone()
        return row or {"pending": 0, "bytes": 0, "keys": 0}

    @staticmethod
    def _charge(conn, mailbox, pending, size, keys):
        for scope in ("", str(mailbox)):
            conn.execute(
                "INSERT INTO inbox_usage(scope, pending, bytes, keys) VALUES (?, ?, ?, ?)"
                " ON CONFLICT(scope) DO UPDATE SET pending=pending+excluded.pending,"
                " bytes=bytes+excluded.bytes, keys=keys+excluded.keys",
                (scope, pending, size, keys))

    def _event(self, conn, seq, state, reason):
        """Append to the ring, or count a repeat of the newest event."""
        last = conn.execute("SELECT * FROM inbox_events ORDER BY cursor DESC LIMIT 1").fetchone()
        if last is not None and (last["seq"], last["state"], last["reason"]) == (seq, state, reason):
            conn.execute("UPDATE inbox_events SET repeats=repeats+1 WHERE cursor=?", (last["cursor"],))
            return
        cursor = conn.execute("INSERT INTO inbox_events(seq, state, reason) VALUES (?, ?, ?)",
                              (seq, state, reason)).lastrowid
        conn.execute("DELETE FROM inbox_events WHERE cursor <= ?", (cursor - self.limits.events,))

    # -- the lodge's view, counts only -----------------------------------------

    def summary(self) -> list[dict]:
        """Each mailbox not closed, in one read snapshot: queued human and agent
        mail, claimed and held, and when the oldest queued message came. Mail
        for a human first, then the longest waiting. Reads no body, sender or key."""
        held = ("CASE WHEN m.state = 'claimed' AND NOT EXISTS ("
                + _VALID.replace("r.hash = ?", "r.hash = m.reader") + ") THEN 'held' ELSE m.state END")
        with self._read() as conn:
            rows = conn.execute(
                "SELECT b.wolt, b.state, coalesce(sum(s.st = 'queued' AND s.priority = ?), 0) human,"
                " coalesce(sum(s.st = 'queued' AND s.priority = ?), 0) agent, coalesce(sum(s.st = 'claimed'), 0) claimed,"
                " coalesce(sum(s.st = 'held'), 0) held, min(CASE WHEN s.st = 'queued' THEN s.created_at END) oldest"
                " FROM inbox_mailboxes b LEFT JOIN (SELECT m.mailbox, m.priority, m.created_at, " + held + " st"
                " FROM inbox_messages m WHERE m.state != 'acknowledged') s ON s.mailbox = b.id"
                " WHERE b.state != 'closed' GROUP BY b.id ORDER BY human > 0 DESC, oldest IS NULL, oldest, b.wolt",
                (HUMAN, AGENT)).fetchall()
        return [{"wolt": r[0], "state": r[1], "queued_human": r[2], "queued_agent": r[3],
                 "claimed": r[4], "held": r[5], "oldest_queued_at": r[6]} for r in rows]

    def messages(self, wolt: str | None = None, before: int | None = None, limit: int = MESSAGE_PAGE) -> dict:
        """The owner's read-only view of retained mail, newest first: every queued, claimed or
        held message (an acknowledged one has no text left) for one receiver, or all when wolt
        is None. Each row: seq (the page cursor only), the sender's name, sender_wolt (set only
        while the sending mailbox is open, so it names a real wolt), human, when it came, its
        state and its text. Never a key, claim, reader or route. before: the previous page's
        oldest seq; next: this page's, or None on the last page."""
        if wolt is not None:
            _text(wolt, self.limits.name_chars, "wolt")
        cursor = _MAX_INT if before is None else _count(before, "before", 1)
        limit = min(_count(limit, "limit", 1), MESSAGE_PAGE)
        held = ("CASE WHEN m.state = 'claimed' AND NOT EXISTS ("
                + _VALID.replace("r.hash = ?", "r.hash = m.reader") + ") THEN 'held' ELSE m.state END")
        with self._read() as conn:
            rows = conn.execute(
                "SELECT m.seq, m.sender_name, src.wolt, m.priority, m.created_at, " + held + ", m.body"
                " FROM inbox_messages m JOIN inbox_mailboxes dest ON dest.id = m.mailbox"
                " LEFT JOIN inbox_mailboxes src ON m.sender = 'mailbox:' || src.id AND src.state = 'open'"
                " WHERE m.state != 'acknowledged' AND dest.state != 'closed' AND (? IS NULL OR dest.wolt = ?)"
                " AND m.seq < ? ORDER BY m.seq DESC LIMIT ?", (wolt, wolt, cursor, limit + 1)).fetchall()
        page = [{"seq": r[0], "sender": r[1], "sender_wolt": r[2], "human": r[3] == HUMAN, "at": r[4],
                 "state": r[5], "text": (r[6] or b"").decode("utf-8", "replace")} for r in rows[:limit]]
        return {"messages": page, "next": page[-1]["seq"] if len(rows) > limit else None}

    def unnoticed_agent_mail(self, wolt: str, reason: str, session=WHOLE) -> list[dict]:
        """Queued mail for the wolt from other agents (never a provider: a lodge
        notice is never noticed) without a lodge notice for this reason yet:
        its seq, the sending mailbox's wolt (only while that very mailbox is
        not closed: a recreated wolt is someone else) and the sender's own key.
        session: only the mail of that lane (None: mail that names no session).
        Reads no body."""
        lane, lane_args = ("", ()) if session is WHOLE else (" AND m.session IS ?", (session,))
        with self._read() as conn:
            rows = conn.execute(
                "SELECT m.seq, s.wolt, m.key, s.id FROM inbox_messages m JOIN inbox_mailboxes b ON b.id = m.mailbox"
                " JOIN inbox_mailboxes s ON m.sender = 'mailbox:' || s.id AND s.state != 'closed'"
                f" WHERE b.wolt = ? AND b.state != 'closed' AND m.state = 'queued'{lane}"
                " AND NOT EXISTS (SELECT 1 FROM inbox_messages n"
                " WHERE n.sender = 'provider:lodge' AND n.key = 'stuck:' || m.seq || ':' || ?) ORDER BY m.seq",
                (wolt, *lane_args, reason)).fetchall()
        return [{"seq": r[0], "sender": r[1], "key": r[2], "mailbox": r[3]} for r in rows]
