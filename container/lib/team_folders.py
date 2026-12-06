"""Each team's folder: wolts/teams/<slug>/, where the team's own work lives.

lodge.db keeps who is on a team (name, lead, members, room). The folder keeps
what the team makes: its brief, shared memory, pages and files. team.json links
the two by the team's id, which never changes and is never reused.

The slug is set once, from the name the team had when it was made, and never
follows a rename: like a wolt's folder name, it is an address, not a label. So
a rename moves nothing and nothing can be orphaned. The lodge creates folders,
archives them when their team goes (to teams/.archive/, never deleted), and
reconciles both ways at startup; wolts never move them by hand.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import unicodedata
from contextlib import closing
from pathlib import Path

import lodge_db

DIRNAME = "teams"
ARCHIVE = ".archive"
MANIFEST = "team.json"
SLUG_CHARS = 40
_SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")

_BRIEF = """# {name}

The team's brief: what the team is for, how it works, who does what.
The lead keeps it current. Members read it before team work.

The team's name, lead and members live in the lodge (`woltspace inbox teams`).
This folder keeps what the team makes:

- `memory/context.md`: what is active now (rewrite it, keep it short)
- `site/`: the team's pages
- `files/`: shared inputs and outputs
"""


def teams_dir(root) -> Path:
    return Path(root) / DIRNAME


def slugify(name: str, team_id: int) -> str:
    """A folder name from a team name: lowercase ASCII words joined by '-',
    at most SLUG_CHARS; 'team-<id>' when nothing is left."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    slug = "-".join(re.findall(r"[a-z0-9]+", text))[:SLUG_CHARS].strip("-")
    return slug or f"team-{team_id}"


def _usable(root) -> bool:
    """wolts/teams is ours unless it is a symlink, a file, or a wolt that took the name first."""
    path = teams_dir(root)
    if path.is_symlink() or path.exists() and not path.is_dir():
        return False
    return not (path / "wolt" / "wolt.json").exists()


def _manifest(folder: Path) -> dict | None:
    try:
        data = json.loads((folder / MANIFEST).read_text())
    except (OSError, ValueError):
        return None
    team_id = data.get("team_id") if isinstance(data, dict) else None
    if type(team_id) is not int or data.get("slug") != folder.name:
        return None
    return data


def index(root) -> dict[int, str]:
    """team id -> slug, for every live folder with a valid team.json."""
    path = teams_dir(root)
    if not _usable(root) or not path.is_dir():
        return {}
    found: dict[int, str] = {}
    for folder in sorted(path.iterdir()):
        if folder.name.startswith(".") or folder.is_symlink() or not folder.is_dir():
            continue
        data = _manifest(folder)
        if data and data["team_id"] not in found:
            found[data["team_id"]] = folder.name
    return found


def slug_of(root, team_id: int) -> str | None:
    return index(root).get(team_id)


def ensure(root, team_id: int, name: str) -> str | None:
    """The team's folder, made if it has none: its slug, or None when wolts/teams
    is not ours to use. Safe to call again and from two processes at once."""
    if not _usable(root):
        return None
    known = slug_of(root, team_id)
    if known:
        return known
    path = teams_dir(root)
    path.mkdir(parents=True, exist_ok=True)
    base = slugify(name, team_id)
    for n in range(1, 1000):
        slug = base if n == 1 else f"{base[:SLUG_CHARS - len(str(n)) - 1]}-{n}"
        folder = path / slug
        try:
            folder.mkdir()  # atomic: whoever makes it owns the slug
        except FileExistsError:
            continue
        for sub in ("memory", "site", "files"):
            (folder / sub).mkdir()
        (folder / "TEAM.md").write_text(_BRIEF.format(name=name))
        (folder / "memory" / "context.md").write_text("")
        # team.json last: a folder without it is never taken for a team's.
        tmp = folder / f".{MANIFEST}.tmp"
        tmp.write_text(json.dumps({"team_id": team_id, "slug": slug, "created_at": int(time.time())}, indent=2) + "\n")
        os.replace(tmp, folder / MANIFEST)
        return slug
    raise OSError(f"no free folder name for team {team_id}")


def archive(root, team_id: int) -> Path | None:
    """Move the team's folder to teams/.archive/<slug>-<id>; never deletes."""
    slug = slug_of(root, team_id)
    if not slug:
        return None
    target_dir = teams_dir(root) / ARCHIVE
    if target_dir.is_symlink():
        return None
    target_dir.mkdir(exist_ok=True)
    target = target_dir / f"{slug}-{team_id}"
    n = 1
    while target.exists():
        n += 1
        target = target_dir / f"{slug}-{team_id}-{n}"
    os.rename(teams_dir(root) / slug, target)
    return target


def _teams(root) -> dict[int, str] | None:
    """Every team in lodge.db (id -> name), or None when there is no roster to read."""
    if not lodge_db.path(root).exists():
        return None
    try:
        with closing(lodge_db.connect(root, readonly=True)) as conn:
            return dict(conn.execute("SELECT id, name FROM teams"))
    except sqlite3.OperationalError:  # no roster yet
        return None


def reconcile(root) -> dict:
    """At startup: a folder for every team, and the folder of a team that is gone
    archived. Folders without a valid team.json are left alone."""
    done = {"created": [], "archived": []}
    teams = _teams(root)
    if teams is None or not _usable(root):
        return done
    have = index(root)
    for team_id, name in sorted(teams.items()):
        if team_id not in have:
            done["created"].append(ensure(root, team_id, name))
    for team_id in sorted(set(have) - set(teams)):
        if archive(root, team_id):
            done["archived"].append(have[team_id])
    return done
