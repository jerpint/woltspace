"""Exercise the Lodge write boundary and its real SQLite inbox custody."""

import json
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

import inbox
import inbox_wake
import lodge_db
import pytest
import team_room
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
    assert response.json() == sent("finch", "lark")
    assert response.headers["cache-control"] == "no-store"
    assert {call.args[1].to for call in wakes.call_args_list} == {"lark", "finch"}
    for name in ("lark", "finch"):
        message, _ = acked(store, tokens[name])
        assert (message.sender, message.priority, message.body) == (
            "Lodge Teams page", inbox.AGENT, "[message from Lodge Teams page]\nMark the trail",
        )
    assert store.fetch(tokens["tern"]) is None

    # One acknowledged receipt can expire before another. Roster churn must
    # still leave the original count and the original recipients intact.
    with lodge_db.write(root) as conn:
        conn.execute("UPDATE inbox_messages SET acked_at = 0 WHERE seq = 1")
    roster.delete(team)
    assert post(ROUTE, json=payload).json() == sent("finch", "lark")
    assert post(ROUTE, json={**payload, "text": "New text"}).status_code == 409
    assert wakes.call_count == 2
    assert rows(root, "SELECT count(*) FROM inbox_messages") == [(2,)]


def test_ordinary_terminal_keys_cannot_impersonate_team_receipts(fixture, monkeypatch):
    root, _, store, post, payload, _ = fixture
    monkeypatch.setattr(lodge, "OUTCOME_WAIT", 0)
    team, submission = payload["team_id"], payload["submission_id"]
    member = rows(root, "SELECT id FROM inbox_mailboxes WHERE wolt='lark'")[0][0]
    key = f"team:{team}:{submission}:3:{member}"
    single = post("/wolts/lark/message", json={"key": key, "text": payload["text"], "from_wolt": "terminal"})
    assert single.status_code == 200
    assert post(ROUTE, json=payload).json() == sent("finch", "lark", "tern")
    # The team's own key goes on with the send's outcome; the terminal's stays as it was sent.
    assert rows(root, "SELECT sender, sender_name FROM inbox_messages WHERE key=? OR key LIKE ?"
                " ORDER BY seq", key, key + ":%") == [
        ("provider:terminal", "terminal"), (inbox.provider_key("terminal", "team"), "Lodge Teams page"),
    ]
    # The same server-written header from an ordinary terminal send keeps its own identity.
    token = reader(store, "s-lark", "lark")
    ordinary, _ = acked(store, token)
    team_mail, _ = acked(store, token)
    assert (ordinary.sender, ordinary.body) == ("terminal", f"[message from terminal]\n{payload['text']}")
    assert team_mail.sender == "Lodge Teams page"


def sent(*names):
    """A send's answer, first or replayed: every member by name (in mailbox order), each queued."""
    return {"queued": len(names), "members": [{"wolt": name, "queued": True} for name in names]}


def legacy_batch(root, store, team, submission, text):
    """A batch exactly as the writer stored it before the label: terminal name and header."""
    with lodge_db.write(root, durable=True) as conn:
        members = conn.execute("SELECT b.id, b.wolt FROM team_members m JOIN inbox_mailboxes b"
                               " ON b.id = m.mailbox_id WHERE m.team_id = ? ORDER BY b.id", (team,)).fetchall()
        for mailbox, wolt_name in members:
            store.admit_within(conn, "terminal", f"team:{team}:{submission}:{len(members)}:{mailbox}",
                               wolt_name, f"[message from terminal]\n{text}", key_scope="team")
    return len(members)


def test_legacy_team_mail_shows_label_and_retries_without_another_send(fixture):
    root, roster, store, post, payload, wakes = fixture
    team = payload["team_id"]
    # Fits under the old 24-byte header, over the limit under the new one.
    text = "x" * (inbox.MAX_PAYLOAD_BYTES - len("[message from terminal]\n"))
    sent = {**payload, "text": text}
    tokens = {name: reader(store, "s-" + name, name) for name in ("lark", "finch", "tern", "wren")}
    assert legacy_batch(root, store, team, sent["submission_id"], text) == 3
    stored = "SELECT seq, sender, sender_name, key, digest, size, body FROM inbox_messages ORDER BY seq"
    before, archived = rows(root, stored), store.history(tokens["lark"])

    delivery = store.fetch(tokens["lark"])
    assert (delivery.sender, delivery.priority, delivery.body) == (
        "Lodge Teams page", inbox.AGENT, f"[message from Lodge Teams page]\n{text}")
    assert store.fetch(tokens["lark"]).body == delivery.body  # the open claim again, same rendering
    assert rows(root, stored) == before
    assert store.history(tokens["lark"]) == archived

    roster.add_member(team, "wren")
    assert post(ROUTE, json=sent).json() == {"queued": 3}
    assert post(ROUTE, json={**sent, "text": "New text"}).status_code == 409
    assert post(ROUTE, json={**sent, "submission_id": "b" * 32}).status_code == 422  # a new send meets the new limit
    assert rows(root, stored) == before
    assert store.fetch(tokens["wren"]) is None
    wakes.assert_not_called()


def test_a_member_that_cannot_take_it_is_named_and_the_others_still_get_it(fixture, monkeypatch):
    root, roster, _, post, payload, wakes = fixture
    # Room for two more messages in the whole lodge: the third member is refused, by name.
    monkeypatch.setattr(inbox, "LIMITS", inbox.Limits(**{**vars(inbox.LIMITS), "pending": 2}))
    response = post(ROUTE, json=payload)
    assert response.status_code == 200
    answer = {"queued": 2, "members": [
        {"wolt": "finch", "queued": True}, {"wolt": "lark", "queued": True},
        {"wolt": "tern", "queued": False, "reason": "pending"}]}
    assert response.json() == answer
    assert {call.args[1].to for call in wakes.call_args_list} == {"lark", "finch"}
    # Only the real batch is on record, its key carrying the number really queued:
    # nothing of the trial pass survives, and a lost answer comes back whole on a
    # retry, even once the limits and the roster have changed since.
    keys = [key for (key,) in rows(root, "SELECT key FROM inbox_messages ORDER BY seq")]
    assert [key.split(":")[3] for key in keys] == ["2", "2"]
    assert rows(root, "SELECT count(*) FROM inbox_events") == [(2,)]
    monkeypatch.setattr(inbox, "LIMITS", inbox.Limits(**{**vars(inbox.LIMITS), "pending": 100}))
    wolt(root, "wren")
    roster.add_member(payload["team_id"], "wren")
    assert post(ROUTE, json=payload).json() == answer
    assert wakes.call_count == 2
    assert rows(root, "SELECT count(*) FROM inbox_messages") == [(2,)]


def test_a_full_inbox_for_every_member_queues_nothing_and_says_why(fixture, monkeypatch):
    root, _, _, post, payload, wakes = fixture
    monkeypatch.setattr(inbox, "LIMITS", inbox.Limits(**{**vars(inbox.LIMITS), "mailbox_bytes": 8}))
    before = usage(root)
    response = post(ROUTE, json=payload)
    assert response.status_code == 409
    assert response.json() == {"error": "send_refused", "reason": "none_queued", "queued": 0, "members": [
        {"wolt": name, "queued": False, "reason": "mailbox_bytes"} for name in ("finch", "lark", "tern")]}
    assert rows(root, "SELECT count(*) FROM inbox_messages") == [(0,)]
    assert rows(root, "SELECT count(*) FROM inbox_events") == [(0,)]
    assert rows(root, "SELECT count(*) FROM inbox_mailboxes WHERE wake IS NOT NULL") == [(0,)]
    assert usage(root) == before
    wakes.assert_not_called()


def test_one_send_wakes_at_most_the_cap(fixture):
    root, roster, _, post, payload, wakes = fixture
    team = payload["team_id"]
    extra = [f"pal{n}" for n in range(inbox.TEAM_WAKE_MAX - 3)]
    for name in extra:
        wolt(root, name)
        roster.add_member(team, name)
    response = post(ROUTE, json=payload)  # exactly the cap: sent
    assert response.status_code == 200 and response.json()["queued"] == inbox.TEAM_WAKE_MAX
    wolt(root, "pal-over")
    roster.add_member(team, "pal-over")
    over = post(ROUTE, json={**payload, "submission_id": "b" * 32})
    assert over.status_code == 409
    assert over.json() == {"error": "send_refused", "reason": "too_many_members",
                           "members": inbox.TEAM_WAKE_MAX + 1, "limit": inbox.TEAM_WAKE_MAX}
    assert wakes.call_count == inbox.TEAM_WAKE_MAX
    assert rows(root, "SELECT count(*) FROM inbox_messages") == [(inbox.TEAM_WAKE_MAX,)]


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
    assert post(ROUTE, json=payload).json() == sent("finch", "lark", "tern")
    acked(store, mark)
    claimed = store.fetch(claim)
    assert claimed is not None
    archive = backup.create_backup(root, out_dir=tmp_path / "out").archive
    copy = backup.restore_backup(archive, to=tmp_path / "restored").wolts_dir
    monkeypatch.setattr(lodge, "WOLTS_DIR", copy)
    assert post(ROUTE, json=payload).json() == sent("finch", "lark", "tern")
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


ROOM = "/api/teams/room"


@pytest.fixture
def owner_browser(monkeypatch):
    async def verified(_request):
        return True

    monkeypatch.setattr(lodge, "_teams_owner", verified)
    return TestClient(lodge.app, base_url="http://localhost:7777")


def room_post(client, payload, mode, **fields):
    response = client.post(ROOM, json={**payload, "mode": mode, **fields})
    assert response.status_code == 200, response.json()
    return response.json()["post"]


def test_a_room_post_wakes_at_most_the_cap(fixture, owner_browser):
    root, roster, _, _, payload, wakes = fixture
    team = payload["team_id"]
    for n in range(inbox.TEAM_WAKE_MAX - 2):
        wolt(root, f"pal{n}")
        roster.add_member(team, f"pal{n}")
    over = owner_browser.post(ROOM, json={**payload, "mode": "team"})
    assert over.status_code == 409
    assert over.json() == {"error": "room_refused", "reason": "too_many_members",
                           "limit": inbox.TEAM_WAKE_MAX}
    assert rows(root, "SELECT count(*) FROM team_posts") == [(0,)]
    assert rows(root, "SELECT count(*) FROM inbox_messages") == [(0,)]
    wakes.assert_not_called()
    # The lead alone, or a quiet post, is well under it.
    assert room_post(owner_browser, payload, "lead")["queued"] == 1
    assert room_post(owner_browser, {**payload, "submission_id": "b" * 32}, "quiet")["queued"] == 0


def test_room_requires_verified_owner_before_storage(fixture, monkeypatch):
    root, _, _, post, payload, wakes = fixture
    monkeypatch.setattr(lodge.tunnel_mgr, "get_tunnel_mode", lambda: "named")
    monkeypatch.setenv("WOLTSPACE_TEAMS_OWNER_HOST", "teams.owner.test")  # a lodge with an owner address
    monkeypatch.setattr(team_room, "read", Mock(side_effect=AssertionError("unauthorized read")))
    monkeypatch.setattr(team_room, "send", Mock(side_effect=AssertionError("unauthorized write")))
    client = TestClient(lodge.app, base_url="http://localhost:7777")
    forwarded = {"Cf-Access-Authenticated-User-Email": "owner@example.invalid"}
    refused = [
        client.get(ROOM, params={"team_id": payload["team_id"]}, headers=forwarded),
        post(ROOM, json={**payload, "mode": "team", "owner": True}, headers=forwarded),
    ]
    assert all(res.status_code == 403 and res.headers["cache-control"] == "no-store" for res in refused)
    assert rows(root, "SELECT * FROM team_posts") == []
    wakes.assert_not_called()


def test_room_nested_posts_and_all_delivery_modes(fixture, owner_browser):
    root, roster, store, _, payload, wakes = fixture
    browser = owner_browser
    team = payload["team_id"]
    query = {"team_id": team}
    initial = browser.get(ROOM, params=query).json()
    members = {member["wolt"]: member["mailbox_id"] for member in initial["members"]}
    assert initial["posts"] == []
    assert initial["members"][0] == {"mailbox_id": members["lark"], "wolt": "lark", "role": "lead"}
    tokens = {name: reader(store, "s-" + name, name) for name in members}

    def committed(root, status):
        assert not lodge_db.in_write()
        assert rows(root, "SELECT count(*) FROM team_posts")[0][0] >= 2
        assert status.priority == inbox.HUMAN

    wakes.side_effect = committed
    quiet = room_post(browser, payload, "quiet")
    assert quiet == {"id": quiet["id"], "parent_id": None, "author": "owner",
                     "created_at": quiet["created_at"], "source": "lodge", "text": payload["text"],
                     "mode": "quiet", "queued": 0}
    assert isinstance(quiet["created_at"], (int, float))
    wakes.assert_not_called()

    lead = room_post(browser, payload, "lead", submission_id="b" * 32, parent_id=quiet["id"])
    assert lead["queued"] == 1
    assert [call.args[1].to for call in wakes.call_args_list] == ["lark"]
    message, _ = acked(store, tokens["lark"])
    assert (message.sender, message.body) == ("Lodge Teams page", "[message from Lodge Teams page]\nMark the trail")
    assert store.fetch(tokens["finch"]) is None

    selected = room_post(browser, payload, "selected", submission_id="c" * 32, parent_id=lead["id"],
                         selected=[members["finch"]])
    assert selected["queued"] == 1
    assert wakes.call_args.args[1].to == "finch"
    store.set_state("tern", "archived")
    team_post = room_post(browser, payload, "team", submission_id="d" * 32, parent_id=lead["id"])
    assert team_post["queued"] == 2
    assert [call.args[1].to for call in wakes.call_args_list[-2:]] == ["lark", "finch"]
    assert browser.get(ROOM, params=query).json()["posts"] == [quiet, lead | {"received": ["lark"]}, selected, team_post]

    # A valid retry keeps the original receipt after the recipient goes away.
    roster.remove_member(team, members["finch"])
    response = browser.get(ROOM, params=query)
    assert response.headers["cache-control"] == "no-store"
    assert [member["wolt"] for member in response.json()["members"]] == ["lark"]
    assert room_post(browser, payload, "selected", submission_id="c" * 32, parent_id=lead["id"],
                     selected=[members["finch"]]) == selected
    assert wakes.call_count == 4
    assert rows(root, "SELECT count(*) FROM inbox_messages") == [(4,)]


def test_room_rejects_invalid_or_out_of_team_targets(fixture, owner_browser):
    root, roster, store, _, payload, wakes = fixture
    browser = owner_browser
    post = room_post(browser, payload, "quiet")
    other = roster.create("Other", lead="wren")
    wren = roster.add_member(other, "wren")
    archived = roster.add_member(payload["team_id"], "tern")
    store.set_state("tern", "archived")
    base = {**payload, "submission_id": "b" * 32, "mode": "quiet"}
    for changes in ({"team_id": other, "parent_id": post["id"]}, {"parent_id": 99}):
        assert browser.post(ROOM, json={**base, **changes}).status_code == 404
    for changes in ({"mode": "selected", "selected": [wren]}, {"mode": "selected", "selected": [archived]}):
        assert browser.post(ROOM, json={**base, **changes}).status_code == 409
    store.set_state("lark", "archived")
    assert browser.post(ROOM, json={**base, "mode": "lead"}).status_code == 409
    for invalid in ({"team_id": True}, {"mode": []}, {"mode": "selected", "selected": [True]},
                    {"mode": "selected", "selected": [wren, wren]}, {"parent_id": 2**63},
                    {"text": "\ud800"}, {"text": "é" * inbox.MAX_PAYLOAD_BYTES},
                    {"author": "forged"}, {"source": "slack"}, {"priority": 1}):
        assert browser.post(ROOM, content=json.dumps({**base, **invalid}),
                            headers={"Content-Type": "application/json"}).status_code == 422
    assert browser.post(ROOM, json={**payload, "mode": "quiet", "text": "changed"}).status_code == 409
    assert rows(root, "SELECT count(*) FROM team_posts") == [(1,)]
    wakes.assert_not_called()


def test_room_late_refusal_rolls_back_post_and_inbox_admission(fixture, owner_browser, monkeypatch):
    root, _, _, _, payload, wakes = fixture
    monkeypatch.setattr(inbox, "LIMITS", inbox.Limits(**{**vars(inbox.LIMITS), "pending": 2}))
    before = usage(root)
    assert owner_browser.post(ROOM, json={**payload, "mode": "team"}).status_code == 409
    for table in ("team_posts", "inbox_messages", "inbox_events"):
        assert rows(root, f"SELECT count(*) FROM {table}") == [(0,)]
    assert rows(root, "SELECT count(*) FROM inbox_mailboxes WHERE wake IS NOT NULL") == [(0,)]
    assert usage(root) == before
    wakes.assert_not_called()


def test_concurrent_room_retries_commit_once(fixture):
    root, _, _, _, payload, wakes = fixture
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(team_room.send, root, {**payload, "mode": "team"})
        second = pool.submit(team_room.send, root, {**payload, "mode": "team"})
        a, created_a = first.result()
        b, created_b = second.result()
    assert a == b
    assert created_a != created_b
    assert rows(root, "SELECT count(*) FROM inbox_messages") == [(3,)]
    assert wakes.call_count == 3


def test_trusted_connector_reply_uses_its_own_receipt_namespace(fixture, owner_browser):
    root, _, store, _, payload, wakes = fixture
    parent = room_post(owner_browser, payload, "quiet")
    reply = {**payload, "mode": "quiet", "parent_id": parent["id"]}
    with lodge_db.write(root, durable=True) as conn:
        post, created, admitted = team_room.submit_within(conn, store, reply, source="slack", author="Guest")
        assert created and not admitted
        assert post["parent_id"] == parent["id"]
        assert (post["author"], post["source"], post["queued"]) == ("Guest", "slack", 0)
    with lodge_db.write(root, durable=True) as conn:
        assert team_room.submit_within(conn, store, reply, source="slack", author="Guest") == (post, False, [])
        with pytest.raises(inbox.Invalid):
            # only the owner-verified paths may wake wolts (team_room._WAKE_SOURCES)
            team_room.submit_within(conn, store, {**reply, "mode": "team"}, source="email", author="Guest")
    result = owner_browser.get(ROOM, params={"team_id": payload["team_id"]})
    assert result.json()["posts"] == [parent, post]
    wakes.assert_not_called()


@pytest.mark.skipif(not (shutil.which("age") and shutil.which("age-keygen")), reason="age is not installed")
def test_encrypted_room_restore_keeps_lineage_receipts_and_inbox_custody(
    fixture, owner_browser, tmp_path, monkeypatch,
):
    root, _, store, legacy_post, payload, wakes = fixture
    browser = owner_browser
    assert legacy_post(ROUTE, json=payload).json() == sent("finch", "lark", "tern")
    mark = reader(store, "s-lark", "lark")
    claim = reader(store, "s-finch", "finch")
    acked(store, mark)
    acked(store, claim)
    quiet = room_post(browser, payload, "quiet")
    reply = room_post(browser, payload, "team", parent_id=quiet["id"], submission_id="b" * 32)
    assert reply["queued"] == 3
    acked(store, mark)
    pending = store.fetch(claim)
    assert pending is not None and pending.sender == "Lodge Teams page"
    assert rows(root, "SELECT count(*) FROM inbox_mailboxes WHERE wake IS NOT NULL")[0][0] > 0

    key = tmp_path / "room-key"
    subprocess.run(["age-keygen", "-o", str(key)], check=True, capture_output=True)
    recipient = subprocess.check_output(["age-keygen", "-y", str(key)], text=True).strip()
    monkeypatch.setenv("WOLTSPACE_BACKUP_AGE_RECIPIENT", recipient)
    archive = backup.create_backup(root, out_dir=tmp_path / "room-out").archive
    assert archive.read_bytes().startswith(backup.AGE_HEADER)
    restored = backup.restore_backup(archive, to=tmp_path / "room-restored", identity=key.read_bytes()).wolts_dir
    monkeypatch.setattr(lodge, "WOLTS_DIR", restored)
    assert browser.get(ROOM, params={"team_id": payload["team_id"]}).json()["posts"] == [
        quiet, reply | {"received": ["lark"]},
    ]
    assert room_post(browser, payload, "team", parent_id=quiet["id"], submission_id="b" * 32) == reply
    assert legacy_post(ROUTE, json=payload).json() == {"queued": 3}
    assert wakes.call_count == 6
    receipts = "SELECT seq, sender, key, digest FROM inbox_messages ORDER BY seq"
    assert rows(root, receipts) == rows(restored, receipts)
    assert rows(restored, "SELECT count(*) FROM inbox_mailboxes WHERE wake IS NOT NULL") == [(0,)]
    restored_store = inbox.Store(restored, inbox.LIMITS)
    with pytest.raises(inbox.Refused, match="reader_invalid"):
        restored_store.fetch(claim)
    delivery = restored_store.fetch(reader(restored_store, "s-new", "finch"))
    assert delivery is not None
    assert (delivery.seq, delivery.claim, delivery.body) == (pending.seq, pending.claim + 1, pending.body)


def test_composer_retry_offer_stays_inside_the_inbox_receipt_window():
    # The tab offers a retry for replayDays - 1 days; the receipts a retry replays are kept RETAIN_SECONDS.
    source = (Path(__file__).resolve().parents[1] / "public/static/teams-composer.js").read_text()
    assert f"export const replayDays = {inbox.RETAIN_SECONDS // 86400};" in source
    assert inbox.RETAIN_SECONDS % 86400 == 0
