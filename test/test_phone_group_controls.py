"""Tests for Step 2 group controls: pause/resume a wolt in a group and real state.who."""

from __future__ import annotations

import asyncio
import http.client
import importlib.util
import json
import socket
import threading
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONNECTOR_PATH = ROOT / "container" / "connectors" / "phone" / "phone_connector.py"
ME = "owner@example.test"


def _load_connector():
    spec = importlib.util.spec_from_file_location("phone_connector_group_controls_mod", CONNECTOR_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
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


class _FakeClient:
    def __init__(self):
        self.welcome = {"features": ["from_wolt", "fresh_chat", "session_follow_guard", "no_replace"]}
        self.events: list[tuple[str, str, str, dict, str]] = []

    async def event(self, kind, route, sender, body, eid):
        self.events.append((kind, route["chat_id"], sender, body, eid))
        return "accepted"


@pytest.fixture
def group_env(tmp_path, monkeypatch):
    mod = _load_connector()
    data_dir = tmp_path / "phone_data"
    data_dir.mkdir()
    monkeypatch.setattr(mod, "DATA", data_dir)
    monkeypatch.setattr(mod, "LOOP", None)
    monkeypatch.setattr(mod, "LODGE_API", "http://127.0.0.1:9")
    monkeypatch.setenv("WOLTSPACE_CONNECTOR_OWNERS", ME)
    roster = [
        {"wolt": "alpha", "owner": ME, "creature": "beaver"},
        {"wolt": "beta", "owner": ME, "creature": "otter"},
        {"wolt": "gamma", "owner": ME, "creature": "raccoon"},
    ]
    monkeypatch.setattr(mod, "wolts", lambda: list(roster))
    monkeypatch.setattr(mod, "_cached_wolts", mod.wolts)
    monkeypatch.setattr(mod, "wolt_statuses", dict)
    monkeypatch.setattr(mod, "lodge_origin", lambda: "")
    monkeypatch.setattr(mod, "CLIENT", _FakeClient())

    async def _noop_warm():
        return None

    monkeypatch.setattr(mod, "_warm_wolts", _noop_warm)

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
        yield mod, request, roster
    finally:
        server.shutdown()
        server.server_close()


def _create_group(mod, members=("alpha", "beta"), text="opening"):
    root = mod.append(
        "human",
        email=ME,
        text=text,
        new_chat=(members[0], {"members": list(members), "lead": members[0], "closed": False}),
    )
    return mod.chat(root["id"]), root


def _bind_slots(mod, group, members=None):
    for wolt in (members or group["members"]):
        slot = uuid.uuid5(uuid.NAMESPACE_URL, group["thread"] + "/" + wolt).hex
        mod.keep(slot, wolt, parent=group["thread"], chosen=True, session=f"{wolt}-seat-111111")


def _woken_wolts(mod) -> list[str]:
    return [
        mod.chat_of_route(route)["wolt"]
        for kind, route, _, _, _ in mod.CLIENT.events
        if kind == "message"
    ]


def test_group_controls_require_same_origin_owner_page(group_env):
    mod, request, _ = group_env
    group, _ = _create_group(mod)
    path = "/api/groups/pause"
    payload = {"thread": group["thread"], "wolt": "beta", "paused": True}
    status, _ = request("POST", path, payload, headers={"Sec-Fetch-Site": "cross-site"})
    assert status == 403
    status, _ = request("POST", path, payload, headers={"Sec-Fetch-Site": ""})
    assert status == 403
    status, _ = request("POST", path, payload, headers={"Origin": "https://evil.example"})
    assert status == 403


def test_pause_and_resume_api_validation_idempotency_and_state_who(group_env):
    mod, request, _ = group_env
    group, _ = _create_group(mod)
    dm = mod.append("human", email=ME, text="hi dm", new_chat=("alpha", {"session": "alpha-dm-111111"}))
    slot_id = uuid.uuid5(uuid.NAMESPACE_URL, group["thread"] + "/beta").hex
    mod.keep(slot_id, "beta", parent=group["thread"])

    # 400 validation errors (including non-bool truthy paused)
    for bad in (
        {},
        {"thread": group["thread"], "wolt": "beta"},
        {"thread": group["thread"], "wolt": "beta", "paused": 1},
        {"thread": group["thread"], "wolt": "beta", "paused": "true"},
        {"thread": "", "wolt": "beta", "paused": True},
        {"thread": group["thread"], "wolt": "", "paused": True},
    ):
        status, _ = request("POST", "/api/groups/pause", bad)
        assert status == 400, bad

    # 404: unknown thread, DM thread, slot thread, non-member
    for bad in (
        {"thread": "missing", "wolt": "beta", "paused": True},
        {"thread": dm["id"], "wolt": "alpha", "paused": True},
        {"thread": slot_id, "wolt": "beta", "paused": True},
        {"thread": group["thread"], "wolt": "gamma", "paused": True},
    ):
        status, _ = request("POST", "/api/groups/pause", bad)
        assert status == 404, bad

    # Initial state.who reports "in" for both group members and DM
    st = mod.state(0)
    assert st["who"][group["thread"]] == {"alpha": "in", "beta": "in"}
    assert st["who"][dm["id"]] == {"alpha": "in"}

    # Pause beta -> 200, real state.who, one lodge notice line
    before_count = len(mod.after(0))
    status, body = request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": "beta", "paused": True})
    assert status == 200
    assert body == {
        "ok": True,
        "thread": group["thread"],
        "wolt": "beta",
        "paused": True,
        "who": {"alpha": "in", "beta": "paused"},
    }
    assert mod.state(0)["who"][group["thread"]] == {"alpha": "in", "beta": "paused"}
    msgs = mod.after(0)
    assert len(msgs) == before_count + 1
    assert msgs[-1]["text"] == "beta paused"
    assert msgs[-1]["meta"]["note"] == "lodge"

    # Idempotent repeat pause -> 200, no duplicate notice
    status, body = request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": "beta", "paused": True})
    assert status == 200 and body["who"]["beta"] == "paused"
    assert len(mod.after(0)) == before_count + 1

    # Resume beta -> 200, real state.who, one lodge notice line ("beta is back")
    status, body = request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": "beta", "paused": False})
    assert status == 200
    assert body["paused"] is False and body["who"] == {"alpha": "in", "beta": "in"}
    assert mod.state(0)["who"][group["thread"]] == {"alpha": "in", "beta": "in"}
    msgs = mod.after(0)
    assert len(msgs) == before_count + 2
    assert msgs[-1]["text"] == "beta is back"
    assert msgs[-1]["meta"]["note"] == "lodge"

    # Idempotent repeat resume -> 200, no duplicate notice
    status, _ = request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": "beta", "paused": False})
    assert status == 200
    assert len(mod.after(0)) == before_count + 2

    # 409 on closed group
    mod.keep(group["thread"], "alpha", closed=True)
    status, _ = request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": "beta", "paused": True})
    assert status == 409


def test_pause_routing_rules_owner_vs_wolt_and_all_paused(group_env):
    mod, request, _ = group_env
    group, _ = _create_group(mod, members=("alpha", "beta", "gamma"))
    _bind_slots(mod, group)

    status, _ = request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": "beta", "paused": True})
    assert status == 200

    async def run():
        # 1. Owner plain message (no @name) goes to non-paused members only
        mod.CLIENT.events.clear()
        m1 = mod.append("human", email=ME, text="status update please", thread=group["thread"])
        await mod.group_delivery(group, m1)
        assert sorted(_woken_wolts(mod)) == ["alpha", "gamma"]

        # 2. Owner naming paused wolt with @ STILL reaches it
        mod.CLIENT.events.clear()
        m2 = mod.append("human", email=ME, text="@beta quick check", thread=group["thread"])
        await mod.group_delivery(group, m2)
        assert _woken_wolts(mod) == ["beta"]

        # 3. Wolt @mention of paused wolt does NOT reach it (owner pause wins)
        mod.CLIENT.events.clear()
        m3 = mod.append("wolt", wolt="alpha", text="@beta take a look", thread=group["thread"])
        await mod.group_delivery(group, m3, author="alpha")
        assert _woken_wolts(mod) == []

        # 4. Wolt @mentioning both paused and unpaused reaches only unpaused
        mod.CLIENT.events.clear()
        m4 = mod.append("wolt", wolt="alpha", text="@beta @gamma thoughts?", thread=group["thread"])
        await mod.group_delivery(group, m4, author="alpha")
        assert _woken_wolts(mod) == ["gamma"]

        # 5. All members paused: plain owner message delivers to nobody and notes everyone is paused
        for w in ("alpha", "gamma"):
            st_code, _ = request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": w, "paused": True})
            assert st_code == 200
        mod.CLIENT.events.clear()
        m5 = mod.append("human", email=ME, text="hello with `@code` only", thread=group["thread"])
        await mod.group_delivery(group, m5)
        assert _woken_wolts(mod) == []
        assert "Everyone in this group is paused" in mod.after(0)[-1]["text"]

    asyncio.run(run())


def test_an_at_name_inside_quoted_words_addresses_nobody(group_env):
    targets = group_env[0].group_targets
    group = {"members": ["pip", "birch", "nell"], "lead": "pip"}
    everyone = ["pip", "birch", "nell"]
    one = 'Quote from pip: "I will ask @nell"\nReply: good'
    assert targets(one, group) == everyone
    assert targets('Quote from pip: "tell @sam"\nReply: good', group) == everyone
    assert targets('Quote from pip: "two lines\n   ask @nell"\nReply: ok', group) == everyone
    several = ('[2 quote replies]\n\n1. Quote from pip: "ask @nell\n\n      or @sam"\n   Reply: ok\n\n'
               '2. Quote from nell: "@birch"\n   Reply: friday')
    assert targets(several, group) == everyone
    # names you write yourself still count: in an answer, in its later lines, and in "Also"
    assert targets(one + " @birch", group) == ["birch"]
    assert targets(one + "\n   and @birch", group) == ["birch"]
    assert targets(several + "\n   and @birch", group) == ["birch"]
    assert targets(several + "\n\nAlso: @nell", group) == ["nell"]
    # an ordinary message that only mentions the word is left alone
    assert targets('see the Quote: "@nell"', group) == ["nell"]
def test_catchup_covers_lines_written_while_paused_and_notes_overflow(group_env):
    mod, request, _ = group_env
    group, opening = _create_group(mod, members=("alpha", "beta"))
    _bind_slots(mod, group)

    async def run():
        # Deliver opening so both seats advance seen_n to opening["n"]
        await mod.group_delivery(group, opening)
        beta_slot = uuid.uuid5(uuid.NAMESPACE_URL, group["thread"] + "/beta").hex
        assert mod.chat(beta_slot)["seen_n"] == opening["n"]

        # Pause beta
        status, _ = request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": "beta", "paused": True})
        assert status == 200

        # Messages while beta is paused: delivered to alpha only, beta's seen_n stays frozen
        mod.CLIENT.events.clear()
        m_during = mod.append("human", email=ME, text="decision while beta paused", thread=group["thread"])
        await mod.group_delivery(group, m_during)
        assert _woken_wolts(mod) == ["alpha"]
        assert mod.chat(beta_slot)["seen_n"] == opening["n"]
        mod.append("wolt", wolt="alpha", text="alpha agreed on decision", thread=group["thread"])

        # Resume beta
        status, _ = request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": "beta", "paused": False})
        assert status == 200
        assert mod.after(0)[-1]["text"] == "beta is back"

        # Next owner message reaches beta with full catch-up of paused stretch + notices
        mod.CLIENT.events.clear()
        m_after = mod.append("human", email=ME, text="now let us ship", thread=group["thread"])
        await mod.group_delivery(group, m_after)
        beta_events = [
            body["text"]
            for kind, route, _, body, _ in mod.CLIENT.events
            if kind == "message" and mod.chat_of_route(route)["wolt"] == "beta"
        ]
        assert len(beta_events) == 1
        delivered = beta_events[0]
        assert "beta paused" in delivered
        assert "decision while beta paused" in delivered
        assert "alpha agreed on decision" in delivered
        assert "beta is back" in delivered
        assert "now let us ship" in delivered

        # Pause again, write >20 lines, resume -> notice warns about 20-line catch-up window
        assert request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": "beta", "paused": True})[0] == 200
        for idx in range(25):
            mod.append("human", email=ME, text=f"busy line {idx}", thread=group["thread"])
        assert request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": "beta", "paused": False})[0] == 200
        resume_line = mod.after(0)[-1]["text"]
        assert resume_line.startswith("beta is back (missed ") and "most recent lines" in resume_line

        mod.CLIENT.events.clear()
        m_latest = mod.append("human", email=ME, text="final ping", thread=group["thread"])
        await mod.group_delivery(group, m_latest)
        beta_latest = next(
            body["text"]
            for kind, route, _, body, _ in mod.CLIENT.events
            if kind == "message" and mod.chat_of_route(route)["wolt"] == "beta"
        )
        assert "busy line 24" in beta_latest
        assert "busy line 0" not in beta_latest

    asyncio.run(run())


def test_queued_message_freezes_recipients_across_resume_and_retry(group_env):
    mod, request, _ = group_env
    group, _ = _create_group(mod, members=("alpha", "beta"))
    _bind_slots(mod, group)

    async def run():
        # 1. Pause beta, queue a plain owner message, resume beta, then drain:
        # beta must NOT wake on the old queued message.
        assert request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": "beta", "paused": True})[0] == 200
        m1 = mod.append("human", email=ME, text="queued while beta paused", thread=group["thread"], deliver=True)
        assert m1["group_to"] == ["alpha"]
        assert request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": "beta", "paused": False})[0] == 200
        mod.CLIENT.events.clear()
        await mod.drain_thread(group["thread"])
        assert _woken_wolts(mod) == ["alpha"]

        # 2. Everyone paused when queued -> frozen empty list [] stays empty even after resuming both
        for w in ("alpha", "beta"):
            assert request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": w, "paused": True})[0] == 200
        m2 = mod.append("human", email=ME, text="queued while all paused", thread=group["thread"], deliver=True)
        assert m2["group_to"] == []
        for w in ("alpha", "beta"):
            assert request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": w, "paused": False})[0] == 200
        mod.CLIENT.events.clear()
        await mod.drain_thread(group["thread"])
        assert _woken_wolts(mod) == []

        # 3. Retry after transient delivery failure never widens recipients to a newly resumed wolt
        assert request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": "beta", "paused": True})[0] == 200
        m3 = mod.append("human", email=ME, text="retry after resume", thread=group["thread"], deliver=True)
        assert m3["group_to"] == ["alpha"]

        orig_event = mod.CLIENT.event
        fail_once = {"fail": True}

        async def flaky_event(kind, route, sender, body, eid):
            if fail_once["fail"]:
                fail_once["fail"] = False
                return "timeout"
            return await orig_event(kind, route, sender, body, eid)

        mod.CLIENT.event = flaky_event
        mod.CLIENT.events.clear()
        await mod.drain_thread(group["thread"])
        assert _woken_wolts(mod) == []

        # Resume beta, make delivery due immediately, and drain retry
        assert request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": "beta", "paused": False})[0] == 200
        with mod.db() as conn:
            conn.execute("update delivery set due=0 where n=?", (m3["n"],))
        await mod.drain_thread(group["thread"])
        assert _woken_wolts(mod) == ["alpha"]
        mod.CLIENT.event = orig_event

        # 4. Wolt @mentioning a paused wolt freezes [] at write time and stays [] after resume
        assert request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": "beta", "paused": True})[0] == 200
        m4 = mod.append("wolt", wolt="alpha", text="@beta check this", thread=group["thread"], deliver=True)
        assert m4["group_to"] == []
        assert request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": "beta", "paused": False})[0] == 200
        mod.CLIENT.events.clear()
        await mod.drain_thread(group["thread"])
        assert _woken_wolts(mod) == []

    asyncio.run(run())


def test_member_leaving_clears_paused_flag(group_env):
    mod, request, _ = group_env
    group, _ = _create_group(mod, members=("alpha", "beta", "gamma"))
    assert request("POST", "/api/groups/pause", {"thread": group["thread"], "wolt": "gamma", "paused": True})[0] == 200
    assert mod.chat(group["thread"]).get("paused") == ["gamma"]
    gamma_slot = mod.keep(
        uuid.uuid5(uuid.NAMESPACE_URL, group["thread"] + "/gamma").hex,
        "gamma",
        parent=group["thread"],
    )
    mod.change_members(gamma_slot, "gamma", "gamma-seat-111111", add=None)
    updated = mod.chat(group["thread"])
    assert "gamma" not in updated["members"]
    assert not updated.get("paused")
    assert mod.state(0)["who"][group["thread"]] == {"alpha": "in", "beta": "in"}
