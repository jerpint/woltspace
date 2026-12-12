"""In-container probe for the IWCL harness test. Read-only: never writes the lodge.

Run inside the test lodge as node:  woltspace-python - <mode> [args] < probe.py
  sessions            JSON: one row per session (harness, status, inbox adapter, native kind/state, boot prompt)
  mail                JSON: every inbox message (sender, recipient, state, times, body from the
                      conversation log), and each mailbox's wake outcomes
"""
import json
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, "/workspace/woltspace/container/lib")
WOLTS = Path(os.environ.get("WOLTSPACE_WOLTS_DIR", "/workspace/wolts"))


def sessions():
    import native_adapters
    from sessions import SessionRegistry
    out = []
    for rec in SessionRegistry(WOLTS).list():
        native = rec.get("native") or {}
        try:
            state, code, ready = native_adapters.state(rec)
        except Exception as exc:  # a probe answer, never a crash
            state, code, ready = "error", type(exc).__name__, None
        out.append({
            "name": rec.get("name"), "wolt": rec.get("wolt"), "harness": rec.get("harness"),
            "status": rec.get("status"), "model": rec.get("model"),
            "inbox_adapter": rec.get("inbox_adapter"), "native_kind": native.get("kind"),
            "native_state": state, "native_code": code,
            "ready_keys": sorted((ready or {}).keys()),
            "boot_pending": bool((rec.get("pending_boot_prompt") or "").strip()),
            "harness_session_id": rec.get("harness_session_id"),
            "tmux": rec.get("tmux_session") or rec.get("tmux") or rec.get("name"),
            "native_addr": native.get("addr"),
            "created_at": rec.get("created_at"),
        })
    print(json.dumps(out))


def mail():
    db = sqlite3.connect(f"file:{WOLTS / '.space' / 'lodge.db'}?mode=ro", uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    boxes = {r["id"]: dict(r) for r in db.execute("SELECT id, wolt, state, wake FROM inbox_mailboxes")}
    msgs = [dict(r) for r in db.execute(
        "SELECT seq, sender, sender_name, key, mailbox, state, created_at, acked_at, size FROM inbox_messages ORDER BY seq")]
    for m in msgs:
        m["recipient"] = boxes.get(m["mailbox"], {}).get("wolt")
    try:
        log = [dict(r) for r in db.execute(
            "SELECT id, at, kind, sender_name, recipient_name, body, outcome FROM conversation_log ORDER BY id")]
    except sqlite3.Error:
        log = []
    wakes = {}
    for b in boxes.values():
        try:
            wakes[b["wolt"]] = json.loads(b["wake"] or "{}")
        except ValueError:
            wakes[b["wolt"]] = {"raw": b["wake"]}
    print(json.dumps({"messages": msgs, "log": log, "wakes": wakes}, default=str))


{"sessions": sessions, "mail": mail}[sys.argv[1]]()
