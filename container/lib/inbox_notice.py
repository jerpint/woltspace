"""Tell whoever sent mail to an agent that cannot wake.

notice(wolts_dir, wolt, reason, owner=...) is the waker's port, called when a wake
ends with neither a hint nor a start. The owner hears through the lodge's own
outbound path (POST /notify with no session: their default channel) while human
mail is queued, when the waker's reservation says so. Each agent that sent queued
mail gets one notice per message and reason in its own inbox, from the lodge at
agent priority, and its normal hint: the notice's key is the dedup, so a repeat
wake adds nothing. Fixed lines, never a message body. No state of its own, no
retry, never raises.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import re
import urllib.request

import inbox
from env_compat import get_env

log = logging.getLogger("inbox_notice")
NOTIFY = "/notify"  # the lodge's own outbound path, on its API

# Why a wake is inhibited, in the owner's words.
REASONS = {
    "not_startable": "it can't be started automatically",
    "stopped": "one of its sessions was stopped, so it stays asleep until rearmed",
    "no_progress": "its last wake didn't pick the mail up",
    "launch_unknown": "an earlier start of it never confirmed and may still come up",
    "resume_failed": "its session could not be resumed",
    "busy": "it was busy starting or stopping",
    "error": "the lodge hit an error while waking it",
    "queued_not_ready": "the session is not ready for a native inbox hint",
    # mail for one session, which can no longer take it; it stays queued for that session
    "session_stopped": "the session it was sent to was stopped; it waits there until that session is resumed",
    "session_unresumable": "the session it was sent to can't be resumed; send it again to the wolt",
    "session_ended": "the session it was sent to has ended; send it again to the wolt",
    "session_unknown": "the session it was sent to is gone; send it again to the wolt",
    "session_unreachable": "the session it was sent to could not be reached; it stays queued for it",
}
NOT_READY = "The session is not ready for a native inbox hint; your mail remains queued."
REACHED = ("hinted", "resumed", "started", "busy")


def plain(reason: str) -> str:
    if reason.startswith("hint_"):
        return f"its session could not be told ({reason})"
    return REASONS.get(reason, f"its wake is held ({reason})")


def _definitely_unsent(exc: Exception) -> bool:
    # A refusal to connect occurs before an HTTP request can be written. A
    # timeout or a reset, including one after delivery, is deliberately not retried.
    return isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, ConnectionRefusedError)


def _route_ready(wolts_dir, chat: dict | None) -> bool:
    adapter = (chat or {}).get("adapter")
    if not adapter:
        return True
    import connector_broker
    import connector_host
    planned = {entry["name"] for entry in connector_host.read_lodge_file(wolts_dir)}
    if adapter not in planned:
        return True  # includes built-in routes
    broker = connector_broker.current()
    return broker is not None and broker.connected(adapter)


def start_retry(wolts_dir) -> None:
    import inbox_outcome_retry
    inbox_outcome_retry.start(wolts_dir, _post, _definitely_unsent, _route_ready)


def stop_retry(wolts_dir) -> None:
    import inbox_outcome_retry
    inbox_outcome_retry.stop(wolts_dir)


def outcome(wolts_dir, wolt: str, *, seqs, how: str, session: str | None = None,
            reason: str | None = None, chat: dict | None = None) -> None:
    """The waker's port for what one wake did with the owner's messages: exactly one line for each
    message it answers (seqs), as before the inbox. A session hinted, resumed or started is named
    with its link, and the chat the message came from follows it; anything else is the reason the
    wolt cannot wake. "Notified" never claims the body was read. Never raises."""
    try:
        if how in REACHED:
            line = (f"🪵 {session} is busy; it gets your message when its current turn ends\n{_link(session)}"
                    if how == "busy" else f"🪵 {session} notified\n{_link(session)}")
            if chat:
                _follow(wolts_dir, wolt, chat, session)
                was = chat.get("was")
                if chat.get("guard_session") and chat.get("adapter") == "phone" and isinstance(was, str) and re.fullmatch(r"[A-Za-z0-9_.-]{0,128}", was):
                    line += f"\n[phone-was:{was}]"
        elif how == "queued_not_ready":  # not reached: no chat follow
            line = f"🪵 {NOT_READY}"
        else:
            line = f"🪵 your mail for {wolt} is waiting, but {wolt} can't wake now: {plain(reason or how)}"
    except Exception as exc:
        log.warning("owner outcome for %s not built: %s", wolt, type(exc).__name__)
        return
    for seq in seqs:  # each message its own line: one lost send never silences the others
        try:
            if not _route_ready(wolts_dir, chat):
                import inbox_outcome_retry
                inbox_outcome_retry.enqueue(wolts_dir, seq, how, session, reason, line, chat)
                continue
            _post(line, chat)
        except Exception as exc:
            if _definitely_unsent(exc):
                try:
                    import inbox_outcome_retry
                    inbox_outcome_retry.enqueue(wolts_dir, seq, how, session, reason, line, chat)
                    continue
                except Exception:
                    log.exception("owner outcome for %s could not be saved", wolt)
            log.warning("owner outcome for %s not sent or ambiguous: %s", wolt, type(exc).__name__)


def _post(message: str, chat: dict | None) -> None:
    """One line through the lodge's own /notify: to the chat when known, else the owner's default."""
    body = {"session": "", "message": message}
    if chat:
        body["adapter"] = chat["adapter"]
        body["chat_id" if chat["adapter"] == "telegram" else "route"] = chat["chat"]
    _call("POST", NOTIFY, body)


def _link(session: str) -> str:
    try:
        url = (_call("GET", "/tunnel") or {}).get("url") or ""
    except Exception:
        url = ""
    return f"{url}/tui?session={session}" if url else session


def _follow(wolts_dir, wolt: str, chat: dict, session: str) -> None:
    """The chat's conversation is the session reached, while the chat is still on that wolt and on
    the conversation it was on when the message went in ("was"): a late outcome never undoes a
    switch the owner made since, even one made at this very moment (one guarded write). Mail
    admitted before "was" was recorded follows as before."""
    import chat_state
    chat_state.follow(wolts_dir, chat["adapter"], chat["chat"], wolt, session,
                      (chat["was"] or "") if "was" in chat else None)


def _call(method: str, path: str, body: dict | None = None):
    api = get_env("WOLTSPACE_API", "http://localhost:7777")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"{api}{path}", data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    # The lodge's own API is local: never through a proxy from the environment.
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=10) as answer:
        raw = answer.read()
    return json.loads(raw) if raw else None


def owner_notice(wolts_dir, wolt: str, reason: str) -> None:
    try:
        rows = inbox.Store(wolts_dir, inbox.LIMITS).summary()
        if not any(r["wolt"] == wolt and r["queued_human"] for r in rows):
            return
        _post(f"🪵 your mail for {wolt} is waiting, but {wolt} can't wake now: {plain(reason)}", None)
    except Exception as exc:
        log.warning("owner notice for %s not sent: %s", wolt, type(exc).__name__)


def sender_notices(wolts_dir, wolt: str, reason: str, session=inbox.WHOLE) -> None:
    try:
        store = inbox.Store(wolts_dir, inbox.LIMITS)
        for mail in store.unnoticed_agent_mail(wolt, reason, session):
            try:
                status = store.admit("lodge", f"stuck:{mail['seq']}:{reason}", mail["sender"],
                                     f"[lodge] your message {mail['key']} to {wolt} is queued, but {wolt} "
                                     f"can't wake now: {plain(reason)}", mailbox=mail["mailbox"])
            except inbox.InboxError as exc:  # the sender's mailbox is gone or full
                log.warning("sender notice for %s not queued: %s", wolt, exc.code)
                continue
            import inbox_wake
            inbox_wake.notify_admitted(wolts_dir, status)
    except Exception as exc:
        log.warning("sender notices for %s not sent: %s", wolt, type(exc).__name__)


def notice(wolts_dir, wolt: str, reason: str, *, owner: bool, session=inbox.WHOLE) -> None:
    """session: only the senders of that lane's mail (None: mail that names no session)."""
    if owner:
        owner_notice(wolts_dir, wolt, reason)
    sender_notices(wolts_dir, wolt, reason, session)
