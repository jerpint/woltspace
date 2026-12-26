"""Keeping a Lodge chat and its terminal in sync: the switch, and the Claude Code hooks that report the terminal.

Off unless woltspace.json turns it on. With `"chat_mirror": {"enabled": true}` a Claude Code session is launched with
hooks that report prompts, replies, questions and permission requests to the Lodge page's connector, over its
owner-only socket. With `"chat_mirror": {"permissions": true}` alone, only its permission requests show in the chat.
Stdlib only.
"""

from __future__ import annotations

import json
import os
import shlex
import sys
from pathlib import Path

HOOK = Path(__file__).resolve().parent / "native" / "chat_mirror_hook.py"
EVENTS = ("UserPromptSubmit", "PreToolUse", "PermissionRequest", "PostToolUse", "Stop")
PERMISSION_EVENTS = ("UserPromptSubmit", "PermissionRequest", "PostToolUse", "Stop")  # the rest say a request is over
TOOL_EVENTS = {"PreToolUse": "AskUserQuestion"}  # matcher: only the questions; other tools are not reported


def enabled(wolts_dir: str | Path) -> bool:
    """The whole mirror: woltspace.json `chat_mirror.enabled`, off when unreadable."""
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


def settings_with_hooks(wolts_dir: str | Path, settings: dict) -> dict:
    """`settings` with the mirror's hooks added after whatever hooks it already has."""
    socket_path = Path(wolts_dir) / ".space" / "run" / "connectors" / "phone.page.sock"
    command = shlex.join([sys.executable, str(HOOK), str(socket_path)])
    hooks = dict(settings.get("hooks") or {})
    only_permissions = permissions(wolts_dir) and not enabled(wolts_dir)
    for event in PERMISSION_EVENTS if only_permissions else EVENTS:
        seconds = 86400 if event == "PermissionRequest" else 10  # a permission waits up to a day for the owner's tap
        entry = {"hooks": [{"type": "command", "timeout": seconds, "command": command}]}
        if event in TOOL_EVENTS:
            entry["matcher"] = TOOL_EVENTS[event]
        if entry not in hooks.get(event, []):  # a command built twice for one attempt adds them once
            hooks[event] = [*hooks.get(event, []), entry]
    return {**settings, "hooks": hooks}


def settings_file(wolts_dir: str | Path, native_settings: Path | None = None) -> Path:
    """The `--settings` file a launch should carry: the attempt's own, with the hooks added, or a shared one."""
    path = native_settings or Path(wolts_dir) / ".space" / "run" / "chat-mirror" / "settings.json"
    base = json.loads(native_settings.read_text()) if native_settings else {}
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}")
    temporary.write_text(json.dumps(settings_with_hooks(wolts_dir, base)))
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)
    return path
