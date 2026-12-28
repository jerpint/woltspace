"""`woltspace.json` `access`: who may reach the lodge through its tunnel (verifier: server/access.py).

Unset keeps 0.6.x behaviour; a file or block that cannot be read refuses remote callers.
No jwt import, so `woltspace access` works with the lodge stopped.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from settings_files import SettingsCorruptError, edit_json

_AUD = r"[A-Za-z0-9_-]{8,256}"
TEAM_DOMAIN = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.cloudflareaccess\.com"
_CHECKS = {  # field: (pattern, required)
    "team_domain": (TEAM_DOMAIN, True),
    "lodge_aud": (_AUD, True),
    "owner_email": (r"[^@\s]+@[^@\s]+\.[^@\s]+", True),
    "apps_aud": (_AUD, False),
}


class AccessInvalid(ValueError):
    pass


def _fits(pattern: str, value: str) -> bool:
    return bool(re.fullmatch(pattern, value)) and value.isprintable()  # it is shown on a terminal


@dataclass(frozen=True)
class AccessSettings:
    team_domain: str
    lodge_aud: str
    owner_email: str
    apps_aud: str = ""

    @classmethod
    def parse(cls, section: object) -> "AccessSettings":
        if not isinstance(section, dict) or set(section) - set(_CHECKS):
            raise AccessInvalid(f"access takes only {', '.join(_CHECKS)}")
        values = {}
        for key, (pattern, required) in _CHECKS.items():
            value = section.get(key, "")
            value = value.strip() if isinstance(value, str) else None
            value = value.lower() if key == "team_domain" and value else value
            if value is None or (value or required) and not _fits(pattern, value):
                raise AccessInvalid(f"access {key} is missing or not valid")
            values[key] = value
        return cls(**values)

    def as_config(self) -> dict:
        return {key: value for key, value in asdict(self).items() if value}


def config_path(wolts_dir: Path) -> Path:
    return Path(wolts_dir) / "woltspace.json"


PENDING_TTL = 600  # seconds a new setting waits for a sign-in that proves it


@dataclass(frozen=True)
class PendingAccess:
    """`access_pending`: a setting on trial beside `access`, which stays in force until a sign-in
    that passes the new one replaces it. Expiry is read from the clock each time, never kept."""

    settings: AccessSettings
    expires_at: int
    last_seen_email: str = ""  # a real sign-in for this setting, by another email

    @property
    def seconds_left(self) -> int:
        left = self.expires_at - int(time.time())
        return left if 0 < left <= PENDING_TTL else 0


def _read(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise AccessInvalid(f"{Path(path).name} does not parse") from None
    if not isinstance(data, dict):
        raise AccessInvalid(f"{Path(path).name} is not a JSON object")
    return {key: data[key] for key in ("access", "access_pending") if data.get(key) is not None}


def _live(data: dict) -> AccessSettings | None:
    return AccessSettings.parse(data["access"]) if "access" in data else None


def _staged(data: dict) -> PendingAccess | None:
    try:
        block = dict(data["access_pending"])
        expires_at, seen = block.pop("expires_at"), block.pop("last_seen_email", "")
        if type(expires_at) is not int or seen and not _fits(_CHECKS["owner_email"][0], seen):
            return None
        return PendingAccess(AccessSettings.parse(block), expires_at, seen)
    except (KeyError, TypeError, ValueError):
        return None


def load(path: Path) -> AccessSettings | None:
    """None when the file or the block is absent; AccessInvalid when either cannot be used."""
    return _live(_read(path))


def staged(path: Path) -> PendingAccess | None:
    """The setting on trial, expired or not (for showing it); None when absent or not usable."""
    try:
        return _staged(_cached_blocks(path))
    except AccessInvalid:
        return None


def pending(path: Path) -> PendingAccess | None:
    """The setting on trial, while its trial runs."""
    found = staged(path)
    return found if found and found.seconds_left else None


_cache: dict[Path, tuple[tuple[int, int], dict]] = {}


def _cached_blocks(path: Path) -> dict:
    """Both blocks as written, re-read only when the file's (mtime_ns, size) changes."""
    try:
        stat = Path(path).stat()
    except FileNotFoundError:
        _cache.pop(path, None)
        return {}
    except OSError:
        raise AccessInvalid(f"{Path(path).name} cannot be read") from None
    kept = _cache.get(path)
    if kept and kept[0] == (stat.st_mtime_ns, stat.st_size):
        return kept[1]
    blocks = _read(path)
    _cache[path] = ((stat.st_mtime_ns, stat.st_size), blocks)
    return blocks


def cached(path: Path) -> AccessSettings | None:
    """`load`, from the cache."""
    return _live(_cached_blocks(path))


def status(path: Path) -> str:
    """ok (in force), pending or expired (nothing in force, a trial running or run out), unset, or
    invalid (it cannot be read, so every remote caller is refused)."""
    try:
        if cached(path):
            return "ok"
        otherwise = "unset"
    except AccessInvalid:
        otherwise = "invalid"
    trial = staged(path)
    return ("pending" if trial.seconds_left else "expired") if trial else otherwise


def save(path: Path, settings: AccessSettings | None) -> None:
    """Write (None removes) the block and end any trial; other keys kept, a corrupt file never replaced."""
    try:
        with edit_json(path) as data:
            data.pop("access_pending", None)
            if settings is None:
                data.pop("access", None)
            else:
                data["access"] = settings.as_config()
    except SettingsCorruptError as exc:
        raise AccessInvalid(str(exc)) from None


def stage(path: Path, settings: AccessSettings) -> None:
    """Start a trial of `settings`; `access` is not touched."""
    try:
        with edit_json(path) as data:
            data["access_pending"] = {**settings.as_config(), "expires_at": int(time.time()) + PENDING_TTL}
    except SettingsCorruptError as exc:
        raise AccessInvalid(str(exc)) from None


def signed_in(path: Path, tried: PendingAccess, email: str) -> bool:
    """A verified sign-in for the setting on trial. The owner's makes it `access` (True); another
    email is written down for `woltspace access show`. False too when the trial is over or replaced."""
    owner = email.casefold() == tried.settings.owner_email.casefold()
    if not owner and (email == tried.last_seen_email or not _fits(_CHECKS["owner_email"][0], email)):
        return False
    try:
        with edit_json(path, allow_missing=False) as data:
            now = _staged(data)
            if now is None or now.settings != tried.settings or not now.seconds_left:
                return False
            if owner:
                del data["access_pending"]
                data["access"] = tried.settings.as_config()
            else:
                data["access_pending"]["last_seen_email"] = email
            return owner
    except (OSError, SettingsCorruptError):
        return False
