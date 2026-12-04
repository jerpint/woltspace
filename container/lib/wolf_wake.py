"""Durable scheduled launches for crons with a quota delay."""

import hashlib
import json
import uuid
from datetime import datetime

import lodge_db
import wolfcore
import wolf_quota

RECHECK_SECONDS = 300
RESET_GRACE_SECONDS = 5


def revision(entry):
    config = {key: value for key, value in entry.items() if not key.startswith("_")}
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()


def enqueue(root, entry, slot, now):
    """Coalesce newer slots while retaining the first occurrence's deadline."""
    owner, name = entry["_owner"], entry["name"]
    origin = wolfcore.parse_at(entry["at"]) if entry.get("at") else slot
    stamp = origin.strftime(wolfcore.STAMP_FORMAT)
    key = revision(entry)
    with lodge_db.write(root) as conn:
        row = conn.execute("SELECT * FROM wolf_pending WHERE wolt=? AND cron=?", (owner, name)).fetchone()
        if row and row["state"] == "launching":
            return
        if row and row["revision"] == key:
            if row["slot"] >= stamp:
                return
            if row["state"] != "settled":
                if row["state"] != "deferred" or origin.timestamp() < row["deadline"]:
                    conn.execute("UPDATE wolf_pending SET slot=? WHERE wolt=? AND cron=?", (stamp, owner, name))
                    return
                _journal(conn, row, "quota-expired", now.timestamp(), harness=row["harness"])
        conn.execute(
            """INSERT OR REPLACE INTO wolf_pending
               (wolt, cron, revision, slot, session, next_check, deadline, state)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'queued')""",
            (owner, name, key, stamp, f"{owner}-wolf-{uuid.uuid4().hex[:12]}",
             now.timestamp(), origin.timestamp() + wolfcore.quota_delay_minutes(entry) * 60),
        )


def pending_for(root, wolt, cron):
    rows = wolfcore._rows(root, "SELECT * FROM wolf_pending WHERE wolt=? AND cron=?", (wolt, cron))
    return rows[0] if rows else None


def due(root, now):
    return wolfcore._rows(
        root, """SELECT wolt, cron, session FROM wolf_pending
                 WHERE state != 'settled' AND next_check <= ? ORDER BY next_check""",
        (now.timestamp(),),
    )


def cancel(root, wolt, name):
    """Forget a reservation when its definition is removed or changed under the file lock."""
    with lodge_db.write(root) as conn:
        row = conn.execute("SELECT * FROM wolf_pending WHERE wolt=? AND cron=?", (wolt, name)).fetchone()
        if row is None:
            return
        if row["state"] != "settled":
            _journal(conn, row, "quota-cancelled", datetime.now().timestamp())
        conn.execute("DELETE FROM wolf_pending WHERE wolt=? AND cron=?", (wolt, name))


def _matching_entry(path, name, key):
    data = wolfcore.read_wolf_json(path)
    for entry in data["crons"]:
        if isinstance(entry, dict) and entry.get("name") == name and revision(entry) == key:
            return data, entry
    return data, None


def _journal(conn, row, action, now, session=None, **extra):
    conn.execute(
        """INSERT INTO wolf_runs(wolt, cron, slot, action, session, ts, extra)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (row["wolt"], row["cron"], row["slot"], action, session, now, json.dumps(extra)),
    )


def _defer(root, row, harness, model, profile, blocked_until, now):
    # Recheck sooner than the reset when the owner restores allowance early or changes engines.
    reset_check = blocked_until + RESET_GRACE_SECONDS
    future_reset = reset_check if reset_check > now else now + RECHECK_SECONDS
    next_check = min(row["deadline"], now + RECHECK_SECONDS, future_reset)
    with lodge_db.write(root) as conn:
        conn.execute(
            """UPDATE wolf_pending SET state='deferred', next_check=?, harness=?, model=?,
               profile=?, blocked_until=? WHERE session=?""",
            (next_check, harness, model, profile, blocked_until, row["session"]),
        )
        if row["state"] != "deferred" or blocked_until != row["blocked_until"]:
            _journal(conn, row, "deferred", now, harness=harness,
                     reset_at=datetime.fromtimestamp(blocked_until).astimezone().isoformat(),
                     next_check=datetime.fromtimestamp(next_check).astimezone().isoformat())
    return {"state": "deferred"}


def _settle(root, row, action, now, *, session=None, **fields):
    with lodge_db.write(root) as conn:
        current = conn.execute("SELECT * FROM wolf_pending WHERE session=?", (row["session"],)).fetchone()
        if current is None or current["state"] == "settled":
            return
        conn.execute("UPDATE wolf_pending SET state='settled' WHERE session=?", (row["session"],))
        _journal(conn, current, action, now, session, **fields)
        if action == "dispatched":
            _journal(conn, current, "fired", now)


def _finish(root, row, path, data, entry, action, now, **fields):
    _settle(root, row, action, now, **fields)
    if entry.get("at") and action in {"dispatched", "quota-expired", "launch-uncertain", "dispatch-failed"}:
        data["crons"].remove(entry)
        wolfcore.atomic_write(path, wolfcore.dump_wolf_json(data))
    response = {"state": action, **fields}
    if action == "dispatched":
        response["notify"] = wolfcore.notify_channel(entry.get("notify"))
        response["prompt_preview"] = entry["prompt"].lstrip().partition("\n")[0][:81]
    return response


def wake(root, wolt, name, session, now: datetime, *, resolve, start, lookup, link_for):
    """Check and launch one reserved wake under the same lock as cron edits."""
    ts = now.timestamp()
    with wolfcore.wolf_json_lock(root, wolt):
        row = pending_for(root, wolt, name)
        if row is None or row["session"] != session or row["state"] == "settled" or row["next_check"] > ts:
            return {"state": "inactive"}
        path = wolfcore.wolf_json_path(root, wolt)
        try:
            data, entry = _matching_entry(path, name, row["revision"])
        except (ValueError, OSError):
            # A partial hand edit can heal before the next worker pass.
            with lodge_db.write(root) as conn:
                conn.execute("UPDATE wolf_pending SET next_check=? WHERE session=?",
                             (ts + RECHECK_SECONDS, session))
            return {"state": "unreadable"}
        if entry is None:
            _settle(root, row, "quota-cancelled", ts)
            return {"state": "quota-cancelled"}
        if row["state"] == "launching":
            existing = lookup(session, wolt)
            if existing and existing.get("runtime") and not existing.get("launching"):
                return _finish(root, row, path, data, entry, "dispatched", ts,
                               session=session, link=link_for(session))
            # A crash can happen between marking an attempt and publishing the runtime. Never replay it.
            return _finish(root, row, path, data, entry, "launch-uncertain", ts, session=session)
        if row["state"] == "deferred" and row["deadline"] <= ts:
            return _finish(root, row, path, data, entry, "quota-expired", ts, harness=row["harness"])
        prompt = entry.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            return _finish(root, row, path, data, entry, "dispatch-failed", ts, error="The cron has no prompt")

        try:
            engine = resolve(wolt)
        except (OSError, ValueError):
            return _finish(root, row, path, data, entry, "dispatch-failed", ts, error="Could not resolve wolt engine")
        harness, model = engine.harness, engine.model
        profile = wolf_quota.profile(root, wolt, harness)
        observed = wolf_quota.observe(root, wolt, harness, model, ts)
        if observed:
            if row["deadline"] <= ts:
                return _finish(root, row, path, data, entry, "quota-expired", ts, harness=harness)
            return _defer(root, row, harness, model, profile, observed, ts)
        if (observed is None and row["state"] == "deferred"
                and (harness, model, profile) == (row["harness"], row["model"], row["profile"])
                and (harness == "codex" or ts < row["blocked_until"] + RESET_GRACE_SECONDS)):
            return _defer(root, row, harness, model, profile, row["blocked_until"], ts)

        with lodge_db.write(root) as conn:
            conn.execute("UPDATE wolf_pending SET state='launching' WHERE session=?", (session,))
        try:
            result = start(wolt=wolt, prompt=prompt, name=session, engine=engine,
                           routing={"adapter": "lodge"})
        except Exception:
            existing = lookup(session, wolt)
            action = "launch-uncertain" if existing else "dispatch-failed"
            return _finish(root, row, path, data, entry, action, ts, session=session,
                           error="Scheduled session could not be confirmed")
        return _finish(root, row, path, data, entry, "dispatched", ts, session=session, link=result.get("url"))
