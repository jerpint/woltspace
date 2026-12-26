"""The terminal's side of a chat: what a session says and asks shows in its chat, and a tap there answers it.

Events come from chat_mirror_hook.py. A permission is answered through the hook itself: its request is held open
until a tap, and the engine shows its own dialog meanwhile, so either place can answer. A question has no such way
back, so it is answered with the key presses the owner would make, only while the screen shows that question.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
import time
from pathlib import Path

# A tap sends back only its button's words, so each button carries its request's code, in characters that do not show:
# a button left over from an earlier dialog must not answer a later one.
HIDDEN = "\u200b\u200c\u200d\u2060"
PERMISSION_REPLY = re.compile(rf"(allow|deny)([{HIDDEN}]{{8}})", re.I)
# Prompts the platform typed itself: they are in the chat already, or were never the owner's words.
PLATFORM = ("You have lodge inbox mail", "New inbox mail", "[From the Lodge app", "reply to this message to talk to this session", "notify --", "WOLTSPACE_")
VIA_PUSH = "notify (terminal)"  # a line that starts with "notify" also sends a push: it waits for the owner
SETTLE = 0.6  # seconds for the terminal to redraw after a key
RULE = re.compile(r"^\s*─{20,}\s*$")  # a plain rule: the one naming the session is below the dialog
WAIT = 86340  # seconds a permission request is held, about a day; the hook itself is given a little longer
TERMINAL_ONLY = "The chat can't answer this request any more: answer it in the terminal."
WAITING: dict = {}  # a button's hidden code -> the Request its hook is waiting on


class Request:
    def __init__(self, session: str, tool: str, tool_input: dict):
        self.session, self.tool, self.tool_input = session, tool, tool_input
        self.done, self.decision = threading.Event(), None


def release(session: str, only=None) -> None:
    """Let the session's waiting hooks go without a decision: the terminal has moved on."""
    for code, request in list(WAITING.items()):
        if request.session == session and (only is None or only == (request.tool, request.tool_input)):
            WAITING.pop(code, None)
            request.done.set()


# spaces, and the box and block characters a terminal draws down the side of wrapped text
FRAME = re.compile(r"[\s\u2500-\u259f]+")


def squash(text: str) -> str:
    return FRAME.sub("", str(text))


def shows(screen: str, *words: str) -> bool:
    """Any of `words` is on screen, however the terminal wrapped or cased them."""
    flat = squash(screen).lower()
    return any(squash(w).lower() in flat for w in words)


def hidden(code: str) -> str:
    """Four hex digits as eight characters that take no room on screen."""
    return "".join(HIDDEN[int(digit, 16) >> 2] + HIDDEN[int(digit, 16) & 3] for digit in code)


class Mirror:
    """`chats` is the connector (its storage functions); `terminal` reads and types into a session."""

    def __init__(self, chats, terminal, sleep=time.sleep, everything=True):
        self.chats, self.terminal, self.sleep = chats, terminal, sleep
        self.everything = everything  # False: only permission requests show in the chat

    # -- state kept per session, so a restart of the connector forgets nothing ------------

    def state(self, session: str) -> dict:
        with self.chats.LOCK, self.chats.db() as c:
            row = c.execute("select v from kv where k=?", ("mirror:" + session,)).fetchone()
        return json.loads(row[0]) if row else {}

    def remember(self, session: str, **changes) -> None:
        with self.chats.LOCK:
            now = {**self.state(session), **changes}
            with self.chats.db() as c:
                c.execute("insert or replace into kv values (?, ?)", ("mirror:" + session, json.dumps(now)))

    def chat_of(self, session: str) -> dict | None:
        """The owner's one-wolt chat that is this session's. Group chats and page threads are left alone."""
        return self.chats.chat_for_session(session)

    def say(self, c: dict, session: str, text: str, via: str = "terminal") -> None:
        self.chats.said(c, text, {"via": via, "session": session})

    # -- terminal -> chat ------------------------------------------------------------------

    def event(self, data: dict, gone=lambda: False) -> str | None:
        """Take one hook event. For a permission request, wait for the owner's tap and return "allow" or "deny"."""
        session, name = str(data.get("session") or ""), data.get("hook_event_name")
        if not session:
            return
        if name in ("UserPromptSubmit", "Stop"):
            release(session)
        elif name == "PostToolUse":
            release(session, (str(data.get("tool_name") or "a tool"), data.get("tool_input") or {}))
        if name == "UserPromptSubmit":
            self.remember(session, notified=False, pending=None)
        elif name in ("PostToolUse", "Stop") and self.state(session).get("pending"):
            self.remember(session, pending=None)
        c = self.chat_of(session)
        if not c:
            return
        # A session launched with the whole mirror keeps reporting it after the switch is turned down to permissions.
        if not self.everything and name != "PermissionRequest":
            return
        if name == "UserPromptSubmit":
            self.typed(c, str(data.get("prompt") or "").strip())
        elif name == "Stop":
            text = str(data.get("last_assistant_message") or "").strip()
            if text and not self.state(session).get("notified"):  # it already wrote here itself this turn
                self.say(c, session, text)
            self.chats.keep(c["thread"], c["wolt"], working_until=None)
        elif name == "PreToolUse" and data.get("tool_name") == "AskUserQuestion":
            self.ask(c, session, (data.get("tool_input") or {}).get("questions") or [])
        elif name == "PermissionRequest" and data.get("tool_name") not in ("AskUserQuestion", "ExitPlanMode"):
            return self.permission(c, session, str(data.get("tool_name") or "a tool"), data.get("tool_input") or {}, gone)

    def typed(self, c: dict, prompt: str) -> None:
        if not prompt or prompt.startswith(("<", "/woltspace")) or any(mark in prompt for mark in PLATFORM):
            return
        with self.chats.LOCK, self.chats.db() as conn:
            rows = conn.execute("select data from messages order by n desc limit 50").fetchall()
        for (raw,) in rows:  # typed in the chat and pasted into the terminal: shown once
            m = json.loads(raw)
            said = str(m.get("text") or "").strip()
            if m.get("kind") == "human" and c["thread"] in (m.get("thread"), m.get("id")) and said == prompt:
                return
        owners = self.chats.owners()
        self.chats.append("human", email=owners[0] if owners else "", text=prompt[:8000], thread=c["thread"],
                          meta={"via": "terminal"})

    def ask(self, c: dict, session: str, questions: list) -> None:
        questions = [q for q in questions if q.get("question") and q.get("options")]
        if not questions:
            return
        self.remember(session, pending={"kind": "ask", "questions": questions})
        self.post_question(c, session, questions[0])

    def post_question(self, c: dict, session: str, q: dict) -> None:
        options = q["options"]
        labels = [str(o.get("label") or "") for o in options]
        lines = [str(q["question"])]
        lines += [f"{i}. {label}" + (f": {o['description']}" if o.get("description") else "")
                  for i, (label, o) in enumerate(zip(labels, options), 1)]
        if q.get("multiSelect"):
            lines.append("Pick one or more: reply with numbers, like 1,2.")
            text = "\n".join(lines)
        else:
            usable = (len(labels) <= 4 and len({x.lower() for x in labels}) == len(labels)
                      and all(x and len(x) <= 40 and not re.search(r"[`*_<>\[\]|]", x) for x in labels))
            buttons = labels if usable else [str(i) for i in range(1, min(len(labels), 4) + 1)]
            text = "\n".join(lines) + "\nbuttons: " + " | ".join(buttons)
        self.say(c, session, text, VIA_PUSH)

    def permission(self, c: dict, session: str, tool: str, tool_input: dict, gone) -> str | None:
        detail = str(tool_input.get("command") or tool_input.get("file_path") or tool_input.get("url")
                     or json.dumps(tool_input))
        code = hidden(secrets.token_hex(2))
        request = WAITING[code] = Request(session, tool, tool_input)  # before the buttons show: a tap can be quick
        self.remember(session, pending={"kind": "permission"})
        shown = detail[:1500].replace("```", "'''")
        self.say(c, session, f"Permission needed: {tool}\n```\n{shown}\n```\nbuttons: Allow{code} | Deny{code}", VIA_PUSH)
        until = time.monotonic() + WAIT
        while not request.done.wait(0.5):
            if gone() or time.monotonic() > until:
                WAITING.pop(code, None)
                break
        return request.decision

    # -- chat -> terminal ------------------------------------------------------------------

    def dialog(self, session: str) -> str:
        """The bottom part of the screen, from the last full rule: where Claude draws its dialogs."""
        lines = self.terminal.screen(session).rstrip().splitlines()
        rules = [i for i, line in enumerate(lines) if RULE.match(line)]
        return "\n".join(lines[rules[-1]:]) if rules else ""

    def key(self, session: str, key: str) -> None:
        self.terminal.key(session, key)
        self.sleep(SETTLE)

    def answer(self, c: dict, session: str, text: str) -> bool:
        """True when `text` was for an open dialog (or a closed one) and must not be delivered as a message."""
        pending = self.state(session).get("pending") or {}
        if reply := PERMISSION_REPLY.fullmatch(text.strip()):
            self.decide(c, session, reply[1].lower(), reply[2])
            return True
        waiting = any(r.session == session for r in list(WAITING.values()))
        # Typed text ends in Enter, which an open dialog reads as yes. The screen is looked at only when no hook is
        # waiting any more (a restarted connector, or a request held too long) and the dialog may still be up.
        if waiting:
            self.say(c, session, "Your message was not sent: a permission is waiting. Tap Allow or Deny first, "
                                 "or answer in the terminal, then send it again.")
            return True
        if self.only_the_terminal(session, pending):
            self.say(c, session, f"Your message was not sent. {TERMINAL_ONLY} Then send it again.")
            return True
        if pending.get("kind") == "ask":
            return self.answer_question(c, session, pending, text.strip(), self.dialog(session))
        if pending:
            self.remember(session, pending=None)
        return False

    def only_the_terminal(self, session: str, pending: dict) -> bool:
        """A permission dialog still on screen with no hook waiting on it: a restarted connector, or a day gone by."""
        return pending.get("kind") == "permission" and shows(self.dialog(session), "do you want to")

    def decide(self, c: dict, session: str, behavior: str, code: str) -> None:
        request = WAITING.get(code)
        if not request or request.session != session or not WAITING.pop(code, None):
            stuck = (not any(r.session == session for r in list(WAITING.values()))
                     and self.only_the_terminal(session, self.state(session).get("pending") or {}))
            self.say(c, session, TERMINAL_ONLY if stuck else "That request is no longer open.")
            return
        # A terminal that already said yes leaves the hook waiting until the tool ends, and the tap changes nothing.
        if not shows(self.dialog(session), "do you want to"):
            self.say(c, session, "The terminal may have answered this already: check there.")
        request.decision = behavior  # once only, never "always allow"
        self.remember(session, pending=None)
        request.done.set()

    def answer_question(self, c, session, pending, text, screen) -> bool:
        questions = pending["questions"]
        current = next((q for q in questions if squash(q["question"]) in squash(screen)), None)
        # A narrow terminal (a phone's) shortens the line under a question and leaves "to navigate" out.
        if not shows(screen, "to navigate", "enter to select", "space to toggle", "submit answers") or (
                current is None and not shows(screen, "submit answers")):
            self.remember(session, pending=None)
            return False
        if current is None:  # every question answered, only the last confirmation is left
            self.key(session, "1")
            return True
        labels = [str(o.get("label") or "") for o in current["options"]]
        wanted = self.choices(text, labels)
        multi = bool(current.get("multiSelect"))
        if multi:
            if not wanted:
                self.say(c, session, "Reply with the option numbers, like 1,2.")
                return True
            for i in range(1, len(labels) + 1):  # a number toggles: only press those that differ
                ticked = bool(re.search(rf"(?<!\d){i}\. \[[^ \]]\]", screen))
                if ticked != (i in wanted):
                    self.key(session, str(i))
            self.key(session, "Right")
            after = self.dialog(session)
            if squash(current["question"]) in squash(after) and shows(after, "enter to confirm"):
                self.key(session, "Enter")
        elif len(wanted) == 1:
            self.key(session, str(wanted[0]))
        else:  # their own words: the dialog's "type something" row
            self.key(session, str(len(labels) + 1))
            self.terminal.paste(session, text)
            self.sleep(SETTLE)
        after = self.dialog(session)
        if shows(after, "submit answers"):
            self.key(session, "1")
            return True
        following = questions[questions.index(current) + 1:]
        if following and squash(following[0]["question"]) in squash(after):
            self.post_question(c, session, following[0])
        return True

    @staticmethod
    def choices(text: str, labels: list[str]) -> list[int]:
        """The option numbers `text` names (by label or number), or none if it names anything else."""
        lowered = [x.lower() for x in labels]
        if text.lower() in lowered:
            return [lowered.index(text.lower()) + 1]
        parts = [p.strip() for p in text.split(",")]
        if all(p.isdigit() and 1 <= int(p) <= len(labels) for p in parts):
            return sorted({int(p) for p in parts})
        if all(p.lower() in lowered for p in parts):
            return sorted({lowered.index(p.lower()) + 1 for p in parts})
        return []


class TmuxTerminal:
    """The session's own pane, through the lodge's session registry and runtime."""

    def __init__(self, wolts_dir):
        self.wolts_dir = wolts_dir

    def _handle(self, session: str):
        from session_runtime import RuntimeHandle, get_runtime
        from sessions import SessionRegistry
        record = SessionRegistry(self.wolts_dir).get(session, check_alive=False)
        if not record:
            raise LookupError(session)
        return get_runtime(), RuntimeHandle.from_record(record)

    def screen(self, session: str) -> str:
        try:
            runtime, handle = self._handle(session)
            return runtime.capture(handle, start=None) or ""
        except Exception:
            return ""  # no screen, no dialog: nothing is typed

    def key(self, session: str, key: str) -> None:
        runtime, handle = self._handle(session)
        runtime.send_key(handle, key)

    def paste(self, session: str, text: str) -> None:
        runtime, handle = self._handle(session)
        runtime.paste(handle, text, settle=0.5)
