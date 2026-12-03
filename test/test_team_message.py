"""Exercise the Lodge write boundary and its real SQLite inbox custody."""

import json
from unittest.mock import Mock

import inbox
import inbox_wake
import lodge_db
import pytest
import team_roster
from inbox_support import acked, reader, rows, usage, wolt  # ty: ignore[import-not-found]
from starlette.testclient import TestClient

from server import app as lodge
from woltspace import backup

ROUTE = "/api/teams/message"


def configure(root, *, enabled=True, discovery=True):
    (root / "woltspace.json").write_text(json.dumps({"inbox": {"enabled": enabled},
                                                    "teams": {"discovery": discovery}}))


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    configure(tmp_path)
    for name in ("lark", "finch", "tern", "wren"):
        wolt(tmp_path, name)
    monkeypatch.setattr(lodge, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(lodge.tunnel_mgr, "get_tunnel_mode", lambda: "off")
    monkeypatch.setattr(lodge.tunnel_mgr, "get_tunnel_url", lambda: "")
    wakes = Mock()
    monkeypatch.setattr(inbox_wake, "notify_admitted", wakes)
    store = inbox.Store(tmp_path, inbox.LIMITS)
    roster = team_roster.Store(tmp_path)
    team = roster.create("Survey", lead="lark", members=["finch", "tern"])
    post = TestClient(lodge.app, base_url="http://localhost:7777").post
    payload = {"team_id": team, "text": "Mark the trail", "submission_id": "a" * 32}
    return tmp_path, roster, store, post, payload, wakes


def test_send_only_to_active_members_and_replay_original_count(fixture):
    root, roster, store, post, payload, wakes = fixture
    team = payload["team_id"]
    tokens = {name: reader(store, "s-" + name, name) for name in ("lark", "finch", "tern", "wren")}
    roster.remove_member(team, roster.add_member(team, "tern"))
    roster.add_member(team, "wren")
    store.set_state("wren", "archived")

    def committed(wolts_dir, status):
        assert not lodge_db.in_write()
        assert rows(wolts_dir, "SELECT count(*) FROM inbox_messages") == [(2,)]
        assert status.priority == inbox.AGENT

    wakes.side_effect = committed
    response = post(ROUTE, json=payload)
    assert response.json() == {"queued": 2}
    assert response.headers["cache-control"] == "no-store"
    assert {call.args[1].to for call in wakes.call_args_list} == {"lark", "finch"}
    for name in ("lark", "finch"):
        message, _ = acked(store, tokens[name])
        assert (message.sender, message.priority, message.body) == (
            "terminal", inbox.AGENT, "[message from terminal]\nMark the trail",
        )
    assert store.fetch(tokens["tern"]) is None

    # One acknowledged receipt can expire before another. Roster churn must
    # still leave the original count and the original recipients intact.
    with lodge_db.write(root) as conn:
        conn.execute("UPDATE inbox_messages SET acked_at = 0 WHERE seq = 1")
    roster.delete(team)
    assert post(ROUTE, json=payload).json() == {"queued": 2}
    assert post(ROUTE, json={**payload, "text": "New text"}).status_code == 409
    assert wakes.call_count == 2
    assert rows(root, "SELECT count(*) FROM inbox_messages") == [(2,)]


def test_ordinary_terminal_keys_cannot_impersonate_team_receipts(fixture, monkeypatch):
    root, _, _, post, payload, _ = fixture
    monkeypatch.setattr(lodge, "OUTCOME_WAIT", 0)
    team, submission = payload["team_id"], payload["submission_id"]
    member = rows(root, "SELECT id FROM inbox_mailboxes WHERE wolt='lark'")[0][0]
    key = f"team:{team}:{submission}:3:{member}"
    single = post("/wolts/lark/message", json={"key": key, "text": payload["text"], "from_wolt": "terminal"})
    assert single.status_code == 200
    assert post(ROUTE, json=payload).json() == {"queued": 3}
    assert rows(root, "SELECT sender, sender_name FROM inbox_messages WHERE key=? ORDER BY seq", key) == [
        ("provider:terminal", "terminal"), (inbox.provider_key("terminal", "team"), "terminal"),
    ]


def test_late_quota_refusal_leaves_no_durable_part_or_wake(fixture, monkeypatch):
    root, _, _, post, payload, wakes = fixture
    monkeypatch.setattr(inbox, "LIMITS", inbox.Limits(**{**vars(inbox.LIMITS), "pending": 2}))
    before = usage(root)
    assert post(ROUTE, json=payload).status_code == 409
    assert rows(root, "SELECT count(*) FROM inbox_messages") == [(0,)]
    assert rows(root, "SELECT count(*) FROM inbox_events") == [(0,)]
    assert rows(root, "SELECT count(*) FROM inbox_mailboxes WHERE wake IS NOT NULL") == [(0,)]
    assert usage(root) == before
    wakes.assert_not_called()


def test_write_gates_and_input_validation(fixture, monkeypatch):
    root, _, store, post, payload, wakes = fixture
    assert post(ROUTE, json=payload, headers={"Origin": "https://other.example"}).status_code == 403
    for settings in ({"discovery": False}, {"enabled": False}):
        configure(root, **settings)
        assert post(ROUTE, json=payload).status_code == 404
    configure(root)
    monkeypatch.setattr(lodge.tunnel_mgr, "get_tunnel_mode", lambda: "quick")
    assert post(ROUTE, json=payload).status_code == 404
    monkeypatch.setattr(lodge.tunnel_mgr, "get_tunnel_mode", lambda: "named")
    for token in ("", "dummy"):
        assert post(ROUTE, json=payload, headers={lodge.TOKEN_HEADER: token}).status_code == 404
    assert post(ROUTE, content=json.dumps(payload)).status_code == 422
    assert post(ROUTE, content="{", headers={"Content-Type": "application/json"}).status_code == 422
    for invalid in ({"team_id": True}, {"team_id": 2**63}, {"submission_id": "bad"},
                    {"text": " "}, {"text": "é" * inbox.MAX_PAYLOAD_BYTES}, {"members": ["lark"]}):
        assert post(ROUTE, json={**payload, **invalid}).status_code == 422
    assert post(ROUTE, json={**payload, "team_id": 99}).status_code == 404
    for name in ("lark", "finch", "tern"):
        store.set_state(name, "archived")
    assert post(ROUTE, json=payload).status_code == 409
    assert rows(root, "SELECT count(*) FROM inbox_messages") == [(0,)]
    wakes.assert_not_called()


def test_backup_restores_team_receipt_and_custody(fixture, tmp_path, monkeypatch):
    root, _, store, post, payload, wakes = fixture
    mark = reader(store, "s-lark", "lark")
    claim = reader(store, "s-finch", "finch")
    assert post(ROUTE, json=payload).json() == {"queued": 3}
    acked(store, mark)
    claimed = store.fetch(claim)
    assert claimed is not None
    archive = backup.create_backup(root, out_dir=tmp_path / "out").archive
    copy = backup.restore_backup(archive, to=tmp_path / "restored").wolts_dir
    monkeypatch.setattr(lodge, "WOLTS_DIR", copy)
    assert post(ROUTE, json=payload).json() == {"queued": 3}
    receipts = "SELECT seq, sender, key, digest FROM inbox_messages ORDER BY seq"
    assert rows(copy, receipts) == rows(root, receipts)
    assert rows(copy, "SELECT count(*) FROM inbox_mailboxes WHERE wake IS NOT NULL") == [(0,)]
    restored = inbox.Store(copy, inbox.LIMITS)
    with pytest.raises(inbox.Refused):
        restored.fetch(claim)
    delivery = restored.fetch(reader(restored, "s-new", "finch"))
    assert delivery is not None
    assert (delivery.seq, delivery.body, delivery.claim) == (claimed.seq, claimed.body, claimed.claim + 1)
    assert wakes.call_count == 3
