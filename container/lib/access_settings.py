"""Who may reach the lodge through its tunnel: `woltspace.json` `access`.

    "access": {"team_domain": "<team>.cloudflareaccess.com",
               "lodge_aud": "<AUD of the lodge's Access application>",
               "owner_email": "<the owner's login email>",
               "apps_aud": "<optional: AUD of the Access application on *.<domain>>"}

With the block set, a request that does not come by a loopback name must carry a
Cloudflare Access token for `lodge_aud` signed for `owner_email`; the verifier is
`server/access.py`. Without it, the lodge keeps 0.6.x behaviour. A file or block
that cannot be read refuses remote callers instead: a lock must not open itself.

Kept apart from the verifier (no jwt import) so `woltspace access` works with the
lodge stopped.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from settings_files import SettingsCorruptError, edit_json

_TEAM_DOMAIN_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.cloudflareaccess\.com")
_AUD_RE = re.compile(r"[A-Za-z0-9_-]{8,256}")
_EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_FIELDS = ("team_domain", "lodge_aud", "owner_email", "apps_aud")


class AccessInvalid(ValueError):
    """`woltspace.json` or its `access` block cannot be used as written."""


@dataclass(frozen=True)
class AccessSettings:
    team_domain: str
    lodge_aud: str
    owner_email: str
    apps_aud: str = ""

    @classmethod
    def parse(cls, section: object) -> "AccessSettings":
        if not isinstance(section, dict):
            raise AccessInvalid("access must be an object")
        unknown = set(section) - set(_FIELDS)
        if unknown:
            raise AccessInvalid(f"unknown access keys: {', '.join(sorted(unknown))}")
        values = {key: section.get(key, "") for key in _FIELDS}
        if not all(isinstance(value, str) for value in values.values()):
            raise AccessInvalid("access values must be strings")
        values = {key: value.strip() for key, value in values.items()}
        values["team_domain"] = values["team_domain"].lower()
        if not _TEAM_DOMAIN_RE.fullmatch(values["team_domain"]):
            raise AccessInvalid("team_domain must be <team>.cloudflareaccess.com")
        if not _AUD_RE.fullmatch(values["lodge_aud"]):
            raise AccessInvalid("lodge_aud must be the Access application's AUD tag")
        if values["apps_aud"] and not _AUD_RE.fullmatch(values["apps_aud"]):
            raise AccessInvalid("apps_aud must be an Access application's AUD tag, or empty")
        if not _EMAIL_RE.fullmatch(values["owner_email"]):
            raise AccessInvalid("owner_email must be an email address")
        return cls(**values)

    def as_config(self) -> dict:
        return {key: value for key, value in asdict(self).items() if value}


def config_path(wolts_dir: Path) -> Path:
    return Path(wolts_dir) / "woltspace.json"


def load(path: Path) -> AccessSettings | None:
    """The `access` block; None when the file or the block is absent. Raises AccessInvalid."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise AccessInvalid(f"{Path(path).name} does not parse") from None
    if not isinstance(data, dict):
        raise AccessInvalid(f"{Path(path).name} is not a JSON object")
    section = data.get("access")
    return None if section is None else AccessSettings.parse(section)


_cache: dict[Path, tuple[tuple[int, int], AccessSettings | None]] = {}


def cached(path: Path) -> AccessSettings | None:
    """`load`, re-read only when the file's (mtime_ns, size) changes."""
    try:
        stat = Path(path).stat()
    except FileNotFoundError:
        return None
    except OSError:
        raise AccessInvalid(f"{Path(path).name} cannot be read") from None
    signature = (stat.st_mtime_ns, stat.st_size)
    kept = _cache.get(path)
    if kept and kept[0] == signature:
        return kept[1]
    settings = load(path)
    _cache[path] = (signature, settings)
    return settings


def save(path: Path, settings: AccessSettings | None) -> None:
    """Write (or with None, remove) `access`; other keys are kept, a corrupt file is never replaced."""
    try:
        with edit_json(path) as data:
            if settings is None:
                data.pop("access", None)
            else:
                data["access"] = settings.as_config()
    except SettingsCorruptError as exc:
        raise AccessInvalid(str(exc)) from None
