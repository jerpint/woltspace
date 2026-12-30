"""Tests for PR 1a: immutable 1:1 DM sessions, upgrade pass with backup/restore, and bare-notify isolation."""

from __future__ import annotations

import asyncio
import http.client
import importlib.util
import io
import json
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONNECTOR_PATH = ROOT / "container" / "connectors" / "phone" / "phone_connector.py"


def _load_connector():
    spec = importlib.util.spec_from_file_location("phone_connector_1to1_mod", CONNECTOR_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # it hands itself to the mirror by its name
    spec.loader.exec_module(mod)
    return mod


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, sock_path: str):
        super().__init__("localhost")
        self._sock_path = sock_path

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(self._sock_path)
        self.sock = s


class _FakeResponse:
    def __init__(self, payload: dict | list, status: int = 200):
        self._raw = json.dumps(payload).encode("utf-8")
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._raw


@pytest.fixture
def phone_env(tmp_path, monkeypatch):
    mod = _load_connector()
    data_dir = tmp_path / "phone_data"
    data_dir.mkdir()
    monkeypatch.setattr(mod, "DATA", data_dir)
    monkeypatch.setattr(mod, "LOOP", None)
    monkeypatch.setattr(mod, "LODGE_API", "http://127.0.0.1:9")
    monkeypatch.setenv("WOLTSPACE_CONNECTOR_OWNERS", "owner@example.test")
    monkeypatch.setattr(
        mod,
        "wolts",
        lambda: [
            {"wolt": "alpha", "owner": "owner@example.test", "creature": "beaver"},
            {"wolt": "beta", "owner": "owner@example.test", "creature": "otter"},
        ],
    )
    monkeypatch.setattr(mod, "_cached_wolts", mod.wolts)
    monkeypatch.setattr(mod, "wolt_statuses", dict)
    monkeypatch.setattr(mod, "lodge_origin", lambda: "")

    sock_path = str(tmp_path / "phone.page.sock")
    server = mod.PageServer(sock_path, mod.Page)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def request(method: str, path: str, body: bytes | dict | None = None, headers: dict | None = None):
        hdrs = {"Host": "localhost", "Sec-Fetch-Site": "same-origin", **(headers or {})}
        raw = b""
        if isinstance(body, dict):
            raw = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        elif isinstance(body, bytes):
            raw = body
        hdrs["Content-Length"] = str(len(raw))
        conn = _UnixHTTPConnection(sock_path)
        try:
            conn.request(method, path, body=raw, headers=hdrs)
            resp = conn.getresponse()
            data = resp.read()
            return resp.status, json.loads(data.decode("utf-8"))
        finally:
            conn.close()

    try:
        yield mod, request, data_dir
    finally:
        server.shutdown()
        server.server_close()


def _seed_legacy_phone_db(db_path: Path) -> dict[str, str]:
    """Create a pre-1:1 phone.db with every row shape for migration testing."""
    conn = sqlite3.connect(db_path)
    conn.execute("pragma user_version = 1")
    conn.execute("create table messages(n integer primary key autoincrement, id text unique, cid text, at real, data text)")
    conn.execute("create table chats(thread text primary key, wolt text, data text)")
    conn.execute("create table kv(k text primary key, v text)")

    def add_chat(tid: str, wolt: str, data: dict):
        conn.execute("insert into chats(thread, wolt, data) values(?,?,?)", (tid, wolt, json.dumps(data)))

    def add_msg(tid: str, text: str, root: bool = False):
        mid = tid if root else uuid.uuid4().hex
        payload = {"id": mid, "at": 1000.0, "kind": "human", "text": text}
        if not root:
            payload["thread"] = tid
        conn.execute("insert into messages(id, cid, at, data) values(?,?,?,?)", (mid, None, 1000.0, json.dumps(payload)))

    ids = {
        "dm_session": "a" * 32,
        "dm_session_and_next": "b" * 32,
        "dm_next_only": "c" * 32,
        "dm_dup_older": "d" * 32,
        "dm_dup_newer_next": "e" * 32,
        "dm_no_session": "f" * 32,
        "group_root": "1" * 32,
        "group_slot": "2" * 32,
        "embed_thread": "3" * 32,
    }

    # 1. Plain DM with session + obsolete switch_uncertain
    add_chat(ids["dm_session"], "alpha", {"session": "alpha-one-oak-1111", "switch_uncertain": True})
    add_msg(ids["dm_session"], "root", root=True)

    # 2. Plain DM with BOTH session and next -> keeps session, drops next
    add_chat(ids["dm_session_and_next"], "alpha", {"session": "alpha-two-pine-2222", "next": "alpha-other-elm-9999"})
    add_msg(ids["dm_session_and_next"], "root", root=True)

    # 3. Plain DM with ONLY next -> promotes next to session
    add_chat(ids["dm_next_only"], "beta", {"next": "beta-three-birch-3333"})
    add_msg(ids["dm_next_only"], "root", root=True)

    # 4. Duplicate session: dm_dup_older (n=4) vs dm_dup_newer_next (n > 600, well past old 500-row scan!)
    add_chat(ids["dm_dup_older"], "alpha", {"session": "alpha-shared-cedar-4444"})
    add_msg(ids["dm_dup_older"], "older root", root=True)
    # Insert 550 filler messages on another thread so old 500-row tail scan would miss dm_dup_older
    for i in range(550):
        add_msg(ids["dm_session"], f"filler {i}")
    add_chat(ids["dm_dup_newer_next"], "alpha", {"next": "alpha-shared-cedar-4444"})
    add_msg(ids["dm_dup_newer_next"], "newer root", root=True)

    # 5. DM with neither session nor next -> frozen no_session
    add_chat(ids["dm_no_session"], "beta", {"chosen": True})
    add_msg(ids["dm_no_session"], "orphan", root=True)

    # 6. Group root, group member slot, and embed page thread -> all untouched!
    add_chat(ids["group_root"], "alpha", {"members": ["alpha", "beta"], "lead": "alpha", "closed": False, "gid": ids["group_root"]})
    add_chat(ids["group_slot"], "alpha", {"parent": ids["group_root"], "next": "alpha-shared-cedar-4444"})
    add_chat(ids["embed_thread"], "alpha", {"session": "alpha-shared-cedar-4444", "origin": {"page": "/wolt/alpha/site/doc.html", "quote": "hi"}})

    conn.commit()
    conn.close()
    return ids


def test_upgrade_chats_1to1_backup_idempotency_and_restore(tmp_path):
    mod = _load_connector()
    db_path = tmp_path / "phone.db"
    ids = _seed_legacy_phone_db(db_path)

    conn = sqlite3.connect(db_path)
    before_chats = dict(conn.execute("select thread, wolt || '|' || data from chats").fetchall())
    before_msg_count = conn.execute("select count(*) from messages").fetchone()[0]

    # Run one-pass upgrade
    summary = mod.upgrade_chats_1to1(conn)
    conn.commit()

    assert summary["total_rows"] == 9
    assert summary["kept_session"] == 2  # dm_session, dm_session_and_next
    assert summary["promoted_next"] == 2  # dm_next_only, dm_dup_newer_next
    assert summary["frozen_duplicate"] == 1  # dm_dup_older
    assert summary["frozen_no_session"] == 1  # dm_no_session
    assert summary["untouched_groups"] == 1
    assert summary["untouched_slots"] == 1
    assert summary["untouched_embeds"] == 1

    # Zero messages deleted
    assert conn.execute("select count(*) from messages").fetchone()[0] == before_msg_count

    # Backup table saved every pre-upgrade row verbatim
    backup_rows = dict(conn.execute("select thread, wolt || '|' || data from chats_backup_1to1").fetchall())
    assert backup_rows == before_chats

    def row_data(tid: str) -> dict:
        return json.loads(conn.execute("select data from chats where thread=?", (tid,)).fetchone()[0])

    assert row_data(ids["dm_session"]) == {"session": "alpha-one-oak-1111"}
    assert row_data(ids["dm_session_and_next"]) == {"session": "alpha-two-pine-2222"}
    assert row_data(ids["dm_next_only"]) == {"session": "beta-three-birch-3333"}
    assert row_data(ids["dm_dup_newer_next"]) == {"session": "alpha-shared-cedar-4444"}
    assert row_data(ids["dm_dup_older"]) == {
        "frozen": True,
        "frozen_reason": "duplicate_session",
        "former_session": "alpha-shared-cedar-4444",
    }
    assert row_data(ids["dm_no_session"]) == {
        "chosen": True,
        "frozen": True,
        "frozen_reason": "no_session",
    }
    # Untouched: group root, group slot, embed page thread
    assert row_data(ids["group_root"])["members"] == ["alpha", "beta"]
    assert row_data(ids["group_slot"]) == {"parent": ids["group_root"], "next": "alpha-shared-cedar-4444"}
    assert row_data(ids["embed_thread"])["session"] == "alpha-shared-cedar-4444"
    assert row_data(ids["embed_thread"])["origin"]["page"] == "/wolt/alpha/site/doc.html"

    # Migration state lives in `migrations` table, never polluting `kv`.
    assert conn.execute("select k from kv").fetchall() == []
    assert conn.execute("select name from migrations").fetchall() == [(mod._UPGRADE_1TO1_KEY,)]

    # Idempotent: second call returns same summary and leaves backup untouched
    second = mod.upgrade_chats_1to1(conn)
    assert second == summary

    # Restore puts every pre-upgrade chat row back verbatim and clears migration marker
    res = mod.restore_chats_1to1_backup(conn)
    assert res == {"restored": 9, "exact": False}
    restored_chats = dict(conn.execute("select thread, wolt || '|' || data from chats").fetchall())
    assert restored_chats == before_chats
    assert conn.execute("select 1 from migrations where name=?", (mod._UPGRADE_1TO1_KEY,)).fetchone() is None
    conn.close()


def test_cli_maintenance_upgrade_report_and_restore(tmp_path):
    db_path = tmp_path / "phone.db"
    _seed_legacy_phone_db(db_path)

    up = subprocess.run(
        [sys.executable, str(CONNECTOR_PATH), "--upgrade-chats", str(db_path)],
        capture_output=True, text=True, check=True,
    )
    summary = json.loads(up.stdout)
    assert summary["kept_session"] == 2 and summary["frozen_duplicate"] == 1

    rep = subprocess.run(
        [sys.executable, str(CONNECTOR_PATH), "--upgrade-report", str(db_path)],
        capture_output=True, text=True, check=True,
    )
    report = json.loads(rep.stdout)
    assert report["migrated"] is True and report["backup_rows"] == 9

    rst = subprocess.run(
        [sys.executable, str(CONNECTOR_PATH), "--restore-chats-backup", str(db_path)],
        capture_output=True, text=True, check=True,
    )
    assert json.loads(rst.stdout)["restored"] == 9


def test_rule1_frozen_and_derived_ended_dm_never_persists_runtime_freeze(phone_env, monkeypatch):
    mod, req, _ = phone_env

    # Never make a synchronous HTTP call in POST /api/messages.
    def fail_urlopen(*args, **kwargs):
        raise AssertionError("POST /api/messages must not make blocking HTTP calls")

    monkeypatch.setattr(mod.urllib.request, "urlopen", fail_urlopen)

    # 1. Upgrade-frozen DM (no session) refuses POST /api/messages with 409 chat_frozen
    m_frozen = mod.append(
        "human", email="owner@example.test", text="old",
        new_chat=("alpha", {"frozen": True, "frozen_reason": "duplicate_session"}),
    )
    before_msgs = len(mod.after(0))
    code, body = req("POST", "/api/messages", {"thread": m_frozen["id"], "text": "try typing"})
    assert code == 409 and body["code"] == "chat_frozen" and body["frozen"] is True
    assert len(mod.after(0)) == before_msgs

    # 2. Active DM whose session is ended in live snapshot -> 409 session_gone, derived (NOT persisted as frozen!)
    m_dead = mod.append(
        "human", email="owner@example.test", text="hi",
        new_chat=("alpha", {"session": "alpha-dead-oak-1111", "chosen": True}),
    )
    live_map = {"alpha-dead-oak-1111": {"status": "completed", "wolt": "alpha", "openable": False}}
    monkeypatch.setattr(mod, "known_sessions", lambda: live_map)
    before_msgs = len(mod.after(0))
    code, body = req("POST", "/api/messages", {"thread": m_dead["id"], "text": "carry me over"})
    assert code == 409 and body["code"] == "session_gone" and body["ended"] is True
    assert not mod.chat(m_dead["id"]).get("frozen")  # NEVER permanently frozen in DB!
    assert len(mod.after(0)) == before_msgs
    st = mod.state(0)
    assert st["ended"][m_dead["id"]] == "completed"
    assert m_dead["id"] not in st["frozen"]
    assert st["sessions"][m_dead["id"]] == "alpha-dead-oak-1111"

    # If the session is later unarchived/recovered, the same DM is writable again automatically!
    live_map["alpha-dead-oak-1111"] = {"status": "running", "wolt": "alpha", "openable": True}
    assert m_dead["id"] not in mod.state(0)["ended"]
    code, body = req("POST", "/api/messages", {"thread": m_dead["id"], "text": "back online"})
    assert code == 200 and body["thread"] == m_dead["id"]

    # 3. Active DM whose session is resting and openable -> 200 (resumes same session)
    m_rest = mod.append(
        "human", email="owner@example.test", text="hi",
        new_chat=("alpha", {"session": "alpha-rest-oak-2222", "chosen": True}),
    )
    live_map["alpha-rest-oak-2222"] = {"status": "resting", "wolt": "alpha", "openable": True}
    code, body = req("POST", "/api/messages", {"thread": m_rest["id"], "text": "wake up"})
    assert code == 200 and body["thread"] == m_rest["id"]
    assert m_rest["id"] not in mod.state(0)["ended"]


def test_no_replace_protocol_feature_applies_to_dms_only_not_group_slots(phone_env, monkeypatch):
    import connector_protocol

    mod, _, _ = phone_env
    assert "no_replace" in connector_protocol.FEATURES

    # Protocol validation: allowed on direct message & attachment; rejected on group or from_wolt
    good_msg = {"type": "event", "id": "e1", "kind": "message", "route": {"chat_id": "c"},
                "sender": "owner", "body": {"text": "hi", "no_replace": True}}
    assert connector_protocol.needs(good_msg) == "no_replace"
    connector_protocol.decode(connector_protocol.encode(good_msg), connector_protocol.FROM_CONNECTOR)

    good_att = {"type": "event", "id": "e2", "kind": "attachment", "route": {"chat_id": "c"},
                "sender": "owner", "body": {"media": "file", "path": "/tmp/a", "name": "a",
                                            "size": 1, "mime": "text/plain", "caption": "", "no_replace": True}}
    assert connector_protocol.needs(good_att) == "no_replace"
    connector_protocol.decode(connector_protocol.encode(good_att), connector_protocol.FROM_CONNECTOR)

    bad_group = {"type": "event", "id": "e3", "kind": "message", "route": {"chat_id": "c"},
                 "sender": "owner", "body": {"text": "hi", "group": True, "no_replace": True}}
    with pytest.raises(connector_protocol.FrameError):
        connector_protocol.decode(connector_protocol.encode(bad_group), connector_protocol.FROM_CONNECTOR)

    # Connector _hand_in sets no_replace=True on 1:1 DMs, NOT on group member slots!
    events = []

    class FakeClient:
        welcome = {"features": ["fresh_chat", "session_follow_guard", "no_replace"]}

        async def event(self, kind, route, sender, body, eid):
            events.append((kind, route["chat_id"], body))
            return "accepted"

    monkeypatch.setattr(mod, "CLIENT", FakeClient())

    dm = mod.append("human", email="owner@example.test", text="dm msg",
                    new_chat=("alpha", {"session": "alpha-one-oak-1111", "chosen": True}))
    asyncio.run(mod.hand_in(mod.chat(dm["id"]), dm))
    assert events[-1][0] == "message" and events[-1][2].get("no_replace") is True

    grp = mod.append("human", email="owner@example.test", text="group msg",
                     new_chat=("alpha", {"members": ["alpha", "beta"], "lead": "alpha", "closed": False}))
    slot_id = uuid.uuid5(uuid.NAMESPACE_URL, grp["id"] + "/alpha").hex
    mod.keep(slot_id, "alpha", parent=grp["id"], session="alpha-two-pine-2222", chosen=True)
    events.clear()
    asyncio.run(mod.hand_in(mod.chat(slot_id), {**grp, "n": grp["n"]}))
    assert events[-1][0] == "message" and "no_replace" not in events[-1][2]


def test_late_waking_opener_recovers_same_chat_and_blocks_outside_hijack(phone_env):
    mod, _, _ = phone_env
    session = "alpha-late-oak-7777"
    other = "alpha-other-elm-8888"

    m = mod.append("human", email="owner@example.test", text="hello",
                   new_chat=("alpha", {"chosen": True, "opener_event": "ev1", "opener_pending": True,
                                       "opener_expected": session}))
    tid = m["id"]

    # While opener is pending, an unrelated session writing on this route is show-only and binds nothing.
    res = asyncio.run(mod.on_send({
        "method": "message", "text": "stray note", "sender_session": other,
        "route": {"chat_id": mod.route_of(mod.chat(tid))},
    }))
    assert res["status"] == "delivered"
    assert not mod.chat(tid).get("session")

    # Opener times out after 30 s -> opener_unconfirmed (NOT frozen).
    mod.expire_opener(tid, "ev1")
    assert mod.chat(tid).get("opener_unconfirmed") is True
    assert not mod.chat(tid).get("frozen")

    # When the reserved session wakes late, it recovers this SAME chat (no duplicate chat created).
    before_chats = len(mod.chats())
    res2 = asyncio.run(mod.on_send({
        "method": "message", "text": "sorry I took a minute", "sender_session": session,
        "route": {"chat_id": mod.route_of(mod.chat(tid))},
    }))
    assert res2["status"] == "delivered"
    assert len(mod.chats()) == before_chats
    recovered = mod.chat(tid)
    assert recovered["session"] == session and not recovered.get("opener_unconfirmed")


def test_rule2_bare_notify_from_embed_page_thread_lands_in_page_thread(phone_env):
    mod, _, _ = phone_env
    session = "alpha-page-oak-5555"
    embed = mod.append(
        "human", email="owner@example.test", text="question about page",
        new_chat=("alpha", {"session": session, "origin": {"page": "/wolt/alpha/site/notes.html", "quote": "hi"}}),
    )
    before_chats = len(mod.chats())
    res = asyncio.run(mod.on_send({
        "method": "message", "text": "🦫 alpha: answer on page thread",
        "sender_session": session, "route": {"chat_id": "alpha"},
    }))
    assert res["status"] == "delivered"
    assert len(mod.chats()) == before_chats  # no orphan DM spawned!
    msg = next(m for m in mod.after(0) if m["id"] == res["message_id"])
    assert msg["thread"] == embed["id"]


def test_inbox_allow_replace_false_resumes_stopped_but_refuses_unresumable(tmp_path):
    import inbox
    import lodge_db

    root = tmp_path / "wolts"
    (root / "alpha" / "wolt").mkdir(parents=True)
    (root / "alpha" / "wolt" / "wolt.json").write_text(json.dumps({"name": "alpha", "type": "beaver"}))
    now = time.time()
    with lodge_db.write(root) as conn:
        conn.execute(
            "INSERT INTO sessions(name, wolt, status, created_at, finished_at, updated_at, record) VALUES (?,?,?,?,?,?,?)",
            ("alpha-stop-oak-1111", "alpha", "stopped", now - 60, now - 10, now - 10,
             json.dumps({"name": "alpha-stop-oak-1111", "wolt": "alpha", "status": "stopped",
                         "harness_session_id": "conv-1"})),
        )
        conn.execute(
            "INSERT INTO sessions(name, wolt, status, created_at, finished_at, updated_at, record) VALUES (?,?,?,?,?,?,?)",
            ("alpha-done-oak-2222", "alpha", "completed", now - 60, now - 10, now - 10,
             json.dumps({"name": "alpha-done-oak-2222", "wolt": "alpha", "status": "completed"})),
        )
    store = inbox.Store(root, inbox.LIMITS)

    # Stopped + resumable -> wakes the SAME session even with allow_replace=False
    st = store.admit(
        "connector:phone", "k-resume", "alpha", "wake me",
        human=True, route={"session": "alpha-stop-oak-1111"},
        revive="alpha-fresh-unused-9999", allow_replace=False,
    )
    assert st.session == "alpha-stop-oak-1111" and st.revive == "resume"

    # Completed / gone for good -> raises Refused instead of spawning alpha-fresh-unused-9999
    with pytest.raises(inbox.Refused) as exc:
        store.admit(
            "connector:phone", "k-ended", "alpha", "hello?",
            human=True, route={"session": "alpha-done-oak-2222"},
            revive="alpha-fresh-unused-9999", allow_replace=False,
        )
    assert exc.value.code == "session_ended"


def test_session_is_ended_matches_inbox_allow_replace_false(tmp_path):
    """Pin phone_connector._session_is_ended to inbox.Store.admit(..., allow_replace=False) so they never drift."""
    import inbox
    import lodge_db

    mod = _load_connector()
    root = tmp_path / "wolts"
    (root / "alpha" / "wolt").mkdir(parents=True)
    (root / "alpha" / "wolt" / "wolt.json").write_text(json.dumps({"name": "alpha", "type": "beaver"}))
    store = inbox.Store(root, inbox.LIMITS)
    now = time.time()

    cases = [
        ("running", True, False),
        ("running", False, False),
        ("stopping", True, False),  # transient: refused as session_stopping (retry), NOT ended
        ("resting", True, False),
        ("resting", False, True),
        ("stopped", True, False),
        ("stopped", False, True),
        ("orphaned", True, False),
        ("orphaned", False, True),
        ("completed", True, True),
        ("completed", False, True),
        ("failed", True, True),
        ("failed", False, True),
        ("archived", True, True),
        ("archived", False, True),
        ("reaped", True, True),
        ("reaped", False, True),
    ]
    for idx, (status, openable, expected_ended) in enumerate(cases):
        sname = f"alpha-case-oak-{idx:04d}"
        rec = {"name": sname, "wolt": "alpha", "status": status}
        if openable:
            rec["harness_session_id"] = f"conv-{idx}"
        with lodge_db.write(root) as conn:
            conn.execute(
                "INSERT INTO sessions(name, wolt, status, created_at, finished_at, updated_at, record) VALUES (?,?,?,?,?,?,?)",
                (sname, "alpha", status, now - 60, now - 10, now - 10, json.dumps(rec)),
            )
        assert mod._session_is_ended({"status": status, "openable": openable}) is expected_ended, (status, openable)
        try:
            store.admit(
                "connector:phone", f"k-{idx}", "alpha", "ping",
                human=True, route={"session": sname},
                revive=f"alpha-fresh-oak-{idx:04d}", allow_replace=False,
            )
            inbox_ended = False
        except inbox.Refused as err:
            # session_stopping is transient ("send again in a moment"), not ended.
            inbox_ended = err.code != "session_stopping"
        assert inbox_ended is expected_ended, f"drift on ({status!r}, openable={openable})"


def test_rule2_bare_notify_from_session_in_group_and_dm_lands_in_dm_not_group(phone_env, tmp_path, monkeypatch):
    """Seat a session in a group + give it a DM -> message the group -> bare notify -> lands in DM, not group."""
    import connector_registry
    import server.notify as notify_mod
    from server.notification_types import Plugin

    mod, _, _ = phone_env
    session = "alpha-seat-oak-1234"

    # Give session its own 1:1 DM
    dm_root = mod.append(
        "wolt", new_chat=("alpha", {"session": session}),
        wolt="alpha", owner="owner@example.test", creature="beaver", text="dm start",
    )
    dm_thread = dm_root["id"]

    # Also seat the SAME session in a group
    group_root = mod.append(
        "human", email="owner@example.test", text="group start",
        new_chat=("alpha", {"members": ["alpha", "beta"], "lead": "alpha", "closed": False}),
    )
    group_thread = group_root["id"]
    slot_thread = uuid.uuid5(uuid.NAMESPACE_URL, group_thread + "/alpha").hex
    mod.keep(slot_thread, "alpha", parent=group_thread, session=session)
    group_slot_route = mod.route_of({"thread": slot_thread, "wolt": "alpha"})

    # Wire real server/notify.py -> phone connector on_send via a fake socket sender
    real_spec = connector_registry.load_folder(ROOT / "container" / "connectors" / "phone", bundled=True)
    spec = SimpleNamespace(
        name="phone", manifest=real_spec.manifest, codec=real_spec.codec,
        default_route_env=None, bundled=True, launchable=True,
    )
    monkeypatch.setattr(notify_mod, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(notify_mod, "OUTBOX_DIR", tmp_path / "outbox")
    monkeypatch.setattr(notify_mod, "_connector_up", lambda name: name == "phone")
    monkeypatch.setattr(notify_mod, "_declared", lambda adapter: spec if adapter == "phone" else None)

    async def fake_phone_send(message, destination, context):
        frame = {
            "method": "message",
            "route": destination,
            "text": message.text,
            "sender_session": message.sender_session,
        }
        res = await mod.on_send(frame)
        assert res["status"] == "delivered"

    monkeypatch.setitem(notify_mod.SENDERS, "phone", Plugin("phone", fake_phone_send))

    # Case A: session's registry record points at its DM; bare notify -> lands in DM
    monkeypatch.setattr(
        notify_mod, "read_session_registry",
        lambda s: {"name": session, "wolt": "alpha", "adapter": "phone", "chat_id": mod.route_of(mod.chat(dm_thread))},
    )
    asyncio.run(notify_mod.send_notification(session, "🦫 alpha: bare from dm-origin"))
    msgs = [m for m in mod.after(0) if m.get("text") == "bare from dm-origin"]
    assert len(msgs) == 1 and msgs[0]["thread"] == dm_thread

    # Case B: even if session's registry record points at the GROUP slot, bare notify STILL lands in DM!
    monkeypatch.setattr(
        notify_mod, "read_session_registry",
        lambda s: {"name": session, "wolt": "alpha", "adapter": "phone", "chat_id": group_slot_route},
    )
    asyncio.run(notify_mod.send_notification(session, "🦫 alpha: bare from group-origin"))
    msgs = [m for m in mod.after(0) if m.get("text") == "bare from group-origin"]
    assert len(msgs) == 1 and msgs[0]["thread"] == dm_thread

    # Case C: explicit --to phone:<group_slot_route> lands in the group!
    asyncio.run(notify_mod.send_notification(
        session, "🦫 alpha: explicit to group",
        explicit={"adapter": "phone", "route": group_slot_route},
    ))
    msgs = [m for m in mod.after(0) if m.get("text") == "explicit to group"]
    assert len(msgs) == 1 and msgs[0]["thread"] == group_thread


def test_rule3_open_new_session_chats_and_continued_links_and_sessions_api(phone_env, monkeypatch):
    mod, req, _ = phone_env
    lodge_sessions = [
        {"name": "alpha-live-one-1111", "wolt": "alpha", "status": "running", "openable": True,
         "adapter": "phone", "engine": "idle", "last_activity": 200},
        {"name": "alpha-stop-two-2222", "wolt": "alpha", "status": "stopped", "openable": True,
         "adapter": "lodge", "last_activity": 100},
        {"name": "alpha-dead-three-3333", "wolt": "alpha", "status": "completed", "openable": False,
         "adapter": "wolf", "last_activity": 50},
    ]
    spawned_payloads = []

    def fake_urlopen(req_or_url, timeout=5):
        url = req_or_url.full_url if hasattr(req_or_url, "full_url") else str(req_or_url)
        if url.endswith("/sessions?view=lodge"):
            return _FakeResponse({"sessions": lodge_sessions})
        if url.endswith("/tunnel"):
            return _FakeResponse({"url": "https://lodge.example"})
        if url.endswith("/sessions/new/lodge"):
            spawned_payloads.append(json.loads(req_or_url.data.decode("utf-8")))
            return _FakeResponse({"name": "alpha-fresh-four-4444", "wolt": "alpha"})
        raise urllib.error.HTTPError(url, 404, "not found", {}, io.BytesIO(b"{}"))

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen)

    # GET /api/sessions exposes status, openable, adapter, engine
    code, live_res = req("GET", "/api/sessions")
    assert code == 200 and len(live_res["sessions"]) == 1
    s_live = live_res["sessions"][0]
    assert s_live["name"] == "alpha-live-one-1111"
    assert s_live["status"] == "running" and s_live["openable"] is True
    assert s_live["adapter"] == "phone" and s_live["engine"] == "idle"

    code, earlier_res = req("GET", "/api/sessions?earlier=1")
    assert code == 200 and [s["name"] for s in earlier_res["sessions"]] == ["alpha-stop-two-2222", "alpha-dead-three-3333"]
    assert earlier_res["sessions"][0]["openable"] is True and earlier_res["sessions"][0]["adapter"] == "lodge"
    assert earlier_res["sessions"][1]["openable"] is False and earlier_res["sessions"][1]["adapter"] == "wolf"

    # POST /api/sessions/open (and /talk alias) is idempotent open-or-create, never re-points another DM
    code, opened1 = req("POST", "/api/sessions/open", {"name": "alpha-live-one-1111"})
    assert code == 200 and opened1["created"] is True and opened1["session"] == "alpha-live-one-1111"
    t1 = opened1["thread"]
    assert mod.chat(t1)["session"] == "alpha-live-one-1111" and "next" not in mod.chat(t1)

    code, opened2 = req("POST", "/api/sessions/talk", {"name": "alpha-live-one-1111", "thread": t1})
    assert code == 200 and opened2["created"] is False and opened2["thread"] == t1

    # Opening an earlier/stopped session creates its 1:1 chat without touching t1
    code, opened_stop = req("POST", "/api/sessions/open", {"name": "alpha-stop-two-2222"})
    assert code == 200 and opened_stop["created"] is True and opened_stop["thread"] != t1
    assert mod.chat(t1)["session"] == "alpha-live-one-1111"

    # POST /api/sessions/new from t1 spawns a NEW chat with two-way continued_from/continued_in and forwards harness/model
    code, created = req("POST", "/api/sessions/new", {
        "thread": t1, "harness": "antigravity", "model": "gemini-4-neon-high",
    })
    assert code == 200 and created["session"] == "alpha-fresh-four-4444"
    assert created["thread"] != t1 and created["continued_from"] == t1
    assert spawned_payloads == [{"wolt": "alpha", "harness": "antigravity", "model": "gemini-4-neon-high"}]
    assert mod.chat(t1)["session"] == "alpha-live-one-1111"  # old chat untouched!

    st = mod.state(0)
    assert st["continued_from"][created["thread"]] == {"thread": t1, "session": "alpha-live-one-1111"}
    assert st["continued_in"][t1] == [{"thread": created["thread"], "session": "alpha-fresh-four-4444"}]

    # POST /api/messages with continued_from also creates the two-way link
    code, m_cont = req("POST", "/api/messages", {
        "who": {"alpha": "in"}, "text": "carrying draft text", "continued_from": t1,
    })
    assert code == 200 and m_cont["id"] != t1
    st2 = mod.state(0)
    assert st2["continued_from"][m_cont["id"]] == {"thread": t1, "session": "alpha-live-one-1111"}
    assert [item["thread"] for item in st2["continued_in"][t1]] == [created["thread"], m_cont["id"]]


def test_lodge_view_include_names_and_state_session_info_and_unconfirmed(phone_env, monkeypatch, tmp_path):
    """list_lodge_view(include_names=...) returns older bound sessions past top-8, and phone state exposes
    session_info, deleted-session ended detection when included=True, and unconfirmed opener threads."""
    from sessions import SessionRegistry

    wolts_dir = tmp_path / "wolts"
    reg = SessionRegistry(wolts_dir)
    now = int(time.time())
    # Create 10 older stopped sessions for alpha (beyond the top-8 per-wolt trim)
    for idx in range(10):
        name = f"alpha-old-{idx:02d}-aaaaaa"
        reg.create(name, wolt="alpha")
        old_ts = now - 200_000 - idx * 1000
        with reg.edit(name, wolt="alpha") as data:
            data["status"] = "stopped"
            data["created_at"] = old_ts
            data["last_activity"] = old_ts
    # Without include_names: trimmed to 8, oldest (#09) dropped
    trimmed = reg.list_lodge_view()
    trimmed_names = {s["name"] for s in trimmed["sessions"]}
    assert len(trimmed_names) == 8
    assert "alpha-old-09-aaaaaa" not in trimmed_names
    assert "included" not in trimmed

    # With include_names: oldest bound session is included and included=True is set
    with_inc = reg.list_lodge_view(include_names={"alpha-old-09-aaaaaa", "alpha-missing-dead-000000"})
    inc_names = {s["name"] for s in with_inc["sessions"]}
    assert "alpha-old-09-aaaaaa" in inc_names
    assert with_inc["included"] is True

    # Verify phone_connector._refresh_engines passes include=, populates session_info, marks missing as ended,
    # and state() exposes unconfirmed chats.
    mod, _req, _data_dir = phone_env
    m_old = mod.append("human", "cid-old", email="owner@example.test", text="old", new_chat=("alpha", {"session": "alpha-old-09-aaaaaa"}))
    m_gone = mod.append("human", "cid-gone", email="owner@example.test", text="gone", new_chat=("alpha", {"session": "alpha-missing-dead-000000"}))
    m_unconf = mod.append("human", "cid-unconf", email="owner@example.test", text="unconf", new_chat=("alpha", {"opener_unconfirmed": True}))
    t_old, t_gone, t_unconf = m_old["id"], m_gone["id"], m_unconf["id"]

    seen_urls: list[str] = []

    def fake_urlopen(req_or_url, timeout=None):
        url = req_or_url.full_url if hasattr(req_or_url, "full_url") else str(req_or_url)
        seen_urls.append(url)
        if "/sessions?view=lodge" in url:
            return _FakeResponse({
                "included": True,
                "sessions": [
                    {
                        "name": "alpha-old-09-aaaaaa",
                        "wolt": "alpha",
                        "status": "stopped",
                        "openable": True,
                        "harness": "claude",
                        "model": "sonnet",
                        "title": "Old bound task",
                    },
                ],
            })
        raise urllib.error.HTTPError(url, 404, "not found", {}, io.BytesIO(b"{}"))

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen)
    assert mod._engines_refreshing.acquire(blocking=False)
    mod._refresh_engines()

    assert any("include=" in u and "alpha-old-09-aaaaaa" in u and "alpha-missing-dead-000000" in u for u in seen_urls)
    st = mod.state(0)
    assert st["session_info"][t_old] == {
        "status": "stopped",
        "openable": True,
        "harness": "claude",
        "model": "sonnet",
        "title": "Old bound task",
    }
    assert t_old not in st["ended"]
    assert st["ended"][t_gone] == "unknown"
    assert st["unconfirmed"] == {t_unconf: True}


def test_wolt_sessions_tags_group_slot_sessions_with_parent_group(phone_env, monkeypatch):
    """GET /api/sessions tags group-slot sessions with `group`/`groups` so the UI keeps the group
    in Active and never displays its internal member seats as unlinked 1:1 rows."""
    mod, req, _data_dir = phone_env
    m_grp = mod.append(
        "human",
        "cid-grp",
        email="owner@example.test",
        text="What to build next?",
        new_chat=("alpha", {"gid": "g1", "lead": "alpha", "members": ["alpha", "beta"], "closed": False}),
    )
    grp_tid = m_grp["id"]
    mod.keep(f"{grp_tid}_alpha", "alpha", parent=grp_tid, session="alpha-seat-one-111111")
    mod.keep(f"{grp_tid}_beta", "beta", parent=grp_tid, session="beta-seat-two-222222")
    m_dm = mod.append(
        "human",
        "cid-dm",
        email="owner@example.test",
        text="Direct hi",
        new_chat=("alpha", {"session": "alpha-dm-one-333333"}),
    )

    lodge_sessions = [
        {"name": "alpha-seat-one-111111", "wolt": "alpha", "status": "running", "alive": True, "last_activity": 100},
        {"name": "beta-seat-two-222222", "wolt": "beta", "status": "running", "alive": True, "last_activity": 99},
        {"name": "alpha-dm-one-333333", "wolt": "alpha", "status": "running", "alive": True, "last_activity": 98},
    ]

    def fake_urlopen(req_or_url, timeout=None):
        url = req_or_url.full_url if hasattr(req_or_url, "full_url") else str(req_or_url)
        if "/sessions?view=lodge" in url:
            return _FakeResponse({"sessions": lodge_sessions})
        if url.endswith("/tunnel"):
            return _FakeResponse({"url": "https://lodge.example"})
        raise urllib.error.HTTPError(url, 404, "not found", {}, io.BytesIO(b"{}"))

    monkeypatch.setattr(mod.urllib.request, "urlopen", fake_urlopen)
    code, res = req("GET", "/api/sessions")
    assert code == 200
    by_name = {s["name"]: s for s in res["sessions"]}
    assert by_name["alpha-seat-one-111111"]["group"] == grp_tid
    assert by_name["alpha-seat-one-111111"]["groups"] == [grp_tid]
    assert "chat" not in by_name["alpha-seat-one-111111"]
    assert by_name["beta-seat-two-222222"]["group"] == grp_tid
    assert by_name["alpha-dm-one-333333"]["chat"] == m_dm["id"]
    assert "group" not in by_name["alpha-dm-one-333333"]


def test_review_retry(phone_env, monkeypatch):
    """P2: identical retry of a draft sent to an existing session returns 200 with the original message,
    while mismatched session/wolt/fresh-draft collisions with the same cid still return 409."""
    m, req, _ = phone_env
    s = "alpha-live-one-1111"
    monkeypatch.setattr(m, "wolt_sessions", lambda *a, **kw: [{"name": s, "wolt": "alpha"}])
    t = m.watch_chat("alpha", s)
    data = {"cid": "retryone", "text": "hello", "who": {"alpha": "in"}, "session": s}
    one = req("POST", "/api/messages", data)
    assert one[0] == 200 and one[1]["thread"] == t
    two = req("POST", "/api/messages", data)
    assert two[0] == 200 and one[1]["id"] == two[1]["id"] and two[1]["thread"] == t, two

    # Reusing the same cid for a different target must still be refused with 409.
    assert req("POST", "/api/messages", {"cid": "retryone", "text": "hello", "who": {"alpha": "in"}})[0] == 409
    assert req("POST", "/api/messages", {"cid": "retryone", "text": "hello", "who": {"alpha": "in"}, "session": "alpha-other-2222"})[0] == 409
    assert req("POST", "/api/messages", {"cid": "retryone", "text": "hello", "who": {"beta": "in"}, "session": s})[0] == 409


def test_review_race(phone_env, monkeypatch):
    """P1: bare notify arriving before new_session_chat finishes never creates two writable DMs,
    and continuation links are preserved when watch_chat reuses the notify-created chat."""
    m, _req, _ = phone_env
    s = "alpha-live-one-1111"
    old_tid = m.watch_chat("alpha", "alpha-prev-zero-0000")

    def spawn(*a, **kw):
        res = asyncio.run(
            m.on_send({"method": "message", "text": "ready", "sender_session": s, "route": {"chat_id": "alpha"}})
        )
        assert res["status"] == "delivered"
        return _FakeResponse({"name": s})

    monkeypatch.setattr(m.urllib.request, "urlopen", spawn)
    code, data = m.new_session_chat("alpha", thread=old_tid)
    assert code == 200, data
    bound = [c for c in m.chats() if c.get("session") == s]
    assert len(bound) == 1, m.chats()
    assert data["thread"] == bound[0]["thread"]
    assert bound[0].get("continued_from") == old_tid
    assert bound[0]["thread"] in (m.chat(old_tid).get("continued_in") or [])

    # Reverse race: watch_chat creates the chat while bare notify is awaiting _known_wolt_async.
    s2 = "alpha-live-two-2222"
    orig_known = m._known_wolt_async

    async def slow_known(wolt_name):
        ok = await orig_known(wolt_name)
        m.watch_chat("alpha", s2)
        return ok

    monkeypatch.setattr(m, "_known_wolt_async", slow_known)
    res2 = asyncio.run(
        m.on_send({"method": "message", "text": "late hello", "sender_session": s2, "route": {"chat_id": "alpha"}})
    )
    assert res2["status"] == "delivered"
    bound2 = [c for c in m.chats() if c.get("session") == s2]
    assert len(bound2) == 1, bound2
    msgs2 = [msg for msg in m.after(0) if msg.get("thread") == bound2[0]["thread"]]
    assert any(msg.get("text") == "late hello" for msg in msgs2)


def test_review_pending(phone_env, monkeypatch):
    """P1: upgrade_chats_1to1 preserves queued/in-flight openers instead of freezing them,
    and delivery sends the queued opener exactly once after a simulated restart."""
    m, _req, _ = phone_env
    root = m.append("human", email="owner@example.test", text="pending", new_chat=("alpha", {}), deliver=True)
    with m.db() as conn:
        conn.execute("delete from migrations")
        summary = m.upgrade_chats_1to1(conn)
    assert summary["kept_pending_opener"] == 1
    assert not m.chat(root["id"]).get("frozen")

    # Simulate post-restart delivery: exactly once to CLIENT, drained cleanly.
    events = []

    class _FakeClient:
        welcome = {"features": ["fresh_chat", "session_follow_guard", "no_replace"]}

        async def event(self, kind, route, sender, body, eid):
            events.append((kind, route, sender, body, eid))
            m.keep(root["id"], "alpha", session="alpha-boot-1111", opener_pending=None, opener_started=None)
            return "accepted"

    monkeypatch.setattr(m, "CLIENT", _FakeClient())
    asyncio.run(m.drain_thread(root["id"]))
    assert len(events) == 1
    assert events[0][0] == "message" and "pending" in events[0][3]["text"]
    # Second drain delivers nothing more.
    asyncio.run(m.drain_thread(root["id"]))
    assert len(events) == 1


def test_review_failed_resume(phone_env, tmp_path):
    """P2: a stopped session with resume_failed=True remains openable for manual retry but sets
    auto_resumable=False so _session_is_ended reports True, matching inbox.py refusal."""
    import sessions
    import inbox
    import lodge_db

    m, _, _ = phone_env
    root = tmp_path / "wolts"
    (root / "alpha" / "wolt").mkdir(parents=True)
    (root / "alpha" / "wolt" / "wolt.json").write_text('{"name":"alpha","type":"beaver"}')
    s = "alpha-old-oak-1234"
    rec = dict(name=s, wolt="alpha", status="stopped", resume_failed=True, harness_session_id="conv")
    now = time.time()
    with lodge_db.write(root) as conn:
        conn.execute(
            "INSERT INTO sessions(name,wolt,status,created_at,finished_at,updated_at,record) VALUES (?,?,?,?,?,?,?)",
            (s, "alpha", "stopped", now - 60, now - 10, now, json.dumps(rec)),
        )
    with pytest.raises(inbox.Refused):
        inbox.Store(root, inbox.LIMITS).admit(
            "connector:phone",
            "k-fail",
            "alpha",
            "ping",
            human=True,
            route={"session": s},
            revive="alpha-new-oak-2345",
            allow_replace=False,
        )
    info = sessions._lodge_record(rec)
    assert info["openable"] is True
    assert info["auto_resumable"] is False
    assert m._session_is_ended(info), info
    assert not m._can_auto_resume(info)

    # Normal stopped session with saved ID and no resume_failed remains auto-resumable.
    ok_rec = dict(name="alpha-ok-oak-5678", wolt="alpha", status="stopped", harness_session_id="conv")
    ok_info = sessions._lodge_record(ok_rec)
    assert ok_info["openable"] is True
    assert ok_info["auto_resumable"] is True
    assert not m._session_is_ended(ok_info)
