"""The terminal's side of a chat: what the owner types in a session, what it answers, and what it asks permission for.

Events come from chat_mirror_hook.py. A permission is answered through the hook itself: its request is held open
until a tap, and the engine shows its own dialog meanwhile, so either place can answer. Nothing is typed.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
import time
from pathlib import Path

import chat_mirror
import typing_in

# What the engine itself hands a session as a prompt, in the engine's own wrapping.
# Claude submits a peer's final report through UserPromptSubmit too. Require the
# hand-back marker so ordinary examples of agent-message markup stay visible.
ENGINE = re.compile(
    r'\s*(?:<(task-notification|system-reminder)>.*?</\1>'
    r'|<agent-message from="[^"<>\s]+">\s*\[Subagent hand-back\].*?</agent-message>)\s*',
    re.S,
)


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


# A tap sends back only its button's words, so each button carries its request's code, in characters that do not show:
# a button left over from an earlier dialog must not answer a later one.
HIDDEN = "\u200b\u200c\u200d\u2060"
PERMISSION_REPLY = re.compile(rf"(allow|deny)([{HIDDEN}]{{8,}})", re.I)  # 8: a button of an older lodge, never open
CODE = 16  # hex digits of a button's code: 64 bits, so a button left in the chat can not answer a later request
ISSUE = threading.Lock()  # one code is handed out at a time
SETTLE = 0.6  # seconds for the terminal to take a paste and redraw
VIA_PUSH = "notify (terminal)"  # a line that starts with "notify" also sends a push: it waits for the owner
RULE = re.compile(r"^\s*─{20,}\s*$")  # a plain rule: the one naming the session is below the dialog
# What stays at the bottom of the screen when a long command has scrolled the dialog's question off the top.
CHOICES = re.compile(r"1\.\s*yes\b.*esc\s*to\s*cancel", re.I | re.S)
WAIT = 86340  # seconds a permission request is held, about a day; the hook itself is given a little longer
TERMINAL_ONLY = "The chat can't answer this request any more: answer it in the terminal."
LOOKS = (0.4, 0.8, 1.5, 2.5, 4.0, 6.0)  # seconds after a tool starts at which the terminal is looked at for a dialog
TOOLS: dict = {}  # session -> a count that moves with every tool event, so an old look at the terminal gives up
MARKS: dict = {}  # session -> the words its engine's terminal shows while a dialog waits
TOLD: dict = {}  # session -> the dialog the chat was last told of, until it is gone from the screen
WHOLE = 6000  # characters of a request the chat shows; a longer one gets no buttons, never a cut text with Allow
HELD: dict = {}  # session -> the engine's ids of its requests that only the terminal can answer, until each ends
SETTLED: dict = {}  # (session, the engine's id of a request) -> when its end was told, kept SETTLED_FOR seconds
SETTLED_FOR = 600
WAITING: dict = {}  # a button's hidden code -> the Request its hook is waiting on


class Request:
    def __init__(self, session: str, tool: str, tool_input: dict, settles: bool = False, rid: str = ""):
        self.session, self.tool, self.tool_input, self.rid = session, tool, tool_input, rid  # rid: the engine's id
        self.settles = settles  # its engine says when the terminal answered: the screen is not read for it
        self.done, self.decision = threading.Event(), None


def operation(tool_input: dict) -> str:
    """All of what a request asks to do, as text: the decision covers every field, so every field is shown,
    an empty one too (an empty content empties the file). The command, path or address first, then the rest."""
    first = next((k for k in ("command", "file_path", "url") if isinstance(tool_input.get(k), str) and tool_input[k]),
                 None)
    if first is None:
        return json.dumps(tool_input)

    def field(name, value) -> str:
        if not isinstance(value, str):
            return f"{name}: {json.dumps(value)}"
        return f"{name}:\n{value}" if "\n" in value else f"{name}: {value or '(empty)'}"
    return "\n".join([tool_input[first], *(field(k, v) for k, v in tool_input.items() if k != first)])


def release(session: str, only=None, rid: str = "") -> None:
    """Let the session's waiting hooks go without a decision: the terminal has moved on. With the engine's id
    for a request, that one alone: two requests may ask the same thing. The id is kept a while, for a request
    whose end arrives before the chat has shown it."""
    if rid:
        now = time.monotonic()
        for key, at in list(SETTLED.items()):
            if now - at > SETTLED_FOR:
                SETTLED.pop(key, None)
        SETTLED[(session, rid)] = now
        HELD.get(session, set()).discard(rid)
    elif only is None:
        HELD.pop(session, None)  # the turn ended
    for code, request in list(WAITING.items()):
        if request.session != session:
            continue
        if (request.rid == rid) if rid else (only is None or only == (request.tool, request.tool_input)):
            WAITING.pop(code, None)
            request.done.set()


def shows_dialog(screen: str) -> bool:
    """A permission dialog is on screen: its question, or, with that scrolled away, its choices at the bottom."""
    bottom = "\n".join([line for line in screen.splitlines() if line.strip()][-12:])
    lines = screen.rstrip().splitlines()
    rules = [i for i, line in enumerate(lines) if RULE.match(line)]
    below = "\n".join(lines[rules[-1]:]) if rules else ""
    return "doyouwantto" in "".join(below.split()).lower() or bool(CHOICES.search(bottom))


def waiting_dialog(screen: str, mark: str) -> str | None:
    """What a dialog at the bottom of the screen asks, None when none is up. `mark` is what the engine's
    status line says while one waits; the question is the few lines above the first choice."""
    lines = [line.rstrip() for line in screen.splitlines() if line.strip()]
    if not mark or mark.lower() not in "\n".join(lines[-4:]).lower():
        return None
    first = next((i for i in range(len(lines) - 1, -1, -1) if re.match(r"\s*>?\s*1\.\s", lines[i])), None)
    if first is None:
        return None
    above = []
    for line in reversed(lines[max(0, first - 3):first]):
        if RULE.match(line):
            break
        above.append(" ".join(line.split()))
    return "\n".join(reversed(above))


def at_prompt(screen: str) -> bool:
    """Whether the terminal shows its input line, "❯" right below a rule: then no dialog is open."""
    lines = screen.splitlines()
    return any(line.startswith("❯") and above.startswith("───") for above, line in zip(lines, lines[1:]))


def hidden(code: str) -> str:
    """Hex digits as characters that take no room on screen, two for each."""
    return "".join(HIDDEN[int(digit, 16) >> 2] + HIDDEN[int(digit, 16) & 3] for digit in code)


class Mirror:
    """`chats` is the connector (its storage functions); `screen` reads what a session's terminal shows."""

    def __init__(self, chats, wolts_dir, screen=None, sleep=time.sleep):
        self.chats, self.wolts_dir, self.sleep = chats, wolts_dir, sleep
        self.screen = screen or TmuxScreen(wolts_dir)
        # Kept in the module, as WAITING is: the page server makes a Mirror for each request.
        self.tools, self.marks, self.told = TOOLS, MARKS, TOLD

    # -- the chat's words in the terminal --------------------------------------------------

    def would_type(self, wolt: str, text: str) -> bool:
        """Whether a new chat's first words can be typed into its session, once that is up."""
        return (chat_mirror.enabled(self.wolts_dir) and typing_in.typeable(text) and not engines_own(text)
                and self.screen.claude_wolt(wolt))

    def type_in(self, session: str, text: str, new: bool = False) -> bool:
        """Type the owner's chat message at the session's prompt. False: not typed, it has to go as mail."""
        if not chat_mirror.enabled(self.wolts_dir) or not typing_in.typeable(text) or engines_own(text):
            return False
        # Its hooks are what bring the answer back: a session has them if it has reported a turn, or if it is `new`,
        # started just now with the mirror on. A new one may not report anything before its first words.
        if not (new or self.kept("mirror:" + session) is not None) or not self.screen.claude(session):
            return False
        screen = self.screen.colours(session)
        if not typing_in.empty(screen):  # a dialog, or something half written there
            return False
        chat_mirror.typed(self.wolts_dir, session, text)  # so it is not copied back as a line from the terminal
        self.keep("from-chat:" + session, [*(self.kept("from-chat:" + session) or [])[-19:], " ".join(text.split())])
        if not typing_in.idle(screen):
            self.keep("by-chat:" + session, True)  # Claude takes it into the running turn, or right after
        self.screen.paste(session, text)
        self.sleep(SETTLE)
        screen = self.screen.colours(session)
        if at_prompt(self.screen(session)) and not typing_in.empty(screen):  # Enter came too early
            self.screen.key(session, "Enter")
        return True

    def kept(self, key: str):
        with self.chats.LOCK, self.chats.db() as c:
            row = c.execute("select v from kv where k=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def keep(self, key: str, value) -> None:
        with self.chats.LOCK, self.chats.db() as c:
            c.execute("insert or replace into kv values (?, ?)", (key, json.dumps(value)))

    def event(self, data: dict, gone=lambda: False) -> str | None:
        """Take one hook event. For a permission request, wait for the owner's tap and return "allow" or "deny"."""
        session, name = str(data.get("session") or ""), data.get("hook_event_name")
        if not session or name not in chat_mirror.EVENTS:
            return
        tool, tool_input = str(data.get("tool_name") or "a tool"), data.get("tool_input") or {}
        if name == "PermissionRequest":
            c = self.chats.chat_for_session(session)
            if c and tool not in ("AskUserQuestion", "ExitPlanMode"):  # those dialogs are the terminal's
                return self.permission(c, session, tool, tool_input, gone, data.get("engine_settles") is True,
                                       str(data.get("request_id") or ""), data.get("terminal_only") is True)
            return
        if name == "PermissionNotice":
            waits = str(data.get("waits") or "").strip()
            if waits and chat_mirror.permissions(self.wolts_dir) and self.chats.chat_for_session(session):
                self.marks[session] = waits
                self.look(session)
            return
        self.tools[session] = self.tools.get(session, 0) + 1  # the turn moved on: a look that is going on gives up
        if name != "PostToolUse":
            self.told.pop(session, None)  # the turn ended or a new one began: no dialog is left
        elif session in self.marks and chat_mirror.permissions(self.wolts_dir):
            self.look(session)  # a tool ran: the dialog of the next one may come up now
        if name == "PostToolUse":
            release(session, (tool, tool_input), str(data.get("request_id") or ""))
        else:
            release(session)
        if name != "PostToolUse" or self.pending(session):
            self.pending(session, False)
        if name == "PostToolUse":
            return
        # Read whether or not a chat shows this session, so a noted line does not linger.
        prompt = str(data.get("prompt") or "").strip()
        sent = typing_in.unwrapped(prompt)  # a long paste arrives in the engine's own tags
        ours = name == "UserPromptSubmit" and chat_mirror.lodge_typed(self.wolts_dir, session, sent)
        c = self.chats.chat_for_session(session)  # the owner's one-wolt chat; never a group or a page thread
        # A session launched with the whole mirror keeps reporting it after the switch is turned down to permissions.
        if not chat_mirror.enabled(self.wolts_dir):
            return
        if not c:
            self.mark(session)  # its chat may open during this turn, on the session's own first message
            return
        if name == "UserPromptSubmit":
            theirs = bool(prompt) and not ours and not engines_own(prompt)
            waiting = (self.kept("from-chat:" + session) or []) if ours else []
            came = [x for x in waiting if x in " ".join(sent.split())]  # several queued ones may arrive as one
            from_chat = bool(came)
            if came:
                self.keep("from-chat:" + session, [x for x in waiting if x not in came])
            self.keep("by-chat:" + session, from_chat)  # True until the next turn starts
            self.started(session, theirs or from_chat)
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
                # An answer to the chat alerts like any message there; one to the terminal does not.
                via = VIA_PUSH if self.kept("by-chat:" + session) is True else "terminal"
                self.chats.said(c, text, {"via": via, "session": session})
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

    # -- permissions -----------------------------------------------------------------------

    def pending(self, session: str, value: bool | None = None) -> bool:
        """Whether a request is open in the session, kept so a restart of the connector forgets nothing."""
        key = "permission:" + session
        with self.chats.LOCK, self.chats.db() as c:
            if value is None:
                row = c.execute("select v from kv where k=?", (key,)).fetchone()
                return bool(row and json.loads(row[0]))
            c.execute("insert or replace into kv values (?, ?)", (key, json.dumps(value)))
        return value

    def permission(self, c: dict, session: str, tool: str, tool_input: dict, gone, settles=False, rid="",
                   terminal_only=False) -> str | None:
        detail = operation(tool_input)
        if rid and (session, rid) in SETTLED:
            return None  # answered in the terminal before it got here
        if terminal_only or len(detail) > WHOLE:
            # No Allow for what the chat cannot show in full: the owner would approve what they did not read.
            start = detail[:1500].replace("```", "'''") + ("\n[... cut]" if len(detail) > 1500 else "")
            # Before the notice: a chat message typed now must not reach the dialog as its answer.
            if rid:
                HELD.setdefault(session, set()).add(rid)
                if (session, rid) in SETTLED:  # it ended meanwhile
                    HELD[session].discard(rid)
            self.pending(session, True)
            self.chats.said(c, f"Permission needed: {tool}\n```\n{start}\n```\n"
                               "This request is not shown in full here: answer it in the terminal.",
                            {"via": VIA_PUSH, "session": session})
            return None
        with ISSUE:  # never the code of a request that is still open: it would take that request's place
            code = hidden(secrets.token_hex(CODE // 2))
            while code in WAITING:
                code = hidden(secrets.token_hex(CODE // 2))
            request = WAITING[code] = Request(session, tool, tool_input, settles, rid)  # before the buttons: a tap can be quick
        if rid and (session, rid) in SETTLED:  # it ended while this was being put up
            WAITING.pop(code, None)
            return None
        self.pending(session, True)
        shown = detail.replace("```", "'''")
        self.chats.said(c, f"Permission needed: {tool}\n```\n{shown}\n```\nbuttons: Allow{code} | Deny{code}",
                        {"via": VIA_PUSH, "session": session})
        until = time.monotonic() + WAIT
        while not request.done.wait(0.5):
            if gone() or time.monotonic() > until:
                WAITING.pop(code, None)
                break
        return request.decision

    def look(self, session: str) -> None:
        self.tools[session] = turn = self.tools.get(session, 0) + 1
        threading.Thread(target=self.watch, args=(session, turn), daemon=True).start()

    def watch(self, session: str, turn: int, sleep=time.sleep) -> None:
        """Say once in the chat that the terminal waits for an answer, if a dialog is up there. For an engine
        whose dialog the chat cannot answer. It only reads the screen: a dialog whose words changed means no
        line in the chat, nothing worse."""
        try:
            before, empty = 0.0, 0
            for at in LOOKS:
                sleep(at - before)
                before = at
                if self.tools.get(session) != turn:
                    return
                asked = waiting_dialog(self.screen(session), self.marks.get(session, ""))
                if asked is None:
                    empty += 1
                    if empty > 1:  # twice in a row: it is gone, not a screen caught while it was being drawn
                        self.told.pop(session, None)
                    continue
                c = self.chats.chat_for_session(session)
                if c and self.told.get(session) != asked:
                    self.told[session] = asked
                    shown = (asked or "(see the terminal)")[:1500].replace("```", "'''")
                    self.chats.said(c, f"Waiting for your approval in the terminal:\n```\n{shown}\n```",
                                    {"via": VIA_PUSH, "session": session})
                return
        except Exception:
            pass

    def say(self, c: dict, session: str, text: str) -> None:
        self.chats.said(c, text, {"via": "terminal", "session": session})

    def answer(self, c: dict, session: str, text: str) -> bool:
        """True when `text` was for a permission dialog (open or closed) and must not be delivered as a message."""
        if reply := PERMISSION_REPLY.fullmatch(text.strip()):
            self.decide(c, session, reply[1].lower(), reply[2])
            return True
        # Typed text ends in Enter, which an open dialog reads as yes.
        if any(r.session == session for r in list(WAITING.values())):
            self.say(c, session, "Your message was not sent: a permission is waiting. Tap Allow or Deny first, "
                                 "or answer in the terminal, then send it again.")
            return True
        if HELD.get(session) or self.only_the_terminal(session):
            self.say(c, session, f"Your message was not sent. {TERMINAL_ONLY} Then send it again.")
            return True
        if self.pending(session):
            self.pending(session, False)
        return False

    def only_the_terminal(self, session: str) -> bool:
        """A permission dialog still on screen with no hook waiting on it: a restarted connector, or a day gone by."""
        return self.pending(session) and shows_dialog(self.screen(session))

    def decide(self, c: dict, session: str, behavior: str, code: str) -> None:
        request = WAITING.get(code)
        if not request or request.session != session or not WAITING.pop(code, None):
            stuck = (not any(r.session == session for r in list(WAITING.values()))
                     and self.only_the_terminal(session))
            self.say(c, session, TERMINAL_ONLY if stuck else "That request is no longer open.")
            return
        # A terminal that already said yes leaves the hook waiting until the tool ends, and the tap changes nothing.
        if not request.settles and not shows_dialog(self.screen(session)):
            self.say(c, session, "The terminal may have answered this already: check there.")
        request.decision = behavior  # once only, never "always allow"
        self.pending(session, False)
        request.done.set()


class TmuxScreen:
    """What the session's own pane shows, through the lodge's session registry and runtime."""

    def __init__(self, wolts_dir):
        self.wolts_dir = wolts_dir

    def __call__(self, session: str) -> str:
        try:
            from session_runtime import RuntimeHandle, get_runtime
            from sessions import SessionRegistry
            record = SessionRegistry(Path(self.wolts_dir)).get(session, check_alive=False)
            return get_runtime().capture(RuntimeHandle.from_record(record), start=None) or ""
        except Exception:
            return ""  # no screen, no dialog

    def _pane(self, session: str):
        from session_runtime import RuntimeHandle, get_runtime
        from sessions import SessionRegistry
        record = SessionRegistry(Path(self.wolts_dir)).get(session, check_alive=False)
        return get_runtime(), RuntimeHandle.from_record(record), record

    def claude(self, session: str) -> bool:
        """Whether Claude Code runs there: the only input line this knows how to read."""
        try:
            from harnesses import resolve_harness
            return resolve_harness(self._pane(session)[2].get("harness")) == "claude"
        except Exception:
            return False

    def claude_wolt(self, wolt: str) -> bool:
        """Whether a new session of this wolt runs Claude Code."""
        try:
            from harnesses import get_default_harness, resolve_harness
            about = json.loads((Path(self.wolts_dir) / wolt / "wolt" / "wolt.json").read_text())
            pinned = str(about.get("harness") or "").strip()
            return (resolve_harness(pinned) if pinned else get_default_harness()) == "claude"
        except Exception:
            return False

    def colours(self, session: str) -> str:
        """The screen with its colour codes; "" when it cannot be read."""
        try:
            runtime, handle, _ = self._pane(session)
            pane = runtime.resolve_delivery_pane(handle).pane_id
            return runtime._run([runtime.tmux, "capture-pane", "-t", pane, "-p", "-e"],
                                capture_output=True, text=True, check=True, timeout=5).stdout or ""
        except Exception:
            return ""

    def paste(self, session: str, text: str) -> None:
        runtime, handle, _ = self._pane(session)
        runtime.paste(handle, text, settle=0.5)

    def key(self, session: str, key: str) -> None:
        runtime, handle, _ = self._pane(session)
        runtime.send_key(handle, key)
