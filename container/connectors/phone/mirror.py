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
import unicodedata
from pathlib import Path

import chat_mirror

# What the engine itself hands a session as a prompt, in the engine's own wrapping.
# Claude submits a peer's final report through UserPromptSubmit too. Require the
# hand-back marker so ordinary examples of agent-message markup stay visible.
ENGINE = re.compile(
    r'\s*(?:<(task-notification|system-reminder)>.*?</\1>'
    r'|<agent-message from="[^"<>\s]+">\s*\[Subagent hand-back\].*?</agent-message>)\s*',
    re.S,
)


LODGE = ("[message from ", "[spawned by ")  # how the lodge starts what one wolt sends another (lib/sessions.py)


def not_the_owners(prompt: str) -> bool:
    """The whole prompt is the engine's: one wrapped block, or several in a row (a hook's wake note is a
    task-notification followed by a system-reminder). A word of the owner's beside a block keeps it theirs.
    Or it is another wolt's message, alone or after such blocks."""
    at = 0
    while block := ENGINE.match(prompt, at):
        at = block.end()
    rest = prompt[at:].strip()
    return rest.startswith(LODGE) if rest else bool(prompt.strip())


# A tap sends back only its button's words, so each button carries its request's code, in characters that do not show:
# a button left over from an earlier dialog must not answer a later one.
HIDDEN = "\u200b\u200c\u200d\u2060"
PERMISSION_REPLY = re.compile(rf"(allow|deny)([{HIDDEN}]{{8,}})", re.I)  # 8: a button of an older lodge, never open
CODE = 16  # hex digits of a button's code: 64 bits, so a button left in the chat can not answer a later request
ISSUE = threading.Lock()  # one code is handed out at a time
VIA_PUSH = "notify (terminal)"  # a line that starts with "notify" also sends a push: it waits for the owner
RULE = re.compile(r"^\s*─{20,}\s*$")  # a plain rule: the one naming the session is below the dialog
# What stays at the bottom of the screen when a long command has scrolled the dialog's question off the top.
CHOICES = re.compile(r"1\.\s*yes\b.*esc\s*to\s*cancel", re.I | re.S)
# A question of Claude's own (AskUserQuestion). Any number: with many answers the first is off the bottom lines.
QUESTION = re.compile(r"\b\d\.\s+\S.*enter\s+to\s+select.*esc\s+to\s+cancel", re.I | re.S)
# The end of a dialog Claude draws above its input box, while text is in there and for a moment after Enter. Its footer
# is in the last lines before the box, with no blank line after it: the same words in an older answer are followed by one.
ABOVE_BOX = re.compile(r"\b\d+\.\s+\S.*^\s*(?:send\s+or\s+clear\s+your\s+message\s+to\s+answer"
                       r"|you\s+can\s+answer\s+in\s+a\s+moment)(?!.*\n\s*\n)", re.I | re.S | re.M)
ELSEWHERE = {"AskUserQuestion": "A question", "ExitPlanMode": "A plan"}  # tools whose dialog only the terminal can answer
WAIT = 86340  # seconds a permission request is held, about a day; the hook itself is given a little longer
TERMINAL_ONLY = "The chat can't answer this request any more: answer it in the terminal."
DRAWN = 3.0  # seconds a dialog is given to come up: after a request came in, and after one before it ended
UNTIL: dict = {}  # session -> when those seconds are over
LOOK_AGAIN = 0.3  # seconds between two looks at a screen that shows no dialog
LOOKS = (0.4, 0.8, 1.5, 2.5, 4.0, 6.0)  # seconds after a tool starts at which the terminal is looked at for a dialog
TOOLS: dict = {}  # session -> a count that moves with every tool event, so an old look at the terminal gives up
MARKS: dict = {}  # session -> the words its engine's terminal shows while a dialog waits
TOLD: dict = {}  # session -> the dialog the chat was last told of, until it is gone from the screen
WHOLE = 6000  # characters of a request the chat shows; a longer one gets no buttons, never a cut text with Allow
TOOL_NAME = 100  # characters of a tool's name; a longer one is not shown whole either
HOLDING: set = set()  # (thread, session) of each chat that was told that its messages wait for a permission
TAPPED: dict = {}  # session -> (tool, input) of each call a tap allowed while the same call was asked twice
SETTLED: dict = {}  # (session, the engine's id of a request) -> when its end was told, kept SETTLED_FOR seconds
SETTLED_FOR = 600
WAITING: dict = {}  # a button's hidden code -> the Request its hook is waiting on


class Request:
    def __init__(self, session: str, tool: str, tool_input: dict, settles: bool = False, rid: str = "", buttons=True,
                 mid: str = ""):
        self.session, self.tool, self.tool_input, self.rid = session, tool, tool_input, rid  # rid: the engine's id
        self.buttons = buttons  # without them only the terminal can answer it, and the chat's messages wait
        self.settles = settles  # its engine says when the terminal answered: the screen is not read for it
        self.mid = mid  # message id of the posted card, when patched on answer/close
        self.done, self.decision = threading.Event(), None
        self.thread = ""  # the chat that shows its buttons


def validate_questions(tool_input: dict) -> list[dict] | None:
    """Validate AskUserQuestion tool_input['questions'] and return visible-sanitized specs, or None."""
    if not isinstance(tool_input, dict):
        return None
    questions = tool_input.get("questions")
    if not isinstance(questions, list) or not (1 <= len(questions) <= 4):
        return None
    try:
        if len(json.dumps(questions, ensure_ascii=False)) > WHOLE:
            return None
    except (TypeError, ValueError):
        return None
    seen, out = set(), []
    for q in questions:
        if not isinstance(q, dict):
            return None
        prompt = q.get("question")
        if not isinstance(prompt, str) or not prompt.strip() or prompt in seen:
            return None
        seen.add(prompt)
        header = q.get("header")
        if header is not None and not isinstance(header, str):
            return None
        multi = q.get("multiSelect", False)
        if multi is not None and not isinstance(multi, bool):
            return None
        opts = q.get("options")
        if not isinstance(opts, list) or not (1 <= len(opts) <= 6):
            return None
        clean_opts, seen_labels = [], set()
        for opt in opts:
            if not isinstance(opt, dict):
                return None
            label = opt.get("label")
            if not isinstance(label, str) or not label.strip() or label in seen_labels:
                return None
            seen_labels.add(label)
            desc = opt.get("description")
            if desc is not None and not isinstance(desc, str):
                return None
            entry = {"label": visible(label)}
            preview = opt.get("preview")
            has_preview = isinstance(preview, str) and bool(preview.strip())
            if desc:
                entry["description"] = f"{visible(desc)} (preview in terminal)" if has_preview else visible(desc)
            elif has_preview:
                entry["description"] = "Preview in terminal"
            clean_opts.append(entry)
        item = {"question": visible(prompt), "options": clean_opts, "multiSelect": bool(multi)}
        if header:
            item["header"] = visible(header)
        out.append(item)
    if len(json.dumps(out, ensure_ascii=False)) > WHOLE:
        return None
    return out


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


def visible(text: str) -> str:
    """`text` with every character that does not show, or that changes how others show, written as <U+202E>:
    direction marks, zero-width ones, a carriage return, unusual blanks. What is approved is what is read."""
    def unseen(char: str) -> bool:
        return (unicodedata.category(char) in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp", "Zs") and char not in " \n\t"
                or char in "\u034f\u115f\u1160\u17b4\u17b5\u2800\u3164\uffa0"  # blanks that count as letters or marks
                or "\ufe00" <= char <= "\ufe0f" or "\U000e0100" <= char <= "\U000e01ef")  # variation selectors
    return "".join(f"<U+{ord(char):04X}>" if unseen(char) else char for char in text)


def let_go(code: str) -> Request | None:
    """Take a request out of WAITING. Another's dialog may only be drawn now."""
    if request := WAITING.get(code):
        UNTIL[request.session] = time.monotonic() + DRAWN
    return WAITING.pop(code, None)


def _matches_only(request: Request, only) -> bool:
    if only is None:
        return True
    tool, tool_input = only
    if request.tool != tool:
        return False
    if tool == "AskUserQuestion":
        qs = tool_input.get("questions") if isinstance(tool_input, dict) else None
        return qs is None or request.tool_input.get("questions") == qs
    return request.tool_input == tool_input


def release(session: str, only=None, rid: str = "") -> None:
    """Let the session's waiting hooks go without a decision: the terminal has moved on. With the engine's id
    for a request, that one alone: two requests may ask the same thing. The id is kept a while, for a request
    whose end arrives before the chat has shown it. Without an id, a call that ended lets go of one request like it."""
    if rid:
        now = time.monotonic()
        for key, at in list(SETTLED.items()):
            if now - at > SETTLED_FOR:
                SETTLED.pop(key, None)
        SETTLED[(session, rid)] = now
    elif only is None:
        TAPPED.pop(session, None)  # the turn ended
    elif only in TAPPED.get(session, []):
        return TAPPED[session].remove(only)  # the end of the one that was tapped: its twin is still asked
    for code, request in list(WAITING.items()):
        if request.session != session:
            continue
        if (request.rid == rid) if rid else _matches_only(request, only):
            let_go(code)
            request.done.set()
            if only and not rid:
                return  # one call ended, so one request: the same call asked again is another


def over_input_box(lines: list[str]) -> list[str]:
    """The lines above Claude's input box, so that no draft in it is read as a dialog; all of them without a box. The
    box is what is between the last plain rule and the nearest one, a session's name in it or not, with a ❯ below it."""
    last = max((i for i, line in enumerate(lines) if RULE.match(line)), default=0)
    top = next((i for i in range(last - 1, -1, -1)
                if re.match(r"\s*─{20,}", lines[i]) and lines[i + 1].lstrip().startswith("\u276f")), len(lines))
    return lines[:top]


def shows_dialog(screen: str) -> bool:
    """A dialog is on screen: a permission's or a plan's question, or, with that scrolled away, its choices at the
    bottom, or a question of Claude's own, or any of them above the input box."""
    bottom = "\n".join([line for line in screen.splitlines() if line.strip()][-12:])
    lines = screen.rstrip().splitlines()
    rules = [i for i, line in enumerate(lines) if RULE.match(line)]
    below = "".join("".join(lines[rules[-1]:]).split()).lower() if rules else ""
    above = "\n".join(over_input_box(lines)[-16:]).rstrip()
    return ("doyouwantto" in below or "wouldyouliketoproceed" in below
            or bool(CHOICES.search(bottom) or QUESTION.search(bottom) or ABOVE_BOX.search(above)))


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


def hidden(code: str) -> str:
    """Hex digits as characters that take no room on screen, two for each."""
    return "".join(HIDDEN[int(digit, 16) >> 2] + HIDDEN[int(digit, 16) & 3] for digit in code)


class Mirror:
    """`chats` is the connector (its storage functions); `screen` reads what a session's terminal shows."""

    def __init__(self, chats, wolts_dir, screen=None):
        self.chats, self.wolts_dir = chats, wolts_dir
        self.screen = screen or TmuxScreen(wolts_dir)
        # Kept in the module, as WAITING is: the page server makes a Mirror for each request.
        self.tools, self.marks, self.told = TOOLS, MARKS, TOLD

    def event(self, data: dict, gone=lambda: False) -> str | None:
        """Take one hook event. For a permission request, wait for the owner's tap and return "allow" or "deny"."""
        session, name = str(data.get("session") or ""), data.get("hook_event_name")
        if not session or name not in chat_mirror.EVENTS:
            return
        tool, tool_input = str(data.get("tool_name") or "a tool"), data.get("tool_input") or {}
        if name == "PermissionRequest":
            c = self.asked_in(session)
            if c and tool not in ELSEWHERE:
                return self.permission(c, session, tool, tool_input, gone, data.get("engine_settles") is True,
                                       str(data.get("request_id") or ""), data.get("terminal_only") is True,
                                       data.get("subagent") is True)
            if (c and not c.get("parent") and tool == "AskUserQuestion" and data.get("subagent") is not True
                    and data.get("terminal_only") is not True
                    and (spec_questions := validate_questions(tool_input)) is not None):
                return self.question(c, session, tool_input, spec_questions, gone,
                                     data.get("engine_settles") is True, str(data.get("request_id") or ""))
            self.arm(session)  # no buttons, but a message from a group or a page must not answer the dialog
            if c:
                if tool == "ExitPlanMode":
                    plan = tool_input.get("plan") if isinstance(tool_input, dict) else None
                    if isinstance(plan, str) and plan.strip():
                        clean = visible(plan)
                        preview = clean[:3000] + ("\n[... full plan in terminal]" if len(clean) > 3000 else "")
                        text = f"A plan is waiting in the terminal:\n```\n{preview.replace('```', chr(39) * 3)}\n```"
                    else:
                        text = "A plan is waiting in the terminal."
                    self.chats.said(c, text, {"via": VIA_PUSH, "session": session, "push": "plan"})
                else:
                    self.chats.said(c, f"{ELSEWHERE[tool]} is waiting in the terminal.",
                                    {"via": VIA_PUSH, "session": session, "push": "question"})
            return
        if name == "PermissionNotice":
            waits = str(data.get("waits") or "").strip()
            if waits and chat_mirror.permissions(self.wolts_dir):
                self.marks[session] = waits
                self.look(session)
            return
        self.tools[session] = self.tools.get(session, 0) + 1  # the turn moved on: a look that is going on gives up
        if name == "PostToolUse":
            if session in self.marks and chat_mirror.permissions(self.wolts_dir):
                self.look(session)  # a tool ran: the dialog of the next one may come up now
            if data.get("subagent") is not True:  # a subagent's request never waits here: it is not the session's twin
                release(session, (tool, tool_input), str(data.get("request_id") or ""))
            return  # one tool ended; another's dialog may still be up, so `pending` stays until held() has looked
        if name == "Stop":
            has_buttons = any(r.session == session and r.buttons for r in list(WAITING.values()))
            if has_buttons or not self.only_the_terminal(session):
                self.told.pop(session, None)  # the turn ended: no dialog is left
                release(session)
                self.pending(session, False)
        elif not self.still_asked(session):
            self.told.pop(session, None)  # a new turn began: no dialog is left
            release(session)
            self.pending(session, False)
        # Read whether or not a chat shows this session, so a noted line does not linger.
        prompt = str(data.get("prompt") or "").strip()
        ours = name == "UserPromptSubmit" and chat_mirror.lodge_typed(self.wolts_dir, session, prompt)
        c = self.asked_in(session)  # the owner's one-wolt chat, else the wolt's seat in a group; never a page thread
        # A session launched with the whole mirror keeps reporting it after the switch is turned down to permissions.
        if not chat_mirror.enabled(self.wolts_dir):
            return
        if not c:
            self.mark(session)  # its chat may open during this turn, on the session's own first message
            return
        group = c.get("parent")  # a seat in a group: its lines go in the group's chat
        thread = group or c["thread"]
        if name == "UserPromptSubmit":
            theirs = bool(prompt) and not ours and not not_the_owners(prompt)
            self.started(session, theirs)
            if theirs:
                owners = self.chats.owners()
                # in a group the page says whose terminal it was typed in
                self.chats.append("human", email=owners[0] if owners else "", text=prompt[:8000], thread=thread,
                                  meta={"via": "terminal", **({"wolt": c["wolt"]} if group else {})})
        else:
            # Only a turn the owner started is theirs to read here: one they typed in the terminal, or one
            # this chat is waiting on. A turn woken by another wolt's mail, a hook or a background task is not.
            # In a group only that: a wolt handed a group message may have nothing to add, and says so by not posting.
            asked = self.started(session, False) or bool(not group and c.get("working_until"))
            text = str(data.get("last_assistant_message") or "").strip()
            if text and asked and not self.notified(session, thread):
                self.chats.said(c, text, {"via": "terminal", "session": session})
            self.chats.keep(c["thread"], c["wolt"], working_until=None)
        self.mark(session)  # where the next look for the session's own words starts

    def asked_in(self, session: str) -> dict | None:
        """Where a session's dialog is told of: its one-wolt chat, else its wolt's seat in a group."""
        seat = getattr(self.chats, "seat_for_session", None)
        return self.chats.chat_for_session(session) or (seat(session) if seat else None)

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
        A message it sent anywhere else does not count, nor does a permission notice: that is the lodge's."""
        with self.chats.LOCK, self.chats.db() as c:
            row = c.execute("select v from kv where k=?", ("mirror:" + session,)).fetchone()
            if not row:
                return False
            rows = c.execute("select data from messages where n > ?", (json.loads(row[0]),)).fetchall()
        for (raw,) in rows:
            m = json.loads(raw)
            via = str((m.get("meta") or {}).get("via", ""))
            if (m.get("kind") == "wolt" and m.get("thread", m.get("id")) == thread
                    and via.startswith("notify") and via != VIA_PUSH):
                return True
        return False

    # -- permissions -----------------------------------------------------------------------

    def pending(self, session: str, value: bool | str | None = None) -> bool | str:
        """Whether a request is open in the session, kept so a restart of the connector forgets nothing. As text:
        what the engine's status line says while its dialog waits (waiting_dialog)."""
        key = "permission:" + session
        with self.chats.LOCK, self.chats.db() as c:
            if value is None:
                row = c.execute("select v from kv where k=?", (key,)).fetchone()
                return json.loads(row[0]) if row else False
            c.execute("insert or replace into kv values (?, ?)", (key, json.dumps(value)))
        return value

    def arm(self, session: str) -> None:
        """A dialog comes up that nothing here waits on: held() reads the screen to know when it is over."""
        UNTIL[session] = time.monotonic() + DRAWN
        self.pending(session, True)

    def still_asked(self, session: str) -> bool:
        """A prompt typed in the terminal under an open dialog is only queued: the dialog is still to be answered."""
        waiting = [r for r in list(WAITING.values()) if r.session == session]
        if not waiting and not self.pending(session):
            return False
        return (any(r.settles for r in waiting) or time.monotonic() < UNTIL.get(session, 0)  # it may still be drawn
                or self.only_the_terminal(session))

    def permission(self, c: dict, session: str, tool: str, tool_input: dict, gone, settles=False, rid="",
                   terminal_only=False, subagent=False) -> str | None:
        detail, name = visible(operation(tool_input)), " ".join(visible(tool).replace("`", "'").split())
        # No Allow for what the chat cannot show in full: the owner would approve what they did not read.
        buttons = not terminal_only and not subagent and len(detail) <= WHOLE and len(name) <= TOOL_NAME
        if rid and (session, rid) in SETTLED:
            return None  # answered in the terminal before it got here
        asked = f"Permission needed: {name[:TOOL_NAME]}\n```\n"
        cut = detail[:1500].replace("```", "'''") + ("\n[... cut]" if len(detail) > 1500 else "")
        why = "A subagent asks this" if subagent else "This request is not shown in full here"
        only_there = f"{asked}{cut}\n```\n{why}: answer it in the terminal."
        if not buttons and not rid:  # nothing will say when it ends
            self.arm(session)  # before the notice: a chat message typed now must not reach the dialog
            self.chats.said(c, only_there, {"via": VIA_PUSH, "session": session})
            return None
        with ISSUE:  # never the code of a request that is still open: it would take that request's place
            code = hidden(secrets.token_hex(CODE // 2))
            while code in WAITING:
                code = hidden(secrets.token_hex(CODE // 2))
            request = WAITING[code] = Request(session, tool, tool_input, settles, rid, buttons)  # before the buttons: a tap can be quick
            request.thread = c.get("parent", c["thread"])  # the chat that shows the buttons: a tap elsewhere is not one
        if rid and (session, rid) in SETTLED:  # it ended while this was being put up
            WAITING.pop(code, None)
            return None
        self.pending(session, True)
        shown = f"{asked}{detail.replace('```', chr(39) * 3)}\n```\n"
        line = self.chats.said(c, f"{shown}buttons: Allow{code} | Deny{code}" if buttons else only_there,
                               {"via": VIA_PUSH, "session": session})
        until = time.monotonic() + WAIT
        while not request.done.wait(0.5):
            if gone() or time.monotonic() > until:
                let_go(code)
                break
        if buttons and not request.decision:
            self.chats.retext(line["id"], f"{shown}This request is no longer open here.")  # its buttons go
        return request.decision

    def question(self, c: dict, session: str, tool_input: dict, spec_questions: list[dict], gone,
                 settles=False, rid="") -> dict | None:
        if rid and (session, rid) in SETTLED:
            return None
        with ISSUE:
            code = secrets.token_hex(CODE // 2)
            while code in WAITING:
                code = secrets.token_hex(CODE // 2)
            request = WAITING[code] = Request(session, "AskUserQuestion", tool_input, settles, rid, buttons=True)
        if rid and (session, rid) in SETTLED:
            WAITING.pop(code, None)
            return None
        self.pending(session, True)
        question_obj = {"code": code, "state": "open", "questions": spec_questions}
        fallback = "\n".join(q["question"] for q in spec_questions)
        line = self.chats.said(c, fallback, {"via": VIA_PUSH, "session": session, "push": "question"},
                               extra={"question": question_obj})
        request.mid = line["id"]
        until = time.monotonic() + WAIT
        while not request.done.wait(0.5):
            if gone() or time.monotonic() > until:
                request.done.set()
                let_go(code)
                break
        if not request.decision:
            self.chats.close_question(c["thread"], code, line["id"])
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
                mark = self.marks.get(session, "")
                screen = self.screen(session)
                if screen is None:
                    continue
                asked = waiting_dialog(screen, mark)
                if asked is None:
                    empty += 1
                    if empty > 1:  # twice in a row: it is gone, not a screen caught while it was being drawn
                        self.told.pop(session, None)
                    continue
                self.pending(session, mark)  # before the notice: a message typed now must not answer the dialog
                c = self.asked_in(session)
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
        """True when `text` is a tap on a permission button (open or closed): never a message to deliver."""
        reply = PERMISSION_REPLY.fullmatch(text.strip())
        if reply:
            self.decide(c, session, reply[1].lower(), reply[2])
        return bool(reply)

    def held(self, c: dict, session: str) -> bool:
        """True while a permission question is open: whatever is delivered then ends in Enter, which the dialog
        reads as yes. The connector keeps the message and asks again; the chat is told once, a group too."""
        waiting = [r for r in list(WAITING.values()) if r.session == session]
        if not waiting and self.pending(session) and time.monotonic() < UNTIL.get(session, 0):
            return True  # too early to tell by the screen, or to tell the chat
        if not waiting and not self.only_the_terminal(session):
            if self.pending(session):
                self.pending(session, False)
            HOLDING.difference_update([told for told in list(HOLDING) if told[1] == session])
            return False
        told = (c.get("parent", c["thread"]), session)
        if told not in HOLDING:
            HOLDING.add(told)
            in_dm = not c.get("parent")
            if in_dm and any(r.tool == "AskUserQuestion" for r in waiting):
                msg = ("Your message waits: a question is open in the terminal. "
                       "Answer the question above, or in the terminal, and the message is sent after that.")
            else:
                tap = any(r.buttons and r.thread == told[0] for r in waiting)  # only where the buttons are
                how = "Tap Allow or Deny, or answer" if tap else "Answer it"
                msg = f"Your message waits: a question is open in the terminal. {how} there, and the message is sent after that."
            self.say(c, session, msg)
        return True

    def only_the_terminal(self, session: str) -> bool:
        """A permission dialog on screen with no hook waiting on it: a restarted connector, a request without
        buttons, or one just answered. Looked at twice: a screen caught while it is drawn shows none. One that
        cannot be read says nothing, so the question counts as open."""
        pending = self.pending(session)
        # An engine with a mark is looked at also before watch() has seen its dialog.
        mark = pending if isinstance(pending, str) else self.marks.get(session, "")

        def up() -> bool:
            screen = self.screen(session)
            return screen is None or bool(pending and shows_dialog(screen)) or waiting_dialog(screen, mark) is not None
        return bool(pending or mark) and any(up() or time.sleep(LOOK_AGAIN) for _ in range(2))

    def decide(self, c: dict, session: str, behavior: str, code: str) -> None:
        request = WAITING.get(code)
        if not request or request.session != session or not let_go(code):
            stuck = (not any(r.session == session for r in list(WAITING.values()))
                     and self.only_the_terminal(session))
            self.say(c, session, TERMINAL_ONLY if stuck else "That request is no longer open.")
            return
        # A terminal that already said yes leaves the hook waiting until the tool ends, and the tap changes nothing.
        if not request.settles and (screen := self.screen(session)) is not None and not shows_dialog(screen):
            self.say(c, session, "The terminal may have answered this already: check there.")
        call = (request.tool, request.tool_input)
        if behavior == "allow" and not request.rid and any(
                (r.session, r.tool, r.tool_input) == (session, *call) for r in list(WAITING.values())):
            TAPPED.setdefault(session, []).append(call)
        # `pending` stays: this dialog is up a moment longer and another may follow, so held() looks at the screen.
        request.decision = behavior  # once only, never "always allow"
        request.done.set()


class TmuxScreen:
    """What the session's own pane shows, through the lodge's session registry and runtime. Empty when the session
    is gone, and None when it is not and its screen could not be read, or has nothing on it yet."""

    def __init__(self, wolts_dir):
        self.wolts_dir = wolts_dir

    def __call__(self, session: str) -> str | None:
        try:
            from session_runtime import RuntimeHandle, get_runtime
            from sessions import SessionRegistry
            record = SessionRegistry(Path(self.wolts_dir)).get(session, check_alive=False)
            if not record:
                return ""
            runtime, handle = get_runtime(), RuntimeHandle.from_record(record)
        except Exception:
            return None
        try:
            if (screen := runtime.capture(handle, start=None)).strip():
                return screen
        except Exception:
            pass
        try:
            panes = [pane.pane_id for pane in runtime.panes_for_session(handle.tmux_session_name)]
            gone = runtime.session_exists(handle) is False or bool(panes and handle.pane_id and handle.pane_id not in panes)
            return "" if gone else None
        except Exception:
            return None
