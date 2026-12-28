"""Guests of private apps: `.space/platform/app-sharing.json` (0600), {"apps": {app: [email | @domain]}}.

A guest still needs a verified Access token for `apps_aud`. A restored copy shares nothing until
the owner deletes `.space/platform/restored.json`; the list itself is kept and backed up.

Cloudflare has to let a guest in too. `change` keeps both in step: the lodge's list decides who opens
which app, and one policy there names every guest of every app.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import access_settings
from cloudflare_access import CloudflareAccess, CloudflareError, NotReady, not_let_in, opens_to_everyone
from settings_files import edit_json, settings_lock

_EMAIL_RE = re.compile(r"[^@\s]+@[a-z0-9.-]+\.[a-z]{2,}")
_DOMAIN_RE = re.compile(r"@[a-z0-9.-]+\.[a-z]{2,}")


def path(wolts_dir: Path) -> Path:
    return Path(wolts_dir) / ".space" / "platform" / "app-sharing.json"


def normalize(entry: str) -> str:
    entry = str(entry).strip().casefold()
    if not (_EMAIL_RE.fullmatch(entry) or _DOMAIN_RE.fullmatch(entry)):
        raise ValueError("Enter a valid email (sam@example.com) or @domain (@example.org).")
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


def _refuse_restored(wolts_dir: Path) -> None:
    if _restored(wolts_dir):  # the kept list is invisible here: an edit would overwrite it
        raise ValueError("this is a restored copy: delete .space/platform/restored.json first")


def every_list(wolts_dir: Path) -> dict[str, set[str]]:
    """The guests of each app that has any. Raises when that cannot be known: `shares` answers "nobody"
    there, and Cloudflare would be told to drop everyone."""
    _refuse_restored(wolts_dir)
    try:
        lists = json.loads(path(wolts_dir).read_text(encoding="utf-8")).get("apps", {}).items()
        return {app: {normalize(entry) for entry in list.copy(entries)}  # a TypeError if not a list
                for app, entries in lists if entries != []}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, AttributeError, TypeError):
        raise ValueError("app-sharing.json cannot be read, so the guests of the other apps are not known") from None


def every_guest(wolts_dir: Path) -> set[str]:
    """The guests of all apps together."""
    return set().union(*every_list(wolts_dir).values())


def sync(wolts_dir: Path, more: set[str] = frozenset(), *, check_login: bool = False) -> bool | None:
    """Tell Cloudflare every guest there is, plus `more`. Raises before any write without an access
    setting in force that covers the apps: a guest let in there could otherwise reach the Lodge itself.
    `check_login` and the answer are those of `CloudflareAccess.sync_guests`."""
    guests = every_guest(wolts_dir) | more
    try:
        setting = access_settings.load(access_settings.config_path(wolts_dir))
    except access_settings.AccessInvalid:
        setting = None
    if setting is None or not setting.apps_aud:
        raise NotReady("Finish Cloudflare sign-in setup first (ask a wolt to run: woltspace access setup)"
                       + (" before inviting people." if more else "."))
    return CloudflareAccess(wolts_dir).sync_guests(setting.apps_aud, sorted(guests), check_login=check_login)


def change(wolts_dir: Path, app: str, *, add: set[str], remove: set[str],
           lodge_only: bool) -> tuple[list[str], str, str]:
    """Let guests in or take them off, here and at Cloudflare. Answers the app's list, a warning, and whether
    Cloudflare's login methods let guests in: "ok", "skipped" (they cannot be read) or "" (not asked).

    Adding: Cloudflare first, so a failure there writes nothing here. Taking off: the lodge first and
    for good, so the guest is out even when Cloudflare fails, which is then the warning."""
    with settings_lock(path(wolts_dir)):  # one change at a time: each tells Cloudflare the whole list
        add = {normalize(entry) for entry in add}
        if add:
            every_guest(wolts_dir)
        listed, warning, login_check = set(shares(wolts_dir, app)), "", ""
        off = listed & {entry.strip().casefold() for entry in remove}
        if remove or not add:
            listed = set(set_shares(wolts_dir, app, sorted(listed - off)))
        if add:
            try:
                if not lodge_only:
                    login_check = "ok" if sync(wolts_dir, add, check_login=True) else "skipped"
            except CloudflareError as exc:
                said = f"{', '.join(sorted(off))} taken off, but nobody was added" if off else "Nothing was shared"
                raise type(exc)(f"{said}: {exc}") from None
            listed = set(set_shares(wolts_dir, app, sorted(listed | add)))
        elif remove and not lodge_only:
            try:
                sync(wolts_dir)
            except (CloudflareError, ValueError) as exc:
                warning = f"Closed in the lodge, but the entry is left at Cloudflare: {exc}"
        return sorted(listed), warning, login_check


def at_cloudflare(wolts_dir: Path, app: str) -> dict:
    """What a visitor of the app's own address meets at Cloudflare. `login`: the address its login covers, "" for
    none; `open`: it lets everyone past; `checked`: it is the one this lodge checks; `missing`: guests it stops."""
    found = {"login": "", "open": False, "checked": False, "missing": [], "error": ""}
    try:
        cloudflare = CloudflareAccess(wolts_dir)
        for host in (f"{app}.{cloudflare.domain}", f"*.{cloudflare.domain}"):  # the exact address wins there
            if login := cloudflare.app_for(host):
                policies = cloudflare.policies(login)
                setting = access_settings.load(access_settings.config_path(wolts_dir))
                return found | {"login": host, "open": opens_to_everyone(policies),
                                "checked": bool(setting and setting.apps_aud and setting.apps_aud == login.get("aud")),
                                "missing": not_let_in(policies, shares(wolts_dir, app))}
    except (CloudflareError, access_settings.AccessInvalid) as exc:
        found["error"] = str(exc)
    return found


def set_shares(wolts_dir: Path, app: str, entries: list[str]) -> list[str]:
    _refuse_restored(wolts_dir)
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
