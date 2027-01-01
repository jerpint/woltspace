"""The stored conversation id of a session record, read the same way everywhere.

Kept apart from sessions so the inbox store can judge a resting session's
resumability without importing the launcher.
"""

from __future__ import annotations

import re

_UUID_RE = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')


def stored_resume_id(data: dict) -> str:
    """The harness conversation id a --resume would replay, or "".

    harness_session_id is the generic field, written by us at spawn.
    claude_session_id is the pre-harness spelling — old sessions resume through
    the fallback, UUID-validated because some legacy sessions stored non-UUID
    values there.
    """
    resume_id = data.get("harness_session_id") or ""
    if resume_id:
        return resume_id
    legacy = data.get("claude_session_id") or ""
    return legacy if isinstance(legacy, str) and _UUID_RE.match(legacy) else ""


def stop_seen(data: dict) -> dict:
    """Which stop of a session this is: the attempt it ended, when, and the stop's own mark
    (written by the owner's stop or archive). An owner's message that brings a stopped
    session back carries what it saw; any later relaunch or stop changes it."""
    return {"attempt": data.get("attempt"), "finished_at": data.get("finished_at"), "stop": data.get("stop")}
