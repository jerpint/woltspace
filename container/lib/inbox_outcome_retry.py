"""Retry owner outcomes only after a definitely failed local connection.

The spool is separate from the inbox database: it never holds message bodies,
only the fixed outcome line and its already-authorized notification route. A
send marked in-flight at a crash is ambiguous and is not retried.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import logging
import os
import sqlite3
import threading
import time
from pathlib import Path

log = logging.getLogger("inbox_outcome_retry")
MAX_PENDING = 4096
MAX_ATTEMPTS = 20
MAX_AGE_SECONDS = 24 * 60 * 60
RETRY_SECONDS = 2.0
_LOCK = threading.Lock()
_RUNNERS: dict[str, tuple[threading.Event, threading.Thread]] = {}


@contextmanager
def _db(root):
    path = Path(root) / ".space" / "inbox-outcome-retry.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    os.close(fd)
    conn = sqlite3.connect(path, timeout=5)
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute("CREATE TABLE IF NOT EXISTS pending (id TEXT PRIMARY KEY, line TEXT NOT NULL, chat TEXT, attempts INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'pending', created REAL NOT NULL)")
    conn.commit()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def enqueue(root, seq, how, session, reason, line, chat):
    """Save one definitely-unsent outcome. Repeated saves use the same id."""
    route = json.dumps(chat, sort_keys=True, separators=(",", ":")) if chat else None
    ident = hashlib.sha256(json.dumps([seq, how, session, reason, route], separators=(",", ":")).encode()).hexdigest()
    with _LOCK, _db(root) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM pending WHERE id=?", (ident,)).fetchone():
            return
        if conn.execute("SELECT count(*) FROM pending").fetchone()[0] >= MAX_PENDING:
            log.error("inbox outcome retry queue is full; outcome %s not saved", ident)
            return
        conn.execute("INSERT OR IGNORE INTO pending(id,line,chat,created) VALUES(?,?,?,?)", (ident, line, route, time.time()))


def retry_once(root, post, definitely_unsent, route_ready=lambda root, chat: True):
    """Try each pending outcome once, outside the database transaction.

    Only a known connection refusal is retried. A timeout, HTTP error or other
    ambiguous exception is dropped and logged; it may have been delivered.
    """
    with _LOCK, _db(root) as conn:
        rows = conn.execute("SELECT id,line,chat,attempts,created FROM pending WHERE state='pending' ORDER BY rowid").fetchall()
    for ident, line, route, attempts, created in rows:
        if time.time() - created >= MAX_AGE_SECONDS:
            with _LOCK, _db(root) as conn:
                conn.execute("DELETE FROM pending WHERE id=? AND state='pending'", (ident,))
            log.warning("inbox outcome %s expired after waiting for its route", ident)
            continue
        chat = json.loads(route) if route else None
        if not route_ready(root, chat):
            continue
        with _LOCK, _db(root) as conn:
            changed = conn.execute("UPDATE pending SET state='sending' WHERE id=? AND state='pending'", (ident,)).rowcount
        if not changed:
            continue
        try:
            post(line, chat)
        except Exception as exc:
            with _LOCK, _db(root) as conn:
                if definitely_unsent(exc) and attempts + 1 < MAX_ATTEMPTS:
                    conn.execute("UPDATE pending SET state='pending', attempts=attempts+1 WHERE id=?", (ident,))
                else:
                    conn.execute("DELETE FROM pending WHERE id=?", (ident,))
                    log.warning("inbox outcome %s abandoned after %s: %s", ident, attempts + 1, type(exc).__name__)
        else:
            with _LOCK, _db(root) as conn:
                conn.execute("DELETE FROM pending WHERE id=?", (ident,))


def start(root, post, definitely_unsent, route_ready=lambda root, chat: True):
    """Start one retry worker per lodge; discard in-flight ambiguous attempts."""
    key = str(Path(root).resolve())
    with _LOCK:
        if key in _RUNNERS:
            return
        with _db(key) as conn:
            lost = conn.execute("DELETE FROM pending WHERE state='sending'").rowcount
        if lost:
            log.warning("%s in-flight inbox outcomes had ambiguous delivery after restart", lost)
        stop = threading.Event()
        def run():
            while not stop.wait(RETRY_SECONDS):
                try:
                    retry_once(key, post, definitely_unsent, route_ready)
                except Exception:
                    log.exception("inbox outcome retry worker failed")
        thread = threading.Thread(target=run, name="inbox-outcome-retry", daemon=True)
        _RUNNERS[key] = (stop, thread)
        thread.start()


def stop(root):
    key = str(Path(root).resolve())
    with _LOCK:
        runner = _RUNNERS.pop(key, None)
    if runner:
        runner[0].set()
        runner[1].join(timeout=12)
