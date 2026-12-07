"""Owner-only Lodge Teams settings over the real roster, behind the shared owner verifier."""

import json
import types

import inbox
import pytest
import team_roster
import wolt_archive
from inbox_support import rows, wolt  # ty: ignore[import-not-found]
from starlette.testclient import TestClient

from server import app as lodge
from server import teams_owner

ROUTE = "/api/teams/settings"
TABLES = "SELECT 'team', id, name, lead_mailbox FROM teams UNION ALL SELECT 'member', team_id, mailbox_id, NULL" \
         " FROM team_members ORDER BY 1, 2, 3"
MIRRORS = [{"provider": "telegram", "linked": False}, {"provider": "slack", "linked": False}]


@pytest.fixture
def lodge_root(tmp_path, monkeypatch):
    (tmp_path / "woltspace.json").write_text(json.dumps({"teams": {"discovery": True}}))
    for name in ("lark", "finch", "tern", "wren"):
        wolt(tmp_path, name)
    store = inbox.Store(tmp_path, inbox.LIMITS)
    with inbox.lodge_db.write(tmp_path) as conn:
        ids = {name: inbox.open_mailbox(conn, tmp_path, name) for name in ("lark", "finch", "tern", "wren")}
    monkeypatch.setattr(lodge, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(lodge.tunnel_mgr, "get_tunnel_mode", lambda: "named")
    monkeypatch.setattr(lodge.tunnel_mgr, "get_tunnel_url", lambda: "")
    monkeypatch.setenv("WOLTSPACE_TEAMS_OWNER_HOST", "teams.owner.test")  # a lodge with an owner address
    return tmp_path, store, ids


@pytest.fixture
def owner(monkeypatch):
    """The shared verifier's seam: allowed(headers, tunnel_mode) -> bool."""
    verifier = types.SimpleNamespace(answer=True, calls=[])

    def allowed(headers, mode, **kwargs):
        verifier.calls.append((headers.get("cf-access-jwt-assertion"), mode))
        return verifier.answer
    monkeypatch.setattr(teams_owner, "allowed", allowed)
    return verifier


def client():
    return TestClient(lodge.app, base_url="http://localhost:7777")


def test_unverified_callers_get_no_store_403_and_change_nothing(lodge_root, monkeypatch):
    root, _, ids = lodge_root
    team = team_roster.Store(root).create("Survey", lead="lark", members=["finch"])
    before = rows(root, TABLES)
    body = {"team_id": team, "name": "Taken", "lead": ids["tern"], "members": [ids["tern"]]}
    monkeypatch.setattr(teams_owner, "allowed", lambda headers, mode, **kwargs: False)
    for response in (client().get(ROUTE), client().get(ROUTE, params={"team_id": team}),
                     client().post(ROUTE, json=body), client().post(ROUTE, json={"name": 1})):
        assert (response.status_code, response.json()) == (403, {"error": "forbidden"})
        assert response.headers["cache-control"] == "no-store"
    assert rows(root, TABLES) == before


def test_the_directory_gate_comes_before_the_verifier(lodge_root, owner, monkeypatch):
    root, _, _ = lodge_root
    monkeypatch.setattr(lodge.tunnel_mgr, "get_tunnel_mode", lambda: "quick")
    assert client().get(ROUTE).status_code == 404
    monkeypatch.setattr(lodge.tunnel_mgr, "get_tunnel_mode", lambda: "named")
    assert client().get(ROUTE, headers={lodge.TOKEN_HEADER: "dummy"}).status_code == 404
    (root / "woltspace.json").write_text(json.dumps({"teams": {"discovery": False}}))
    assert client().post(ROUTE, json={}).status_code == 404
    assert owner.calls == []
    (root / "woltspace.json").write_text(json.dumps({"teams": {"discovery": True}}))
    assert client().get(ROUTE, headers={"Cf-Access-Jwt-Assertion": "dummy.jwt"}).status_code == 200
    assert owner.calls == [("dummy.jwt", "named")]
    cross = client().post(ROUTE, json={}, headers={"Origin": "https://other.example"})
    assert cross.status_code == 403 and owner.calls == [("dummy.jwt", "named")]


def test_owner_creates_and_edits_a_team_and_readers_see_it(lodge_root, owner):
    root, store, ids = lodge_root
    with inbox.lodge_db.write(root) as conn:  # a stale mailbox of a wolt the lodge no longer has
        stale = conn.execute("INSERT INTO inbox_mailboxes(wolt, state, created_at) VALUES ('gone', 'open', 0)").lastrowid
    store.set_state("wren", "archived")  # its wolt.json stays: only the mailbox state refuses it
    options = [{"mailbox_id": ids[n], "wolt": n} for n in ("finch", "lark", "tern")]
    assert client().get(ROUTE).json() == {"team": None, "options": options, "mirrors": MIRRORS}

    created = client().post(ROUTE, json={"name": "Survey", "lead": ids["lark"], "members": [ids["finch"], ids["lark"]]})
    team = created.json()["team"]["team_id"]
    assert created.headers["cache-control"] == "no-store"
    assert created.json() == {"team": {"team_id": team, "name": "Survey", "slug": "survey", "lead": ids["lark"], "members": [
        {"mailbox_id": ids["lark"], "wolt": "lark", "role": "lead"},
        {"mailbox_id": ids["finch"], "wolt": "finch", "role": "member"},
    ]}, "options": options, "mirrors": MIRRORS}
    assert client().get(ROUTE, params={"team_id": team}).json() == created.json()

    edited = client().post(ROUTE, json={"team_id": team, "name": "Survey West", "lead": ids["tern"],
                                        "members": [ids["tern"], ids["finch"]]}).json()["team"]
    assert (edited["name"], edited["lead"], [m["wolt"] for m in edited["members"]]) == (
        "Survey West", ids["tern"], ["tern", "finch"])
    assert edited["slug"] == "survey"  # a rename keeps the folder
    assert [(t["name"], t["lead"]) for t in team_roster.directory(root)] == [("Survey West", "tern")]
    with inbox.lodge_db.connect(root) as conn:
        assert team_roster.active_role(conn, team, ids["lark"]) is None
        assert team_roster.active_role(conn, team, ids["tern"]) == "lead"
    before = rows(root, TABLES)
    for members, lead in (([stale], stale), ([ids["wren"]], ids["wren"]), ([ids["finch"]], ids["tern"]),
                          ([ids["finch"], 999], ids["finch"])):
        refused = client().post(ROUTE, json={"team_id": team, "name": "Other", "lead": lead, "members": members})
        assert refused.status_code == 409, members
    assert rows(root, TABLES) == before


def test_input_validation_names_and_missing_teams(lodge_root, owner):
    root, _, ids = lodge_root
    store = team_roster.Store(root)
    first = store.create("Survey", lead="lark")
    second = store.create("Dispatch", lead="finch")
    before = rows(root, TABLES)
    good = {"team_id": second, "name": "Dispatch", "lead": ids["finch"], "members": [ids["finch"]]}
    for change in ({"name": ""}, {"name": " Dispatch"}, {"name": "Two\nlines"}, {"name": "x" * 61},
                   {"lead": True}, {"lead": "1"}, {"members": []}, {"members": [ids["finch"]] * 2},
                   {"members": ids["finch"]}, {"team_id": 0}, {"owner": True}):
        assert client().post(ROUTE, json={**good, **change}).status_code == 422, change
    assert client().post(ROUTE, content=json.dumps(good)).status_code == 422
    assert client().post(ROUTE, json={k: v for k, v in good.items() if k != "lead"}).status_code == 422
    for query in ("x", "-1", "1.0", "٣", str(2**63)):
        assert client().get(ROUTE, params={"team_id": query}).status_code == 422, query
    assert client().get(ROUTE, params={"team_id": 999}).json() == {"error": "team_missing"}
    assert client().post(ROUTE, json={**good, "team_id": 999}).status_code == 404
    assert client().post(ROUTE, json={**good, "name": "Survey"}).json()["error"] == "refused"
    assert client().post(ROUTE, json={**good, "team_id": None}).status_code == 422
    assert rows(root, TABLES) == before
    assert client().post(ROUTE, json=good).status_code == 200  # its own name is not a clash
    assert first in {t["team_id"] for t in team_roster.directory(root)}


def test_legacy_roster_round_trips_and_keeps_rows_of_inactive_members(lodge_root, owner):
    root, _, ids = lodge_root
    team = team_roster.Store(root).create("Survey\n<West>", lead="wren", members=["lark", "finch"])
    wolt_archive.archive_wolt("wren", wolts_dir=root)  # the lead's mailbox is no longer open
    view = client().get(ROUTE, params={"team_id": team}).json()["team"]
    assert view == {"team_id": team, "name": "Survey <West>", "slug": "survey-west", "lead": None, "members": [
        {"mailbox_id": ids["finch"], "wolt": "finch", "role": "member"},
        {"mailbox_id": ids["lark"], "wolt": "lark", "role": "member"},
    ]}
    saved = client().post(ROUTE, json={"team_id": team, "name": view["name"], "lead": ids["lark"],
                                       "members": [m["mailbox_id"] for m in view["members"]]})
    assert saved.json()["team"]["lead"] == ids["lark"]
    assert rows(root, "SELECT name FROM teams") == [("Survey <West>",)]
    assert rows(root, "SELECT mailbox_id FROM team_members WHERE team_id = ? ORDER BY 1", team) == sorted(
        [(ids["lark"],), (ids["finch"],), (ids["wren"],)])


def test_without_an_owner_address_settings_follow_the_lodge_page(lodge_root, monkeypatch):
    root, _, ids = lodge_root
    monkeypatch.delenv("WOLTSPACE_TEAMS_OWNER_HOST")
    monkeypatch.setattr(teams_owner, "allowed", lambda headers, mode, **kwargs: pytest.fail("verifier consulted"))
    for mode in ("off", "named"):
        monkeypatch.setattr(lodge.tunnel_mgr, "get_tunnel_mode", lambda mode=mode: mode)
        assert client().get(ROUTE).status_code == 200
    created = client().post(ROUTE, json={"name": "Local", "lead": ids["lark"], "members": [ids["lark"]]})
    assert created.status_code == 200, created.json()
    refused = client().post(ROUTE, json={"name": "Elsewhere", "lead": ids["lark"], "members": [ids["lark"]]},
                            headers={"Origin": "https://elsewhere.test"})
    assert refused.status_code == 403  # the Lodge's own cross-origin guard still applies
