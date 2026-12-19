"""`woltspace.json` `access`: who may reach the lodge through its tunnel (verifier: server/access.py).

Unset keeps 0.6.x behaviour; a file or block that cannot be read refuses remote callers.
No jwt import, so `woltspace access` works with the lodge stopped.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from settings_files import SettingsCorruptError, edit_json

_AUD = r"[A-Za-z0-9_-]{8,256}"
_CHECKS = {  # field: (pattern, required)
    "team_domain": (r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.cloudflareaccess\.com", True),
    "lodge_aud": (_AUD, True),
    "owner_email": (r"[^@\s]+@[^@\s]+\.[^@\s]+", True),
    "apps_aud": (_AUD, False),
}


class AccessInvalid(ValueError):
    pass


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
            if value is None or (value or required) and not re.fullmatch(pattern, value):
                raise AccessInvalid(f"access {key} is missing or not valid")
            values[key] = value
        return cls(**values)

    def as_config(self) -> dict:
        return {key: value for key, value in asdict(self).items() if value}


def config_path(wolts_dir: Path) -> Path:
    return Path(wolts_dir) / "woltspace.json"


def load(path: Path) -> AccessSettings | None:
    """None when the file or the block is absent; AccessInvalid when either cannot be used."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise AccessInvalid(f"{Path(path).name} does not parse") from None
    if not isinstance(data, dict):
        raise AccessInvalid(f"{Path(path).name} is not a JSON object")
    return None if data.get("access") is None else AccessSettings.parse(data["access"])


_cache: dict[Path, tuple[tuple[int, int], AccessSettings | None]] = {}


def cached(path: Path) -> AccessSettings | None:
    """`load`, re-read only when the file's (mtime_ns, size) changes."""
    try:
        stat = Path(path).stat()
    except FileNotFoundError:
        _cache.pop(path, None)
        return None
    except OSError:
        raise AccessInvalid(f"{Path(path).name} cannot be read") from None
    kept = _cache.get(path)
    if kept and kept[0] == (stat.st_mtime_ns, stat.st_size):
        return kept[1]
    settings = load(path)
    _cache[path] = ((stat.st_mtime_ns, stat.st_size), settings)
    return settings


def save(path: Path, settings: AccessSettings | None) -> None:
    """Write (None removes) the block; other keys kept, a corrupt file never replaced."""
    try:
        with edit_json(path) as data:
            if settings is None:
                data.pop("access", None)
            else:
                data["access"] = settings.as_config()
    except SettingsCorruptError as exc:
        raise AccessInvalid(str(exc)) from None
