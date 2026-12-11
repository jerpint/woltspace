"""
The lodge's changing state, in one SQLite file: <wolts_dir>/.space/lodge.db.

Every lodge process on the machine (control plane, session-reg, connectors)
opens the same file. WAL lets readers run while one writer writes, and
busy_timeout makes a second writer wait instead of failing, so no code of ours
takes a lock: a read-modify-write goes inside `write()`, whose BEGIN IMMEDIATE
holds SQLite's write lock until it commits.

Text that agents and humans read (memory, settings, logs, chat history) stays
in files; only rows that change live here.
"""

from __future__ import annotations

import contextlib
import errno
import importlib.metadata
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

# Each entry runs once per file, and meta records it as migration:<id>.
# Every missing id runs, in id order, so PRs that each add one can land in
# any order. Add an entry; never edit a shipped one. An entry is additive by
# default: older code that does not know it still reads and writes the file.
# One that is not (a dropped or renamed column, a changed meaning) also goes
# in _BREAKING, and the file then refuses every build that does not know it.
_MIGRATIONS: list[tuple[int, tuple[str, ...]]] = [
    (1, (
        "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
        # Six columns the lodge queries on; the rest of the session record
        # stays JSON in `record`, so a new field needs no migration.
        """CREATE TABLE IF NOT EXISTS sessions (
            name               TEXT PRIMARY KEY,
            wolt               TEXT NOT NULL,
            status             TEXT NOT NULL,
            created_at         INTEGER NOT NULL,
            last_activity      INTEGER,
            finished_at        INTEGER,
            harness            TEXT,
            harness_session_id TEXT UNIQUE,
            record             TEXT NOT NULL,
            updated_at         INTEGER NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS sessions_wolt_status"
        " ON sessions(wolt, status, created_at DESC)",
        "CREATE INDEX IF NOT EXISTS sessions_status ON sessions(status)",
    )),
    (2, (
        # The owner's consents. scope: the approved directory for kind 'auto',
        # the dig's name for kind 'dig' (whose `record` holds the rest).
        """CREATE TABLE IF NOT EXISTS grants (
            kind           TEXT NOT NULL,
            wolt_id        TEXT NOT NULL,
            scope          TEXT NOT NULL DEFAULT '',
            policy_version INTEGER NOT NULL DEFAULT 0,
            approved_at    INTEGER NOT NULL,
            record         TEXT,
            PRIMARY KEY (kind, wolt_id, scope)
        )""",
        # A dig's name is one dig for the whole lodge, whichever wolt holds it.
        "CREATE UNIQUE INDEX IF NOT EXISTS grants_dig_name ON grants(scope) WHERE kind='dig'",
        # The wolf's journal, one row per event. A row with action 'fired'
        # claims `slot` (a minute) for its cron: the newest one is "last run".
        """CREATE TABLE IF NOT EXISTS wolf_runs (
            id      INTEGER PRIMARY KEY,
            wolt    TEXT NOT NULL,
            cron    TEXT NOT NULL,
            slot    TEXT,
            action  TEXT NOT NULL,
            session TEXT,
            ts      REAL NOT NULL,
            extra   TEXT
        )""",
        # Unique so a re-import of a line or stamp already taken is skipped.
        # The key holds a REAL ts: importers copy it bit for bit, and nothing
        # may round or normalize it, or the same event goes in twice.
        "CREATE UNIQUE INDEX IF NOT EXISTS wolf_runs_key ON wolf_runs(wolt, cron, action, ts)",
    )),
    (3, (
        # Which wolt and session a chat talks to. Telegram keys by chat id;
        # Slack by thread ("channel:root_ts") or, for a wolt choice, by the
        # owner's user id. The two never collide: a user id has no colon.
        """CREATE TABLE IF NOT EXISTS chat_state (
            adapter        TEXT NOT NULL,
            chat_id        TEXT NOT NULL,
            active_wolt    TEXT,
            active_session TEXT,
            record         TEXT,
            updated_at     INTEGER NOT NULL,
            PRIMARY KEY (adapter, chat_id)
        )""",
        # Slack messages waiting for the owner to pick a wolt. `text` is
        # cleared once claimed, so a message is delivered at most once.
        """CREATE TABLE IF NOT EXISTS pending_messages (
            id         TEXT PRIMARY KEY,
            adapter    TEXT NOT NULL,
            user       TEXT NOT NULL,
            channel    TEXT NOT NULL,
            root_ts    TEXT NOT NULL,
            picker_ts  TEXT NOT NULL DEFAULT '',
            event_id   TEXT,
            text       TEXT,
            state      TEXT NOT NULL,
            wolt       TEXT,
            session    TEXT,
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS pending_user"
        " ON pending_messages(adapter, user, state, expires_at)",
        # Apps the owner wants running; `record` is the whole state dict.
        """CREATE TABLE IF NOT EXISTS apps_running (
            name       TEXT PRIMARY KEY,
            pid        INTEGER,
            port       INTEGER,
            tunnel_pid INTEGER,
            tunnel_url TEXT,
            keeper     TEXT,
            started_at INTEGER NOT NULL,
            record     TEXT NOT NULL
        )""",
    )),
    (4, (
        # Events a connector handed in, by its own id: a resend after a
        # reconnect is answered "duplicate" and not dispatched again. Pruned
        # after a week (connector_events.prune).
        """CREATE TABLE IF NOT EXISTS connector_events (
            connector TEXT NOT NULL,
            event_id  TEXT NOT NULL,
            ts        REAL NOT NULL,
            PRIMARY KEY (connector, event_id)
        )""",
        "CREATE INDEX IF NOT EXISTS connector_events_ts ON connector_events(ts)",
    )),
    (5, (
        # The lodge inbox (inbox.py): a mailbox per agent, pulled by its
        # sessions. Off unless woltspace.json enables it. Ids are never reused:
        # a recreated wolt gets a new mailbox, and a closed one stays closed.
        # wake: the waker's JSON (inbox_wake.py): its reserved session, or why it is inhibited.
        """CREATE TABLE IF NOT EXISTS inbox_mailboxes (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            wolt       TEXT NOT NULL,
            state      TEXT NOT NULL,
            created_at REAL NOT NULL,
            wake       TEXT
        )""",
        "CREATE UNIQUE INDEX IF NOT EXISTS inbox_mailbox_wolt"
        " ON inbox_mailboxes(wolt) WHERE state != 'closed'",
        # A session's grant to read its wolt's mailbox: the token's SHA-256,
        # never the token. acks counts first acknowledgements only.
        """CREATE TABLE IF NOT EXISTS inbox_readers (
            hash       BLOB PRIMARY KEY,
            mailbox    INTEGER NOT NULL REFERENCES inbox_mailboxes(id),
            session    TEXT NOT NULL,
            created_at REAL NOT NULL,
            revoked    INTEGER NOT NULL DEFAULT 0,
            acks       INTEGER NOT NULL DEFAULT 0
        )""",
        "CREATE INDEX IF NOT EXISTS inbox_reader_session ON inbox_readers(session)",
        # Mail. sender stores the key namespace, separate from the sender name;
        # body goes at acknowledgement, while size and the SHA-256 of its UTF-8
        # bytes stay to match retries until the row is pruned.
        """CREATE TABLE IF NOT EXISTS inbox_messages (
            seq         INTEGER PRIMARY KEY AUTOINCREMENT,
            sender      TEXT NOT NULL,
            sender_name TEXT NOT NULL,
            key         TEXT NOT NULL,
            mailbox     INTEGER NOT NULL REFERENCES inbox_mailboxes(id),
            priority    INTEGER NOT NULL,
            body        BLOB,
            size        INTEGER NOT NULL,
            digest      BLOB NOT NULL,
            state       TEXT NOT NULL,
            reader      BLOB,
            claim       INTEGER NOT NULL DEFAULT 0,
            created_at  REAL NOT NULL,
            acked_at    REAL,
            UNIQUE (sender, key)
        )""",
        "CREATE INDEX IF NOT EXISTS inbox_queued"
        " ON inbox_messages(mailbox, priority, seq) WHERE state = 'queued'",
        "CREATE INDEX IF NOT EXISTS inbox_claimed ON inbox_messages(reader) WHERE state = 'claimed'",
        "CREATE INDEX IF NOT EXISTS inbox_acked ON inbox_messages(acked_at) WHERE state = 'acknowledged'",
        # A fixed-size ring of state changes for observers; the oldest go.
        """CREATE TABLE IF NOT EXISTS inbox_events (
            cursor  INTEGER PRIMARY KEY AUTOINCREMENT,
            seq     INTEGER NOT NULL,
            state   TEXT NOT NULL,
            reason  TEXT,
            repeats INTEGER NOT NULL DEFAULT 1
        )""",
        # Running totals, one row for the lodge ('') and one per mailbox id,
        # changed in the same transaction as the rows they count.
        """CREATE TABLE IF NOT EXISTS inbox_usage (
            scope   TEXT PRIMARY KEY,
            pending INTEGER NOT NULL,
            bytes   INTEGER NOT NULL,
            keys    INTEGER NOT NULL
        )""",
    )),
    (6, (
        # Session policies to record version 2, where "auto" is the engine's
        # own Auto and the old "auto" (no checks at all) is "bypass". First a
        # missing policy or a bare string becomes a version 1 object, then
        # every version 1 object becomes version 2. Breaking: an older build
        # would read "bypass" as unknown.
        """UPDATE sessions SET record = json_set(record, '$.execution_policy', json_object(
            'mode', coalesce(nullif(json_extract(record, '$.execution_policy'), ''), 'auto'),
            'isolation', 'external', 'policy_version', 1))
        WHERE coalesce(json_type(record, '$.execution_policy'), 'null') IN ('null', 'text')""",
        """UPDATE sessions SET record = json_set(record,
            '$.execution_policy.mode', CASE json_extract(record, '$.execution_policy.mode')
                WHEN 'prompt' THEN 'prompt' ELSE 'bypass' END,
            '$.execution_policy.isolation',
                coalesce(json_extract(record, '$.execution_policy.isolation'), 'external'),
            '$.execution_policy.policy_version', 2)
        WHERE json_type(record, '$.execution_policy') = 'object'
            AND coalesce(json_extract(record, '$.execution_policy.policy_version'), 1) = 1
            AND coalesce(json_extract(record, '$.execution_policy.mode'), 'auto') IN ('auto', 'prompt')""",
    )),
    (7, (
        # Conversation history (conversation_log.py): text the inbox admitted and notify
        # sent, while woltspace.json enables it. Mailbox ids are plain integers, never
        # foreign keys: inbox pruning never reaches the archive. size is the retained
        # UTF-8, original_size the text's own (larger only when cut to a prefix).
        """CREATE TABLE IF NOT EXISTS conversation_log (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            at                REAL NOT NULL,
            kind              TEXT NOT NULL,
            sender_mailbox    INTEGER,
            sender_name       TEXT NOT NULL,
            recipient_mailbox INTEGER,
            recipient_name    TEXT NOT NULL,
            human             INTEGER NOT NULL,
            body              TEXT NOT NULL,
            size              INTEGER NOT NULL,
            original_size     INTEGER NOT NULL,
            outcome           TEXT
        )""",
        "CREATE INDEX IF NOT EXISTS conversation_log_sender ON conversation_log(sender_mailbox, id)",
        "CREATE INDEX IF NOT EXISTS conversation_log_recipient ON conversation_log(recipient_mailbox, id)",
        # The archive's running totals, one row, changed in the write that changes them.
        """CREATE TABLE IF NOT EXISTS conversation_usage (
            id    INTEGER PRIMARY KEY CHECK (id = 1),
            rows  INTEGER NOT NULL,
            bytes INTEGER NOT NULL
        )""",
    )),
    # Passive roster data. Older builds can still disarm and use the inbox.
    # Match the offline restore definitions in woltspace.backup.
    (9, (
        """CREATE TABLE teams (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE CHECK (length(trim(name)) > 0),
        lead_mailbox INTEGER NOT NULL,
        FOREIGN KEY (id, lead_mailbox) REFERENCES team_members(team_id, mailbox_id)
            DEFERRABLE INITIALLY DEFERRED
    )""",
        """CREATE TABLE team_members (
        team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
        mailbox_id INTEGER NOT NULL REFERENCES inbox_mailboxes(id),
        PRIMARY KEY (team_id, mailbox_id)
    )""",
    )),
    (10, (
        # (8 and 9 are taken by changes still open; each id is recorded on its own, so they
        # may land before or after this one.)
        # The session a message is for: a destination, not a hint. NULL is mail for the wolt,
        # which any of its sessions may take. Breaking: a build that does not know the column
        # would hand addressed mail to whichever session fetched first (inbox.Store.fetch).
        "ALTER TABLE inbox_messages ADD COLUMN session TEXT",
        "CREATE INDEX IF NOT EXISTS inbox_queued_session"
        " ON inbox_messages(mailbox, session, priority, seq) WHERE state = 'queued'",
    )),
    # Keep history and receipts across team deletion. Team IDs are never reused.
    # Match the exact passive layout recognized by offline restore.
    (11, (
        """CREATE TABLE team_posts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        team_id INTEGER NOT NULL,
        submission_id TEXT NOT NULL,
        parent_id INTEGER CHECK (parent_id < id),
        author TEXT NOT NULL,
        created_at REAL NOT NULL,
        source TEXT NOT NULL,
        text TEXT NOT NULL,
        mode TEXT NOT NULL CHECK (mode IN ('quiet', 'lead', 'team', 'selected')),
        queued INTEGER NOT NULL CHECK (queued >= 0),
        fingerprint BLOB NOT NULL,
        UNIQUE (team_id, source, submission_id),
        UNIQUE (team_id, id),
        FOREIGN KEY (team_id, parent_id) REFERENCES team_posts(team_id, id)
    )""",
    )),
    # Passive page selection chat history (page_chat.py). Older builds can still
    # disarm and use the inbox; inbox_seq is a plain nullable integer (no FK).
    (13, (
        """CREATE TABLE IF NOT EXISTS page_chat_threads (
            id            TEXT PRIMARY KEY,
            wolt          TEXT NOT NULL,
            page          TEXT NOT NULL,
            quote         TEXT NOT NULL,
            session       TEXT,
            submission_id TEXT NOT NULL UNIQUE,
            created_at    REAL NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS page_chat_threads_wolt_page ON page_chat_threads(wolt, page, created_at DESC, id DESC)",
        """CREATE TABLE IF NOT EXISTS page_chat_messages (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            thread_id     TEXT NOT NULL REFERENCES page_chat_threads(id) ON DELETE CASCADE,
            role          TEXT NOT NULL CHECK (role IN ('owner', 'wolt')),
            submission_id TEXT NOT NULL,
            text          TEXT NOT NULL,
            created_at    REAL NOT NULL,
            fingerprint   BLOB NOT NULL,
            inbox_seq     INTEGER,
            UNIQUE (thread_id, role, submission_id)
        )""",
        "CREATE INDEX IF NOT EXISTS page_chat_messages_thread ON page_chat_messages(thread_id, id)",
    )),
]
_BREAKING: set[int] = {6, 10}


class SchemaTooNew(sqlite3.DatabaseError):
    """lodge.db holds a breaking migration this build does not know."""


def path(wolts_dir) -> Path:
    return Path(wolts_dir) / ".space" / "lodge.db"


def connect(wolts_dir, *, readonly: bool = False, durable: bool = False,
            busy_ms: int = 5000) -> sqlite3.Connection:
    """A new connection, never shared across threads. Readonly (mode=ro) fails
    on a missing file, so a reader never creates an empty lodge. Durable syncs
    every commit to disk (synchronous=FULL), from before the schema is touched:
    for mail the lodge holds for someone (inbox.py). busy_ms bounds the wait
    for another writer."""
    db = path(wolts_dir)
    if readonly:
        conn = sqlite3.connect(
            f"{db.resolve().as_uri()}?mode=ro", uri=True, isolation_level=None
        )
    else:
        db.parent.mkdir(parents=True, exist_ok=True)
        _create(db)
        conn = sqlite3.connect(db, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(f"PRAGMA busy_timeout={int(busy_ms)}")
        if not readonly:
            _wal(conn)
        conn.execute(f"PRAGMA synchronous={'FULL' if durable else 'NORMAL'}")
        conn.execute("PRAGMA foreign_keys=ON")
        if readonly:
            # mode=ro opens lazily: touch the file now so a missing one
            # fails here, not at the caller's first query.
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
            _refuse_newer(conn)
        else:
            ensure_schema(conn)
    except BaseException:
        conn.close()
        raise
    return conn


_NO_LINKS = {errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EMLINK}  # what link says without hard links


def _create(db: Path) -> None:
    """Session prompts live here: a new file is owner-only from birth (SQLite gives -wal and
    -shm the main file's mode); an existing one keeps its own and is never opened here: closing
    a descriptor of it drops every POSIX lock this process holds on it, other connections'
    included, and another process may then checkpoint the WAL away under them
    (SQLITE_IOERR_SHORT_READ). A new file is closed under a private name, then linked, so not
    even a first create holds one; only a filesystem without hard links creates it in place."""
    if not os.path.lexists(db):
        fd, private = tempfile.mkstemp(prefix=f".{db.name}.", dir=db.parent)  # 0600
        os.close(fd)
        try:
            os.link(private, db)
            return
        except FileExistsError:  # another opener created it first
            pass
        except OSError as exc:
            if exc.errno not in _NO_LINKS:
                raise
            # no hard links here: in place, its descriptor open for a moment while published
            with contextlib.suppress(FileExistsError):
                os.close(os.open(db, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        finally:
            os.unlink(private)
    for refused, code in ((db.is_dir(), errno.EISDIR), (not os.access(db, os.R_OK | os.W_OK), errno.EACCES)):
        if refused:  # what the old open of an existing file refused, said as it would have
            raise OSError(code, os.strerror(code), str(db))


def _wal(conn: sqlite3.Connection) -> None:
    """Switch a new file to WAL. The mode is stored in the file, so only its
    first openers set it, and busy_timeout does not cover the switch: several
    processes opening a new file at once retry it here."""
    for _ in range(100):
        if conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal":
            return
        try:
            conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc):
                raise
            time.sleep(0.05)
    conn.execute("PRAGMA journal_mode=WAL")


def _applied(conn: sqlite3.Connection) -> set[int]:
    try:
        rows = conn.execute("SELECT key FROM meta WHERE key LIKE 'migration:%'")
        return {int(row[0].split(":", 1)[1]) for row in rows}
    except sqlite3.OperationalError:  # no meta table: a new file
        return set()


def applied_migrations(conn: sqlite3.Connection) -> list[int]:
    return sorted(_applied(conn))


def _build() -> str:
    try:
        return importlib.metadata.version("woltspace")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _refuse_newer(conn: sqlite3.Connection) -> int:
    """The file's floor (meta.min_schema), or SchemaTooNew when this build is below it."""
    try:
        meta = dict(conn.execute(
            "SELECT key, value FROM meta WHERE key IN ('min_schema', 'written_by')"))
    except sqlite3.OperationalError:  # no meta table: a new file
        return 0
    floor = int(meta.get("min_schema", 0))
    known = {version for version, _ in _MIGRATIONS}
    if floor != 0 and floor not in known:
        newest = max(known)
        support = (f"this build knows up to {newest}" if floor > newest
                   else f"this build does not know migration {floor}")
        raise SchemaTooNew(
            f"lodge.db needs schema >= {floor} (written by {meta.get('written_by', 'unknown')}); "
            f"{support}. Install that build or newer.")
    return floor


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Apply every migration meta has no record of, in one transaction, and
    record the floor and this build. Writes nothing to a file above this build."""
    _refuse_newer(conn)
    if {version for version, _ in _MIGRATIONS} <= _applied(conn):
        return
    conn.execute("BEGIN IMMEDIATE")
    try:
        done = _applied(conn)  # another process may have won
        floor = _refuse_newer(conn)
        for version, statements in sorted(_MIGRATIONS):
            if version in done:
                continue
            for statement in statements:
                conn.execute(statement)
            conn.execute(
                "INSERT INTO meta(key, value) VALUES (?, strftime('%s','now'))",
                (f"migration:{version}",),
            )
        conn.execute(
            "INSERT INTO meta(key, value) VALUES ('min_schema', ?), ('written_by', ?)"
            " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(max([floor, *_BREAKING])), _build()),
        )
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:  # SQLite may have rolled back already (FULL, IOERR)
            conn.execute("ROLLBACK")
        raise


_STATE = threading.local()


@contextmanager
def write(wolts_dir, *, durable: bool = False, busy_ms: int = 5000):
    """One write transaction: BEGIN IMMEDIATE, then COMMIT, or ROLLBACK on error.

    BEGIN IMMEDIATE takes the write lock up front, so what the block reads
    cannot change before it writes. This is the lodge's only lock.
    """
    conn = connect(wolts_dir, durable=durable, busy_ms=busy_ms)
    try:
        conn.execute("BEGIN IMMEDIATE")
        outer = in_write()
        _STATE.writing = True
        try:
            yield conn
        except BaseException:
            if conn.in_transaction:  # SQLite may have rolled back already (FULL, IOERR)
                conn.execute("ROLLBACK")
            raise
        finally:
            _STATE.writing = outer
        conn.execute("COMMIT")
    finally:
        conn.close()


def in_write() -> bool:
    """True while this thread holds a write transaction.

    A write holds the lodge's one lock, so it runs SQL only: never a
    subprocess (tmux, ps), never network I/O. The tests enforce it with this.
    """
    return getattr(_STATE, "writing", False)


def run_imports(wolts_dir, importers: dict) -> dict:
    """Import whatever old state files are still there, at every boot.

    importers maps a store name to fn(conn, wolts_dir) -> (counts, retire),
    where retire lists the paths it read; an empty retire means there was
    nothing to import. Each importer must insert OR IGNORE on its natural key,
    so a row already in the DB wins over a stale file. That makes the files
    themselves the gate: a lodge downgraded and upgraded again imports what
    the old release wrote in between.

    Each store runs in its own write transaction, which also records
    imported_at:<store> = {"at", ...counts} for /health. Only after the
    commit is each retired path renamed to <name>.imported (a lock file is
    deleted, and so are the locks beside a file or inside a folder): a failed
    commit leaves the sources to import again. A rename that fails is logged
    and never stops the boot. Returns {store: counts} for the stores that ran.
    """
    ran = {}
    for store, importer in importers.items():
        with write(wolts_dir) as conn:
            counts, retire = importer(conn, wolts_dir)
            if not retire:
                continue
            conn.execute(
                "INSERT INTO meta(key, value) VALUES (?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (f"imported_at:{store}", json.dumps({"at": int(time.time()), **counts})),
            )
        for source in retire:
            try:
                _retire(Path(source))
            except OSError as exc:
                print(f"[lodge_db] imported {source} but could not retire it: {exc}",
                      file=sys.stderr)
        ran[store] = counts
    return ran


def _retire(source: Path) -> None:
    if source.suffix == ".lock":
        source.unlink(missing_ok=True)
        return
    if not source.exists():
        return
    target = source.with_name(source.name + ".imported")
    n = 2
    while target.exists():  # an earlier import's leftovers stay as they are
        target = source.with_name(f"{source.name}.imported.{n}")
        n += 1
    source.rename(target)
    locks = target.glob("*.lock") if target.is_dir() else [source.with_suffix(".lock")]
    for lock in locks:
        lock.unlink(missing_ok=True)


def imports(conn: sqlite3.Connection) -> dict:
    """{store: {"at": epoch, ...counts}} for every store imported so far."""
    rows = conn.execute("SELECT key, value FROM meta WHERE key LIKE 'imported_at:%'")
    return {row[0].split(":", 1)[1]: json.loads(row[1]) for row in rows}
