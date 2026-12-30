"""Interactive Questions (AskUserQuestion), ExitPlanMode A1 preview, push redaction, and Stop screen-check."""

import importlib
import io
import json
import sqlite3
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "container" / "connectors" / "phone"))
sys.path.insert(0, str(ROOT / "container" / "lib" / "native"))

import chat_mirror_hook  # noqa: E402
from mirror import (HOLDING, VIA_PUSH, WAITING, WHOLE, Mirror, release, validate_questions)  # noqa: E402

SAMPLE_INPUT = {
    "questions": [
        {
            "question": "Pick a color?",
            "header": "Color",
            "options": [
                {"label": "Red\u200b", "description": "Warm"},
                {"label": "Blue", "description": "Cool"},
            ],
            "multiSelect": False,
        },
        {
            "question": "Which toppings?",
            "header": "Toppings",
            "options": [
                {"label": "Cheese"},
                {"label": "Olives"},
                {"label": "Basil"},
            ],
            "multiSelect": True,
        },
    ]
}


@pytest.fixture(autouse=True)
def fast_drawn(monkeypatch):
    monkeypatch.setattr("mirror.DRAWN", 0)
    HOLDING.clear()
    WAITING.clear()


# -- 1. chat_mirror_hook.py allowlist ----------------------------------------------------------

def _run_hook(monkeypatch, decision):
    event = {"hook_event_name": "PermissionRequest", "tool_name": "AskUserQuestion", "tool_input": SAMPLE_INPUT}
    monkeypatch.setenv("WOLTSPACE_WOLT_SESSION", "alpha-s1")
    monkeypatch.setattr(sys, "argv", ["chat_mirror_hook.py", "/tmp/unused.sock"])
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event)))

    class FakeConn:
        def __init__(self, path, timeout):
            pass

        def request(self, method, path, body, headers):
            pass

        def getresponse(self):
            class Resp:
                def read(self):
                    return json.dumps({"decision": decision}).encode()
            return Resp()

    monkeypatch.setattr(chat_mirror_hook, "Local", FakeConn)
    buf = io.StringIO()
    monkeypatch.setattr(sys, "stdout", buf)
    chat_mirror_hook.main()
    return buf.getvalue().strip()


def test_hook_allows_string_and_allowlisted_dict_only(monkeypatch):
    out = json.loads(_run_hook(monkeypatch, "allow"))
    assert out["hookSpecificOutput"]["decision"] == {"behavior": "allow"}

    out = json.loads(_run_hook(monkeypatch, {
        "behavior": "allow",
        "updatedInput": {"answers": {"Pick a color?": "Blue"}},
        "message": "ignored on allow",
        "extra": "dropped",
    }))
    assert out["hookSpecificOutput"]["decision"] == {
        "behavior": "allow",
        "updatedInput": {"answers": {"Pick a color?": "Blue"}},
    }

    out = json.loads(_run_hook(monkeypatch, {
        "behavior": "deny",
        "message": "no thanks",
        "updatedInput": {"ignored": True},
        "evil": 1,
    }))
    assert out["hookSpecificOutput"]["decision"] == {"behavior": "deny", "message": "no thanks"}

    assert _run_hook(monkeypatch, {"behavior": "other", "updatedInput": {}}) == ""


# -- 2. mirror.py validation, AskUserQuestion, release, held, ExitPlanMode A1, Stop ------------

class FakeChats:
    LOCK = threading.RLock()

    def __init__(self, tmp_path):
        self.path = tmp_path / "db"
        self.lines, self.metas, self.extras, self.patches = [], [], [], []
        with self.db() as c:
            c.execute("create table kv (k primary key, v)")

    def db(self):
        return sqlite3.connect(self.path)

    def chat_for_session(self, session):
        return {"session": "s", "thread": "t", "wolt": "w"} if session == "s" else None

    def said(self, c, text, meta, extra=None):
        self.lines.append(text)
        self.metas.append(meta)
        self.extras.append(extra)
        return {"id": f"m{len(self.lines)}"}

    def patch_message(self, mid, **fields):
        self.patches.append((mid, fields))

    def close_question(self, thread, code, mid=""):
        self.patches.append((mid, {"question": {"code": code, "state": "closed"}}))

    def retext(self, mid, text):
        self.patches.append((mid, {"text": text}))

    def keep(self, *a, **kw):
        pass


def test_validate_questions_accepts_valid_and_rejects_malformed():
    spec = validate_questions(SAMPLE_INPUT)
    assert spec is not None and len(spec) == 2
    assert spec[0]["options"][0]["label"] == "Red<U+200B>"
    assert spec[0]["header"] == "Color" and spec[0]["multiSelect"] is False
    assert spec[1]["multiSelect"] is True

    assert validate_questions({}) is None
    assert validate_questions({"questions": []}) is None
    assert validate_questions({"questions": [{"question": "Q", "options": [{"label": "A"}]}] * 2}) is None  # duplicate
    assert validate_questions({"questions": [{"question": f"Q{i}", "options": [{"label": "A"}]} for i in range(5)]}) is None
    assert validate_questions({"questions": [{"question": "Q", "options": []}]}) is None
    assert validate_questions({"questions": [{"question": "Q", "options": [{"label": f"O{i}"} for i in range(7)]}]}) is None
    assert validate_questions({"questions": [{"question": "Q", "options": [{"label": "A"}], "multiSelect": "yes"}]}) is None
    assert validate_questions({"questions": [{"question": "Q", "options": [{"label": "A"}, {"label": "A"}]}]}) is None
    huge = {"questions": [{"question": "Q", "options": [{"label": "x" * (WHOLE + 10)}]}]}
    assert validate_questions(huge) is None
    # Hidden characters expand under visible() and must also respect WHOLE
    hidden_huge = {"questions": [{"question": "Q", "options": [{"label": "a" + ("\u200b" * (WHOLE // 4))}]}]}
    assert validate_questions(hidden_huge) is None


def test_question_posts_card_holds_dm_and_releases_on_post_tool_use_with_answers(tmp_path):
    chats = FakeChats(tmp_path)
    side = Mirror(chats, tmp_path, lambda s: "─" * 40 + "\n Do you want to proceed?")
    got = []
    req = {"session": "s", "hook_event_name": "PermissionRequest", "tool_name": "AskUserQuestion", "tool_input": SAMPLE_INPUT}
    t = threading.Thread(target=lambda: got.append(side.event(req)), daemon=True)
    t.start()
    until = time.time() + 5
    while not chats.extras and time.time() < until:
        time.sleep(0.01)
    assert len(WAITING) == 1
    q_obj = chats.extras[0]["question"]
    assert q_obj["state"] == "open" and len(q_obj["code"]) == 16
    assert chats.metas[0] == {"via": VIA_PUSH, "session": "s", "push": "question"}

    # held() wording: DM vs group
    assert side.held({"thread": "t", "wolt": "w"}, "s")
    assert "Answer the question above, or in the terminal" in chats.lines[-1]
    assert side.held({"thread": "slot", "parent": "g", "wolt": "w"}, "s")
    assert "Answer it there" in chats.lines[-1]

    # PostToolUse adds "answers" to tool_input -> release() still matches AskUserQuestion
    side.event({"session": "s", "hook_event_name": "PostToolUse", "tool_name": "AskUserQuestion",
                "tool_input": {**SAMPLE_INPUT, "answers": {"Pick a color?": "Blue"}}})
    t.join(5)
    assert got == [None] and not WAITING
    assert chats.patches and chats.patches[-1][1]["question"]["state"] == "closed"


def test_exit_plan_mode_preview_and_truncation(tmp_path):
    chats = FakeChats(tmp_path)
    side = Mirror(chats, tmp_path, lambda s: "")
    long_plan = "Step 1: ```code```\n" + ("a" * 3050)
    side.event({"session": "s", "hook_event_name": "PermissionRequest", "tool_name": "ExitPlanMode",
                "tool_input": {"plan": long_plan}})
    assert chats.metas[0] == {"via": VIA_PUSH, "session": "s", "push": "plan"}
    assert chats.lines[0].startswith("A plan is waiting in the terminal:\n```\nStep 1: '''code'''\n")
    assert "[... full plan in terminal]" in chats.lines[0]

    chats.lines.clear(), chats.metas.clear()
    side.event({"session": "s", "hook_event_name": "PermissionRequest", "tool_name": "ExitPlanMode", "tool_input": {}})
    assert chats.lines[0] == "A plan is waiting in the terminal."
    assert chats.metas[0] == {"via": VIA_PUSH, "session": "s", "push": "plan"}


def test_stop_keeps_buttonless_hold_when_dialog_still_on_screen(tmp_path):
    chats = FakeChats(tmp_path)
    dialog_screen = "─" * 40 + "\n Do you want to proceed?\n 1. Yes\n esc to cancel"
    side = Mirror(chats, tmp_path, lambda s: dialog_screen)
    side.arm("s")
    assert side.pending("s") is True
    side.event({"session": "s", "hook_event_name": "Stop"})
    assert side.pending("s") is True  # subagent/terminal-only dialog still visible

    side.screen = lambda s: "❯ "
    side.event({"session": "s", "hook_event_name": "Stop"})
    assert side.pending("s") is False


def test_subagent_ask_user_question_falls_back_to_terminal_only(tmp_path):
    chats = FakeChats(tmp_path)
    side = Mirror(chats, tmp_path, lambda s: "")
    res = side.event({
        "session": "s", "hook_event_name": "PermissionRequest",
        "tool_name": "AskUserQuestion", "tool_input": SAMPLE_INPUT, "subagent": True,
    }, gone=lambda: True)
    assert res is None
    assert not WAITING
    assert side.pending("s") is True
    assert chats.extras == [None]
    assert chats.metas == [{"via": VIA_PUSH, "session": "s", "push": "question"}]
    assert "waiting in the terminal" in chats.lines[0]


# -- 3. phone_connector.py: question_reply, _patch_message, startup sweep, push_one ------------

@pytest.fixture
def phone(tmp_path, monkeypatch):
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    monkeypatch.setenv("WOLTSPACE_LODGE_DATA", str(tmp_path / ".space"))
    import phone_connector
    importlib.reload(phone_connector)
    monkeypatch.setattr(phone_connector, "DATA", tmp_path / ".space" / "phone")
    (tmp_path / ".space" / "phone").mkdir(parents=True, exist_ok=True)
    phone_connector.db().close()
    monkeypatch.setattr(phone_connector, "owners", lambda: ["owner@example.com"])
    monkeypatch.setattr(phone_connector, "wolt_card", lambda w: {"wolt": w, "owner": "", "creature": "beaver"})
    monkeypatch.setattr(phone_connector, "known_sessions", lambda: {
        "alpha-s1": {"status": "running"},
        "beta-s2": {"status": "running"},
    })
    with phone_connector.LOCK, phone_connector.db() as conn:
        conn.execute("insert into chats(thread, wolt, data) values(?, ?, ?)",
                     ("t1", "alpha", json.dumps({"session": "alpha-s1", "wolt": "alpha"})))
    return phone_connector


def test_question_reply_end_to_end_validation_idempotency_and_raw_labels(phone):
    side = phone.permissions_side()
    got = []
    req = {"session": "alpha-s1", "hook_event_name": "PermissionRequest",
           "tool_name": "AskUserQuestion", "tool_input": SAMPLE_INPUT}
    t = threading.Thread(target=lambda: got.append(side.event(req)), daemon=True)
    t.start()
    until = time.time() + 5
    while not WAITING and time.time() < until:
        time.sleep(0.01)
    code = next(iter(WAITING))

    # Invalid reply (out-of-range index) -> 400 and WAITING[code] stays open
    st, err = phone.handle_question_reply({
        "thread": "t1", "cid": "c-bad",
        "question_reply": {"code": code, "answers": [{"picked": [9]}, {"picked": [0]}]},
    }, "owner@example.com")
    assert st == 400 and code in WAITING

    # Invalid single-select with both picked and other -> 400
    st, _ = phone.handle_question_reply({
        "thread": "t1", "cid": "c-bad2",
        "question_reply": {"code": code, "answers": [{"picked": [0], "other": "both"}, {"picked": [0]}]},
    }, "owner@example.com")
    assert st == 400 and code in WAITING

    # Valid reply: index 0 (raw label has U+200B) + multi-select [0, 2] + other
    st, msg = phone.handle_question_reply({
        "thread": "t1", "cid": "c-ok", "text": "client spoofed text",
        "question_reply": {"code": code, "answers": [{"picked": [0]}, {"picked": [0, 2], "other": "extra"}]},
    }, "owner@example.com")
    t.join(5)
    assert st == 200
    assert "client spoofed" not in msg["text"]
    assert msg["question_reply"]["answers"][0]["display"] == "Red<U+200B>"
    assert msg["question_reply"]["answers"][1]["display"] == "Cheese, Basil, extra"
    # Raw label (with actual \u200b) sent to Claude in updatedInput
    assert got == [{
        "behavior": "allow",
        "updatedInput": {
            **SAMPLE_INPUT,
            "answers": {
                "Pick a color?": "Red\u200b",
                "Which toppings?": "Cheese, Basil, extra",
            },
        },
    }]
    # Appended without deliver=True -> delivery table empty
    with phone.db() as conn:
        assert conn.execute("select count(*) from delivery").fetchone() == (0,)
        rows = [json.loads(r[0]) for r in conn.execute("select data from messages order by n").fetchall()]
    patches = [r for r in rows if r.get("kind") == "patch"]
    assert any(p.get("question", {}).get("state") == "answered" for p in patches)

    # cid idempotency -> 200 with same message
    st2, msg2 = phone.handle_question_reply({
        "thread": "t1", "cid": "c-ok",
        "question_reply": {"code": code, "answers": [{"picked": [0]}, {"picked": [0, 2], "other": "extra"}]},
    }, "owner@example.com")
    assert st2 == 200 and msg2["id"] == msg["id"]

    # Already-answered code with new cid -> 409
    st3, _ = phone.handle_question_reply({
        "thread": "t1", "cid": "c-late",
        "question_reply": {"code": code, "answers": [{"picked": [0]}, {"picked": [0]}]},
    }, "owner@example.com")
    assert st3 == 409


def test_startup_sweep_closes_open_questions_only(phone):
    c = phone.chat("t1")
    m1 = phone.said(c, "Q1", {"via": VIA_PUSH, "push": "question"}, extra={"question": {"code": "a" * 16, "state": "open", "questions": []}})
    m2 = phone.said(c, "Q2", {"via": VIA_PUSH, "push": "question"}, extra={"question": {"code": "b" * 16, "state": "answered", "questions": []}})
    assert phone.close_open_questions() == 1
    with phone.db() as conn:
        d1 = json.loads(conn.execute("select data from messages where id=?", (m1["id"],)).fetchone()[0])
        d2 = json.loads(conn.execute("select data from messages where id=?", (m2["id"],)).fetchone()[0])
    assert d1["question"]["state"] == "closed"
    assert d2["question"]["state"] == "answered"


def test_push_one_maps_question_and_plan_labels(phone, monkeypatch):
    sent = []

    class FakeWebPush:
        @staticmethod
        def webpush(sub, data, **kw):
            sent.append(json.loads(data))

    monkeypatch.setitem(sys.modules, "pywebpush", FakeWebPush)
    monkeypatch.setattr(phone, "valid_subscription", lambda sub: True)
    monkeypatch.setattr(phone, "push_keys", lambda: ("priv", "pub"))
    with phone.db() as conn:
        conn.execute("insert into subscriptions(endpoint, sub) values(?, ?)",
                     ("https://push.example/1", json.dumps({"endpoint": "https://push.example/1", "keys": {"p256dh": "a", "auth": "b"}})))
    c = phone.chat("t1")
    for push_val in ("question", "plan", None):
        meta = {"via": VIA_PUSH, **({"push": push_val} if push_val else {})}
        m = phone.said(c, "secret body", meta)
        with phone.db() as conn:
            conn.execute("insert or replace into pushes(n, endpoint, due, tries) values(?, ?, 0, 0)", (m["n"], "https://push.example/1"))
        assert phone.push_one() is True
    assert [p["body"] for p in sent] == ["Question waiting", "Plan waiting", "Permission needed"]


def test_isolation_refuses_other_chat_group_frozen_permission_and_newer_question(phone):
    """A question reply may only answer the exact AskUserQuestion in its own writable 1:1 DM."""
    from mirror import Request

    # Build fresh chats: t2 (other DM), g1 (group root), g1_slot (group member), t_frozen (frozen DM)
    with phone.LOCK, phone.db() as conn:
        conn.execute("insert into chats(thread, wolt, data) values(?, ?, ?)",
                     ("t2", "beta", json.dumps({"session": "beta-s2", "wolt": "beta"})))
        conn.execute("insert into chats(thread, wolt, data) values(?, ?, ?)",
                     ("g1", "alpha", json.dumps({"members": ["alpha", "beta"], "wolt": "alpha"})))
        conn.execute("insert into chats(thread, wolt, data) values(?, ?, ?)",
                     ("g1_slot", "alpha", json.dumps({"parent": "g1", "session": "alpha-s1", "wolt": "alpha"})))
        conn.execute("insert into chats(thread, wolt, data) values(?, ?, ?)",
                     ("t_frozen", "alpha", json.dumps({"session": "alpha-s1", "wolt": "alpha", "frozen": True})))

    # Post open question card for t1 / alpha-s1 + a second open question + an open Bash permission request
    c1 = phone.chat("t1")
    code_q1 = "1111222233334444"
    code_q2 = "5555666677778888"
    code_perm = "9999aaaabbbbcccc"
    card = phone.said(c1, "Pick a color?", {"via": VIA_PUSH, "push": "question"},
                      extra={"question": {"code": code_q1, "state": "open", "questions": SAMPLE_INPUT["questions"]}})
    req_q1 = WAITING[code_q1] = Request("alpha-s1", "AskUserQuestion", SAMPLE_INPUT, mid=card["id"])
    req_q2 = WAITING[code_q2] = Request("alpha-s1", "AskUserQuestion", SAMPLE_INPUT)
    req_perm = WAITING[code_perm] = Request("alpha-s1", "Bash", {"command": "ls"})
    valid_answers = [{"picked": [0]}, {"picked": [0]}]

    # 1) Wrong DM (different session), group root, group slot, unknown thread, frozen DM -> refused; q1 stays open
    for bad_thread, expected_status in (("t2", 409), ("g1", 404), ("g1_slot", 404), ("nope", 404), ("t_frozen", 409)):
        st, _ = phone.handle_question_reply({
            "thread": bad_thread, "cid": f"iso-{bad_thread}",
            "question_reply": {"code": code_q1, "answers": valid_answers},
        }, "owner@example.com")
        assert st == expected_status
        assert code_q1 in WAITING and req_q1.decision is None
        with phone.db() as conn:
            d = json.loads(conn.execute("select data from messages where id=?", (card["id"],)).fetchone()[0])
            assert d["question"]["state"] == "open"

    # 2) Permission request code cannot be answered through question_reply
    st, _ = phone.handle_question_reply({
        "thread": "t1", "cid": "iso-perm",
        "question_reply": {"code": code_perm, "answers": valid_answers},
    }, "owner@example.com")
    assert st == 409 and code_perm in WAITING and req_perm.decision is None

    # 3) Answering code_q1 answers ONLY q1 and never touches q2 or perm
    st, _ = phone.handle_question_reply({
        "thread": "t1", "cid": "iso-q1-ok",
        "question_reply": {"code": code_q1, "answers": valid_answers},
    }, "owner@example.com")
    assert st == 200
    assert code_q1 not in WAITING and req_q1.decision is not None
    assert code_q2 in WAITING and req_q2.decision is None
    assert code_perm in WAITING and req_perm.decision is None


def test_lost_let_go_race_returns_409_and_closes_card_without_appending(phone, monkeypatch):
    from mirror import Request

    c1 = phone.chat("t1")
    code = "f1e2d3c4b5a69788"
    card = phone.said(c1, "Pick?", {"via": VIA_PUSH, "push": "question"},
                      extra={"question": {"code": code, "state": "open", "questions": SAMPLE_INPUT["questions"]}})
    WAITING[code] = Request("alpha-s1", "AskUserQuestion", SAMPLE_INPUT, mid=card["id"])
    monkeypatch.setattr(phone, "let_go", lambda c: None)  # simulates PostToolUse releasing right before claim
    st, _ = phone.handle_question_reply({
        "thread": "t1", "cid": "lost-race-1",
        "question_reply": {"code": code, "answers": [{"picked": [0]}, {"picked": [0]}]},
    }, "owner@example.com")
    assert st == 409
    with phone.db() as conn:
        d = json.loads(conn.execute("select data from messages where id=?", (card["id"],)).fetchone()[0])
        assert d["question"]["state"] == "closed"
        assert conn.execute("select count(*) from messages where cid=?", ("lost-race-1",)).fetchone() == (0,)


def test_stale_reply_closes_orphaned_open_card(phone):
    c1 = phone.chat("t1")
    orphan_code = "deadbeefcafebabe"
    card = phone.said(c1, "Old question", {"via": VIA_PUSH, "push": "question"},
                      extra={"question": {"code": orphan_code, "state": "open", "questions": []}})
    st, _ = phone.handle_question_reply({
        "thread": "t1", "cid": "stale-1",
        "question_reply": {"code": orphan_code, "answers": [{"picked": [0]}]},
    }, "owner@example.com")
    assert st == 409
    with phone.db() as conn:
        d = json.loads(conn.execute("select data from messages where id=?", (card["id"],)).fetchone()[0])
    assert d["question"]["state"] == "closed"


@pytest.mark.parametrize("same_cid", [True, False])
def test_concurrent_replies_keep_card_answered_and_cid_idempotent(phone, monkeypatch, same_cid):
    from mirror import Request

    c1 = phone.chat("t1")
    code = "a1b2c3d4e5f60718" if same_cid else "b2c3d4e5f6071829"
    card = phone.said(c1, "Pick?", {"via": VIA_PUSH, "push": "question"},
                      extra={"question": {"code": code, "state": "open", "questions": SAMPLE_INPUT["questions"]}})
    WAITING[code] = Request("alpha-s1", "AskUserQuestion", SAMPLE_INPUT, mid=card["id"])

    entered = threading.Event()
    release_first = threading.Event()
    orig_append = phone.append

    def slow_append(*a, **kw):
        entered.set()
        release_first.wait(5)
        return orig_append(*a, **kw)

    monkeypatch.setattr(phone, "append", slow_append)
    res1, res2 = [], []
    payload1 = {"thread": "t1", "cid": f"race-{same_cid}-1",
                "question_reply": {"code": code, "answers": [{"picked": [0]}, {"picked": [0]}]}}
    payload2 = {"thread": "t1", "cid": payload1["cid"] if same_cid else f"race-{same_cid}-2",
                "question_reply": {"code": code, "answers": [{"picked": [0]}, {"picked": [0]}]}}

    t1 = threading.Thread(target=lambda: res1.append(phone.handle_question_reply(payload1, "owner@example.com")))
    t2 = threading.Thread(target=lambda: res2.append(phone.handle_question_reply(payload2, "owner@example.com")))
    t1.start()
    assert entered.wait(5)
    t2.start()
    time.sleep(0.05)  # t2 is waiting on LOCK while t1 is inside append
    release_first.set()
    t1.join(5)
    t2.join(5)

    assert res1[0][0] == 200
    if same_cid:
        assert res2[0][0] == 200 and res2[0][1]["id"] == res1[0][1]["id"]
    else:
        assert res2[0][0] == 409
    with phone.db() as conn:
        d = json.loads(conn.execute("select data from messages where id=?", (card["id"],)).fetchone()[0])
    assert d["question"]["state"] == "answered"


def test_failed_append_restores_waiting_request_and_keeps_card_open(phone, monkeypatch):
    from mirror import Request

    c1 = phone.chat("t1")
    code = "c3d4e5f60718293a"
    card = phone.said(c1, "Pick?", {"via": VIA_PUSH, "push": "question"},
                      extra={"question": {"code": code, "state": "open", "questions": SAMPLE_INPUT["questions"]}})
    req = WAITING[code] = Request("alpha-s1", "AskUserQuestion", SAMPLE_INPUT, mid=card["id"])

    orig_append = phone.append
    boom = {"once": True}

    def flaky_append(*a, **kw):
        if boom["once"]:
            boom["once"] = False
            raise sqlite3.OperationalError("database is locked")
        return orig_append(*a, **kw)

    monkeypatch.setattr(phone, "append", flaky_append)
    payload = {"thread": "t1", "cid": "retry-after-fail",
               "question_reply": {"code": code, "answers": [{"picked": [1]}, {"picked": [1]}]}}
    with pytest.raises(sqlite3.OperationalError):
        phone.handle_question_reply(payload, "owner@example.com")
    assert code in WAITING and not req.done.is_set()
    with phone.db() as conn:
        d = json.loads(conn.execute("select data from messages where id=?", (card["id"],)).fetchone()[0])
    assert d["question"]["state"] == "open"

    st, msg = phone.handle_question_reply(payload, "owner@example.com")
    assert st == 200 and req.done.is_set() and code not in WAITING
    with phone.db() as conn:
        d = json.loads(conn.execute("select data from messages where id=?", (card["id"],)).fetchone()[0])
    assert d["question"]["state"] == "answered"


def test_main_invokes_close_open_questions_on_startup(phone):
    import inspect
    src = inspect.getsource(phone.main)
    assert "close_open_questions()" in src


def test_validate_questions_notes_option_preview_in_description():
    raw = {
        "questions": [{
            "question": "Pick a layout?",
            "options": [
                {"label": "Compact", "description": "Single column", "preview": "+---+\n| A |\n+---+"},
                {"label": "Wide", "preview": "+-----+-----+\n|  A  |  B  |\n+-----+-----+"},
                {"label": "Plain", "description": "No preview", "preview": "   "},
                {"label": "Odd", "preview": 123},
            ],
            "multiSelect": False,
        }]
    }
    spec = validate_questions(raw)
    assert spec is not None
    opts = spec[0]["options"]
    assert opts[0] == {"label": "Compact", "description": "Single column (preview in terminal)"}
    assert opts[1] == {"label": "Wide", "description": "Preview in terminal"}
    assert opts[2] == {"label": "Plain", "description": "No preview"}
    assert opts[3] == {"label": "Odd"}
    assert raw["questions"][0]["options"][0]["label"] == "Compact"


def test_close_question_and_timeout_do_not_downgrade_answered_card(phone, monkeypatch):
    side = phone.permissions_side()
    got = []
    allow_exit = threading.Event()
    req = {"session": "alpha-s1", "hook_event_name": "PermissionRequest",
           "tool_name": "AskUserQuestion", "tool_input": SAMPLE_INPUT}
    t = threading.Thread(target=lambda: got.append(side.event(req, gone=allow_exit.is_set)), daemon=True)
    t.start()
    until = time.time() + 5
    while (not WAITING or not WAITING[next(iter(WAITING))].mid) and time.time() < until:
        time.sleep(0.01)
    code = next(iter(WAITING))
    req = WAITING[code]
    mid = req.mid
    # Simulate an answered card still in DB when Mirror.question() exits on gone() without decision.
    with phone.LOCK, phone.db() as conn:
        phone._set_question_state_conn(conn, "t1", code, "answered", mid)
    allow_exit.set()
    t.join(5)
    assert got == [None] and req.done.is_set()
    phone.close_question("t1", code, mid)
    with phone.db() as conn:
        d = json.loads(conn.execute("select data from messages where id=?", (mid,)).fetchone()[0])
    assert d["question"]["state"] == "answered"


def test_failed_append_does_not_restore_done_request(phone, monkeypatch):
    from mirror import Request
    code = "deadbeef01234567"
    req = Request("alpha-s1", "AskUserQuestion", SAMPLE_INPUT, buttons=True, mid="")
    WAITING[code] = req

    def fail_after_done(*a, **kw):
        req.done.set()
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(phone, "append", fail_after_done)
    payload = {"thread": "t1", "cid": "fail-after-done",
               "question_reply": {"code": code, "answers": [{"picked": [0]}, {"picked": [0]}]}}
    with pytest.raises(sqlite3.OperationalError):
        phone.handle_question_reply(payload, "owner@example.com")
    assert code not in WAITING
