"""The terminal's side of a chat: what the owner types in a session, and what it answers, show in its chat.

Events come from chat_mirror_hook.py.
"""

from __future__ import annotations

import json
import re

import chat_mirror

# What the engine itself hands a session as a prompt, in the engine's own wrapping.
ENGINE = re.compile(r"\s*<(task-notification|system-reminder)>.*?</\1>\s*", re.S)


def engines_own(prompt: str) -> bool:
    """The whole prompt is the engine's: one wrapped block, or several in a row (a hook's wake note is a
    task-notification followed by a system-reminder). A word of the owner's beside a block keeps it theirs."""
    at = 0
    while at < len(prompt):
        block = ENGINE.match(prompt, at)
        if not block:
            return False
        at = block.end()
    return bool(prompt.strip())


class Mirror:
    """`chats` is the connector (its storage functions)."""

    def __init__(self, chats, wolts_dir):
        self.chats, self.wolts_dir = chats, wolts_dir

    def event(self, data: dict) -> None:
        session, name = str(data.get("session") or ""), data.get("hook_event_name")
        if not session or name not in ("UserPromptSubmit", "Stop"):
            return
        # Read whether or not a chat shows this session, so a noted line does not linger.
        prompt = str(data.get("prompt") or "").strip()
        ours = name == "UserPromptSubmit" and chat_mirror.lodge_typed(self.wolts_dir, session, prompt)
        c = self.chats.chat_for_session(session)  # the owner's one-wolt chat; never a group or a page thread
        if not c:
            self.mark(session)  # its chat may open during this turn, on the session's own first message
            return
        if name == "UserPromptSubmit":
            theirs = bool(prompt) and not ours and not engines_own(prompt)
            self.started(session, theirs)
            if theirs:
                owners = self.chats.owners()
                self.chats.append("human", email=owners[0] if owners else "", text=prompt[:8000],
                                  thread=c["thread"], meta={"via": "terminal"})
        else:
            # Only a turn the owner started is theirs to read here: one they typed in the terminal, or one
            # this chat is waiting on. A turn woken by another wolt's mail, a hook or a background task is not.
            asked = self.started(session, False) or bool(c.get("working_until"))
            text = str(data.get("last_assistant_message") or "").strip()
            if text and asked and not self.notified(session, c["thread"]):
                self.chats.said(c, text, {"via": "terminal", "session": session})
            self.chats.keep(c["thread"], c["wolt"], working_until=None)
        self.mark(session)  # where the next look for the session's own words starts

    def started(self, session: str, by_owner: bool) -> bool:
        """Note whether the turn now starting is one the owner typed in the terminal; return what was noted."""
        key = "mirror-own:" + session
        with self.chats.LOCK, self.chats.db() as c:
            row = c.execute("select v from kv where k=?", (key,)).fetchone()
            c.execute("insert or replace into kv values (?, ?)", (key, json.dumps(bool(by_owner))))
        return bool(row and json.loads(row[0]))

    def mark(self, session: str) -> None:
        with self.chats.LOCK, self.chats.db() as c:
            n = c.execute("select coalesce(max(n), 0) from messages").fetchone()[0]
            c.execute("insert or replace into kv values (?, ?)", ("mirror:" + session, json.dumps(n)))

    def notified(self, session: str, thread: str) -> bool:
        """The session already wrote to this chat itself in this turn: its final words are not repeated.
        A message it sent anywhere else does not count."""
        with self.chats.LOCK, self.chats.db() as c:
            row = c.execute("select v from kv where k=?", ("mirror:" + session,)).fetchone()
            if not row:
                return False
            rows = c.execute("select data from messages where n > ?", (json.loads(row[0]),)).fetchall()
        for (raw,) in rows:
            m = json.loads(raw)
            if (m.get("kind") == "wolt" and m.get("thread", m.get("id")) == thread
                    and str((m.get("meta") or {}).get("via", "")).startswith("notify")):
                return True
        return False
