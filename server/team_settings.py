"""The owner's Lodge Teams settings: wire shapes over the shared roster seam."""

from contextlib import closing

import lodge_db
import team_mirrors
import team_roster


def _id(value) -> int:
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError("invalid id")
    return value


def _view(root, team_id) -> dict:
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        conn.execute("BEGIN")
        view = team_roster.settings(conn, root, team_id)
        return {**view, "mirrors": team_mirrors.linked_within(conn, team_id)}


def read(root, team_id: str | None) -> dict:
    """GET: team_id absent for the create options, else the decimal ID of a team."""
    if team_id is not None and not (team_id.isascii() and team_id.isdecimal()):
        raise ValueError("invalid id")
    return _view(root, None if team_id is None else _id(int(team_id)))


def save(root, payload) -> dict:
    """POST {team_id?, name, lead, members}: the saved state, as read() returns it."""
    if not isinstance(payload, dict) or not {"name", "lead", "members"} <= payload.keys() <= {
            "team_id", "name", "lead", "members"}:
        raise ValueError("invalid settings")
    team_id = _id(payload["team_id"]) if "team_id" in payload else None
    name, lead, members = payload["name"], _id(payload["lead"]), payload["members"]
    if (not isinstance(name, str) or not 0 < len(name) <= team_roster.NAME_CHARS
            or team_roster._plain(name) != name or not isinstance(members, list)
            or not members or len({_id(m) for m in members}) != len(members)):
        raise ValueError("invalid settings")
    return _view(root, team_roster.Store(root).save(team_id, name, lead, members))
