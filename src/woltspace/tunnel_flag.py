"""WOLTSPACE_PUBLIC_TUNNEL: one decision, made once at launch.

The control plane's tunnel (server/tunnel.py) starts only when the variable is
exactly "true", case aside. The launcher resolves the value here and hands the
server an explicit "true" or "false", so the server's own fallback never runs
and every status line reports the decision the server makes.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

KEY = "WOLTSPACE_PUBLIC_TUNNEL"
#: Printed for a value that is not true, false or empty. Never echoes the value.
WARNING = f"warning: {KEY} is not true, false or empty; the tunnel stays off"


def parse(value: str) -> tuple[bool, bool]:
    """(enabled, recognised). "true" in any case is on; "false" and empty are off.

    Anything else is off too, and unrecognised so the caller can warn.
    """
    word = value.lower()
    return word == "true", word in ("true", "false", "")


def file_value(env_file: Path) -> str | None:
    """The key's value in a lodge .env; None when the file or the key is absent.

    A broken or unreadable .env must not break start: it counts as absent.
    """
    try:
        if not env_file.is_file():
            return None
        from dotenv import dotenv_values

        return dotenv_values(env_file).get(KEY)
    except (OSError, ImportError, UnicodeDecodeError):
        return None


def resolve(environ: Mapping[str, str], env_file: Path, default: bool) -> tuple[bool, bool]:
    """(enabled, recognised) in launch order.

    A key present in the process environment wins, even when empty; then the
    lodge's .env; only absence from both selects the runtime default (native
    off, container on).
    """
    value = environ[KEY] if KEY in environ else file_value(env_file)
    if value is None:
        return default, True
    return parse(value)


def explicit(enabled: bool) -> str:
    """The value handed to the server: never absent, never ambiguous."""
    return "true" if enabled else "false"
