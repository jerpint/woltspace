#!/usr/bin/env python3
"""Antigravity hook: hand a turn's start and end to the Lodge page's connector. See chat_mirror.py.

Registered in the session folder's `.agents/hooks.json` for PreInvocation and Stop, and with the
permissions switch for PreToolUse and PostToolUse, as
`antigravity_mirror.py <wolts dir>`. Antigravity runs hooks inside its agent loop and reads their stdout as
JSON, so this always prints `{}`, always exits 0, and is quick: one bounded post to a local socket.

A hook can deny a tool but cannot allow one: after "allow" the terminal still asks. So the chat cannot answer
Antigravity's permission dialog. PreToolUse only tells the connector that a tool is about to run; the
connector reads the terminal and says in the chat when the dialog is waiting there.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


DIALOG = "needs you"  # what Antigravity's status line says while one of its dialogs waits in the terminal


def last_words(transcript: str) -> str:
    """The newest answer text of the turn that just ended: the last PLANNER_RESPONSE with content after the
    last USER_INPUT in the conversation's transcript.jsonl."""
    words = ""
    try:
        with open(transcript, encoding="utf-8", errors="replace") as lines:
            for line in lines:
                try:
                    step = json.loads(line)
                except ValueError:
                    continue
                kind = step.get("type") if isinstance(step, dict) else None
                if kind == "USER_INPUT":
                    words = ""
                elif kind == "PLANNER_RESPONSE" and isinstance(step.get("content"), str) and step["content"].strip():
                    words = step["content"].strip()
    except OSError:
        pass
    return words


def newest_input(transcript: str) -> int | None:
    """The step index of the newest USER_INPUT in the transcript, None when it has none (or cannot be read)."""
    newest = None
    try:
        with open(transcript, encoding="utf-8", errors="replace") as lines:
            for count, line in enumerate(lines):
                try:
                    step = json.loads(line)
                except ValueError:
                    continue
                if isinstance(step, dict) and step.get("type") == "USER_INPUT":
                    index = step.get("step_index")
                    newest = index if isinstance(index, int) else count
    except OSError:
        pass
    return newest


def typed_now(event: dict, wolts_dir: str, session: str) -> bool:
    """Whether this turn began with something typed. `lastUserInput` alone cannot say: it keeps the last
    typed prompt through later turns that a message from outside started (the lodge's own hint arrives that
    way), so the same text would be reported again. A turn is typed when the transcript's newest USER_INPUT
    is one not reported before; the transcript may trail the hook by a moment, so it is read a few times.
    When it cannot be read at all, the prompt is reported: a line shown twice beats a line of the owner's lost."""
    import time
    state = Path(wolts_dir) / ".space" / "run" / "chat-mirror" / f"agy-{session}.json"
    try:
        seen = json.loads(state.read_text())
    except (OSError, ValueError):
        seen = {}
    conversation, transcript = str(event.get("conversationId") or ""), str(event.get("transcriptPath") or "")
    before = seen.get(conversation)
    newest = None
    for _ in range(6):
        newest = newest_input(transcript)
        if newest is not None and newest != before:
            break
        time.sleep(0.2)
    if newest is None:
        return True
    if newest == before:
        return False
    try:
        state.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = state.with_name(f".{state.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps({conversation: newest}))
        os.replace(tmp, state)
    except OSError:
        pass
    return True


def main() -> None:
    import chat_mirror
    event = json.load(sys.stdin)
    session, wolts_dir = os.environ.get("WOLTSPACE_WOLT_SESSION", ""), sys.argv[1]
    own = os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "")
    if not session or not isinstance(event, dict):
        return
    if own and event.get("conversationId") and event["conversationId"].lower() != own.lower():
        return  # another conversation's turn (a subagent, a nested agy): not this session's
    name = event.get("hookEventName")
    if name == "PreInvocation" and event.get("invocationNum", 0) == 0:  # once a turn, not before every model call
        prompt = str(event.get("lastUserInput") or "").strip()
        if prompt and chat_mirror.enabled(wolts_dir) and typed_now(event, wolts_dir, session):
            chat_mirror.report(wolts_dir, session, "UserPromptSubmit", prompt)
    elif name == "PreToolUse":
        call = event.get("toolCall") if isinstance(event.get("toolCall"), dict) else {}
        chat_mirror.notice(wolts_dir, session, str(call.get("name") or "a tool"), {}, DIALOG)
    elif name == "PostToolUse":
        if chat_mirror.permissions(wolts_dir):  # the tool ran: the connector stops looking for its dialog
            chat_mirror.settled(wolts_dir, session, "", {})
    elif name == "Stop" and not event.get("continuationActive"):
        chat_mirror.report(wolts_dir, session, "Stop", last_words(str(event.get("transcriptPath") or "")))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    print("{}")
