"""Guests of private apps: `.space/platform/app-sharing.json` (0600), {"apps": {app: [email | @domain]}}.

A guest still needs a verified Access token for `apps_aud`. A restored copy shares nothing until
the owner deletes `.space/platform/restored.json`; the list itself is kept and backed up.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from settings_files import edit_json

_EMAIL_RE = re.compile(r"[^@\s]+@[a-z0-9.-]+\.[a-z]{2,}")
_DOMAIN_RE = re.compile(r"@[a-z0-9.-]+\.[a-z]{2,}")


def path(wolts_dir: Path) -> Path:
    return Path(wolts_dir) / ".space" / "platform" / "app-sharing.json"


def normalize(entry: str) -> str:
    entry = str(entry).strip().casefold()
    if not (_EMAIL_RE.fullmatch(entry) or _DOMAIN_RE.fullmatch(entry)):
        raise ValueError(f"not an email or @domain: {entry[:80]!r}")
    return entry


def _restored(wolts_dir: Path) -> bool:
    return (Path(wolts_dir) / ".space" / "platform" / "restored.json").is_file()


def shares(wolts_dir: Path, app: str) -> list[str]:
    """The app's guest list; empty on a restored copy or when the file cannot be read."""
    if _restored(wolts_dir):
        return []
    try:
        entries = json.loads(path(wolts_dir).read_text(encoding="utf-8"))["apps"][app]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    return [entry for entry in entries if isinstance(entry, str)] if isinstance(entries, list) else []


def set_shares(wolts_dir: Path, app: str, entries: list[str]) -> list[str]:
    if _restored(wolts_dir):  # the kept list is invisible here: an edit would overwrite it
        raise ValueError("this is a restored copy: delete .space/platform/restored.json first")
    clean = sorted({normalize(entry) for entry in entries})
    target = path(wolts_dir)
    try:  # the rewrite copies this mode, so the list is never readable by others, not even briefly
        os.chmod(target, 0o600)
    except FileNotFoundError:
        pass  # a new file starts 0600 (mkstemp)
    with edit_json(target) as data:
        apps = data.setdefault("apps", {})
        if not isinstance(apps, dict):
            raise ValueError("app-sharing.json has an unexpected 'apps' entry")
        if clean:
            apps[app] = clean
        else:
            apps.pop(app, None)
    return clean


def is_shared(email: str, entries: list[str]) -> bool:
    """Exact email, or exactly its @domain (never a suffix match)."""
    email = email.casefold()
    return "@" in email and (email in entries or "@" + email.rpartition("@")[2] in entries)
