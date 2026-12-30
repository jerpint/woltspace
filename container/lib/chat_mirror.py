"""Keeping a Lodge chat and its terminal in step: the switch, the hooks, and what the lodge typed itself.

Off unless woltspace.json turns it on. With `"chat_mirror": {"enabled": true}` a Claude Code session is launched with
hooks that report its prompts, replies and permission requests to the Lodge page's connector, over that connector's
owner-only socket. With `"chat_mirror": {"permissions": true}` alone, only its permission requests show in the chat.
Every line the lodge types into a session is noted here first, so the connector can tell it from the owner's own.
An engine without such hooks reports its turns through report(), and asks for a permission through ask(), from
whatever watches it.
Stdlib only.
"""

from __future__ import annotations

import fcntl
import hashlib
import http.client
import json
import os
import shlex
import socket
import sys
import time
import re
import unicodedata
from contextlib import contextmanager
from pathlib import Path

HOOK = Path(__file__).resolve().parent / "native" / "chat_mirror_hook.py"
# The prompt and the turn's end are both mirrored, and both say that an open permission request is over.
HOOKS = ("UserPromptSubmit", "PermissionRequest", "PostToolUse", "Stop")  # Claude Code's own hook events
# What the connector takes: those, and a notice of ours that a dialog waits in a terminal (no hook of Claude's:
# written into its settings, it stops the session at a settings error).
EVENTS = (*HOOKS, "PermissionNotice")
KEPT = 86400  # seconds a typed line is remembered: it may sit queued behind a permission held for a day
MOST = 500  # typed lines kept for a session, the newest
JOINED = 20  # characters a typed line needs to be looked for inside a prompt: a short "yes" is in many of the owner's
UNSAFE = re.compile(r"[^A-Za-z0-9_.-]")


def enabled(wolts_dir: str | Path) -> bool:
    """woltspace.json `chat_mirror.enabled`, off when unreadable."""
    try:
        config = json.loads((Path(wolts_dir) / "woltspace.json").read_text())
        return config.get("chat_mirror", {}).get("enabled") is True
    except (OSError, ValueError, AttributeError, RecursionError):
        return False


def permissions(wolts_dir: str | Path) -> bool:
    """Permission requests only: woltspace.json `chat_mirror.permissions`, off when unreadable."""
    try:
        config = json.loads((Path(wolts_dir) / "woltspace.json").read_text())
        return config.get("chat_mirror", {}).get("permissions") is True
    except (OSError, ValueError, AttributeError, RecursionError):
        return False


def active(wolts_dir: str | Path) -> bool:
    return enabled(wolts_dir) or permissions(wolts_dir)


def _folder(wolts_dir: str | Path) -> Path:
    path = Path(wolts_dir) / ".space" / "run" / "chat-mirror"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def _squash(text: str) -> str:
    """Words with single spaces, without the characters a terminal may drop on the way (controls, zero-width ones)."""
    return " ".join("".join(x for x in text if x.isspace() or unicodedata.category(x) not in ("Cc", "Cf")).split())


def _mark(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


@contextmanager
def _lines(wolts_dir: str | Path, session: str):
    """The session's typed lines, each [time, length, hash, hash of its first characters] and never the words, under
    a lock."""
    path = _folder(wolts_dir) / f"typed-{UNSAFE.sub('-', session)}.json"
    with open(os.open(path, os.O_RDWR | os.O_CREAT, 0o600), "r+") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        try:
            lines = [x for x in json.loads(file.read() or "[]") if x[0] > time.time() - KEPT]
        except (ValueError, TypeError, IndexError):
            lines = []
        yield lines
        file.seek(0)
        file.truncate()
        file.write(json.dumps(lines[-MOST:]))


def typed(wolts_dir: str | Path, session: str, text: str) -> None:
    """The lodge is about to type `text` into `session`. Never raises: delivery comes first."""
    text = _squash(text)
    if not text or not enabled(wolts_dir):
        return
    try:
        with _lines(wolts_dir, session) as lines:
            lines.append([time.time(), len(text), _mark(text), _mark(text[:JOINED])])
    except OSError:
        pass


def lodge_typed(wolts_dir: str | Path, session: str, prompt: str) -> bool:
    """True when the prompt is lines the lodge typed (one, or several the engine took together), or has a long one
    in it, joined to a half-typed draft or an engine's note. Those lines are then forgotten. A short line counts
    only as the whole prompt, so no words of the owner's are lost to it."""
    rest = _squash(prompt)
    if not rest:
        return False
    with _lines(wolts_dir, session) as lines:
        left = list(lines)
        while rest:
            found = next((x for x in left if (len(rest) == x[1] or rest[x[1]:x[1] + 1] == " ")
                          and _mark(rest[:x[1]]) == x[2]), None)
            if not found:
                break
            left.remove(found)
            rest = rest[found[1] + 1:]
        if rest:
            left = _without_joined(lines, _squash(prompt))
        ours = len(left) < len(lines)
        lines[:] = left
    return ours


def _without_joined(lines: list, prompt: str) -> list:
    """`lines` without the long ones that stand in the prompt and end where a word ends. They may start anywhere:
    a paste follows a draft without a space. Only where a line's first characters match is the whole of it
    compared: a prompt can be a long paste."""
    left, starts, at = list(lines), {x[3] for x in lines if len(x) > 3}, 0
    while at + JOINED <= len(prompt):
        found = None
        if (start := _mark(prompt[at:at + JOINED])) in starts:
            found = next((x for x in left if x[3:] == [start] and prompt[at + x[1]:at + x[1] + 1] in ("", " ")
                          and _mark(prompt[at:at + x[1]]) == x[2]), None)
        if found:
            left.remove(found)
        at += found[1] if found else 1
    return left


def _socket(wolts_dir: str | Path) -> Path:
    return Path(wolts_dir) / ".space" / "run" / "connectors" / "phone.page.sock"


class _Local(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float):
        super().__init__("lodge", timeout=timeout)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def _post(wolts_dir: str | Path, body: dict, timeout: float) -> dict | None:
    """One event to the Lodge page's connector; its answer, or None when it took nothing. Never raises."""
    try:
        connection = _Local(str(_socket(wolts_dir)), timeout)
        try:
            connection.request("POST", "/hook/mirror", json.dumps(body), {"Content-Type": "application/json"})
            answer = connection.getresponse()
            return json.loads(answer.read() or b"{}") if answer.status < 300 else None
        finally:
            connection.close()
    except Exception:
        return None


def report(wolts_dir: str | Path, session: str, event: str, text: str, timeout: float = 2) -> bool:
    """Hand one event of `session` to the Lodge page's connector, in the shape chat_mirror_hook.py sends:
    "UserPromptSubmit" with the prompt, or "Stop" with the turn's last words. For an engine that has no hooks
    of Claude's kind. True when the connector took it. Never raises, and a lodge that is down is ignored."""
    field = {"UserPromptSubmit": "prompt", "Stop": "last_assistant_message"}.get(event)
    if not field or not session or not enabled(wolts_dir):
        return False
    return _post(wolts_dir, {"session": session, "hook_event_name": event, field: text}, timeout) is not None


def ask(wolts_dir: str | Path, session: str, tool: str, tool_input: dict, timeout: float = 86395,
        request: str = "", whole: bool = True) -> str | None:
    """Show one permission request of `session` in its chat and wait for the owner's tap: "allow", "deny", or
    None when nobody tapped (no chat, the switch off, settled() called, or the lodge down). For an engine whose
    own messages say when its terminal answered: `engine_settles` tells the connector not to read the screen.

    `request` is the engine's own id for it, so settled() lets go of this request and no other. `whole` False
    says the chat cannot show everything the request covers: it is then shown without buttons, for the terminal,
    and waited for all the same, so that the chat holds its messages back until it is over and no longer."""
    if not session or not active(wolts_dir):
        return None
    answer = _post(wolts_dir, {"session": session, "hook_event_name": "PermissionRequest", "tool_name": tool,
                               "tool_input": tool_input, "engine_settles": True, "request_id": str(request),
                               "terminal_only": not whole}, timeout) or {}
    return answer.get("decision") if answer.get("decision") in ("allow", "deny") else None


def settled(wolts_dir: str | Path, session: str, tool: str, tool_input: dict, request: str = "") -> None:
    """The request ask() is waiting on was answered somewhere else: let it go, and take its buttons out of play.
    With the engine's id for it, only that one, also when this arrives before the chat has shown it."""
    if session and active(wolts_dir):
        _post(wolts_dir, {"session": session, "hook_event_name": "PostToolUse", "tool_name": tool,
                          "tool_input": tool_input, "request_id": str(request)}, 2)


def notice(wolts_dir: str | Path, session: str, tool: str, tool_input: dict, waits: str) -> None:
    """A tool is about to run in an engine whose own terminal dialog cannot be answered from outside. The
    connector looks at the session's screen for a moment and, when it shows a line with `waits`, says in the
    chat that the terminal waits for an answer. Returns at once: the engine's loop is not held."""
    if session and permissions(wolts_dir):
        _post(wolts_dir, {"session": session, "hook_event_name": "PermissionNotice", "tool_name": tool,
                          "tool_input": tool_input, "waits": waits}, 3)


def settings_with_hooks(wolts_dir: str | Path, settings: dict) -> dict:
    """`settings` with the mirror's hooks added after whatever hooks it already has."""
    command = shlex.join([sys.executable, str(HOOK), str(_socket(wolts_dir))])
    hooks = dict(settings.get("hooks") or {})
    for event in HOOKS:
        seconds = 86400 if event == "PermissionRequest" else 10  # a permission waits up to a day for the owner's tap
        entry = {"hooks": [{"type": "command", "timeout": seconds, "command": command}]}
        if entry not in hooks.get(event, []):  # a command built twice for one attempt adds them once
            hooks[event] = [*hooks.get(event, []), entry]
    return {**settings, "hooks": hooks}


def settings_file(wolts_dir: str | Path, native_settings: Path | None = None) -> Path:
    """The `--settings` file a launch should carry: the attempt's own, with the hooks added, or a shared one."""
    path = native_settings or _folder(wolts_dir) / "settings.json"
    base = json.loads(native_settings.read_text()) if native_settings else {}
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}")
    temporary.write_text(json.dumps(settings_with_hooks(wolts_dir, base)))
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)
    return path
