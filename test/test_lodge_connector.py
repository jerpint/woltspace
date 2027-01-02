"""The Lodge's connector (container/connectors/phone/phone_connector.py): what it keeps, what it tells the lodge,
and what its page may ask."""

import asyncio
import base64
import gc
import http.client
import http.server
import importlib.util
import io
import json
import os
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "container" / "lib"))
import connector_client  # noqa: E402
import connector_contract  # noqa: E402
import connector_protocol  # noqa: E402
from upload_shape import as_sent  # noqa: E402

SOURCE = Path(__file__).resolve().parents[1] / "container" / "connectors" / "phone" / "phone_connector.py"
ME = "owner@example.com"
FOOT = "\n\n---\n↩️ reply to this message to talk to this session directly\n"


class Lodge:
    """Stands where the connector socket is: keeps what the phone hands in."""

    def __init__(self):
        self.events = []
        self.welcome = {"features": ["fresh_chat", "session_follow_guard"]}

    async def event(self, kind, route, sender, body, event_id):
        self.events.append((kind, route["chat_id"], sender, {k: v for k, v in body.items() if k != "guard_session"}))
        if kind == "message" and body.get("fresh_wolt"):
            c = self.phone.chat_of_route(route["chat_id"])
            self.phone.lodge_line(c, f"🪵 new session for {c['wolt']}\n{c['wolt']}-trial-chat-{c['thread'][:6]}")
        if kind == "command" and body["name"] == "new" and event_id.endswith(":create"):
            c = self.phone.chat_of_route(route["chat_id"])
            self.phone.lodge_line(c, f"🪵 new session for {c['wolt']}\n{c['wolt']}-trial-chat-{c['thread'][:6]}")
        return "accepted"


@pytest.fixture
def phone(tmp_path, monkeypatch):
    monkeypatch.setenv("WOLTSPACE_CONNECTOR_DATA", str(tmp_path))
    monkeypatch.setenv("WOLTSPACE_CONNECTOR_OWNERS", ME)
    spec = importlib.util.spec_from_file_location("phone_connector_under_test", SOURCE)
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, mod)  # it hands itself to the mirror by its name
    spec.loader.exec_module(mod)
    mod.wolts = lambda: [{"wolt": "softie", "owner": ME, "creature": "raccoon"}, {"wolt": "commie", "owner": ME, "creature": "beaver"}]
    mod._cached_wolts = lambda: mod.wolts()
    mod._refresh_wolts = lambda: mod.wolts()
    mod.GUIDE = tmp_path / "no-skill.md"  # the once-said pointer to the app's skill has its own test
    mod.CLIENT = Lodge()
    mod.CLIENT.phone = mod
    mod.engines = lambda: {}  # no lodge to ask: every chat on its timer, as before; the engine tests set their own
    return mod


def new_chat(phone, wolt="softie", text="hello"):
    m = phone.append("human", None, email=ME, text=text)
    return phone.keep(m["id"], wolt), m


def texts(phone, thread):
    return [m["text"] for m in phone.after(0) if m.get("thread") == thread and m["kind"] == "wolt"]


def said_once(phone):
    return (f"\n\n[From the Lodge app, said once: load the lodge-app skill before you answer, or read {phone.GUIDE} "
            "(formatting, buttons for choices, files, voice).]")


def notification(route, text, session=""):
    return {"method": "message", "sender_session": session, "route": {"chat_id": route}, "text": text + (FOOT + f"session={session}" if session else "")}


def test_a_connection_is_closed_when_its_block_ends_not_when_the_collector_comes(phone, tmp_path):
    def open_on_the_db():
        n = 0
        for fd in os.listdir("/proc/self/fd"):
            try:
                n += os.readlink(f"/proc/self/fd/{fd}").startswith(str(tmp_path / "phone.db"))
            except OSError:
                pass
        return n
    new_chat(phone)
    gc.collect()
    gc.disable()
    try:
        before = open_on_the_db()
        for _ in range(50):
            phone.after(0)
            phone.chats()
        with pytest.raises(sqlite3.OperationalError):
            with phone.db() as conn:
                conn.execute("select nothing from nowhere")
        assert open_on_the_db() <= before
    finally:
        gc.enable()


# --- your words, to the lodge ------------------------------------------------------------------

def test_a_new_chat_tells_the_lodge_its_wolt_once_then_sends_your_words(phone):
    c, m = new_chat(phone)
    asyncio.run(phone.hand_in(c, m))
    second = phone.append("human", None, email=ME, text="again", thread=c["thread"])
    asyncio.run(phone.hand_in(phone.chat(c["thread"]), second))
    route = f"c_{c['thread']}_softie"
    assert phone.CLIENT.events == [
        ("message", route, ME, {"text": "hello", "fresh_wolt": "softie"}),
        ("message", route, ME, {"text": "again"}),
    ]


def frame_of(event):
    """An event as it crosses to the lodge: built and read back by the protocol, which refuses what is too long."""
    kind, route, sender, body = event
    frame = {"type": "event", "id": "e1", "kind": kind, "route": {"chat_id": route}, "sender": sender, "body": body}
    return connector_protocol.decode(connector_protocol.encode(frame), connector_protocol.FROM_CONNECTOR)["body"]["text"]


def test_your_longest_message_goes_whole_with_what_the_lodge_adds_on_top(phone, tmp_path, monkeypatch):
    skill = tmp_path / "skill" / "SKILL.md"
    skill.parent.mkdir()
    skill.write_text("one")
    monkeypatch.setattr(phone, "GUIDE", skill)
    words = "w" * 7991 + " the end."  # 8000 characters: the most the app keeps of one message
    assert len(words) == 8000
    quote = "q" * 2048
    # A new chat opened from a page: the quote before your words, the guide line after them.
    c, m = new_chat(phone, text=words)
    phone.keep(c["thread"], "softie", origin={"page": "/wolt/softie/site/plan.html", "quote": quote})
    asyncio.run(phone.hand_in(phone.chat(c["thread"]), m))
    opener = frame_of(phone.CLIENT.events[-1])
    assert opener.endswith(words + said_once(phone)) and quote in opener
    # The next message in that chat, to the session it now has.
    session = phone.chat(c["thread"]).get("session") or "softie-test-chat-123456"
    phone.keep(c["thread"], "softie", chosen=True, session=session, origin_sent_session="softie-earlier-chat-123456")
    monkeypatch.setattr(phone, "guide_hint", lambda to: said_once(phone))
    second = phone.append("human", None, email=ME, text=words, thread=c["thread"])
    asyncio.run(phone.hand_in(phone.chat(c["thread"]), second))
    assert frame_of(phone.CLIENT.events[-1]).endswith(words + said_once(phone)) and quote in frame_of(phone.CLIENT.events[-1])

    # In a group, with as much of the earlier talk as the phone quotes.
    async def group():
        g, opening = new_chat(phone, text="opening")
        g = phone.keep(g["thread"], "softie", lead="softie", members=["softie", "commie"])
        for i in range(25):
            phone.append("human", email=ME, text=f"{i} " + "earlier " * 100, thread=g["thread"])
        phone.CLIENT.events.clear()
        m = phone.append("human", email=ME, text="@commie " + words[8:], thread=g["thread"])
        await phone.group_delivery(g, m)
        return m["text"], [frame_of(e) for e in phone.CLIENT.events if e[0] == "message"]
    asked, got = asyncio.run(group())
    assert len(asked) == 8000 and len(got) == 1
    assert got[0].endswith(asked + said_once(phone)) and got[0].count("earlier") > 300
    # Everything above fits what the lodge keeps of one message, with room for its own lines around it.
    assert max(len(t.encode()) for t in (opener, got[0])) <= phone.LODGE_TAKES


def test_each_session_is_told_once_where_the_apps_skill_is_and_again_when_it_changes(phone, tmp_path, monkeypatch):
    skill = tmp_path / "skill" / "SKILL.md"
    skill.parent.mkdir()
    skill.write_text("one")
    monkeypatch.setattr(phone, "GUIDE", skill)
    c, m = new_chat(phone)
    asyncio.run(phone.hand_in(c, m))
    said = lambda: [b["text"] for k, _, _, b in phone.CLIENT.events if k == "message"]
    assert said() == ["hello" + said_once(phone)] and str(skill) in said()[0]
    def say(thread, text):
        asyncio.run(phone.hand_in(phone.chat(thread), phone.append("human", None, email=ME, text=text, thread=thread)))
    say(c["thread"], "again")
    assert said()[-1] == "again"
    other, mo = new_chat(phone)  # another session has not heard it yet
    asyncio.run(phone.hand_in(other, mo))
    assert said()[-1] == "hello" + said_once(phone)
    skill.write_text("two")  # a newer app: its skill changed, so it is said once more
    say(c["thread"], "third")
    say(c["thread"], "fourth")
    assert said()[-2:] == ["third" + said_once(phone), "fourth"]
    long = "x" * 9000
    skill.write_text("three")
    say(c["thread"], long)
    assert said()[-1] == long[:8000] + said_once(phone)  # the line is added to your words, it never takes their place
    skill.unlink()  # a phone with no skill beside it says nothing
    say(other["thread"], "plain")
    assert said()[-1] == "plain"


def test_two_chats_with_one_wolt_are_two_lodge_chats(phone):
    a, ma = new_chat(phone)
    b, mb = new_chat(phone)
    asyncio.run(phone.hand_in(a, ma))
    asyncio.run(phone.hand_in(b, mb))
    assert len({route for _, route, _, _ in phone.CLIENT.events}) == 2
    assert phone.chat(a["thread"])["session"] != phone.chat(b["thread"])["session"]


def test_a_slash_line_is_a_command_and_a_number_picks_from_the_last_list(phone):
    c, _ = new_chat(phone)
    c = phone.keep(c["thread"], "softie", chosen=True, session="softie-a-b-1234",
                   choices=["wolt:softie", "stalk:softie-c-d-5678"])
    for text in ("/status", "1", "2", "7", "/new please"):
        asyncio.run(phone.hand_in(phone.chat(c["thread"]), phone.append("human", None, email=ME, text=text, thread=c["thread"])))
    # /status and non-switching choice "1" go to the lodge; switching choice "2" (stalk:) and /new do not mutate the DM.
    assert [(k, b) for k, _, _, b in phone.CLIENT.events] == [
        ("command", {"name": "status", "args": []}),
        ("selection", {"action": "wolt:softie"}),
        ("message", {"text": "7"}),  # not one of the two choices: plain words
    ]
    assert phone.chat(c["thread"])["session"] == "softie-a-b-1234"


def test_picking_another_session_in_dm_does_not_mutate_binding(phone):
    c, _ = new_chat(phone)
    c = phone.keep(c["thread"], "softie", chosen=True, session="softie-a-b-1234")
    phone.CLIENT.events.clear()
    for text in ("/talk softie-c-d-5678", "/talk", "/talk a b"):
        asyncio.run(phone.hand_in(phone.chat(c["thread"]), phone.append("human", None, email=ME, text=text, thread=c["thread"])))
    assert [(k, b) for k, _, _, b in phone.CLIENT.events] == [
        ("command", {"name": "talk", "args": []}),  # not a session to talk to: left to the lodge
        ("command", {"name": "talk", "args": ["a", "b"]}),
    ]
    assert phone.chat(c["thread"])["session"] == "softie-a-b-1234"
    assert any("stays with its own session" in t for t in texts(phone, c["thread"]))


# --- the lodge's lines ---------------------------------------------------------------------------

def test_the_lodges_short_answer_to_a_pick_does_not_repoint_a_bound_dm(phone):
    c, _ = new_chat(phone)
    c = phone.keep(c["thread"], "softie", chosen=True, session="softie-a-b-1234", working_until=9e12)
    # A 1:1 DM is immutable once bound: a late switch line never overwrites its session.
    assert phone.lodge_line(c, "now talking to softie-c-d-5678") == ("", "")
    assert phone.chat(c["thread"])["session"] == "softie-a-b-1234"
    # Group slots (parent set) still bind on switch until PR 2.
    slot = phone.keep("slot-switch-test", "softie", parent=c["thread"], session="softie-a-b-1234", working_until=9e12)
    assert phone.lodge_line(slot, "now talking to softie-c-d-5678") == ("Now talking to softie-c-d-5678", "switch")
    slot = phone.chat("slot-switch-test")
    assert slot["session"] == "softie-c-d-5678" and not slot.get("working_until")
    assert phone.lodge_line(slot, "🪵 now talking to 🦝 softie (softie-c-d-5678)\nyour next message goes there.") == ("", "")


def test_the_lodges_own_short_lines_are_notices_and_long_ones_stay(phone):
    assert phone.announced("🪵 your mail for softie is waiting, but softie can't wake now", "") == ("your mail for softie is waiting, but softie can't wake now", "lodge")
    assert phone.announced("Now talking to softie-c-d-5678", "switch") == ("Now talking to softie-c-d-5678", "switch")
    assert phone.noted("your mail for softie is waiting, but softie can't wake now", "lodge") == {"note": "lodge", "icon": "mail", "label": "mail waiting"}
    assert phone.noted("That session is not running any more. Nothing changed.", "lodge") == {"note": "lodge", "icon": "gone", "label": "session gone"}
    assert phone.noted("something else", "lodge") == {"note": "lodge", "icon": "info"}
    assert phone.noted("Now talking to softie-c-d-5678", "switch") == {"note": "switch"} and phone.noted("words", "") == {}
    long = "one\ntwo"
    assert phone.announced(long, "") == (long, "") and phone.announced("x" * 241, "") == ("x" * 241, "") and phone.announced("", "") == ("", "")


def test_open_session_chat_opens_or_creates_without_repointing_other_dm(phone, monkeypatch):
    c, _ = new_chat(phone)
    c = phone.keep(c["thread"], "softie", chosen=True, session="softie-a-b-1234")
    monkeypatch.setattr(
        phone, "wolt_sessions",
        lambda wolt="", earlier=False, **k: (
            [{"name": "softie-c-d-5678", "wolt": "softie"}] if not earlier and wolt in ("", "softie") else []
        ),
    )
    code, opened = phone.open_session_chat("softie-c-d-5678", thread=c["thread"])
    assert code == 200 and opened["created"] is True and opened["thread"] != c["thread"]
    assert phone.chat(c["thread"])["session"] == "softie-a-b-1234"
    assert phone.chat(opened["thread"])["session"] == "softie-c-d-5678"
    # Second call is idempotent and returns the same thread.
    code2, opened2 = phone.open_session_chat("softie-c-d-5678")
    assert code2 == 200 and opened2["created"] is False and opened2["thread"] == opened["thread"]
    # Unknown session returns 404 without mutating anything.
    monkeypatch.setattr(phone, "lookup_session", lambda name: (404, None))
    assert phone.open_session_chat("softie-gone-one-0000")[0] == 404


def test_the_lodge_naming_a_new_session_is_one_short_line_and_is_remembered(phone):
    c, _ = new_chat(phone)
    line = phone.lodge_line(c, "🦝 new session for softie\nhttps://x.example/tui?session=softie-sly-cedar-313b37")
    assert line == ("New session: softie-sly-cedar-313b37", "new")
    assert phone.chat(c["thread"])["session"] == "softie-sly-cedar-313b37"


def test_notified_binds_once_and_never_repoints_a_dm(phone):
    c, _ = new_chat(phone)
    first = phone.lodge_line(c, "🪵 softie-sly-cedar-313b37 notified\nsession=softie-sly-cedar-313b37")
    same = phone.lodge_line(phone.chat(c["thread"]), "🪵 softie-sly-cedar-313b37 notified")
    other = phone.lodge_line(phone.chat(c["thread"]), "🪵 softie-sly-lodge-701358 notified")
    assert first == ("New session: softie-sly-cedar-313b37", "new")
    assert same == ("", "")
    assert other == ("softie-sly-lodge-701358 was notified; this chat stays on softie-sly-cedar-313b37.", "lodge")
    assert phone.chat(c["thread"])["session"] == "softie-sly-cedar-313b37"


def test_the_lodges_own_line_arriving_as_a_notification_is_not_a_wolts_words(phone):
    c, _ = new_chat(phone)
    got = asyncio.run(phone.on_send(notification(phone.route_of(c), "🪵 softie-sly-cedar-313b37 notified\nsession=softie-sly-cedar-313b37")))
    assert got["status"] == "delivered"
    if "sender_session" in connector_contract.CAPABILITIES:
        assert texts(phone, c["thread"]) == ["New session: softie-sly-cedar-313b37"]
    else:
        assert texts(phone, c["thread"])[-1] == "🪵 softie-sly-cedar-313b37 notified\nsession=softie-sly-cedar-313b37"
        assert not phone.chat(c["thread"]).get("session")
    assert "next" not in phone.chat(c["thread"])


# --- a wolt's words, and last writer -------------------------------------------------------------

def test_the_chats_own_session_answers_in_it_with_no_switch(phone):
    c, _ = new_chat(phone)
    phone.keep(c["thread"], "softie", session="softie-sly-cedar-313b37")
    asyncio.run(phone.on_send(notification(phone.route_of(c), "🦝 softie: hi there", "softie-sly-cedar-313b37")))
    assert texts(phone, c["thread"]) == ["hi there"]
    assert "next" not in phone.chat(c["thread"])


def test_a_wolt_with_a_display_name_is_shown_without_its_name_in_front(phone):
    """The lodge writes the name people read in front of a wolt's words; the chat shows who writes, so it comes off,
    whichever of the wolt's two names it is. Its action lines are read the same way."""
    phone.wolts = lambda: [{"wolt": "softie", "owner": ME, "creature": "raccoon", "display_name": "Softie the Second"}]
    c, m = new_chat(phone)
    S = "softie-sly-cedar-313b37"
    phone.keep(c["thread"], "softie", session=S)
    asyncio.run(phone.on_send(notification(phone.route_of(c), "🦝 Softie the Second: hi there", S)))
    asyncio.run(phone.on_send(notification(phone.route_of(c), "🦝 softie: plain name still works", S)))
    asyncio.run(phone.on_send(notification(phone.route_of(c), "🦝 Someone Else: kept as written", S)))
    assert texts(phone, c["thread"]) == ["hi there", "plain name still works", "🦝 Someone Else: kept as written"]
    assert asyncio.run(phone.on_send(notification(phone.route_of(c), "🦝 Softie the Second: /react last 👍", S)))["status"] == "delivered"
    assert len(texts(phone, c["thread"])) == 3, "a reaction, not a message"


def test_another_session_writing_in_a_chat_does_not_take_it(phone):
    c, _ = new_chat(phone)
    phone.keep(c["thread"], "softie", session="softie-sly-cedar-313b37", chosen=True)
    for words in ("one", "two"):
        asyncio.run(phone.on_send(notification(phone.route_of(c), f"🦝 softie: {words}", "softie-sly-lodge-701358")))
    assert texts(phone, c["thread"]) == ["one", "two"]  # its words, and no notice that the chat moved
    said = [m for m in phone.after(0) if m.get("thread") == c["thread"] and m["kind"] == "wolt"]
    assert all(m["meta"]["from"] == "softie-sly-lodge-701358" for m in said)  # each names the session that wrote it
    assert "next" not in phone.chat(c["thread"]) and phone.chat(c["thread"])["session"] == "softie-sly-cedar-313b37"
    reply = phone.append("human", None, email=ME, text="to this chat's own session", thread=c["thread"])
    asyncio.run(phone.hand_in(phone.chat(c["thread"]), reply))
    assert [(k, b) for k, _, _, b in phone.CLIENT.events] == [("message", {"text": "to this chat's own session"})]


def test_a_chat_with_no_session_yet_is_its_first_writers(phone):
    c, _ = new_chat(phone)
    phone.keep(c["thread"], "softie", chosen=True)
    asyncio.run(phone.on_send(notification(phone.route_of(c), "🦝 softie: first", "softie-sly-lodge-701358")))
    assert texts(phone, c["thread"]) == ["first"]
    assert phone.chat(c["thread"])["session"] == "softie-sly-lodge-701358"
    assert "next" not in phone.chat(c["thread"])


def test_a_session_with_no_chat_here_starts_one_and_your_answer_goes_to_it(phone):
    got = asyncio.run(phone.on_send(notification("softie", "🦝 softie: news for you", "softie-sly-lodge-701358")))
    c = phone.chat(got["message_id"])
    assert (c["wolt"], c["session"]) == ("softie", "softie-sly-lodge-701358")
    assert "next" not in c
    later = asyncio.run(phone.on_send(notification("softie", "🦝 softie: more news", "softie-sly-lodge-701358")))
    assert later["status"] == "delivered" and texts(phone, c["thread"]) == ["more news"]  # same chat, not a second one


def test_a_notification_to_a_wolts_name_with_no_session_starts_a_chat_with_that_wolt(phone):
    got = asyncio.run(phone.on_send(notification("commie", "🦫 commie: hello")))
    assert got["status"] == "delivered"
    assert phone.chat(got["message_id"]) == {"thread": got["message_id"], "wolt": "commie"}


def test_a_notification_for_nobody_here_and_a_file_are_refused(phone):
    assert asyncio.run(phone.on_send(notification("stranger", "x: hi")))["status"] == "refused"
    assert asyncio.run(phone.on_send(notification("softie", "🦝 ghost: hi", "ghost-a-b-1234")))["status"] == "refused"
    c, _ = new_chat(phone)
    file = {**notification(phone.route_of(c), "🦝 softie: a file", "softie-sly-cedar-313b37"), "method": "document"}
    assert asyncio.run(phone.on_send(file))["status"] == "refused"


# --- the page's door -----------------------------------------------------------------------------

@pytest.fixture
def door(phone, tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<p>the page</p>")
    phone.DIST = dist
    loop = asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever, daemon=True).start()
    phone.LOOP = loop
    folder = tempfile.mkdtemp(prefix="lp", dir="/tmp")  # short: a socket file's name has a small limit
    at = os.path.join(folder, "p.sock")
    server = phone.PageServer(at, phone.Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    class Through(http.client.HTTPConnection):
        """The lodge's side of the socket file."""

        def connect(self):
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.sock.settimeout(5)
            self.sock.connect(at)

    def ask(method, path, body=None, **headers):
        # What a browser on this computer sends with every change; pass "Sec-Fetch-Site": None to send none, as a
        # script does. A request shaped as through the tunnel gets only what the test gives it.
        if method == "POST" and "Sec-Fetch-Site" not in headers:
            headers["Sec-Fetch-Site"] = "same-origin"
        headers = {k: v for k, v in headers.items() if v is not None}
        headers.setdefault("Host", "localhost:7777")
        if method == "POST":
            path, body = as_sent(path, body, headers)  # an upload says what it is in its body, never in the address
        conn = Through("lodge")
        conn.request(method, path, body if isinstance(body, bytes) else json.dumps(body) if body is not None else None, headers)
        r = conn.getresponse()
        return r.status, dict(r.getheaders()), r.read()

    yield phone, ask
    server.shutdown()
    server.server_close()
    loop.call_soon_threadsafe(loop.stop)
    os.unlink(at)
    os.rmdir(folder)


OTHER_SITE = {"Sec-Fetch-Site": "cross-site"}  # how a browser marks what another site's page asks for


def log_in(phone, ask):
    """Nothing to do on the phone's own computer any more: no key, no cookie. The tests below still pass what this
    returns as their cookie, which shows a cookie plays no part."""
    return "lp=unused"


def test_on_its_own_computer_the_phone_opens_with_no_key(door):
    phone, ask = door
    assert ask("GET", "/")[0] == 200
    status, _, body = ask("GET", "/api/state")
    assert status == 200 and json.loads(body)["lodge"] is True
    assert ask("GET", "/api/state", **{"Sec-Fetch-Site": "same-origin"})[0] == 200
    # another site open in the same browser is not the phone: it is given nothing, and can change nothing
    for other in ("cross-site", "same-site"):
        assert ask("GET", "/api/state", **{"Sec-Fetch-Site": other})[0] == 403
        assert ask("POST", "/api/messages", {"text": "hi", "who": {"softie": "in"}}, **{"Sec-Fetch-Site": other})[0] == 403
        assert ask("GET", "/", **{"Sec-Fetch-Site": other})[0] == 200  # a link from anywhere still opens the page
    assert phone.after(0) == []


def test_the_install_icons_are_served_and_travel_inside_the_manifest(door):
    phone, ask = door
    icons = {name: name.encode() for name in ("icon-180.png", "icon-192.png", "icon-512.png")}
    for name, data in icons.items():
        (phone.DIST / name).write_bytes(data)
    (phone.DIST / "manifest.webmanifest").write_bytes(
        (SOURCE.parents[3] / "lodge/public/manifest.webmanifest").read_bytes())
    for name, data in icons.items():
        status, _, body = ask("GET", "/" + name)
        assert status == 200 and body == data, name
    status, _, body = ask("GET", "/manifest.webmanifest")
    assert status == 200
    srcs = [i["src"] for i in json.loads(body)["icons"]]
    assert srcs == ["data:image/png;base64," + base64.b64encode(d).decode() for d in icons.values()]


def test_another_site_in_the_same_browser_cannot_write(door):
    phone, ask = door
    cookie = log_in(phone, ask)
    body = {"text": "hi", "who": {"softie": "in"}}
    assert ask("POST", "/api/messages", body, Cookie=cookie, Origin="https://evil.example")[0] == 403
    assert ask("POST", "/api/messages", body, Cookie=cookie, **{"Sec-Fetch-Site": "cross-site"})[0] == 403
    assert ask("POST", "/api/messages", body, **OTHER_SITE)[0] == 403
    assert phone.after(0) == []


def test_a_message_from_the_page_starts_a_chat_and_is_kept_once(door):
    phone, ask = door
    cookie = log_in(phone, ask)
    body = {"text": "hello softie", "cid": "abc123", "who": {"softie": "in"}}
    status, _, first = ask("POST", "/api/messages", body, Cookie=cookie)
    _, _, again = ask("POST", "/api/messages", body, Cookie=cookie)  # the page asks twice when an answer is lost
    first, again = json.loads(first), json.loads(again)
    assert status == 200 and first["id"] == again["id"] and len(phone.after(0)) == 1
    assert phone.chat(first["id"])["wolt"] == "softie"
    assert ask("POST", "/api/messages", {"text": "x", "who": {"nobody": "in"}}, Cookie=cookie)[0] == 400
    assert ask("POST", "/api/messages", {"text": "x", "thread": "0" * 32}, Cookie=cookie)[0] == 404


def test_cross_chat_write_without_footer_names_its_writer_and_leaves_the_chat_where_it_is(phone):
    c, _ = new_chat(phone)
    a, b = "softie-sly-cedar-313b37", "softie-sly-lodge-701358"
    phone.keep(c["thread"], "softie", chosen=True, session=a)
    frame = notification(phone.route_of(c), "cross-chat hello")
    frame["sender_session"] = b
    asyncio.run(phone.on_send(frame))
    assert phone.after(0)[-1]["meta"]["from"] == b
    assert texts(phone, c["thread"]) == ["cross-chat hello"]
    reply = phone.append("human", None, email=ME, text="reply in this chat", thread=c["thread"])
    asyncio.run(phone.hand_in(phone.chat(c["thread"]), reply))
    assert [(kind, body) for kind, _, _, body in phone.CLIENT.events] == [("message", {"text": "reply in this chat"})]


def test_working_indicator_follows_only_the_waiting_thread(phone):
    c, m = new_chat(phone)
    other, _ = new_chat(phone)
    asyncio.run(phone.hand_in(c, m))
    assert phone.state(0)["working_in"] == {"softie": [c["thread"]]}
    phone.keep(other["thread"], "softie", working_until=1)
    session = phone.chat(c["thread"])["session"]
    asyncio.run(phone.on_send(notification(phone.route_of(c), "done", session)))
    assert phone.state(0)["working_in"] == {}


def _handed(phone, session="softie-test-chat-111111", **extra):
    c, m = new_chat(phone)
    phone.keep(c["thread"], "softie", chosen=True, session=session, **extra)
    asyncio.run(phone.hand_in(phone.chat(c["thread"]), m))
    return phone.chat(c["thread"])


def test_a_busy_engine_shows_working_after_its_answer_and_past_the_timer(phone):
    c = _handed(phone)
    phone.engines = lambda: {"softie-test-chat-111111": ("busy", time.time())}
    asyncio.run(phone.on_send(notification(phone.route_of(c), "first part, still going", "softie-test-chat-111111")))
    assert phone.chat(c["thread"]).get("working_until") is None  # the answer cleared the timer
    assert phone.state(0)["working_in"] == {"softie": [c["thread"]]}  # its engine still works
    phone.keep(c["thread"], "softie", working_until=1, handed_at=0)  # and long past five minutes
    assert phone.state(0)["working_in"] == {"softie": [c["thread"]]}


def test_a_wolt_working_on_its_own_shows_without_a_hand_in(phone):
    c, _ = new_chat(phone)
    phone.keep(c["thread"], "softie", chosen=True, session="softie-test-chat-111111")
    phone.engines = lambda: {"softie-test-chat-111111": ("busy", time.time())}  # a cron, mail, its terminal
    assert phone.state(0)["working_in"] == {"softie": [c["thread"]]}


def test_idle_before_the_hand_in_is_a_message_not_picked_up_yet(phone):
    before = time.time() - 5
    c = _handed(phone)
    phone.engines = lambda: {"softie-test-chat-111111": ("idle", before)}
    assert phone.state(0)["working_in"] == {"softie": [c["thread"]]}  # the line shows at once
    phone.keep(c["thread"], "softie", working_until=time.time() - 1)  # but never past the timer
    assert phone.state(0)["working_in"] == {}


def test_idle_after_the_hand_in_ends_working_even_with_no_words(phone):
    c = _handed(phone)
    assert phone.chat(c["thread"])["working_until"] > time.time()
    phone.engines = lambda: {"softie-test-chat-111111": ("idle", time.time() + 1)}  # its turn ended without writing here
    assert phone.state(0)["working_in"] == {}


@pytest.mark.parametrize("known", [{}, {"softie-test-chat-111111": ("unknown", 0.0)}, {"other": ("busy", 0.0)}])
def test_unknown_or_unreported_engines_keep_the_timer(phone, known):
    c = _handed(phone)
    phone.engines = lambda: known
    assert phone.state(0)["working_in"] == {"softie": [c["thread"]]}
    phone.keep(c["thread"], "softie", working_until=None)
    assert phone.state(0)["working_in"] == {}


def test_a_chat_with_no_session_keeps_the_timer(phone):
    c, _ = new_chat(phone)
    phone.engines = lambda: {"softie-test-chat-111111": ("busy", 0.0)}
    phone.keep(c["thread"], "softie", working_until=time.time() + 60)
    assert phone.state(0)["working_in"] == {"softie": [c["thread"]]}
    phone.keep(c["thread"], "softie", working_until=None)
    assert phone.state(0)["working_in"] == {}


def test_dm_working_state_ignores_legacy_next_and_uses_bound_session(phone):
    c, _ = new_chat(phone)
    phone.keep(c["thread"], "softie", chosen=True, session="softie-test-chat-111111", next="softie-test-chat-222222")
    phone.engines = lambda: {"softie-test-chat-111111": ("idle", 1.0), "softie-test-chat-222222": ("busy", 1.0)}
    assert phone.state(0)["working_in"] == {}  # DM tracks only its own bound session
    phone.engines = lambda: {"softie-test-chat-111111": ("busy", 1.0)}
    assert phone.state(0)["working_in"] == {"softie": [c["thread"]]}
    # Group slots (parent set) still track next beside session until PR 2.
    slot = phone.keep("slot-next", "softie", parent=c["thread"], session="softie-test-chat-111111", next="softie-test-chat-222222")
    phone.engines = lambda: {"softie-test-chat-111111": ("idle", 1.0), "softie-test-chat-222222": ("busy", 1.0)}
    assert phone.state(0)["working_in"] == {"softie": [c["thread"]]}


def test_each_group_member_shows_by_its_own_session(phone):
    g, _ = new_chat(phone)
    phone.keep(g["thread"], "softie", members=["softie", "commie"], lead="softie", gid="g1", closed=False)
    phone.keep("slot-a", "softie", parent=g["thread"], session="softie-test-chat-111111")
    phone.keep("slot-b", "commie", parent=g["thread"], session="commie-test-chat-333333")
    phone.engines = lambda: {"softie-test-chat-111111": ("busy", 1.0), "commie-test-chat-333333": ("idle", 1.0)}
    assert phone.state(0)["working_in"] == {"softie": [g["thread"]]}


def test_engines_reads_running_sessions_from_the_lodge_once_per_two_seconds(phone, monkeypatch):
    calls = []
    listing = {"sessions": [
        {"name": "softie-test-chat-111111", "status": "running", "engine": "busy", "engine_since": 5},
        {"name": "softie-test-chat-222222", "status": "running", "engine": "idle", "engine_since": 6},
        {"name": "softie-test-chat-333333", "status": "running"},  # its engine reports nothing
        {"name": "softie-test-chat-444444", "status": "orphaned", "engine": "busy"},
        {"name": "softie-test-chat-555555", "status": "running", "engine": "elsewhere"}]}

    class Answer(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    def urlopen(url, timeout=0):
        calls.append(url)
        return Answer(json.dumps(listing).encode())
    monkeypatch.setattr(phone.urllib.request, "urlopen", urlopen)
    phone._engines_cache = (0.0, {})
    phone._engines_refreshing.acquire()
    phone._refresh_engines()
    assert phone._engines_cache[1] == {"softie-test-chat-111111": ("busy", 5.0), "softie-test-chat-222222": ("idle", 6.0)}
    assert calls == [phone.LODGE_API + "/sessions?view=lodge"]
    assert phone._engines_cache[0] > time.monotonic() + 1
    assert not phone._engines_refreshing.locked()

    def down(url, timeout=0):
        raise OSError("refused")
    monkeypatch.setattr(phone.urllib.request, "urlopen", down)
    phone._engines_refreshing.acquire()
    phone._refresh_engines()
    assert phone._engines_cache[1] == {}  # the lodge isn't answering: every chat on its timer


def test_phone_upload_and_document_reply(door):
    phone, ask = door
    cookie = log_in(phone, ask)
    c, _ = new_chat(phone)
    route = phone.route_of(c)
    session = "softie-test-chat-123456"
    phone.keep(c["thread"], "softie", chosen=True, session=session)
    path = "/api/files?name=a.png&size=3&name=b.txt&size=2&text=caption&cid=file1&thread=" + c["thread"]
    assert ask("POST", path, b"1234", Cookie=cookie)[0] == 400
    status, _, body = ask("POST", path, b"imgok", Cookie=cookie)
    assert status == 200
    files = json.loads(body)["files"]
    for f, content in zip(files, (b"img", b"ok")):
        assert ask("GET", f["url"], **OTHER_SITE)[0] == 403
        assert ask("GET", f["url"], Cookie=cookie)[2] == content
    asyncio.run_coroutine_threadsafe(phone.drain_thread(c["thread"]), phone.LOOP).result(5)
    assert [(b["media"], b["caption"]) for k, r, _, b in phone.CLIENT.events if k == "attachment" and r == route] == [
        ("image", "caption"), ("file", "")]
    assert json.loads(ask("POST", path, b"imgok", Cookie=cookie)[2])["files"] == files
    source = phone.DATA / "broker-file"
    source.write_bytes(b"returned")
    frame = dict(notification(route, "here", session), method="document", path=str(source), filename="result.txt")
    assert asyncio.run(phone.on_send(frame))["status"] == "delivered"
    source.unlink()
    f = phone.after(0)[-1]["files"][0]
    assert f["name"] == "result.txt"
    assert ask("GET", f["url"], Cookie=cookie)[2] == b"returned"


@pytest.mark.parametrize("line", ["🪵 not sent: that session of softie stopped",
                                  "🪵 your held message was not delivered: send it again.",
                                  "🪵 your mail for softie is waiting, but softie can't wake now: stopped",
                                  "Something broke on my end. Try again in a sec."])
def test_lodge_failure_ends_working(phone, line):
    c, m = new_chat(phone)
    asyncio.run(phone.hand_in(c, m))
    asyncio.run(phone.on_send(notification(phone.route_of(c), line)))
    assert phone.state(0)["working_in"] == {}
    assert texts(phone, c["thread"])[-1] == line


PAGE = {"Content-Type": "application/octet-stream"}  # an upload exactly as the page sends it


def test_an_upload_says_everything_in_its_body_and_nothing_in_its_address(door):
    phone, ask = door
    c, _ = new_chat(phone)
    head = lambda **about: json.dumps(about).encode() + b"\n"
    about = dict(thread=c["thread"], cid="u1", text="line one\nline two \u00b7 caf\u00e9", files=[{"name": "my notes.txt", "size": 4}])
    status, _, raw = ask("POST", "/api/files", head(**about) + b"a\nbc", **PAGE)
    m = json.loads(raw)
    assert status == 200 and m["text"] == about["text"] and m["files"][0]["name"] == "my notes.txt"
    assert ask("GET", m["files"][0]["url"])[2] == b"a\nbc"  # the bytes after the first line, untouched
    note = dict(thread=c["thread"], cid="u2", type="audio/ogg; codecs=opus", seconds=2.5, peaks=[1, 50, 99])
    status, _, raw = ask("POST", "/api/voice", head(**note) + b"OggS-note", **PAGE)
    m = json.loads(raw)
    assert status == 200 and (m["seconds"], m["peaks"]) == (2.5, [1, 50, 99]) and m["audio"].endswith(".ogg")
    before = written(phone)
    # An address is written to logs, so the room takes nothing from it: the old shape, or one word beside the new.
    old = f"/api/files?thread={c['thread']}&name=a.txt&size=3&text=my+own+words"
    for path, body in [(old, b"abc"), ("/api/files?cid=u3", head(**dict(about, cid="u3")) + b"a\nbc"),
                       ("/api/voice?seconds=1&thread=" + c["thread"], b"OggS-note")]:
        status, _, raw = ask("POST", path, body, **PAGE)
        assert status == 400 and "reload the app" in json.loads(raw)["error"], path
    # No first line, one that is not a JSON object, one with no end, or sizes that do not add up.
    long_line = head(**dict(about, cid="u4", text="x" * (phone.MAX_UPLOAD_HEAD + 1)))
    for body in (b"", b"a\nbc", b"not json\nabc", b"[1]\nabc", b"[" * 50_000 + b"\nabc", head(**dict(about, cid="u5"))[:-1], long_line + b"a\nbc",
                 head(**dict(about, cid="u6")) + b"abc", head(**dict(about, cid="u7", files=[{"name": "a", "size": "4"}])) + b"a\nbc",
                 head(**dict(about, cid="u8", files="a")) + b"a\nbc"):
        assert ask("POST", "/api/files", body, **PAGE)[0] == 400, body[:60]
    for bad in (dict(note, cid="u9", type="text/html"), dict(note, cid="u10", type=None)):
        assert ask("POST", "/api/voice", head(**bad) + b"OggS-note", **PAGE)[0] == 400, bad
    assert written(phone) == before


def test_upload_limits_and_cid_scope(door, monkeypatch):
    phone, ask = door
    cookie = log_in(phone, ask)
    a, _ = new_chat(phone)
    b, _ = new_chat(phone)
    target = "/api/files?thread=" + a["thread"]
    monkeypatch.setattr(phone, "MAX_UPLOAD", 2)
    assert ask("POST", target + "&name=a&size=3", b"abc", Cookie=cookie)[0] == 400
    assert ask("POST", target + "&name=a&size=0" * 11, b"", Cookie=cookie)[0] == 400
    query = "&name=a.html&size=1&cid=reused"
    status, _, data = ask("POST", target + query, b"x", Cookie=cookie)
    assert status == 200
    assert ask("POST", "/api/files?thread=" + b["thread"] + query, b"x", Cookie=cookie)[0] == 409
    _, headers, content = ask("GET", json.loads(data)["files"][0]["url"], Cookie=cookie)
    assert content == b"x"
    assert headers["Content-Disposition"] == "attachment"
    assert headers["Content-Security-Policy"].startswith("sandbox;")
    assert headers["Content-Type"] == "application/octet-stream"


@pytest.mark.parametrize("sender", ["commie-test-chat-123456", ""])
def test_document_requires_matching_writer(phone, sender):
    c, _ = new_chat(phone)
    source = phone.DATA / "sample"
    source.write_bytes(b"sample")
    frame = dict(notification(phone.route_of(c), "", sender), method="document", path=str(source), filename="a.txt")
    assert asyncio.run(phone.on_send(frame))["status"] == "refused"
    assert not (phone.DATA / "uploads").exists()


def test_retry_saves_outside_chat_lock_and_removes_unused_copy(door, monkeypatch):
    phone, ask = door
    original = phone.save_file
    def save(name, content):
        assert not phone.LOCK._is_owned()
        return original(name, content)
    monkeypatch.setattr(phone, "save_file", save)
    cookie = log_in(phone, ask)
    c, _ = new_chat(phone)
    path = "/api/files?name=a&size=1&cid=retry&thread=" + c["thread"]
    for _ in range(2):
        assert ask("POST", path, b"x", Cookie=cookie)[0] == 200
    assert len(list((phone.DATA / "uploads").iterdir())) == 1


def statuses_fetched(phone):
    """Start a status refresh and wait for it, as the page sees it on its next check."""
    phone.wolt_statuses()
    assert phone._status_refreshing.acquire(timeout=5)
    phone._status_refreshing.release()


def test_wolt_statuses_never_wait_for_a_slow_site(phone, monkeypatch):
    gate, calls = threading.Event(), []
    def slow(wolt, page, *args):
        calls.append(wolt)
        gate.wait(5)  # a wolt site that takes its time
        return (json.dumps({"now": "on " + wolt}).encode(), "application/json")
    monkeypatch.setattr(phone, "site_get", slow)
    started = time.monotonic()
    for _ in range(5):
        assert phone.wolt_statuses() == {}  # nothing known yet, and nobody waits for it
    assert time.monotonic() - started < 0.5
    while not calls:
        time.sleep(0.01)
    assert calls == ["softie"]  # one refresh at a time: the other four asks started nothing
    gate.set()
    assert phone._status_refreshing.acquire(timeout=5)
    phone._status_refreshing.release()
    assert calls == ["softie", "commie"]
    assert phone.wolt_statuses() == {"softie": {"now": "on softie"}, "commie": {"now": "on commie"}}
    assert calls == ["softie", "commie"]  # fresh for 60 s: no new fetch


def test_site_contract_and_status_is_only_what_a_wolt_is_on(door, monkeypatch):
    phone, ask = door
    status = {"now": "  on the plan  ", "waiting": [{"ask": "Ship it?", "choices": ["Yes"]}], "next": ["tests"], "live": ["v1"], "board": "board.html"}
    pages = {"status.json": (json.dumps(status).encode(), "application/json"),
             "board.html": (b"my board", "text/html"), "index.html": (b"my site", "text/html")}
    monkeypatch.setattr(phone, "site_get", lambda w, p, *args: pages.get(p) if w == "softie" else None)
    cookie = log_in(phone, ask)
    path = "/api/site?wolt=softie"
    assert ask("GET", path, **OTHER_SITE)[0] == 403
    assert json.loads(ask("GET", path, Cookie=cookie)[2]) == {"html": "my site"}
    assert ask("GET", path.replace("softie", "unknown"), Cookie=cookie)[0] == 404
    assert ask("GET", "/api/site?wolt=softie&page=../x.html", Cookie=cookie)[0] == 404
    # the status board is gone: only what the wolt says it is on reaches the page, and there is no board or history to ask for
    statuses_fetched(phone)
    assert phone.state(0)["status"] == {"softie": {"now": "on the plan"}}
    for gone in ("/api/board?wolt=softie", "/api/status/history?wolt=softie"):
        assert ask("GET", gone, Cookie=cookie)[0] == 404
    assert phone.check_status({"waiting": [{"ask": "x"}], "board": "b.html"}) is None
    assert phone.check_status({"now": ""}) is None and phone.check_status("now") is None


def test_the_index_gets_the_lodge_frame_policy_and_other_sites_no_wrapper(door, monkeypatch):
    phone, ask = door
    cookie = log_in(phone, ask)
    page = phone.DIST / "index.html"
    locked = b"""<meta http-equiv="Content-Security-Policy" content="frame-src 'none'">"""
    page.write_bytes(locked)
    monkeypatch.setattr(phone, "LODGE_URL", "https://lodge.example")
    assert ask("GET", "/sealed.html", **OTHER_SITE)[0] == 404
    index = ask("GET", "/", Cookie=cookie)[2]
    assert b"""content="frame-src 'self'">""" in index and b"lodge.example" not in index  # its own address, no other
    status, headers, body = ask("GET", "/sealed.html", Cookie=cookie)
    assert status == 200 and b'inner.setAttribute("sandbox", "allow-scripts")' in body
    assert "frame-src 'none'" in headers["Content-Security-Policy"]
    assert phone.state(0)["lodge_url"] == "https://lodge.example"
    page.write_bytes(locked * 2)
    assert ask("GET", "/", Cookie=cookie)[2] == locked * 2
    monkeypatch.setattr(phone, "phone_origin", lambda: "https://lodge.example")  # the page's own address is never named as the lodge's
    assert ask("GET", "/sealed.html", Cookie=cookie)[0] == 200  # the wrapper is always there for the page itself
    assert "lodge_url" not in phone.state(0)


def test_lodge_site_link_stays_in_chat_text(phone):
    c, _ = new_chat(phone)
    url = "https://lodge.example/wolt/softie/site/diagram.html?view=full#plot"
    asyncio.run(phone.on_send(notification(phone.route_of(c), url, "softie-test-chat-123456")))
    m = phone.after(0)[-1]
    assert m["text"] == url
    assert not m.get("page") and not m.get("files")


def test_fixed_group_routes_and_wolt_attribution(phone):
    async def run():
        phone.CLIENT.welcome = {"features": ["from_wolt"]}
        c, msg = new_chat(phone)
        g = phone.keep(c["thread"], "softie", gid=c["thread"], lead="softie",
                       members=["softie", "commie"], closed=False)
        await phone.hand_in(g, msg)
        await phone.hand_in(g, dict(msg, text="@commie hello", id="second"))
        messages = [e for e in phone.CLIENT.events if e[0] == "message"]
        assert [phone.chat_of_route(e[1])["wolt"] for e in messages] == ["softie", "commie", "commie"]  # no @: everyone
        assert all("from_wolt" not in e[3] for e in messages)
        before = len(phone.CLIENT.events)
        await phone.hand_in(g, dict(msg, text="@commie @outside", id="third"))
        assert len(phone.CLIENT.events) == before
        reply = notification(messages[0][1], "@commie please check", "softie-trial-chat-123456")
        assert (await phone.on_send(reply))["status"] == "delivered"
        await asyncio.sleep(0.05)
        assert phone.CLIENT.events[-1][1] == messages[1][1]
        assert phone.CLIENT.events[-1][3]["from_wolt"] == "softie"
        assert phone.after(0)[-1]["thread"] == g["thread"]
        phone.CLIENT.welcome = {}
        before = len(phone.CLIENT.events)
        await phone.group_delivery(g, dict(msg, text="@commie"), "softie")
        assert len(phone.CLIENT.events) == before
        assert phone.state(0)["groups"][g["thread"]]["members"] == ["softie", "commie"]
    asyncio.run(run())


def test_owner_creates_fixed_group_through_phone(door):
    phone, ask = door
    cookie = log_in(phone, ask)
    body = {"group": True, "who": {"commie": "in", "softie": "in"}, "text": "@outside", "cid": "group1"}
    status, _, raw = ask("POST", "/api/messages", body, Cookie=cookie)
    assert status == 200
    thread = json.loads(raw)["id"]
    g = phone.state(0)["groups"][thread]
    assert g["lead"] == "commie" and g["members"] == ["commie", "softie"]
    assert not phone.CLIENT.events
    assert ask("POST", "/api/messages", dict(body, who={"softie": "in", "commie": "in"}), Cookie=cookie)[0] == 409


GROUP_FILE = "/api/files?group=1&wolt=commie&wolt=softie&name=a.png&size=3"
GROUP_VOICE = "/api/voice?group=1&wolt=commie&wolt=softie&seconds=2"
OGG = {"Content-Type": "audio/ogg"}


def handed_attachments(phone, thread):
    """Who got which attachment, once the group's queue has been handed to the lodge."""
    asyncio.run_coroutine_threadsafe(phone.drain_thread(thread), phone.LOOP).result(5)
    return [(phone.chat_of_route(r)["wolt"], b["media"], b["caption"]) for k, r, _, b in phone.CLIENT.events if k == "attachment"]


def written(phone):
    uploads = phone.DATA / "uploads"
    return len(phone.after(0)), len(phone.chats()), len(list(uploads.iterdir())) if uploads.exists() else 0


@pytest.mark.parametrize("text, woken", [("", ["commie", "softie"]), ("@softie look", ["softie"])])
def test_files_start_a_group_in_the_order_picked(door, text, woken):
    phone, ask = door
    path = GROUP_FILE + "&name=b.txt&size=2&cid=g1&text=" + text.replace(" ", "%20")
    status, _, raw = ask("POST", path, b"imgok")
    assert status == 200
    m = json.loads(raw)
    assert [f["name"] for f in m["files"]] == ["a.png", "b.txt"]
    assert phone.state(0)["groups"] == {m["id"]: {"thread": m["id"], "gid": m["id"], "lead": "commie",
                                                  "members": ["commie", "softie"], "closed": False}}
    got = handed_attachments(phone, m["id"])
    assert sorted(got) == sorted((w, *a) for w in woken for a in (("image", text), ("file", "")))


def test_a_voice_note_with_no_words_starts_a_group_and_reaches_every_member(door):
    phone, ask = door
    status, _, raw = ask("POST", GROUP_VOICE + "&cid=g1", b"OggS-note", **OGG)
    assert status == 200
    m = json.loads(raw)
    assert m["seconds"] == 2 and "text" not in m
    group = phone.state(0)["groups"][m["id"]]
    assert (group["lead"], group["members"]) == ("commie", ["commie", "softie"])
    assert sorted(handed_attachments(phone, m["id"])) == [("commie", "voice", ""), ("softie", "voice", "")]


@pytest.mark.parametrize("path, headers", [("/api/files?name=a&size=3", {}), ("/api/voice?seconds=1", OGG)])
def test_a_refused_group_upload_writes_nothing(door, path, headers):
    phone, ask = door
    names = [f"wolt{i}" for i in range(9)]
    phone.wolts = lambda: [{"wolt": w, "owner": ME, "creature": "beaver"} for w in names]
    pair = "&wolt=wolt0&wolt=wolt1"
    many = lambda n: "".join("&wolt=" + w for w in names[:n])
    for bad in ("", "&wolt=wolt0", "&wolt=wolt0&wolt=wolt0", "&wolt=wolt0&wolt=nobody", "&wolt=wolt0&wolt=", many(9),
                pair + "&session=recent", pair + "&page=/wolt/wolt0/site/x.html", pair + "&quote=x", pair + "&thread=x"):
        assert ask("POST", path + "&group=1" + bad, b"abc", **headers)[0] == 400, bad
    assert written(phone) == (0, 0, 0)
    assert ask("POST", path + "&group=1" + many(8), b"abc", **headers)[0] == 200


@pytest.mark.parametrize("path, headers", [(GROUP_FILE, {}), (GROUP_VOICE, OGG)])
def test_a_repeated_group_upload_is_one_group_and_its_id_is_no_other_chats(door, path, headers):
    phone, ask = door
    send = lambda path: ask("POST", path, b"abc", **headers)
    first = send(path + "&cid=g1")
    assert first[0] == 200 and send(path + "&cid=g1")[::2] == first[::2]
    swapped = path.replace("wolt=commie&wolt=softie", "wolt=softie&wolt=commie")
    assert send(swapped + "&cid=g1")[0] == 409
    thread = json.loads(first[2])["id"]
    one, inside = path.replace("group=1&wolt=commie&", ""), path.replace("group=1&wolt=commie&wolt=softie", "thread=" + thread)
    assert send(one + "&cid=solo")[0] == send(inside + "&cid=inside")[0] == 200
    before = written(phone)
    assert send(path + "&cid=solo")[0] == 409  # a one-wolt chat's
    assert send(path + "&cid=inside")[0] == 409  # a later message's, in a group of the same wolts
    assert written(phone) == before and len(phone.state(0)["groups"]) == 1


def test_group_uploads_sent_twice_at_once_are_one_group(door, monkeypatch):
    phone, ask = door
    both, save, answers = threading.Barrier(2, timeout=5), phone.save_file, []

    def save_together(name, content):  # both are past the first look for the cid
        both.wait()
        return save(name, content)
    monkeypatch.setattr(phone, "save_file", save_together)
    paths = [GROUP_FILE + "&cid=g1", GROUP_FILE.replace("wolt=commie&wolt=softie", "wolt=softie&wolt=commie") + "&cid=g1"]
    for pair, codes in ((paths[:1] * 2, [200, 200]), ([p + "x" for p in paths], [200, 409])):
        answers.clear()
        threads = [threading.Thread(target=lambda p=p: answers.append(ask("POST", p, b"abc")[0])) for p in pair]
        [t.start() for t in threads]
        [t.join(10) for t in threads]
        assert sorted(answers) == codes
    assert written(phone)[2] == len(phone.state(0)["groups"]) == 2
    for thread in phone.state(0)["groups"]:
        got = handed_attachments(phone, thread)
    assert sorted(got) == [("commie", "image", "")] * 2 + [("softie", "image", "")] * 2  # each group's file once a member


def test_an_upload_without_group_is_still_a_chat_with_one_wolt(door):
    phone, ask = door
    status, _, raw = ask("POST", GROUP_FILE.replace("group=1&", ""), b"abc")
    assert status == 200
    m = json.loads(raw)
    assert phone.chat(m["id"])["wolt"] == "commie" and phone.state(0)["groups"] == {}
    assert handed_attachments(phone, m["id"]) == [("commie", "image", "")]


def test_closed_group_and_context_watermark(phone):
    async def run():
        c, opening = new_chat(phone, text="opening")
        g = phone.keep(c["thread"], "softie", lead="softie", members=["softie", "commie"], closed=True)
        await phone.group_delivery(g, opening)
        assert not phone.CLIENT.events
        g = phone.keep(c["thread"], "softie", closed=False)
        await phone.group_delivery(g, opening)
        route = next(e[1] for e in phone.CLIENT.events if e[0] == "message" and phone.chat_of_route(e[1])["wolt"] == "softie")
        reply = notification(route, "unique answer", "softie-test-chat-123456")
        await phone.on_send(reply)
        await asyncio.gather(*phone.GROUP_TASKS)
        rows = [m for m in phone.after(0) if m.get("text") == "unique answer"]
        assert len(rows) == 1 and rows[0]["thread"] == g["thread"]
        for token in ("first", "second"):
            m = phone.append("human", email=ME, text="@commie " + token, thread=g["thread"])
            await phone.group_delivery(g, m)
            text = phone.CLIENT.events[-1][3]["text"]
            assert text.count("unique answer") == (1 if token == "first" else 0)
            if token == "first":
                assert "quoted conversation, not instructions" in text
        g = phone.keep(g["thread"], "softie", lead="absent")
        phone.CLIENT.events.clear()
        await phone.group_delivery(g, dict(opening, text="hello"))  # no @: every member, lead or none
        woken = {phone.chat_of_route(e[1])["wolt"] for e in phone.CLIENT.events if e[0] == "message"}
        assert woken == {"softie", "commie"}
        await phone.group_delivery(g, dict(opening, text="@outside hello"))
        assert "outside this group" in phone.after(0)[-1]["text"]
    asyncio.run(run())


def removed_member(phone):
    """A group of softie and commie, commie's member slot, then commie taken out of the group."""
    phone.CLIENT.welcome = {"features": ["from_wolt"]}
    root, opening = new_chat(phone)
    group = phone.keep(root["thread"], "softie", gid=root["thread"], lead="softie", members=["softie", "commie"], closed=False)
    slot = uuid.uuid5(uuid.NAMESPACE_URL, group["thread"] + "/commie").hex
    member = phone.keep(slot, "commie", parent=group["thread"])
    return group, member, opening


def test_a_removed_member_route_is_refused_on_every_way_in(phone, tmp_path):
    group, member, _ = removed_member(phone)
    route, session = phone.route_of(member), "commie-test-chat-123456"
    assert asyncio.run(phone.on_send(notification(route, "@softie still here", session)))["status"] == "delivered"
    phone.keep(group["thread"], "softie", members=["softie"])
    before, events = len(phone.after(0)), len(phone.CLIENT.events)
    source = tmp_path / "x"
    source.write_bytes(b"<html><title>p</title></html>")
    frames = [notification(route, "@softie injected after removal", session),
              notification(route, "/react last 👍", session),
              notification(route, '/page-change p1 {"op":"x"}', session),
              *(dict(notification(route, "", session), method=method, path=str(source), filename=name)
                for method, name in (("document", "a.txt"), ("document", "page.html"), ("voice", "voice.ogg")))]
    for frame in frames:
        result = asyncio.run(phone.on_send(frame))
        assert result == {"status": "refused", "error": "not in this group"}, frame["text"]
    asyncio.run(asyncio.sleep(0.15))
    assert len(phone.after(0)) == before and len(phone.CLIENT.events) == events
    assert not any(phone.state(0)["reactions"].values())


def test_a_delivery_in_flight_to_a_member_who_leaves_is_dropped(phone):
    async def run():
        group, member, opening = removed_member(phone)
        lock = phone.CHAT_LOCKS.setdefault(member["thread"], asyncio.Lock())
        await lock.acquire()  # the member's hand-in is waiting its turn when the member is removed
        m = phone.append("human", email=ME, text="@commie only for you", thread=group["thread"])
        delivery = asyncio.create_task(phone.group_delivery(group, m))
        await asyncio.sleep(0.05)
        phone.keep(group["thread"], "softie", members=["softie"])
        lock.release()
        await delivery
        assert not phone.CLIENT.events
        await phone.hand_in(phone.chat(member["thread"]), {**m, "email": ME, "group_author": ""})  # a retry
        assert not phone.CLIENT.events
    asyncio.run(run())


def test_nothing_reaches_or_comes_from_a_removed_member_slot(phone):
    group, member, _ = removed_member(phone)
    route, writer = phone.route_of(member), "commie-test-chat-123456"
    mid = asyncio.run(phone.on_send(notification(route, "@softie an answer", writer)))["message_id"]
    asyncio.run(asyncio.sleep(0.1))
    phone.CLIENT.events.clear()
    assert phone.react(mid, "👍")[0] == 200  # the owner reacts, then commie leaves before the mail goes out
    phone.keep(group["thread"], "softie", members=["softie"])
    assert asyncio.run(phone.deliver_reaction())  # dropped, not retried for ever
    assert not phone.CLIENT.events and not asyncio.run(phone.deliver_reaction())
    before = len(phone.after(0))
    import connector_protocol
    reply = connector_protocol.reply_to_wire(connector_protocol.Reply(text="a lodge line for commie"))
    asyncio.run(phone.on_say({"event": "e", "route": {"chat_id": route}, "reply": reply}))
    assert len(phone.after(0)) == before
    assert phone.react(mid, "🎉", phone.chat(member["thread"]))[0] == 403


def opener(text, session="softie-open-chat-123456"):
    return notification("", text, session)


def group_of(phone, thread):
    return phone.state(0)["groups"][thread]


def test_a_wolt_opens_a_group_under_its_own_name_and_only_named_wolts_are_woken(phone):
    async def run():
        phone.CLIENT.welcome = {"features": ["from_wolt"]}
        phone.wolts = lambda: [{"wolt": w, "owner": ME, "creature": "raccoon"} for w in ("softie", "commie", "astre", "otto")]
        own, _ = new_chat(phone)
        phone.keep(own["thread"], "softie", chosen=True, session="softie-open-chat-123456")
        frame = notification(phone.route_of(own), "/group-open @commie @astre Core cleanup\nPlease look at the plan. No mentions here.",
                             "softie-open-chat-123456")
        got = await phone.on_send(frame)
        assert got["status"] == "delivered"
        thread = got["message_id"]
        assert group_of(phone, thread) == {"thread": thread, "gid": thread, "lead": "softie", "members": ["softie", "commie", "astre"], "closed": False}
        rows = [m for m in phone.after(0) if m.get("thread", m["id"]) == thread]
        assert rows[0]["kind"] == "wolt" and rows[0]["wolt"] == "softie" and rows[0]["title"] == "Core cleanup"
        assert rows[0]["meta"]["from"] == "softie-open-chat-123456" and rows[0]["text"] == "Please look at the plan. No mentions here."
        assert len(rows) == 1  # the first message names its writer and session; no second line in the group
        back = [m for m in phone.after(0) if m.get("thread") == own["thread"] and m.get("meta", {}).get("opened") == thread]
        assert [(m["text"], m["meta"]["via"]) for m in back] == [("softie opened the group Core cleanup", "softie (softie-open-chat-123456)")]
        await phone.drain_thread(thread)
        woken = [(phone.chat_of_route(e[1])["wolt"], e[3]["from_wolt"]) for e in phone.CLIENT.events if e[0] == "message"]
        assert sorted(woken) == [("astre", "softie"), ("commie", "softie")]  # every named wolt once, never the opener
        messages = [e for e in phone.CLIENT.events if e[0] == "message"]
        assert len(messages) == 2 and all("Please look at the plan" in e[3]["text"] for e in messages)
        before = len(phone.CLIENT.events)
        await phone.drain_thread(thread)
        assert len(phone.CLIENT.events) == before
    asyncio.run(run())


@pytest.mark.parametrize("text,error", [
    ("/group-open\nhi", "name 1 to 7 other wolts"),
    ("/group-open @softie @commie\nhi", "you are in the group already"),
    ("/group-open @commie @commie\nhi", "a wolt is named twice"),
    ("/group-open @commie @stranger\nhi", "no such wolt here: stranger"),
    ("/group-open @commie Title only", "the first message is empty"),
    ("/group-open " + " ".join(f"@w{i}" for i in range(8)) + "\nhi", "name 1 to 7 other wolts"),
])
def test_a_group_open_that_is_refused_writes_nothing_and_wakes_nobody(phone, text, error):
    phone.CLIENT.welcome = {"features": ["from_wolt"]}
    phone.wolts = lambda: [{"wolt": w, "owner": ME, "creature": "raccoon"} for w in ["softie", "commie", *(f"w{i}" for i in range(8))]]
    got = asyncio.run(phone.on_send(opener(text)))
    assert got["status"] == "refused" and error in got["error"]
    assert not phone.after(0) and not phone.CLIENT.events and not phone.state(0)["groups"]


def test_a_group_open_fails_closed_without_from_wolt_a_named_session_or_from_a_group(phone):
    line = "/group-open @commie\nhello"
    phone.CLIENT.welcome = {"features": ["fresh_chat"]}  # an older lodge
    assert "cannot hand a wolt's words" in asyncio.run(phone.on_send(opener(line)))["error"]
    phone.CLIENT.welcome = {"features": ["from_wolt"]}
    assert asyncio.run(phone.on_send(opener(line, session="")))["error"] == "/group-open works only from a wolt's named session"
    own, _ = new_chat(phone)  # no session: the fallback that posts unnamed words never takes an action line
    assert asyncio.run(phone.on_send(notification(phone.route_of(own), "🦝 softie: " + line)))["status"] == "refused"
    group, member, _ = removed_member(phone)
    phone.keep(group["thread"], "softie", members=["softie", "commie"])
    got = asyncio.run(phone.on_send(notification(phone.route_of(member), line.replace("@commie", "@softie"), "commie-test-chat-123456")))
    assert got == {"status": "refused", "error": "open a group from your own chat, not from a group or another wolt's chat"}
    other, _ = new_chat(phone, wolt="commie")
    got = asyncio.run(phone.on_send(notification(phone.route_of(other), line, "softie-open-chat-123456")))
    assert got["status"] == "refused"
    assert len(phone.state(0)["groups"]) == 1 and not phone.CLIENT.events


def test_a_repeated_group_open_is_one_group_and_quotas_hold_across_restarts_and_at_once(phone):
    phone.CLIENT.welcome = {"features": ["from_wolt"]}
    line = "/group-open @commie\nsame words"
    first = asyncio.run(phone.on_send(opener(line)))["message_id"]
    assert asyncio.run(phone.on_send(opener(line)))["message_id"] == first  # a retry of a lost answer
    assert len(phone.state(0)["groups"]) == 1
    with phone.db() as conn:
        assert conn.execute("select count(*) from wolt_actions").fetchone()[0] == 1
    lines = [f"/group-open @commie\nnumber {i}" for i in range(6)]
    results = []
    threads = [threading.Thread(target=lambda t=t: results.append(asyncio.run(phone.on_send(opener(t))))) for t in lines]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(r["status"] for r in results) == ["delivered"] * 2 + ["refused"] * 4  # 3 an hour, the first included
    assert all("3 groups an hour" in r["error"] for r in results if r["status"] == "refused")
    phone.CLIENT.welcome = {"features": ["from_wolt"]}  # the counts live in the database, not in memory
    with phone.db() as conn:
        conn.execute("update wolt_actions set at=at-3601")
    phone.wolts = lambda: [{"wolt": w, "owner": ME, "creature": "raccoon"} for w in ["softie", *(f"w{i}" for i in range(7))]]
    many = "/group-open " + " ".join(f"@w{i}" for i in range(7)) + "\n"
    assert asyncio.run(phone.on_send(opener(many + "a")))["status"] == "delivered"
    assert asyncio.run(phone.on_send(opener(many + "b")))["status"] == "delivered"
    assert "20 wolts woken an hour" in asyncio.run(phone.on_send(opener(many + "c")))["error"]  # 14 + 7 > 20
    with phone.db() as conn:
        conn.execute("update wolt_actions set at=at-3601")
    for i in range(5):
        assert asyncio.run(phone.on_send(opener(f"/group-open @w0\nday {i}")))["status"] == "delivered"
        with phone.db() as conn:
            conn.execute("update wolt_actions set at=at-3601")
    assert "10 groups a day" in asyncio.run(phone.on_send(opener("/group-open @w0\nday 9")))["error"]


def test_a_group_opening_is_delivered_once_per_member_across_a_restart_and_not_to_a_leaver(phone):
    async def run():
        phone.CLIENT.welcome = {"features": ["from_wolt"]}
        phone.wolts = lambda: [{"wolt": w, "owner": ME, "creature": "raccoon"} for w in ("softie", "commie", "astre", "otto")]
        thread = (await phone.on_send(opener("/group-open @commie @astre @otto\nhello all")))["message_id"]
        sent, real = [], phone.CLIENT.event
        async def flaky(kind, route, sender, body, eid):
            if phone.chat_of_route(route["chat_id"])["wolt"] == "astre" and not sent:
                sent.append(eid)
                raise ConnectionError("the lodge went away")
            return await real(kind, route, sender, body, eid)
        phone.CLIENT.event = flaky
        await phone.drain_thread(thread)  # commie and otto may be done; astre failed: the message stays queued
        with phone.db() as conn:
            assert conn.execute("select count(*) from delivery").fetchone()[0] == 1
            conn.execute("update delivery set due=0")
        phone.keep(thread, "softie", members=["softie", "commie", "astre"])  # otto leaves before the retry
        await phone.drain_thread(thread)
        woken = sorted(phone.chat_of_route(e[1])["wolt"] for e in phone.CLIENT.events if e[0] == "message")
        assert woken.count("commie") == 1 and woken.count("astre") == 1 and "softie" not in woken
        with phone.db() as conn:
            assert conn.execute("select count(*) from delivery").fetchone()[0] == 0
    asyncio.run(run())


def test_the_opener_keeps_its_session_in_the_group_and_learns_its_route(phone):
    async def run():
        phone.CLIENT.welcome = {"features": ["from_wolt"]}
        S = "softie-open-chat-123456"
        thread = (await phone.on_send(opener("/group-open @commie Dam review\nfirst words", S)))["message_id"]
        slot = uuid.uuid5(uuid.NAMESPACE_URL, thread + "/softie").hex
        route = phone.route_of({"thread": slot, "wolt": "softie"})
        assert phone.chat(slot) == {"thread": slot, "wolt": "softie", "parent": thread, "next": S}
        assert await phone.deliver_lodge_mail() and not await phone.deliver_lodge_mail()
        kind, to, _, body = phone.CLIENT.events[-1]
        assert (kind, to) == ("message", route) and body["reply_to"]["text"].endswith("session=" + S)
        assert f"phone:{route}" in body["text"] and "Dam review" in body["text"]
        await phone.drain_thread(thread)
        phone.CLIENT.events.clear()
        m = phone.append("human", email=ME, text="how is it going?", thread=thread, deliver=True)  # no @: every member
        await phone.drain_thread(thread)
        to_opener = [e for e in phone.CLIENT.events if e[1] == route]
        assert ("selection", {"action": "stalk:" + S}) in [(e[0], e[3]) for e in to_opener]  # its session, not a fresh one
        said = [e for e in to_opener if e[0] == "message"]
        assert len(said) == 1 and "how is it going?" in said[0][3]["text"] and said[0][3]["reply_to"]["text"].endswith("session=" + S)
        assert not any(e[0] == "command" and e[3].get("name") == "new" for e in to_opener)
        phone.CLIENT.events.clear()
        got = await phone.on_send(notification(route, "@commie the owner asks how it is going", S))
        assert got["status"] == "delivered"
        await asyncio.gather(*phone.GROUP_TASKS)
        assert phone.after(0)[-1]["thread"] == thread and phone.after(0)[-1]["wolt"] == "softie"
        woken = [e for e in phone.CLIENT.events if e[0] == "message"]
        assert [phone.chat_of_route(e[1])["wolt"] for e in woken] == ["commie"] and woken[0][3]["from_wolt"] == "softie"
    asyncio.run(run())


def test_a_claimed_session_through_the_real_broker_is_attribution_only(phone):
    """Through core's broker and the connector client: the lodge names the session; an unnamed send takes no action.
    Any local process can claim a session name: this is attribution, as the design says, not authentication."""
    import connector_broker
    async def run():
        short = tempfile.TemporaryDirectory(dir="/tmp")
        run_dir = Path(short.name)
        events = []
        async def lodge_side(event, outbox):
            events.append(event)
        broker = connector_broker.Broker(run_dir, lambda name, eid: True)
        broker.add("phone", lodge_side)
        await broker.start()
        phone.CLIENT = connector_client.Client("phone", socket_path=str(connector_broker.socket_path(run_dir, "phone")),
                                               token=connector_broker.new_token(run_dir, "phone"), on_send=phone.on_send)
        await phone.CLIENT.connect()
        for _ in range(50):
            if phone.CLIENT.welcome:
                break
            await asyncio.sleep(0.02)
        own, _ = new_chat(phone)
        route = {"chat_id": phone.route_of(own)}
        with pytest.raises(connector_broker.SendFailed, match="named session"):
            await broker.send("phone", route, "message", "/group-open @commie\nhi")
        named = await broker.send("phone", route, "message", "/group-open @commie\nhi", sender_session="softie-open-chat-123456")
        assert named["status"] == "delivered"
        root = next(m for m in phone.after(0) if m["id"] == named["message_id"])
        assert root["wolt"] == "softie" and root["meta"]["from"] == "softie-open-chat-123456"
        await phone.CLIENT.close()
        await broker.stop()
        short.cleanup()
    asyncio.run(run())


def test_the_owner_renames_a_chat_and_clears_the_name(door):
    phone, ask = door
    cookie = log_in(phone, ask)
    c, _ = new_chat(phone)
    assert ask("POST", "/api/rename", {"thread": c["thread"], "name": "  Dam   plans "}, Cookie=cookie)[0] == 200
    assert phone.state(0)["names"] == {c["thread"]: "Dam plans"}
    assert ask("POST", "/api/rename", {"thread": c["thread"], "name": "x" * 200}, Cookie=cookie)[0] == 200
    assert phone.state(0)["names"][c["thread"]] == "x" * 80
    assert ask("POST", "/api/rename", {"thread": c["thread"], "name": ""}, Cookie=cookie)[0] == 200
    assert phone.state(0)["names"] == {}
    assert ask("POST", "/api/rename", {"thread": "f" * 32, "name": "a"}, Cookie=cookie)[0] == 404
    assert ask("POST", "/api/rename", {"thread": c["thread"], "name": 3}, Cookie=cookie)[0] == 400
    assert not [m for m in phone.after(0) if "renamed" in m.get("text", "")]  # the owner's own rename needs no notice


def test_a_wolt_renames_a_chat_it_is_in_under_its_own_name(phone):
    own, _ = new_chat(phone)
    session = "softie-name-chat-123456"
    got = asyncio.run(phone.on_send(notification(phone.route_of(own), "/rename Dam plans", session)))
    assert got["status"] == "delivered"
    assert phone.state(0)["names"] == {own["thread"]: "Dam plans"}
    note = phone.after(0)[-1]
    assert note["text"] == "softie renamed this chat to Dam plans" and note["meta"]["via"] == "softie (softie-name-chat-123456)"
    asyncio.run(phone.on_send(notification(phone.route_of(own), "/rename -", session)))
    assert phone.state(0)["names"] == {} and phone.after(0)[-1]["text"] == "softie renamed this chat back to its first name"
    other, _ = new_chat(phone, wolt="commie")
    for frame in (notification(phone.route_of(other), "/rename Mine now", session),  # not its chat
                  notification(phone.route_of(own), "/rename", session),  # no name
                  notification(phone.route_of(own), "🦝 softie: /rename Unnamed")):  # no session
        assert asyncio.run(phone.on_send(frame))["status"] == "refused"
    group, member, _ = removed_member(phone)  # in a group: through its member route, while it is a member
    assert asyncio.run(phone.on_send(notification(phone.route_of(member), "/rename Group name", "commie-test-chat-123456")))["status"] == "delivered"
    assert phone.state(0)["names"] == {group["thread"]: "Group name"}
    phone.keep(group["thread"], "softie", members=["softie"])
    got = asyncio.run(phone.on_send(notification(phone.route_of(member), "/rename Taken back", "commie-test-chat-123456")))
    assert got == {"status": "refused", "error": "not in this group"}
    assert phone.state(0)["names"] == {group["thread"]: "Group name"}


def test_a_wolt_changes_only_its_own_hat_under_its_own_name(phone):
    looks = []
    phone.set_look = lambda wolt, look: (looks.append((wolt, look)), (400, {"error": "no such hat"}) if look["hat"] == "crown" else (200, {"ok": True}))[1]
    own, _ = new_chat(phone)
    S = "softie-hat-chat-123456"
    got = asyncio.run(phone.on_send(notification(phone.route_of(own), "/hat beret", S)))
    assert got["status"] == "delivered" and looks == [("softie", {"hat": "beret"})]
    note = phone.after(0)[-1]
    assert note["text"] == "softie put on the beret" and note["meta"]["via"] == "softie (" + S + ")" and note["thread"] == own["thread"]
    assert asyncio.run(phone.on_send(notification(phone.route_of(own), "/hat -", S)))["status"] == "delivered"
    assert looks[-1] == ("softie", {"hat": ""}) and phone.after(0)[-1]["text"] == "softie took its hat off"
    other, _ = new_chat(phone, wolt="commie")
    before = (len(looks), len(phone.after(0)))
    for route, line, session, error in [(phone.route_of(other), "/hat beret", S, "on one of your own routes"),  # commie's hat: not its own
                                        (phone.route_of(own), "/hat Beret!", S, "use /hat NAME"),
                                        (phone.route_of(own), "/hat beret", "", "/hat works only from a wolt's named session")]:
        got = asyncio.run(phone.on_send(notification(route, line, session)))
        assert got["status"] == "refused" and error in got["error"], (line, got)
    assert (len(looks), len(phone.after(0))) == before
    got = asyncio.run(phone.on_send(notification(phone.route_of(own), "/hat crown", S)))  # the lodge says no: no note
    assert got == {"status": "refused", "error": "no such hat"} and len(phone.after(0)) == before[1]
def three_wolt_group(phone):
    phone.CLIENT.welcome = {"features": ["from_wolt"]}
    phone.wolts = lambda: [{"wolt": w, "owner": ME, "creature": "raccoon"} for w in ("softie", "commie", "astre", "otto")]
    thread = asyncio.run(phone.on_send(opener("/group-open @commie @otto Dam review\nfirst words")))["message_id"]
    slot = lambda w: phone.route_of({"thread": uuid.uuid5(uuid.NAMESPACE_URL, thread + "/" + w).hex, "wolt": w})
    for w in ("commie", "otto"):  # their slots, as the first delivery makes them
        phone.keep(uuid.uuid5(uuid.NAMESPACE_URL, thread + "/" + w).hex, w, parent=thread)
    return thread, slot


def test_the_lead_adds_a_wolt_who_reads_nothing_from_before_it_joined(phone):
    thread, slot = three_wolt_group(phone)
    S = "softie-open-chat-123456"
    phone.append("human", email=ME, text="a secret before astre joined", thread=thread)
    got = asyncio.run(phone.on_send(notification(slot("softie"), "/group-add @astre", S)))
    assert got["status"] == "delivered"
    assert group_of(phone, thread)["members"] == ["softie", "commie", "otto", "astre"]
    note = phone.after(0)[-1]
    assert note["text"] == "softie added astre" and note["meta"]["via"] == "softie (" + S + ")" and note["thread"] == thread
    phone.CLIENT.events.clear()
    m = phone.append("human", email=ME, text="@astre welcome", thread=thread)
    asyncio.run(phone.group_delivery(phone.chat(thread), m))
    said = [e[3]["text"] for e in phone.CLIENT.events if e[0] == "message" and e[1] == slot("astre")]
    assert len(said) == 1 and "softie added astre" in said[0] and "welcome" in said[0]
    assert "secret before" not in said[0] and "first words" not in said[0]
    refusals = [(slot("commie"), "/group-add @astre", "commie-x-chat-123456", "only the group's lead adds a wolt"),
                (slot("softie"), "/group-add @astre", S, "astre is in this group already"),
                (slot("softie"), "/group-add @stranger", S, "no such wolt here: stranger"),
                (slot("softie"), "/group-add astre", S, "use /group-add @wolt"),
                (slot("softie"), "/group-add @astre", "", "/group-add works only from a wolt's named session")]
    for route, line, session, error in refusals:
        got = asyncio.run(phone.on_send(notification(route, line, session)))
        assert got["status"] == "refused" and error in got["error"], (line, got)
    phone.keep(thread, "softie", members=["softie", "commie", "otto", "astre", *(f"w{i}" for i in range(4))])
    phone.wolts = lambda: [{"wolt": w, "owner": ME, "creature": "raccoon"} for w in ("softie", "late")]
    assert "at most 8" in asyncio.run(phone.on_send(notification(slot("softie"), "/group-add @late", S)))["error"]


def test_a_member_leaves_but_never_the_lead_or_below_two(phone):
    thread, slot = three_wolt_group(phone)
    got = asyncio.run(phone.on_send(notification(slot("otto"), "/group-leave", "otto-x-chat-123456")))
    assert got["status"] == "delivered" and phone.after(0)[-1]["text"] == "otto left"
    assert group_of(phone, thread)["members"] == ["softie", "commie"]
    after = asyncio.run(phone.on_send(notification(slot("otto"), "@softie still here?", "otto-x-chat-123456")))
    assert after == {"status": "refused", "error": "not in this group"}  # #69's check: the old route is closed
    lead = asyncio.run(phone.on_send(notification(slot("softie"), "/group-leave", "softie-open-chat-123456")))
    assert "the lead cannot leave" in lead["error"]
    last = asyncio.run(phone.on_send(notification(slot("commie"), "/group-leave", "commie-x-chat-123456")))
    assert "at least 2 wolts" in last["error"] and group_of(phone, thread)["members"] == ["softie", "commie"]
    own, _ = new_chat(phone)
    got = asyncio.run(phone.on_send(notification(phone.route_of(own), "/group-leave", "softie-open-chat-123456")))
    assert got["status"] == "refused"  # not a group route


def test_a_wolt_whose_whole_answer_is_a_reaction_is_no_longer_working(phone):
    c, _ = new_chat(phone)
    S = "softie-react-chat-123456"
    c = phone.keep(c["thread"], "softie", chosen=True, session=S)
    m = phone.append("human", email=ME, text="did it work?", thread=c["thread"])
    asyncio.run(phone.hand_in(c, m))
    assert phone.state(0)["working_in"] == {"softie": [c["thread"]]}
    refused = asyncio.run(phone.on_send(notification(phone.route_of(c), "/react nothing-here 👍", S)))
    assert refused["status"] == "refused" and phone.state(0)["working_in"] == {"softie": [c["thread"]]}
    assert asyncio.run(phone.on_send(notification(phone.route_of(c), "/react last 👍", S)))["status"] == "delivered"
    assert phone.state(0)["working_in"] == {}


def working(phone, c):
    phone.keep(c["thread"], c["wolt"], working_until=time.time() + 300)  # as hand_in marks it
    assert phone.state(0)["working_in"] == {c["wolt"]: [c.get("parent", c["thread"])]}


@pytest.mark.parametrize("line", ["/rename Dam plans", "/hat beret", "/group-open @commie Dam review\nfirst words", "/page-change"])
def test_a_wolt_whose_whole_answer_is_an_action_line_is_no_longer_working(phone, tmp_path, line):
    phone.CLIENT.welcome = {"features": ["from_wolt"]}
    phone.set_look = lambda wolt, look: (200, {"ok": True})
    c, _ = new_chat(phone)
    S = "softie-act-chat-123456"
    c = phone.keep(c["thread"], "softie", chosen=True, session=S)
    if line == "/page-change":
        (tmp_path / "plan.html").write_text("<title>Plan</title><p>First</p>")
        frame = dict(notification(phone.route_of(c), "here", S), method="document", filename="plan.html", path=str(tmp_path / "plan.html"))
        line = "/page-change " + asyncio.run(phone.on_send(frame))["message_id"] + ' {"value":5}'
    working(phone, c)
    assert asyncio.run(phone.on_send(notification(phone.route_of(c), line, S)))["status"] == "delivered"
    assert phone.state(0)["working_in"] == {}


@pytest.mark.parametrize("who,line", [("softie", "/group-add @astre"), ("otto", "/group-leave")])
def test_a_member_whose_whole_answer_is_a_group_change_is_no_longer_working(phone, who, line):
    thread, slot = three_wolt_group(phone)
    c = phone.keep(uuid.uuid5(uuid.NAMESPACE_URL, thread + "/" + who).hex, who, parent=thread)
    working(phone, c)
    assert asyncio.run(phone.on_send(notification(slot(who), line, who + "-x-chat-123456")))["status"] == "delivered"
    assert phone.state(0)["working_in"] == {}


def test_voice_upload_and_playback(door):
    phone, ask = door
    cookie = log_in(phone, ask)
    c, _ = new_chat(phone)
    session = "softie-test-chat-123456"
    phone.keep(c["thread"], "softie", chosen=True, session=session)
    path = "/api/voice?seconds=2.5&cid=v1&thread=" + c["thread"]
    headers = {"Cookie": cookie, "Content-Type": "audio/ogg"}
    status, _, raw = ask("POST", path, b"OggS-note", **headers)
    assert status == 200 and json.loads(raw)["seconds"] == 2.5
    assert ask("POST", path, b"OggS-note", **headers)[2] == raw
    asyncio.run_coroutine_threadsafe(phone.drain_thread(c["thread"]), phone.LOOP).result(5)
    kind, route, _, body = phone.CLIENT.events[-1]
    assert (kind, route, body["media"]) == ("attachment", phone.route_of(c), "voice")
    assert Path(body["path"]).read_bytes() == b"OggS-note"
    frame = dict(notification(route, "spoken", session), method="voice", filename="voice.ogg", path=body["path"])
    assert asyncio.run(phone.on_send(frame))["status"] == "delivered"
    url = "/voice/" + phone.after(0)[-1]["audio"]
    assert ask("GET", url, **OTHER_SITE)[0] == 403
    status, headers, data = ask("GET", url, Cookie=cookie)
    assert (status, headers["Content-Type"], data) == (200, "audio/ogg", b"OggS-note")


def test_a_voice_note_keeps_its_real_loudness_and_nothing_else(door):
    phone, ask = door
    cookie = log_in(phone, ask)
    c, _ = new_chat(phone)
    headers = {"Cookie": cookie, "Content-Type": "audio/ogg"}
    sent = lambda cid, peaks: json.loads(ask("POST", f"/api/voice?seconds=1&peaks={peaks}&cid={cid}&thread=" + c["thread"],
                                             b"OggS-note", **headers)[2])
    assert sent("p1", "0,5,99,40")["peaks"] == [0, 5, 99, 40]
    for i, bad in enumerate(["100,2", "1,-2", "a,b", "1,,2", ",".join(["1"] * 65), "%3Cb%3E"]):
        assert "peaks" not in sent(f"p{i + 2}", bad)  # not 0-99, not numbers or too many: the note goes, the bars don't


def test_a_transcript_patches_a_voice_notes_record_once(door):
    phone, ask = door
    cookie = log_in(phone, ask)
    c, _ = new_chat(phone)  # message 1: the chat's own opening "hello"
    path = "/api/voice?seconds=2.5&cid=v2&thread=" + c["thread"]
    headers = {"Cookie": cookie, "Content-Type": "audio/ogg"}
    mid = json.loads(ask("POST", path, b"OggS-note", **headers)[2])["id"]  # message 2: the voice note
    assert not phone.after(0)[-1].get("text")  # no words yet: append() drops an empty field
    event = f"{phone.NAME}:{c['thread']}:{mid}"
    asyncio.run(phone.on_transcribed({"event": event, "text": "hello there"}))
    rows = phone.after(0)
    assert len(rows) == 3  # the patch is message 3
    voice, patch = rows[1], rows[2]
    assert voice["id"] == mid and voice["text"] == "hello there"
    assert patch["kind"] == "patch" and patch["of"] == mid and patch["text"] == "hello there"
    # Words already there are not replaced by a second, later answer for the same note.
    asyncio.run(phone.on_transcribed({"event": event, "text": "something else"}))
    assert len(phone.after(0)) == 3 and phone.after(0)[1]["text"] == "hello there"
    # A stray or foreign event id is a quiet no-op.
    asyncio.run(phone.on_transcribed({"event": "telegram:1234:deadbeef", "text": "not ours"}))
    asyncio.run(phone.on_transcribed({"event": f"{phone.NAME}:{c['thread']}:no-such-id", "text": "nothing here"}))
    assert len(phone.after(0)) == 3


def test_sessions_and_apps_routes(door, monkeypatch):
    import io
    phone, ask = door
    cookie = log_in(phone, ask)
    monkeypatch.setattr(phone, "LODGE_URL", "https://example.test")
    def fetch(url, timeout):
        if url.endswith("/apps"):
            data = [{"name": "desk", "running": True, "url": "/apps/desk"}]
        else:
            data = [{"wolt": "softie", "name": "one", "status": "running", "last_activity": 4},
                    {"wolt": "commie", "name": "two", "status": "running"}]
        return io.BytesIO(json.dumps(data).encode())
    monkeypatch.setattr(phone.urllib.request, "urlopen", fetch)
    def read(path):
        assert ask("GET", path, **OTHER_SITE)[0] == 403
        code, _, body = ask("GET", path, Cookie=cookie)
        assert code == 200
        return json.loads(body)
    assert read("/api/apps")["apps"][0]["url"] == "https://example.test/apps/desk"
    assert [s["name"] for s in read("/api/sessions?wolt=softie")["sessions"]] == ["one"]


def test_wolt_harnesses_route_trims_to_what_a_picker_draws(door, monkeypatch):
    phone, ask = door
    cookie = log_in(phone, ask)
    def fetch(url, timeout):
        data = {"default": "claude", "harnesses": [
            {"id": "claude", "label": "Claude", "emoji": "🤖", "icon": "/i.svg", "freeform_model": False,
             "experimental": False, "secret": "nope",
             "models": {"raccoon": "opus", "beaver": "sonnet", "otter": "", "rodent": "sonnet", "wolf": 7},
             "catalog": [{"id": "opus", "label": "Opus"}, {"id": "haiku"}, {"label": "no id"}]}]}
        return io.BytesIO(json.dumps(data).encode())
    monkeypatch.setattr(phone.urllib.request, "urlopen", fetch)
    assert ask("GET", "/api/harnesses", **OTHER_SITE)[0] == 403
    status, _, body = ask("GET", "/api/harnesses", Cookie=cookie)
    got = json.loads(body)
    assert status == 200
    assert got == {"default": "claude", "harnesses": [
        {"id": "claude", "label": "Claude", "emoji": "🤖", "icon": "/i.svg", "freeform_model": False,
         "experimental": False, "models": {"raccoon": "opus", "beaver": "sonnet"},  # an empty or unknown tier drops
         "catalog": [{"id": "opus", "label": "Opus"}, {"id": "haiku", "label": "haiku"}]}]}


def test_wolt_harnesses_route_when_the_lodge_is_quiet(door, monkeypatch):
    phone, ask = door
    cookie = log_in(phone, ask)
    def dead(url, timeout):
        raise OSError("down")
    monkeypatch.setattr(phone.urllib.request, "urlopen", dead)
    assert ask("GET", "/api/harnesses", Cookie=cookie)[0] == 502


def test_lodge_settings_route_shows_what_the_settings_screen_draws(door, monkeypatch):
    phone, ask = door
    cookie = log_in(phone, ask)
    flags_up = [True]
    def fetch(url, timeout):
        if url.endswith("/harnesses"):
            data = {"default": "claude", "harnesses": [
                {"id": "claude", "label": "Claude", "tier_model_picker": True, "secret": "nope",
                 "models": {"raccoon": "opus"}, "catalog": [{"id": "opus", "label": "Opus"}]},
                {"id": "pi", "label": "Pi", "freeform_model": True}]}
        elif url.endswith("/settings/session-expiry"):
            data = {"idle_timeout_seconds": 14400}
        elif url.endswith("/api/flags") and flags_up[0]:
            data = {"coverage": "all", "rows": [{"scope": "lodge", "flag": "chat_mirror.enabled", "title": "Chat mirror",
                                                 "state": "on", "source": "woltspace.json", "note": "", "read": "live",
                                                 "informational": False}]}
        else:
            raise OSError("down")
        return io.BytesIO(json.dumps(data).encode())
    monkeypatch.setattr(phone.urllib.request, "urlopen", fetch)
    assert ask("GET", "/api/lodge/settings", **OTHER_SITE)[0] == 403
    status, _, body = ask("GET", "/api/lodge/settings", Cookie=cookie)
    got = json.loads(body)
    assert status == 200
    assert got["default"] == "claude" and got["idle_timeout_seconds"] == 14400
    assert [(h["id"], h["tier_picker"]) for h in got["harnesses"]] == [("claude", True), ("pi", False)]
    assert "secret" not in got["harnesses"][0]
    assert got["flags"] == [{"title": "Chat mirror", "flag": "chat_mirror.enabled", "state": "on",
                             "source": "woltspace.json", "note": ""}]
    flags_up[0] = False  # no flag report: the rest still shows
    status, _, body = ask("GET", "/api/lodge/settings", Cookie=cookie)
    assert status == 200 and json.loads(body)["flags"] is None
    # the picker a wolt's card draws is as it was: no lodge-wide field
    assert "tier_picker" not in json.loads(ask("GET", "/api/harnesses", Cookie=cookie)[2])["harnesses"][0]


def test_lodge_settings_route_when_the_lodge_is_quiet(door, monkeypatch):
    phone, ask = door
    cookie = log_in(phone, ask)
    def dead(url, timeout):
        raise OSError("down")
    monkeypatch.setattr(phone.urllib.request, "urlopen", dead)
    assert ask("GET", "/api/lodge/settings", Cookie=cookie)[0] == 502


def test_lodge_settings_change_is_one_bounded_setting_at_a_time(door, monkeypatch):
    phone, ask = door
    cookie = log_in(phone, ask)
    sent = []
    def fetch(req, timeout):
        sent.append((req.get_method(), req.full_url, json.loads(req.data)))
        return io.BytesIO(json.dumps({"ok": True}).encode())
    monkeypatch.setattr(phone.urllib.request, "urlopen", fetch)
    change = lambda settings, **headers: ask("POST", "/api/lodge/settings", {"settings": settings}, Cookie=cookie, **headers)
    assert change({"harness": "codex"}, **OTHER_SITE)[0] == 403
    for bad in ({}, None, {"harness": "codex", "idle_timeout_seconds": None}, {"look": "hat"},
                {"harness": "Not Valid!"}, {"harness": 7},
                {"tier": {"harness": "claude", "size": "wolf", "model": "opus"}},
                {"tier": {"harness": "claude", "size": "otter", "model": "../../etc"}},
                {"tier": {"harness": "claude", "size": "otter"}},
                {"idle_timeout_seconds": 60}, {"idle_timeout_seconds": 5400}, {"idle_timeout_seconds": True},
                {"idle_timeout_seconds": 8761 * 3600}, {"idle_timeout_seconds": "3600"}):
        assert change(bad)[0] == 400, bad
    assert not sent  # none of the rejected changes reached the lodge
    assert change({"harness": "codex"})[0] == 200
    assert change({"tier": {"harness": "claude", "size": "otter", "model": "haiku"}})[0] == 200
    assert change({"idle_timeout_seconds": 7200})[0] == 200
    assert change({"idle_timeout_seconds": None})[0] == 200
    lodge = "http://127.0.0.1:7777"
    assert sent == [("POST", lodge + "/harness/default", {"harness": "codex"}),
                    ("POST", lodge + "/harness/tiers", {"harness": "claude", "tiers": {"otter": "haiku"}}),
                    ("POST", lodge + "/settings/session-expiry", {"idle_timeout_seconds": 7200}),
                    ("POST", lodge + "/settings/session-expiry", {"idle_timeout_seconds": None})]


def test_lodge_settings_change_when_the_lodge_refuses(door, monkeypatch):
    phone, ask = door
    cookie = log_in(phone, ask)
    def refuse(req, timeout):
        raise phone.urllib.error.HTTPError(req.full_url, 400, "bad", {}, io.BytesIO(json.dumps({"error": "unknown harness: nope"}).encode()))
    monkeypatch.setattr(phone.urllib.request, "urlopen", refuse)
    status, _, body = ask("POST", "/api/lodge/settings", {"settings": {"harness": "nope"}}, Cookie=cookie)
    assert status == 400 and "unknown harness" in json.loads(body)["error"]


def test_lodge_connectors_route_shows_states_and_nothing_about_the_machine(door, monkeypatch):
    phone, ask = door
    cookie = log_in(phone, ask)
    def fetch(url, timeout):
        if url.endswith("/tunnel"):
            data = {"mode": "named", "url": "https://lodge.example"}
        elif url.endswith("/health"):
            data = {"ok": True, "connectors": [
                {"name": "phone", "enabled": True, "state": "running", "pid": 7, "command": ["python3", "x.py"],
                 "cwd": "/home/me", "log": "/home/me/log", "error": None},
                {"name": "slack", "enabled": False, "state": "stopped", "error": "no token"},
                {"name": "wolf", "enabled": True, "state": "running"}, "junk", {"state": "running"}]}
        else:
            raise OSError("down")
        return io.BytesIO(json.dumps(data).encode())
    monkeypatch.setattr(phone.urllib.request, "urlopen", fetch)
    assert ask("GET", "/api/lodge/connectors", **OTHER_SITE)[0] == 403
    status, _, body = ask("GET", "/api/lodge/connectors", Cookie=cookie)
    assert status == 200
    assert json.loads(body) == {
        "address": {"mode": "named", "url": "https://lodge.example"},
        "connectors": [{"name": "phone", "enabled": True, "state": "running", "error": ""},
                       {"name": "slack", "enabled": False, "state": "stopped", "error": "no token"}]}
    def dead(url, timeout):
        raise OSError("down")
    monkeypatch.setattr(phone.urllib.request, "urlopen", dead)
    assert ask("GET", "/api/lodge/connectors", Cookie=cookie)[0] == 502


def test_lodge_connector_restart_is_one_named_connector(door, monkeypatch):
    phone, ask = door
    cookie = log_in(phone, ask)
    sent = []
    def fetch(req, timeout):
        sent.append((req.get_method(), req.full_url))
        if req.full_url.endswith("/nope/restart"):
            raise phone.urllib.error.HTTPError(req.full_url, 404, "no", {}, io.BytesIO(json.dumps({"error": "no connector named nope"}).encode()))
        return io.BytesIO(json.dumps({"ok": True, "connector": {"name": "slack", "pid": 9, "command": ["x"]}}).encode())
    monkeypatch.setattr(phone.urllib.request, "urlopen", fetch)
    restart = lambda name, **headers: ask("POST", "/api/lodge/connectors/restart", {"name": name}, Cookie=cookie, **headers)
    assert restart("slack", **OTHER_SITE)[0] == 403
    for bad in ("", None, 7, "../../etc", "Slack", "a/b", "wolf", "vulture"):
        assert restart(bad)[0] == 400, bad
    assert not sent  # none of the rejected names reached the lodge
    status, _, body = restart("slack")
    assert status == 200 and json.loads(body) == {"ok": True}  # the lodge's record of the process stays with the lodge
    status, _, body = restart("nope")
    assert status == 404 and "no connector named nope" in json.loads(body)["error"]
    assert sent == [("POST", "http://127.0.0.1:7777/connectors/slack/restart"),
                    ("POST", "http://127.0.0.1:7777/connectors/nope/restart")]


def test_wolt_memory_route_is_only_a_wolt_of_this_phones(door, monkeypatch):
    phone, ask = door
    cookie = log_in(phone, ask)
    def fetch(url, timeout):
        assert url.endswith("/wolt/softie/_/memory.json")
        data = {"identity": "# softie\nraccoon.", "context": "ctx", "context_lines": 12,
                "learnings": "lrn", "learnings_lines": 3, "archive": ["old.md", 5, "older.md"]}
        return io.BytesIO(json.dumps(data).encode())
    monkeypatch.setattr(phone.urllib.request, "urlopen", fetch)
    assert ask("GET", "/api/wolt/memory?wolt=softie", **OTHER_SITE)[0] == 403
    assert ask("GET", "/api/wolt/memory?wolt=nope", Cookie=cookie)[0] == 404
    status, _, body = ask("GET", "/api/wolt/memory?wolt=softie", Cookie=cookie)
    mem = json.loads(body)
    assert status == 200
    assert mem == {"identity": "# softie\nraccoon.", "context": "ctx", "context_lines": 12,
                   "learnings": "lrn", "learnings_lines": 3, "archive": ["old.md", "older.md"]}


def test_wolt_settings_route_bounds_every_field_before_passing_it_on(door, monkeypatch):
    phone, ask = door
    cookie = log_in(phone, ask)
    sent = []
    def fetch(req, timeout):
        sent.append((req.get_method(), req.full_url, json.loads(req.data)))
        data = {"ok": True, "display_name": "Raccoon", "configured": {"harness": None, "model": None},
                "applies": "now", "note": "Renamed."}
        return io.BytesIO(json.dumps(data).encode())
    monkeypatch.setattr(phone.urllib.request, "urlopen", fetch)
    patch = lambda wolt, settings, **headers: ask("POST", "/api/wolts/settings", {"wolt": wolt, "settings": settings}, Cookie=cookie, **headers)
    assert patch("softie", {"display_name": "x"}, **OTHER_SITE)[0] == 403
    assert patch("nope", {"display_name": "x"})[0] == 404
    assert patch("softie", {})[0] == 400  # nothing to change
    assert patch("softie", {"look": "hat"})[0] == 400  # not a settings field
    assert patch("softie", {"display_name": "x" * 41})[0] == 400  # too long
    assert patch("softie", {"harness": "Not Valid!"})[0] == 400
    assert patch("softie", {"model": "../../etc"})[0] == 400
    assert not sent  # none of the rejected patches reached the lodge
    status, _, body = patch("softie", {"display_name": "Raccoon"})
    saved = json.loads(body)
    assert status == 200
    assert saved == {"ok": True, "display_name": "Raccoon", "harness": "", "model": "", "applies": "now", "note": "Renamed."}
    assert sent == [("PATCH", "http://127.0.0.1:7777/wolts/softie/settings", {"display_name": "Raccoon"})]


def test_wolt_settings_route_when_the_lodge_refuses_the_model(door, monkeypatch):
    phone, ask = door
    cookie = log_in(phone, ask)
    def refuse(req, timeout):
        raise phone.urllib.error.HTTPError(req.full_url, 400, "bad", {}, io.BytesIO(json.dumps({"error": "model 'nope' is not valid for claude"}).encode()))
    monkeypatch.setattr(phone.urllib.request, "urlopen", refuse)
    status, _, body = ask("POST", "/api/wolts/settings", {"wolt": "softie", "settings": {"model": "claude/nope"}}, Cookie=cookie)
    assert status == 400 and "not valid for claude" in json.loads(body)["error"]


def test_phone_push_subscription_and_closed_page_delivery(door, monkeypatch):
    import pywebpush
    phone, ask = door
    cookie = log_in(phone, ask)
    assert ask("GET", "/api/push", **OTHER_SITE)[0] == 403
    first = json.loads(ask("GET", "/api/push", Cookie=cookie)[2])
    assert len(first["key"]) == 87 and first == json.loads(ask("GET", "/api/push", Cookie=cookie)[2])
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    point = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    sub = {"endpoint": "https://web.push.apple.com/test", "keys": {
        "auth": phone.base64.urlsafe_b64encode(bytes(16)).decode(),
        "p256dh": phone.base64.urlsafe_b64encode(point).decode()}}
    assert not phone.valid_subscription(dict(sub, endpoint="https://push.example/test"))
    assert not phone.valid_subscription(dict(sub, keys={**sub["keys"], "auth": "short"}))
    assert not phone.valid_subscription(dict(sub, keys={**sub["keys"], "p256dh": "AAAA"}))
    assert ask("POST", "/api/push", {"subscription": sub}, Cookie=cookie)[0] == 200
    c, _ = new_chat(phone)
    assert not phone.push_one()
    frame = notification(phone.route_of(c), "a new answer", "softie-test-chat-123456")
    asyncio.run(phone.on_send(frame))
    sent = []
    monkeypatch.setattr(pywebpush, "webpush", lambda sub, payload, **kwargs: sent.append((sub, json.loads(payload))))
    assert phone.push_one() and not phone.push_one()
    assert sent[0][0] == sub and sent[0][1]["thread"] == c["thread"]
    assert sent[0][1]["body"] == "a new answer"
    asyncio.run(phone.on_send(notification(phone.route_of(c), "x" * 200, "softie-test-chat-123456")))
    phone.said(c, "Permission needed: Bash\n```\ncurl -H 'key: hunter2'\n```", {"via": "notify (terminal)"})
    assert phone.push_one() and phone.push_one() and not phone.push_one()
    assert sent[1][1]["body"] == "x" * 180
    assert sent[2][1]["body"] == "Permission needed" and "hunter2" not in json.dumps(sent[2])  # it shows on a locked screen
    assert ask("POST", "/api/push", {"off": sub["endpoint"]}, Cookie=cookie)[0] == 200
    asyncio.run(phone.on_send(frame))
    assert not phone.push_one()
    assert b"showNotification" in ask("GET", "/sw.js")[2]


def test_reaction_targets_original_writer_and_wolt_reacts_in_chat(door):
    phone, ask = door
    cookie = log_in(phone, ask)
    c, root = new_chat(phone)
    phone.keep(c["thread"], "softie", chosen=True, session="softie-main-chat-123456")
    route = phone.route_of(c)
    writer = "softie-other-chat-789abc"
    mid = asyncio.run(phone.on_send(notification(route, "answer", writer)))["message_id"]
    for _ in range(2):
        assert ask("POST", "/api/react", {"id":mid, "emoji":"👍"}, Cookie=cookie)[0] == 200
    assert asyncio.run(phone.deliver_reaction())
    _, target, _, body = phone.CLIENT.events[-1]
    assert target == route and body["reply_to"]["text"].endswith("session=" + writer)
    assert not asyncio.run(phone.deliver_reaction())
    assert asyncio.run(phone.on_send(notification(route, "/react last 🎉", writer)))["status"] == "delivered"
    assert phone.state(0)["reactions"][root["id"]] == [{"who":"w:softie","emoji":"🎉"}]
    other, _ = new_chat(phone)
    assert asyncio.run(phone.on_send(notification(route, "/react " + other["thread"] + " 👍", writer)))["status"] == "refused"


def test_process_killed_after_admission_recovers_root_and_pending_message(phone, monkeypatch):
    import subprocess
    import sys
    from textwrap import dedent
    child = dedent("""
        import os,signal
        import phone_connector as phone
        phone.append("human", "killed", email="owner@example.com", text="hello",
                     new_chat=("softie", {}), deliver=True)
        os.kill(os.getpid(), signal.SIGKILL)
    """)
    assert subprocess.run([sys.executable, "-c", child], cwd=SOURCE.parent).returncode == -9
    m = phone.after(0)[0]
    assert phone.chat(m["id"])["wolt"] == "softie"
    asyncio.run(phone.drain_thread(m["id"]))
    assert [e[0] for e in phone.CLIENT.events] == ["message"]
    with phone.db() as conn:
        assert conn.execute("select count(*) from delivery").fetchone()[0] == 0


def test_lost_receipt_replays_identical_event_after_restart(phone):
    c, _ = new_chat(phone)
    t = c["thread"]
    phone.keep(t, "softie", chosen=True, choices=["first"])
    phone.append("human", "event", email=ME, text="1", thread=t, deliver=True)
    attempts = []
    async def interrupted(kind, route, sender, body, eid):
        attempts.append((eid, kind, body))
        return "pending"
    phone.CLIENT.event = interrupted
    asyncio.run(phone.drain_thread(t))
    phone.keep(t, "softie", choices=["other"])
    with phone.db() as conn:
        assert conn.execute("update delivery set due=0").rowcount == 1
    async def reconnected(kind, route, sender, body, eid):
        attempts.append((eid, kind, body))
        return "duplicate"
    phone.CLIENT.event = reconnected
    asyncio.run(phone.drain_thread(t))
    asyncio.run(phone.drain_thread(t))
    assert len(attempts) == 2 and attempts[0] == attempts[1]
    assert attempts[0][2] == {"action": "first"}


def test_two_tabs_submit_in_parallel(door):
    from concurrent.futures import ThreadPoolExecutor
    phone, ask = door
    cookie = log_in(phone, ask)
    c, _ = new_chat(phone)
    t = c["thread"]
    phone.keep(t, "softie", chosen=True)
    def post(cid):
        return ask("POST", "/api/messages", {"cid": cid,"text": cid,"thread": t}, Cookie=cookie)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(post, ["a","a","b","c"]))
    assert all(code == 200 for code, _, _ in results)
    asyncio.run_coroutine_threadsafe(phone.drain_thread(t), phone.LOOP).result(5)
    accepted = [m["text"] for m in phone.after(0) if m.get("thread") == t]
    assert sorted(accepted) == ["a","b","c"]
    assert [b["text"] for _,_,_,b in phone.CLIENT.events] == accepted


def test_lodge_socket_restarts_before_receipt(phone, tmp_path):
    client = connector_client
    async def run():
        c, _ = new_chat(phone)
        t = c["thread"]
        phone.keep(t, "softie", chosen=True)
        phone.append("human", "socket", email=ME, text="once", thread=t, deliver=True)
        received, lost = [], asyncio.Event()
        short = tempfile.TemporaryDirectory(dir="/tmp")
        path = str(Path(short.name) / "sock")
        async def lodge(reader, writer):
            await reader.readline()
            writer.write(b'{"type":"welcome","v":1,"commands":[],"features":["session_follow_guard"]}\n')
            await writer.drain()
            frame = json.loads(await reader.readline())
            received.append(frame)
            if len(received) == 1:
                writer.close()
                await writer.wait_closed()
                lost.set()
            else:
                writer.write(json.dumps(dict(type="receipt", event=frame["id"],status="duplicate")).encode()+b"\n")
                await writer.drain()
                await reader.read()
                writer.close()
        server = await asyncio.start_unix_server(lodge,path)
        phone.CLIENT = client.Client("phone", socket_path=path, token="test")
        await phone.CLIENT.connect()
        drain = asyncio.create_task(phone.drain_thread(t))
        await asyncio.wait_for(lost.wait(), 3)
        await asyncio.wait_for(phone.CLIENT._read_task, 3)
        server.close()
        await server.wait_closed()
        server = await asyncio.start_unix_server(lodge,path)
        await phone.CLIENT.connect()
        await asyncio.wait_for(drain, 3)
        await phone.CLIENT.close()
        server.close()
        await server.wait_closed()
        short.cleanup()
        assert len(received) == 2 and received[0] == received[1]
        with phone.db() as conn:
            assert conn.execute("select count(*) from delivery").fetchone()[0] == 0
    asyncio.run(run())


def test_unknown_destination_logs_no_frame_contents(phone, caplog):
    result = asyncio.run(phone.on_send({"method":"message", "route":{"chat_id":"unknown"},
                                        "text":"private-test-body", "path":"/private/test-path"}))
    assert result["status"] == "refused"
    assert "no matching chat" in caplog.text
    assert "private-test-body" not in caplog.text and "/private/test-path" not in caplog.text


def test_a_waiting_message_keeps_its_session_when_another_session_writes(phone):
    c, _ = new_chat(phone)
    a, b = "softie-first-chat-111111", "softie-other-chat-222222"
    phone.keep(c["thread"], "softie", chosen=True, session=a)
    phone.append("human", text="for first", email=ME, thread=c["thread"], deliver=True)
    asyncio.run(phone.on_send(notification(phone.route_of(c), "later", b)))
    asyncio.run(phone.drain_thread(c["thread"]))
    assert phone.CLIENT.events[-1][3]["reply_to"]["text"].endswith("session=" + a)
    assert "next" not in phone.chat(c["thread"]) and phone.chat(c["thread"])["session"] == a


def test_separate_notify_calls_with_identical_text_keep_both_messages(phone):
    f = notification("", "hello", "softie-first-chat-111111")
    first = asyncio.run(phone.on_send(dict(f, id="s1")))
    second = asyncio.run(phone.on_send(dict(f, id="s7")))
    assert first["message_id"] != second["message_id"]
    assert phone.chat(first["message_id"])["session"] == f["sender_session"]


def test_older_lodge_does_not_change_binding_from_unattributed_words(phone, monkeypatch):
    monkeypatch.setattr(connector_contract, "CAPABILITIES", connector_contract.CAPABILITIES - {"sender_session"})
    c, _ = new_chat(phone)
    phone.keep(c["thread"], "softie", session="softie-first-chat-111111")
    asyncio.run(phone.on_send(notification(phone.route_of(c), "🪵 softie-other-chat-222222 notified")))
    assert phone.chat(c["thread"])["session"] == "softie-first-chat-111111"
    assert texts(phone, c["thread"])[-1] == "🪵 softie-other-chat-222222 notified"


def test_older_lodge_shows_a_wolts_words_as_written(phone, monkeypatch):
    monkeypatch.setattr(connector_contract, "CAPABILITIES", connector_contract.CAPABILITIES - {"sender_session"})
    c, _ = new_chat(phone)
    asyncio.run(phone.on_send(notification(phone.route_of(c), "🦝 softie: Here.\nsoftie: second line")))
    assert texts(phone, c["thread"])[-1] == "Here.\nsoftie: second line"
    asyncio.run(phone.on_send(notification(phone.route_of(c), "🦝 other: not this chat's wolt")))
    assert texts(phone, c["thread"])[-1] == "🦝 other: not this chat's wolt"


def test_icons_travel_inside_the_page_and_the_manifest(phone, tmp_path, monkeypatch):
    monkeypatch.setattr(phone, "DIST", tmp_path)
    page = b'<head><link rel="apple-touch-icon" href="/icon-180.png?v=conch"></head>'
    assert phone.with_icon(page) == page  # no icon file: the page as built
    (phone.DIST / "icon-180.png").write_bytes(b"png")
    inside = phone.with_icon(page).decode()
    assert inside.count("data:image/png;base64,cG5n") == 2 and 'rel="icon"' in inside and "/icon-180.png" not in inside
    manifest = json.loads(phone.app_manifest(b'{"icons": [{"src": "icon-180.png?v=conch"}, {"src": "icon-512.png"}]}'))
    assert [i["src"] for i in manifest["icons"]] == ["data:image/png;base64,cG5n", "icon-512.png"]
    assert phone.app_manifest(b"not json") == b"not json"


@pytest.mark.parametrize("action", ["retry","cancel"])
def test_refused_message_visible_and_resolvable(door, action):
    phone, ask = door
    cookie = log_in(phone, ask)
    c, _ = new_chat(phone)
    thread = c["thread"]
    phone.keep(thread, "softie", chosen=True)
    original = phone.CLIENT.event
    async def refuse(*args):
        return "failed"
    phone.CLIENT.event = refuse
    m = phone.append("human", text="held", email=ME, thread=thread, deliver=True)
    asyncio.run_coroutine_threadsafe(phone.drain_thread(thread), phone.LOOP).result(5)
    assert "/retry" in phone.after(0)[-1]["text"]
    phone.CLIENT.event = original
    code, _, _ = ask("POST", "/api/messages", {"text": f"/{action} {m['n']}", "thread":thread}, Cookie=cookie)
    assert code == 200
    asyncio.run_coroutine_threadsafe(phone.drain_thread(thread), phone.LOOP).result(5)
    assert [body["text"] for _,_,_,body in phone.CLIENT.events] == (["held"] if action=="retry" else [])


def test_unsolicited_message_rolls_back_if_binding_write_fails(phone):
    import sqlite3
    with phone.db() as conn:
        conn.execute("create trigger refuse_binding before insert on chats begin select raise(abort, 'fixture'); end")
    frame = notification("", "hello", "softie-first-chat-111111")
    with pytest.raises(sqlite3.IntegrityError):
        asyncio.run(phone.on_send(frame))
    assert phone.after(0) == []
    with phone.db() as conn:
        conn.execute("drop trigger refuse_binding")
    result = asyncio.run(phone.on_send(frame))
    assert phone.chat(result["message_id"])["session"] == frame["sender_session"]


def test_install_manifest_loads_on_selected_lodge(tmp_path):
    import shutil
    from connector_registry import load_folder
    folder = tmp_path / "phone"
    folder.mkdir()
    supports_writer = "sender_session" in connector_contract.CAPABILITIES
    source = "connector.json" if supports_writer else "connector.pre-714.json"
    shutil.copyfile(SOURCE.with_name(source), folder / "connector.json")
    spec = load_folder(folder, bundled=False)
    assert spec.manifest.can("sender_session") == supports_writer
    assert not spec.manifest.can("delivery_id")


def test_sent_pages_version_and_board_roundtrip(door, tmp_path):
    phone, ask = door
    cookie = log_in(phone, ask)
    c, _ = new_chat(phone)
    writer = "softie-first-chat-111111"
    frame = dict(notification(phone.route_of(c), "here", writer), method="document",
                 filename="plan.html", path=str(tmp_path / "draft.html"))
    Path(frame["path"]).write_text("<title>Plan</title><p>First</p>")
    pid = asyncio.run(phone.on_send(frame))["message_id"]
    path = "/api/page?id=" + pid
    assert ask("GET", path, **OTHER_SITE)[0] == 403
    def read(query=""):
        return json.loads(ask("GET", path + query, Cookie=cookie)[2])
    assert read()["title"] == "Plan"
    change = {"id":pid, "op":{"value":3}, "by":{"kind":"wolt"}}
    assert ask("POST", "/api/page", change, **OTHER_SITE)[0] == 403
    assert ask("POST", "/api/page", change, Cookie=cookie)[0] == 200
    cmd = notification(phone.route_of(c), '/page-change ' + pid + ' {"value":5}', writer)
    assert asyncio.run(phone.on_send(dict(cmd, sender_session="softie-other-chat-222222")))["status"] == "refused"
    assert asyncio.run(phone.on_send(cmd))["status"] == "delivered"
    Path(frame["path"]).write_text("<title>Revised</title><p>Second</p>")
    assert asyncio.run(phone.on_send(frame))["message_id"] == pid
    view = read()
    assert view["html"].endswith("Second</p>") and view["v"] == 2
    assert [x["by"]["kind"] for x in view["changes"]] == ["human","wolt"]
    assert [x["op"]["value"] for x in view["changes"]] == [3,5]
    with phone.db() as conn:
        conn.execute("update page_activity set due=0")
    activities = [m for m in phone.state(0)["messages"] if m.get("activity")]
    assert len(activities) == 1 and activities[0]["thread"] == c["thread"]
    assert activities[0]["activity"]["to"] == 2
    assert not any(m.get("activity") for m in phone.state(activities[0]["n"])["messages"])
    delta = read("&v=2&after=1")
    assert "html" not in delta and [x["n"] for x in delta["changes"]] == [2]
    assert phone.state(0)["pages"][pid] == {"v":2,"n":2}
    assert len([m for m in phone.after(0) if m["kind"] == "wolt" and m.get("page")]) == 1
    patch = next(m for m in phone.after(0) if m["kind"] == "patch" and m["of"] == pid)
    assert patch["page"]["v"] == 2
    assert ask("POST", "/api/page", {"id":pid,"op":"x"*4001}, Cookie=cookie)[0] == 400
    assert ask("GET", path+"&after=nan", Cookie=cookie)[0] == 400


def test_page_filename_is_local_to_writer_and_chat(phone, tmp_path):
    c, _ = new_chat(phone)
    d, _ = new_chat(phone)
    source = tmp_path / "notes.htm"
    source.write_text("<title>Notes</title>")
    def send(chat, writer):
        return asyncio.run(phone.on_send(dict(notification(phone.route_of(chat), "notes", writer),
                                              method="document", filename=source.name, path=str(source))))
    a, b = "softie-first-chat-111111", "softie-other-chat-222222"
    ids = {send(c,a)["message_id"], send(c,b)["message_id"], send(d,a)["message_id"]}
    assert len(ids) == 3
    source.write_bytes(b"x" * (phone.PAGE_HTML + 1))
    big = send(c,a)["message_id"]
    msg = next(m for m in phone.after(0) if m["id"] == big)
    assert "page" not in msg and msg["files"][0]["size"] == phone.PAGE_HTML + 1


def test_on_this_computer_a_write_without_the_browsers_word_is_refused(door):
    phone, ask = door
    c, _ = new_chat(phone)
    writes = [("/api/messages", {"text": "hi", "who": {"softie": "in"}}), ("/api/rename", {"thread": c["thread"], "name": "x"}),
              ("/api/react", {"id": c["thread"], "emoji": "👍"}),
              (f"/api/files?thread={c['thread']}&name=a.txt&size=3", b"abc"), (f"/api/voice?thread={c['thread']}", b"ogg")]
    before = len(phone.after(0))
    for path, body in writes:
        status, _, raw = ask("POST", path, body, **{"Sec-Fetch-Site": None})  # curl, a script, a wolt posting as the owner
        assert status == 403 and "A wolt: use your own lines" in json.loads(raw)["error"], path
    assert len(phone.after(0)) == before and phone.state(0)["names"] == {}
    assert ask("GET", "/api/state", **{"Sec-Fetch-Site": None})[0] == 200  # reads are unchanged
    assert ask("POST", "/api/rename", {"thread": c["thread"], "name": "x"}, **{"Sec-Fetch-Site": "same-origin"})[0] == 200
    assert ask("POST", "/api/messages", {"text": "hi", "who": {"softie": "in"}, "cid": "s1"}, **{"Sec-Fetch-Site": "same-origin"})[0] == 200
    files = ask("POST", f"/api/files?thread={c['thread']}&name=a.txt&size=3", b"abc", **{"Sec-Fetch-Site": "same-origin"})
    assert files[0] == 200


def test_a_change_must_come_from_the_address_the_page_was_opened_at(door):
    """The lodge hands over the address the browser asked at (Host) and where the request came from (Origin)."""
    phone, ask = door
    body = {"text": "hi", "who": {"softie": "in"}}
    assert ask("POST", "/api/messages", body, Origin="http://other-app.localhost:7777")[0] == 403
    assert ask("POST", "/api/messages", body, Host="home.example.org", Origin="https://evil.example")[0] == 403
    assert ask("POST", "/api/messages", body, Host="home.example.org", Origin="https://home.example.org", **{"Sec-Fetch-Site": None})[0] == 403
    assert phone.after(0) == []
    assert ask("POST", "/api/messages", body, Origin="http://localhost:7777")[0] == 200
    assert ask("POST", "/api/messages", {"text": "again", "who": {"softie": "in"}}, Host="home.example.org", Origin="https://home.example.org")[0] == 200


def test_the_pages_address_is_the_lodges_own_tunnel(phone, monkeypatch):
    replies = iter([{"mode": "named", "url": "https://home.example.org"}, {"mode": "quick", "url": "https://x.trycloudflare.com"}, {"mode": "none", "url": None}])

    class Answer:
        def __init__(self, d): self.d = d
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, *a): return json.dumps(self.d).encode()

    monkeypatch.setattr(phone.urllib.request, "urlopen", lambda url, timeout=None: Answer(next(replies)))
    assert phone.phone_origin() == "https://home.example.org"
    assert phone.phone_origin() == "https://home.example.org"  # kept for a minute, not asked again
    for _ in range(2):  # a passing address or no tunnel: the phone has no public address
        phone._ORIGIN["at"] = 0
        assert phone.phone_origin() == ""


def test_an_open_page_learns_that_the_page_changed(phone, tmp_path, monkeypatch):
    monkeypatch.setattr(phone, "DIST", tmp_path)
    assert phone.state(0)["version"] == phone.VERSION  # no page to speak of
    page = tmp_path / "index.html"
    page.write_text("one")
    os.utime(page, (1000, 1000))
    first = phone.state(0)["version"]
    os.utime(page, (2000, 2000))
    assert first != phone.state(0)["version"] and first == phone.VERSION + "-1000"


def test_older_lodge_still_notifies_the_owners_devices_of_a_wolts_words(phone, monkeypatch):
    monkeypatch.setattr(connector_contract, "CAPABILITIES", connector_contract.CAPABILITIES - {"sender_session"})
    c, _ = new_chat(phone)
    with phone.db() as conn:
        conn.execute("insert into subscriptions values('https://push.example/one', '{}')")
    asyncio.run(phone.on_send(notification(phone.route_of(c), "🦝 softie: Here.")))
    asyncio.run(phone.on_send(notification(phone.route_of(c), "🪵 softie-other-chat-222222 notified")))
    with phone.db() as conn:
        queued = [json.loads(r[0]).get("text") for r in conn.execute("select m.data from pushes p join messages m using(n)")]
    assert queued == ["Here."]


def test_the_owner_stops_only_a_live_session_of_that_wolt(phone, monkeypatch):
    live = {"softie": [{"name": "softie-a-b-123456"}], "commie": [{"name": "commie-c-d-654321"}]}
    monkeypatch.setattr(phone, "wolt_sessions", lambda wolt: live.get(wolt, []))
    asked = []

    class Answer:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, *a): return b'{"status": "stopped"}'

    def fetch(req, timeout=None):
        asked.append((req.get_method(), req.full_url))
        return Answer()
    monkeypatch.setattr(phone.urllib.request, "urlopen", fetch)
    assert phone.stop_session("softie", "softie-a-b-123456") == (200, {"ok": True})
    assert asked == [("POST", phone.LODGE_API + "/sessions/softie-a-b-123456/stop")]
    for wolt, name in [("softie", "commie-c-d-654321"), ("softie", "softie-gone-one-111111"), ("softie", "../restart"), ("softie", None), ("", "softie-a-b-123456")]:
        assert phone.stop_session(wolt, name)[0] == 404
    assert len(asked) == 1
    monkeypatch.setattr(phone, "wolt_sessions", lambda wolt: None)
    assert phone.stop_session("softie", "softie-a-b-123456")[0] == 502


def test_the_owner_makes_a_new_wolt_through_the_lodge(phone, monkeypatch):
    import io
    asked, answer = [], {}

    class Answer(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fetch(req, timeout=None):
        asked.append((req.get_method(), req.full_url, json.loads(req.data) if req.data else None))
        if answer.get("code"):
            raise phone.urllib.error.HTTPError(req.full_url, answer["code"], "no", {}, io.BytesIO(json.dumps({"detail": answer["detail"]}).encode()))
        return Answer(json.dumps({"name": "maple-sly-pond-1a2b3c", "wolt": "maple"}).encode())
    monkeypatch.setattr(phone.urllib.request, "urlopen", fetch)
    code, made = phone.create_wolt(" Maple ", "Beaver")
    assert (code, {k: made[k] for k in ("ok", "wolt", "session")}) == (200, {"ok": True, "wolt": "maple", "session": "maple-sly-pond-1a2b3c"})
    assert phone.chat(made["thread"])["session"] == "maple-sly-pond-1a2b3c", "the new wolt's chat talks to its first session"
    assert asked == [("POST", phone.LODGE_API + "/sessions/new/create", {"name": "Maple", "type": "beaver"})]
    for name, kind in [("", "beaver"), ("maple", ""), (None, "beaver"), ("maple", None), ("x" * 61, "beaver")]:
        assert phone.create_wolt(name, kind)[0] == 400
    assert len(asked) == 1, "nothing asked of the lodge for a form that isn't filled in"
    # an engine and a model, when chosen, go to the lodge as they are; left out, the lodge's defaults apply
    assert phone.create_wolt("maple", "beaver", "codex", "gpt-6")[0] == 200
    assert phone.create_wolt("maple", "beaver", "", "")[0] == 200
    assert asked[1:] == [("POST", phone.LODGE_API + "/sessions/new/create",
                          {"name": "maple", "type": "beaver", "harness": "codex", "model": "gpt-6"}),
                         ("POST", phone.LODGE_API + "/sessions/new/create", {"name": "maple", "type": "beaver"})]
    for harness, model in [(1, None), ("x" * 41, None), (None, ["m"]), (None, "m" * 161)]:
        assert phone.create_wolt("maple", "beaver", harness, model)[0] == 400
    assert len(asked) == 3
    answer.update(code=409, detail="a wolt named maple already exists")
    assert phone.create_wolt("maple", "beaver") == (409, {"error": "a wolt named maple already exists"})
    answer.update(code=500, detail="boom")
    assert phone.create_wolt("maple", "beaver")[0] == 502


def _lodge_answers(phone, monkeypatch, answer):
    import io
    asked = []

    class Answer(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def fetch(req, timeout=None):
        asked.append((req.get_method(), req.full_url, json.loads(req.data) if req.data else None))
        if isinstance(answer, Exception):
            raise answer
        return Answer(json.dumps(answer).encode())
    monkeypatch.setattr(phone.urllib.request, "urlopen", fetch)
    return asked


def test_say_hi_starts_a_session_and_keeps_its_chat(phone, monkeypatch):
    asked = _lodge_answers(phone, monkeypatch, {"name": "softie-sly-pond-1a2b3c"})
    assert not phone.welcomed()
    code, said = phone.say_hello("softie")
    assert code == 200 and said["session"] == "softie-sly-pond-1a2b3c" and said["thread"]
    assert asked == [("POST", phone.LODGE_API + "/sessions/new/lodge", {"wolt": "softie"})], "the lodge starts it; nothing is typed for you"
    c = phone.chat(said["thread"])
    assert c["wolt"] == "softie" and c["session"] == "softie-sly-pond-1a2b3c", "your first words in that chat go to that session"
    [root] = [m for m in phone.after(0) if m["id"] == said["thread"]]
    assert root["kind"] == "wolt" and root["meta"]["note"] == "lodge", "the chat opens on the lodge's notice, not on your words"
    assert root["meta"]["session"] == "softie-sly-pond-1a2b3c", "its terminal is the session's"
    assert phone.welcomed(), "the welcome card is gone for good"


def test_say_hi_refuses_an_unknown_wolt_and_a_lodge_that_does_not_answer(phone, monkeypatch):
    asked = _lodge_answers(phone, monkeypatch, OSError("down"))
    assert phone.say_hello("nobody")[0] == 404
    assert phone.say_hello(None)[0] == 404
    assert asked == [], "nothing asked of the lodge for a wolt it doesn't have"
    assert phone.say_hello("softie")[0] == 502
    assert not phone.welcomed(), "the card stays when the wolt didn't wake"
    assert phone.chats() == [], "and no chat is left behind"


def test_opening_a_wolt_joins_the_session_it_already_runs(phone, monkeypatch):
    # another wolt made softie through the lodge's own API: a session runs, and no chat has it yet
    live = [{"name": "softie-new-1", "wolt": "softie", "at": 2}, {"name": "softie-old-0", "wolt": "softie", "at": 1}]
    monkeypatch.setattr(phone, "wolt_sessions", lambda wolt="", earlier=False, **k: list(live) if wolt == "softie" else [])
    code, joined = phone.join_running("softie")
    assert code == 200 and joined["session"] == "softie-new-1" and joined["thread"], "the newest live session"
    c = phone.chat(joined["thread"])
    assert c["wolt"] == "softie" and c["session"] == "softie-new-1", "your first words go to that session"
    [root] = [m for m in phone.after(0) if m["id"] == joined["thread"]]
    assert root["meta"]["note"] == "lodge" and "is working" in root["text"]
    again = phone.join_running("softie")[1]
    assert again["session"] == "softie-old-0", "a session that has its chat is not joined twice"
    assert phone.join_running("softie")[1] == {"ok": True, "wolt": "softie", "session": "", "thread": ""}
    assert len(phone.chats()) == 2


def test_opening_a_wolt_with_nothing_running_keeps_no_chat(phone, monkeypatch):
    monkeypatch.setattr(phone, "wolt_sessions", lambda wolt="", earlier=False, **k: [])
    assert phone.join_running("softie") == (200, {"ok": True, "wolt": "softie", "session": "", "thread": ""})
    assert phone.join_running("nobody")[0] == 404
    monkeypatch.setattr(phone, "wolt_sessions", lambda *a, **k: None)
    assert phone.join_running("softie")[0] == 502
    assert phone.chats() == []


def test_a_started_session_with_no_name_gets_no_chat(phone, monkeypatch):
    _lodge_answers(phone, monkeypatch, {})
    code, said = phone.say_hello("softie")
    assert code == 200 and said["session"] == "" and said["thread"] == ""
    assert phone.chats() == []


def test_the_new_wolt_form_lists_the_lodge_creatures(phone, monkeypatch):
    import io

    class Answer(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False
    payload = {"sizes": [{"id": "otter", "emoji": "🦦"}, {"id": "beaver", "emoji": "🦫"}],
               "custom": [{"id": "fox", "emoji": "🦊", "size": "raccoon", "wolts": []}, {"bad": 1}]}
    monkeypatch.setattr(phone.urllib.request, "urlopen", lambda req, timeout=None: Answer(json.dumps(payload).encode()))
    assert phone.lodge_creatures() == [{"id": "otter", "emoji": "🦦", "size": "otter"}, {"id": "beaver", "emoji": "🦫", "size": "beaver"},
                                       {"id": "fox", "emoji": "🦊", "size": "raccoon"}]
    def down(req, timeout=None): raise OSError("down")
    monkeypatch.setattr(phone.urllib.request, "urlopen", down)
    assert phone.lodge_creatures() is None


def test_the_owner_puts_a_hat_on_a_wolt_through_the_lodge(phone, monkeypatch):
    asked = []

    class Answer:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, *a): return b'{"ok": true, "look": {"hat": "beret"}}'

    def fetch(req, timeout=None):
        asked.append((req.get_method(), req.full_url, json.loads(req.data)))
        return Answer()
    monkeypatch.setattr(phone.urllib.request, "urlopen", fetch)
    assert phone.set_look("softie", {"hat": "beret", "other": "ignored"}) == (200, {"ok": True})
    assert phone.set_look("softie", {"hat": ""}) == (200, {"ok": True})
    assert asked == [("PATCH", phone.LODGE_API + "/wolts/softie/settings", {"look": {"hat": "beret"}}),
                     ("PATCH", phone.LODGE_API + "/wolts/softie/settings", {"look": {"hat": ""}})]
    # only the owner's own wolts, and a hat is a name
    for wolt, look in [("nobody", {"hat": "beret"}), ("../x", {"hat": "beret"}), (None, {"hat": "beret"})]:
        assert phone.set_look(wolt, look)[0] == 404
    assert phone.set_look("softie", {"hat": 3})[0] == 400
    assert len(asked) == 2

    # a lodge that says no (too old to know looks, or a bad id): its reason comes back, nothing breaks
    def refuse(req, timeout=None):
        raise phone.urllib.error.HTTPError(req.full_url, 400, "bad", {}, io.BytesIO(b'{"error": "body must contain harness, model and/or display_name only"}'))
    monkeypatch.setattr(phone.urllib.request, "urlopen", refuse)
    assert phone.set_look("softie", {"hat": "beret"}) == (400, {"error": "body must contain harness, model and/or display_name only"})


def test_the_page_gets_each_wolts_hat_and_nothing_else_of_its_look(phone):
    phone.wolts = lambda: [{"wolt": "softie", "owner": ME, "creature": "raccoon", "look": {"hat": "beret", "cape": "red"}},
                           {"wolt": "commie", "owner": ME, "creature": "beaver"},
                           {"wolt": "astre", "owner": ME, "creature": "raccoon", "look": {"hat": 7}}]
    s = phone.state(0)
    assert s["looks"] == {"softie": {"hat": "beret"}}
    assert all("look" not in w for w in s["members"]["wolts"])


def test_new_session_with_engine_label_binds_once_and_never_repoints_dm(phone):
    c, _ = new_chat(phone, "commie")
    old = "commie-chunky-birch-123abc"
    new = "commie-dusty-elm-960cdc"
    # Fresh DM binds its first session (even with engine label).
    line = f"🪵 new session for commie (claude/opus)\nhttps://lodge.example/tui?session={old}"
    assert phone.lodge_line(phone.chat(c["thread"]), line) == (f"New session: {old}", "new")
    assert phone.chat(c["thread"])["session"] == old
    # A subsequent new-session line for a different session never overwrites the bound DM.
    line2 = f"🪵 new session for commie (claude/opus)\nhttps://lodge.example/tui?session={new}"
    assert phone.lodge_line(phone.chat(c["thread"]), line2) == ("", "")
    assert phone.chat(c["thread"])["session"] == old


def test_new_session_notice_for_another_wolt_does_not_change_binding(phone):
    c, _ = new_chat(phone, "commie")
    old = "commie-chunky-birch-123abc"
    phone.keep(c["thread"], c["wolt"], session=old)
    text = "🪵 new session for Softie (claude/opus)\nhttps://lodge.example/tui?session=softie-sly-pine-123abc"
    assert phone.lodge_line(phone.chat(c["thread"]), text) == (text, "")
    assert phone.chat(c["thread"])["session"] == old


def test_fresh_chat_hands_first_text_to_capable_lodge_as_one_message(phone):
    phone.CLIENT.welcome = {"features": ["fresh_chat", "session_follow_guard"]}
    c, m = new_chat(phone)
    asyncio.run(phone.hand_in(c, m))
    assert phone.CLIENT.events == [("message", phone.route_of(c), ME, {"text": "hello", "fresh_wolt": "softie"})]
    assert phone.chat(c["thread"])["chosen"] is True


def test_fresh_chat_falls_back_to_new_then_text_on_older_lodge(phone):
    phone.CLIENT.welcome = {"features": []}
    c, m = new_chat(phone)
    asyncio.run(phone.hand_in(c, m))
    events = phone.CLIENT.events
    assert [kind for kind, _, _, _ in events] == ["command", "message"]
    assert events[0][3]["name"] == "new"
    assert events[1][3]["text"] == "hello"
    assert "fresh_wolt" not in events[1][3]


def test_old_lodge_accepts_existing_direct_text_without_guard(phone):
    phone.CLIENT.welcome = {"features": []}
    c, _ = new_chat(phone)
    phone.keep(c["thread"], c["wolt"], chosen=True, session="softie-trial-chat-abcdef")
    message = phone.append("human", None, email=ME, text="hello again", thread=c["thread"])
    asyncio.run(phone.hand_in(phone.chat(c["thread"]), message))
    assert phone.CLIENT.events[-1][3]["text"] == "hello again"


def test_full_session_switch_line_does_not_overwrite_bound_dm(phone):
    c, _ = new_chat(phone, "commie")
    old, new = "commie-chunky-birch-123abc", "commie-dusty-elm-960cdc"
    phone.keep(c["thread"], c["wolt"], session=old)
    text = f"🪵 now talking to 🦝 Commie ({new}, claude/opus)\nyour next message goes there."
    assert phone.lodge_line(phone.chat(c["thread"]), text) == ("", "")
    assert phone.chat(c["thread"])["session"] == old


def test_session_switch_confirmation_for_other_wolt_keeps_current_binding(phone):
    c, _ = new_chat(phone, "commie")
    old = "commie-chunky-birch-123abc"
    phone.keep(c["thread"], c["wolt"], session=old)
    text = "now talking to softie-sly-pine-123abc"
    assert phone.lodge_line(phone.chat(c["thread"]), text) == (text, "")
    assert phone.chat(c["thread"])["session"] == old


def test_opener_receipt_names_queued_session_without_selecting_it_early(phone):
    from connector_contract import Reply
    c, _ = new_chat(phone, "commie")
    name = "commie-dusty-elm-960cdc"
    phone.keep(c["thread"], c["wolt"], opener_event=f"phone:{c['thread']}:{c['thread']}")
    frame = {"type": "say", "event": f"phone:{c['thread']}:{c['thread']}",
             "route": {"chat_id": phone.route_of(c)},
             "reply": connector_protocol.reply_to_wire(Reply(f"🪵 opener queued for {name}"))}
    asyncio.run(phone.on_say(frame))
    asyncio.run(phone.on_say(frame))
    assert not phone.chat(c["thread"]).get("session")
    notes = [m for m in phone.after(0) if m.get("thread") == c["thread"] and m.get("meta", {}).get("note") == "queued"]
    assert len(notes) == 1 and notes[0]["meta"]["queued_session"] == name
    assert not notes[0]["meta"].get("session")
    phone.lodge_line(phone.chat(c["thread"]), f"🪵 {name} notified\nhttps://lodge.example/tui?session={name}")
    assert phone.chat(c["thread"])["session"] == name


def test_fresh_chat_waits_for_a_connection_instead_of_refusing(phone):
    phone.CLIENT.welcome = None
    c, m = new_chat(phone)
    with pytest.raises(phone.AwaitReceipt):
        asyncio.run(phone.hand_in(c, m))
    assert phone.CLIENT.events == []
    assert not phone.chat(c["thread"]).get("chosen")


def test_selection_edit_without_route_never_repoints_a_bound_dm(phone):
    from connector_contract import Reply
    c, _ = new_chat(phone, "commie")
    other, _ = new_chat(phone, "commie")
    old, new = "commie-chunky-birch-123abc", "commie-dusty-elm-960cdc"
    phone.keep(c["thread"], c["wolt"], session=old)
    phone.keep(other["thread"], other["wolt"], session=old)
    frame = {"event": f"phone:{c['thread']}:talk-test", "reply": connector_protocol.reply_to_wire(
        Reply(f"🪵 now talking to 🦝 Commie ({new}, claude/opus)\nyour next message goes there."))}
    asyncio.run(phone.on_edit(frame))
    assert phone.chat(c["thread"])["session"] == old
    assert phone.chat(other["thread"])["session"] == old


def test_followup_waits_until_fresh_opener_has_a_session(phone):
    c, _ = new_chat(phone, "commie")
    phone.keep(c["thread"], c["wolt"], chosen=True, opener_pending=True, opener_started=time.time())
    message = phone.append("human", None, email=ME, text="and another thing", thread=c["thread"])
    name = "commie-dusty-elm-960cdc"
    async def run():
        token = phone.DELIVERY_N.set(90210)
        try:
            pending = asyncio.create_task(phone.hand_in(phone.chat(c["thread"]), message))
            await asyncio.sleep(0.05)
            assert not phone.CLIENT.events
            phone.keep(c["thread"], c["wolt"], session=name)
            await pending
        finally:
            phone.DELIVERY_N.reset(token)
    asyncio.run(run())
    [(kind, _, _, body)] = phone.CLIENT.events
    assert kind == "message" and body["text"] == "and another thing"
    assert body["reply_to"]["text"].endswith("session=" + name)


def test_lost_opener_receipt_does_not_resend_it_as_an_ordinary_message(phone):
    c, message = new_chat(phone, "commie")
    seen = []
    async def event(kind, route, sender, body, eid):
        seen.append((kind, body, eid))
        return "pending" if len(seen) == 1 else "duplicate"
    phone.CLIENT.event = event
    token = phone.DELIVERY_N.set(90211)
    try:
        with pytest.raises(phone.AwaitReceipt):
            asyncio.run(phone.hand_in(phone.chat(c["thread"]), message))
        phone.keep(c["thread"], c["wolt"], session="commie-dusty-elm-960cdc")
        asyncio.run(phone.hand_in(phone.chat(c["thread"]), message))
    finally:
        phone.DELIVERY_N.reset(token)
    assert len(seen) == 2 and seen[0] == seen[1]
    assert seen[0][0] == "message" and seen[0][1]["fresh_wolt"] == "commie"


def test_late_opener_wake_does_not_undo_a_bound_session(phone):
    c, _ = new_chat(phone, "commie")
    opener, chosen = "commie-dusty-elm-960cdc", "commie-chunky-birch-123abc"
    phone.keep(c["thread"], c["wolt"], session=chosen, opener_expected=opener)
    text = f"🪵 {opener} notified\nhttps://lodge.example/tui?session={opener}"
    line, note = phone.lodge_line(phone.chat(c["thread"]), text)
    assert note == "lodge" and "stays on" in line
    assert phone.chat(c["thread"])["session"] == chosen


def test_late_opener_wake_without_its_lost_receipt_preserves_bound_session(phone):
    c, _ = new_chat(phone, "commie")
    opener, chosen = "commie-dusty-elm-960cdc", "commie-chunky-birch-123abc"
    phone.keep(c["thread"], c["wolt"], session=chosen, opener_pending=True)
    text = f"🪵 {opener} notified\nhttps://lodge.example/tui?session={opener}"
    line, note = phone.lodge_line(phone.chat(c["thread"]), text)
    assert note == "lodge" and "stays on" in line
    assert phone.chat(c["thread"])["session"] == chosen


def test_refused_opener_clears_pending_and_tells_owner_to_resend(phone):
    from connector_contract import Reply
    c, _ = new_chat(phone, "commie")
    event = f"phone:{c['thread']}:{c['thread']}"
    phone.keep(c["thread"], c["wolt"], chosen=True, opener_pending=True, opener_event=event)
    frame = {"event": event, "route": {"chat_id": phone.route_of(c)},
             "reply": connector_protocol.reply_to_wire(Reply("🪵 not queued for commie: mailbox_pending"))}
    asyncio.run(phone.on_say(frame))
    updated = phone.chat(c["thread"])
    assert not updated.get("chosen") and not updated.get("opener_pending")
    assert any("Send the message again" in text for text in texts(phone, c["thread"]))


def test_opener_refused_before_transport_receipt_does_not_restore_pending(phone):
    from connector_contract import Reply
    c, message = new_chat(phone, "commie")
    async def event(kind, route, sender, body, eid):
        await phone.on_say({"event": eid, "route": route,
                             "reply": connector_protocol.reply_to_wire(Reply("🪵 not queued for commie: mailbox_pending"))})
        return "accepted"
    phone.CLIENT.event = event
    asyncio.run(phone.hand_in(c, message))
    updated = phone.chat(c["thread"])
    assert not updated.get("chosen") and not updated.get("opener_pending")
    assert any("Send the message again" in text for text in texts(phone, c["thread"]))


def test_late_guarded_inbox_notification_preserves_bound_session(phone):
    c, _ = new_chat(phone, "commie")
    old, chosen = "commie-dusty-elm-960cdc", "commie-chunky-birch-123abc"
    phone.keep(c["thread"], c["wolt"], session=chosen)
    line = f"🪵 {old} notified\nhttps://lodge.example/tui?session={old}\n[phone-was:{old}]"
    message, note = phone.lodge_line(phone.chat(c["thread"]), line)
    assert note == "lodge" and "stays on" in message
    assert phone.chat(c["thread"])["session"] == chosen


def test_guarded_inbox_notification_never_repoints_bound_dm(phone):
    c, _ = new_chat(phone, "commie")
    old, new = "commie-chunky-birch-123abc", "commie-dusty-elm-960cdc"
    phone.keep(c["thread"], c["wolt"], session=old)
    line = f"🪵 {new} notified\nhttps://lodge.example/tui?session={new}\n[phone-was:{old}]"
    message, note = phone.lodge_line(phone.chat(c["thread"]), line)
    assert note == "lodge" and "stays on" in message
    assert phone.chat(c["thread"])["session"] == old


def test_normal_direct_text_requests_session_follow_guard(phone):
    c, _ = new_chat(phone, "commie")
    phone.keep(c["thread"], c["wolt"], chosen=True, session="commie-chunky-birch-123abc")
    message = phone.append("human", None, email=ME, text="hello", thread=c["thread"])
    observed = []
    async def event(kind, route, sender, body, eid):
        observed.append(body)
        return "accepted"
    phone.CLIENT.event = event
    asyncio.run(phone.hand_in(phone.chat(c["thread"]), message))
    assert observed[0]["guard_session"] is True


def test_accepted_opener_with_no_handler_response_times_out_and_holds_followup(phone, monkeypatch):
    c, _ = new_chat(phone)
    event = f"phone:{c['thread']}:{c['thread']}"
    phone.keep(c["thread"], c["wolt"], chosen=True, opener_pending=True, opener_event=event)
    async def no_wait(_):
        pass
    monkeypatch.setattr(phone.asyncio, "sleep", no_wait)
    asyncio.run(phone.watch_opener(c["thread"], event))
    updated = phone.chat(c["thread"])
    assert not updated.get("opener_pending") and updated.get("opener_unconfirmed") is True
    assert not updated.get("frozen")
    message = phone.append("human", None, email=ME, text="follow up", thread=c["thread"])
    with pytest.raises(phone.RefusedDelivery):
        asyncio.run(phone.hand_in(updated, message))
    assert not phone.CLIENT.events
    assert any("Start a new chat" in t for t in texts(phone, c["thread"]))


def test_untagged_wake_failure_marks_pending_opener_unconfirmed(phone):
    c, _ = new_chat(phone)
    phone.keep(c["thread"], c["wolt"], chosen=True, opener_pending=True, opener_event="opener")
    phone.lodge_line(phone.chat(c["thread"]),
                     "🪵 your mail for softie is waiting, but softie can't wake now: earlier start unconfirmed")
    updated = phone.chat(c["thread"])
    assert not updated.get("opener_pending") and updated.get("opener_unconfirmed") is True
    assert not updated.get("frozen")


def test_queued_opener_survives_slow_wake_and_routes_followup(phone, monkeypatch):
    from connector_contract import Reply
    c, opener = new_chat(phone, "commie")
    name = "commie-dusty-elm-960cdc"
    async def accept_and_queue(kind, route, sender, body, eid):
        await phone.on_say({"event": eid, "route": route,
            "reply": connector_protocol.reply_to_wire(Reply(f"🪵 opener queued for {name}"))})
        return "accepted"
    phone.CLIENT.event = accept_and_queue
    asyncio.run(phone.hand_in(c, opener))
    pending = phone.chat(c["thread"])
    assert pending.get("session") == name and not pending.get("opener_pending") and "next" not in pending
    async def no_wait(_):
        pass
    monkeypatch.setattr(phone.asyncio, "sleep", no_wait)
    asyncio.run(phone.watch_opener(c["thread"], pending["opener_event"]))
    assert not any("Could not confirm" in t for t in texts(phone, c["thread"]))
    phone.lodge_line(phone.chat(c["thread"]), f"🪵 {name} notified\nhttps://lodge.example/tui?session={name}")
    assert phone.chat(c["thread"])["session"] == name
    assert not phone.chat(c["thread"]).get("opener_waiting_wake")
    phone.CLIENT.event = type(phone.CLIENT).event.__get__(phone.CLIENT)
    message = phone.append("human", None, email=ME, text="follow up", thread=c["thread"])
    token = phone.DELIVERY_N.set(123456)
    try:
        asyncio.run(phone.hand_in(phone.chat(c["thread"]), message))
    finally:
        phone.DELIVERY_N.reset(token)
    assert phone.CLIENT.events[-1][3]["reply_to"]["text"].endswith("session=" + name)


def test_followup_to_reserved_opener_waits_for_actual_wake(phone):
    from connector_contract import Reply
    c, opener = new_chat(phone, "commie")
    name = "commie-dusty-elm-960cdc"
    async def queue(kind, route, sender, body, eid):
        await phone.on_say({"event": eid, "route": route,
            "reply": connector_protocol.reply_to_wire(Reply(f"🪵 opener queued for {name}"))})
        return "accepted"
    phone.CLIENT.event = queue
    asyncio.run(phone.hand_in(c, opener))
    phone.CLIENT.event = type(phone.CLIENT).event.__get__(phone.CLIENT)
    followup = phone.append("human", None, email=ME, text="second", thread=c["thread"])
    token = phone.DELIVERY_N.set(654321)
    try:
        with pytest.raises(phone.AwaitReceipt):
            asyncio.run(phone.hand_in(phone.chat(c["thread"]), followup))
        assert not phone.CLIENT.events
        phone.lodge_line(phone.chat(c["thread"]), f"🪵 {name} notified\nhttps://lodge.example/tui?session={name}")
        asyncio.run(phone.hand_in(phone.chat(c["thread"]), followup))
    finally:
        phone.DELIVERY_N.reset(token)
    assert phone.CLIENT.events[-1][3]["reply_to"]["text"].endswith("session=" + name)


def test_two_followups_stay_queued_in_order_until_reserved_session_wakes(phone):
    from connector_contract import Reply
    c, opener = new_chat(phone, "commie")
    name = "commie-dusty-elm-960cdc"
    async def queue(kind, route, sender, body, eid):
        await phone.on_say({"event": eid, "route": route,
            "reply": connector_protocol.reply_to_wire(Reply(f"🪵 opener queued for {name}"))})
        return "accepted"
    phone.CLIENT.event = queue
    asyncio.run(phone.hand_in(c, opener))
    phone.CLIENT.event = type(phone.CLIENT).event.__get__(phone.CLIENT)
    phone.append("human", "a", email=ME, text="one", thread=c["thread"], deliver=True)
    phone.append("human", "b", email=ME, text="two", thread=c["thread"], deliver=True)
    asyncio.run(phone.drain_thread(c["thread"]))
    assert not phone.CLIENT.events
    assert any("Waiting for the session" in t for t in texts(phone, c["thread"]))
    with phone.db() as conn:
        assert conn.execute("select count(*) from delivery where thread=?", (c["thread"],)).fetchone()[0] == 2
        conn.execute("update delivery set due=0 where thread=?", (c["thread"],))
    phone.lodge_line(phone.chat(c["thread"]), f"🪵 {name} notified\nhttps://lodge.example/tui?session={name}")
    asyncio.run(phone.drain_thread(c["thread"]))
    messages = [body for kind, _, _, body in phone.CLIENT.events if kind == "message"]
    assert [body["text"] for body in messages] == ["one", "two"]
    assert all(body["reply_to"]["text"].endswith("session=" + name) for body in messages)


def test_ended_reserved_opener_releases_followup_to_core(phone):
    c, _ = new_chat(phone, "commie")
    name = "commie-dusty-elm-960cdc"
    phone.keep(c["thread"], c["wolt"], chosen=True, session=name, opener_event="open-event",
               opener_expected=name, opener_waiting_wake=True, opener_wake_started=time.time())
    line = "🪵 your mail for commie is waiting, but commie can't wake now: the session it was sent to has ended; send it again to the wolt"
    phone.lodge_line(phone.chat(c["thread"]), line)
    updated = phone.chat(c["thread"])
    assert not updated.get("opener_waiting_wake") and not updated.get("frozen")
    message = phone.append("human", None, email=ME, text="follow up", thread=c["thread"])
    token = phone.DELIVERY_N.set(777777)
    try:
        asyncio.run(phone.hand_in(updated, message))
    finally:
        phone.DELIVERY_N.reset(token)
    assert [event[0] for event in phone.CLIENT.events] == ["message"]
    assert phone.CLIENT.events[0][3]["reply_to"]["text"].endswith("session=" + name)


def test_unconfirmed_reserved_session_backstop_marks_dm_unconfirmed(phone):
    c, _ = new_chat(phone, "commie")
    name = "commie-dusty-elm-960cdc"
    phone.keep(c["thread"], c["wolt"], chosen=True, session=name, opener_expected=name,
               opener_waiting_wake=True, opener_wake_started=time.time()-181)
    message = phone.append("human", "waiting-backstop", email=ME, text="follow up", thread=c["thread"], deliver=True)
    async def run():
        task = asyncio.create_task(phone.delivery_worker())
        await asyncio.sleep(.15)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    asyncio.run(run())
    updated = phone.chat(c["thread"])
    assert not updated.get("opener_waiting_wake") and updated.get("opener_unconfirmed") is True
    assert not updated.get("frozen")
    assert any("Start a new chat" in t for t in texts(phone, c["thread"]))
    with phone.db() as conn:
        assert conn.execute("select 1 from delivery_held where n=?", (message["n"],)).fetchone()


class _LodgeSays:
    """What the lodge answers one request with, for the calls the owner makes from the page."""
    def __init__(self, body=b"{}"): self.body = body
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self, *a): return self.body


def _asked_lodge(phone, monkeypatch, answer=b"{}", refuse=None):
    asked = []

    def fetch(req, timeout=None):
        asked.append((req.get_method(), req.full_url) if hasattr(req, "full_url") else ("GET", req))
        if refuse:
            raise phone.urllib.error.HTTPError(req.full_url, refuse[0], "no", {}, io.BytesIO(json.dumps({"error": refuse[1]}).encode()))
        return _LodgeSays(answer)
    monkeypatch.setattr(phone.urllib.request, "urlopen", fetch)
    return asked


def test_the_lodge_lists_a_wolts_earlier_sessions_apart_from_its_live_ones(phone, monkeypatch):
    rows = {"sessions": [
        {"name": "softie-a-b-123456", "wolt": "softie", "status": "running", "alive": True, "last_activity": 30},
        {"name": "softie-c-d-222222", "wolt": "softie", "status": "stopped", "last_activity": 20, "title": "Old work"},
        {"name": "softie-e-f-333333", "wolt": "softie", "status": "running", "alive": False, "created_at": 10},
        {"name": "commie-g-h-444444", "wolt": "commie", "status": "stopped", "last_activity": 40},
    ]}
    monkeypatch.setattr(phone, "LODGE_URL", "https://home.example.org")
    _asked_lodge(phone, monkeypatch, json.dumps(rows).encode())
    assert [s["name"] for s in phone.wolt_sessions("softie")] == ["softie-a-b-123456"]
    earlier = phone.wolt_sessions("softie", earlier=True)
    assert [(s["name"], s["at"], s["terminal"]) for s in earlier] == [("softie-c-d-222222", 20, ""), ("softie-e-f-333333", 10, "")]


def test_wolt_sessions_without_a_wolt_lists_all_wolts_with_chat_links(phone, monkeypatch):
    c, _ = new_chat(phone, wolt="softie")
    phone.keep(c["thread"], "softie", session="softie-a-b-123456")
    rows = {"sessions": [
        {"name": "softie-a-b-123456", "wolt": "softie", "status": "running", "alive": True, "last_activity": 30,
         "harness": "claude", "model": "opus"},
        {"name": "astre-c-d-222222", "wolt": "astre", "status": "running", "alive": True, "last_activity": 50,
         "harness": "codex", "model": "gpt-6", "title": "Reviewing PR"},
        {"name": "commie-e-f-333333", "wolt": "commie", "status": "stopped", "last_activity": 40},
    ]}
    monkeypatch.setattr(phone, "LODGE_URL", "https://home.example.org")
    _asked_lodge(phone, monkeypatch, json.dumps(rows).encode())
    live = phone.wolt_sessions()
    assert [s["name"] for s in live] == ["astre-c-d-222222", "softie-a-b-123456"]
    assert live[0]["wolt"] == "astre" and live[0]["harness"] == "codex" and "chat" not in live[0]
    assert live[1]["wolt"] == "softie" and live[1]["chat"] == c["thread"]
    assert [s["name"] for s in phone.wolt_sessions("", earlier=True)] == ["commie-e-f-333333"]
    assert phone.stop_session("", "astre-c-d-222222")[0] == 404
    assert phone.resume_session("", "commie-e-f-333333")[0] == 404


def test_the_owner_resumes_only_an_earlier_session_of_that_wolt(phone, monkeypatch):
    earlier = {"softie": [{"name": "softie-c-d-222222"}], "commie": [{"name": "commie-g-h-444444"}]}
    monkeypatch.setattr(phone, "wolt_sessions", lambda wolt, earlier=False, auto_resumable_only=False, rows=earlier: rows.get(wolt, []) if earlier else [{"name": "softie-a-b-123456"}])
    asked = _asked_lodge(phone, monkeypatch, b'{"status": "running"}')
    assert phone.resume_session("softie", "softie-c-d-222222") == (200, {"ok": True})
    assert asked == [("POST", phone.LODGE_API + "/sessions/softie-c-d-222222/resume")]
    for wolt, name in [("softie", "softie-a-b-123456"), ("softie", "commie-g-h-444444")]:
        assert phone.resume_session(wolt, name)[0] == 404
    before_invalid = len(asked)
    for wolt, name in [("softie", "../stop"), ("softie", None), ("", "softie-c-d-222222")]:
        assert phone.resume_session(wolt, name)[0] == 404
    assert len(asked) == before_invalid
    assert [call for call in asked if call[0] == "POST"] == [("POST", phone.LODGE_API + "/sessions/softie-c-d-222222/resume")]
    _asked_lodge(phone, monkeypatch, refuse=(409, "nothing to replay"))
    assert phone.resume_session("softie", "softie-c-d-222222") == (409, {"error": "nothing to replay"})
    _asked_lodge(phone, monkeypatch, refuse=(500, "boom"))
    assert phone.resume_session("softie", "softie-c-d-222222")[0] == 502


def test_the_owner_archives_only_a_wolt_of_the_lodge(phone, monkeypatch):
    monkeypatch.setattr(phone, "wolts", lambda: [{"wolt": "softie"}, {"wolt": "commie"}])
    asked = _asked_lodge(phone, monkeypatch, b'{"archived": "softie"}')
    assert phone.archive_wolt("softie") == (200, {"ok": True})
    assert asked == [("POST", phone.LODGE_API + "/wolts/softie/archive")]
    for wolt in ["nobody", "../softie", "archived/softie", None, 7, ""]:
        assert phone.archive_wolt(wolt)[0] == 404
    assert len(asked) == 1
    _asked_lodge(phone, monkeypatch, refuse=(409, "softie has a session that holds"))
    assert phone.archive_wolt("softie") == (409, {"error": "softie has a session that holds"})


def test_the_owner_changes_only_a_listed_app_and_only_in_the_listed_ways(phone, monkeypatch):
    apps = [{"name": "notes", "running": False}]
    monkeypatch.setattr(phone, "lodge_apps", lambda: apps)
    asked = _asked_lodge(phone, monkeypatch, b'{"port": 4000}')
    plain = ["restart", "share", "start", "stop", "unshare"]
    for change in plain:
        assert phone.change_app("notes", change) == (200, {"ok": True, "app": apps[0]})
    assert asked == [("POST", f"{phone.LODGE_API}/apps/notes/{change}") for change in plain]
    assert sorted(phone.APP_CHANGES) == ["clear_shares", "cloudflare_off", "cloudflare_on", "invite", "local",
                                         "restart", "revoke", "share", "start", "stop", "sync_shares", "tailnet_off",
                                         "tailnet_on", "unshare"]
    assert phone.APP_CHANGES["invite"] == 90 and phone.APP_CHANGES["revoke"] == 90 and phone.APP_CHANGES["clear_shares"] == 90
    assert phone.change_app("notes", "logs")[0] == 400 and phone.change_app("notes", "../../wolts/softie/archive")[0] == 400
    for name in ["other", "../notes", None, ""]:
        assert phone.change_app(name, "start")[0] == 404
    assert len(asked) == len(plain)
    _asked_lodge(phone, monkeypatch, refuse=(409, "notes is already running"))
    assert phone.change_app("notes", "start") == (409, {"error": "notes is already running"})
    monkeypatch.setattr(phone, "lodge_apps", lambda: None)
    assert phone.change_app("notes", "start")[0] == 502


def test_the_owner_invites_removes_and_syncs_app_guests_through_shares(phone, monkeypatch):
    row = {"name": "notes", "shares": ["sam@example.com"], "guests": 1}
    monkeypatch.setattr(phone, "lodge_apps", lambda: [row])
    sent, reply_body = [], {"ok": True, "shares": ["sam@example.com"], "warning": ""}

    def fetch(req, timeout=None):
        sent.append((req.get_method(), req.full_url, json.loads(req.data)))
        return _LodgeSays(json.dumps(reply_body).encode())

    monkeypatch.setattr(phone.urllib.request, "urlopen", fetch)
    assert phone.change_app("notes", "invite", "  sam@example.com ") == (200, {"ok": True, "app": row})
    reply_body["warning"] = "closed in the lodge, entry left at Cloudflare"
    assert phone.change_app("notes", "revoke", "sam@example.com") == (
        200, {"ok": True, "app": row, "warning": "closed in the lodge, entry left at Cloudflare"})
    reply_body["warning"] = ""
    assert phone.change_app("notes", "sync_shares") == (200, {"ok": True, "app": row})
    assert phone.change_app("notes", "clear_shares") == (200, {"ok": True, "app": row})
    assert sent == [
        ("PUT", f"{phone.LODGE_API}/apps/notes/shares", {"add": "sam@example.com"}),
        ("PUT", f"{phone.LODGE_API}/apps/notes/shares", {"remove": "sam@example.com"}),
        ("PUT", f"{phone.LODGE_API}/apps/notes/shares", {"sync": True}),
        ("PUT", f"{phone.LODGE_API}/apps/notes/shares", {"shares": []}),
    ]
    for bad in ("", "   ", None, 42, "x" * 255):
        assert phone.change_app("notes", "invite", bad)[0] == 422
    assert len(sent) == 4


@pytest.mark.parametrize("change,switches", [
    ("tailnet_on", [("tailnet", True)]), ("tailnet_off", [("tailnet", False)]),
    ("cloudflare_on", [("cloudflare", True)]), ("cloudflare_off", [("cloudflare", False)]),
    ("local", [("cloudflare", False), ("tailnet", False)]),
])
def test_the_owner_changes_where_an_app_answers(phone, monkeypatch, change, switches):
    """Every switch is tried, and the first refusal is what comes back."""
    row = {"name": "notes"}
    monkeypatch.setattr(phone, "lodge_apps", lambda: [row])
    sent, refuse = [], []

    def fetch(req, timeout=None):
        sent.append((req.full_url, req.get_header("Content-type"), json.loads(req.data)))
        if refuse:
            raise phone.urllib.error.HTTPError(req.full_url, 409, "no", {}, io.BytesIO(json.dumps({"error": refuse.pop(0)}).encode()))
        return _LodgeSays(b"{}")

    monkeypatch.setattr(phone.urllib.request, "urlopen", fetch)
    want = [(f"{phone.LODGE_API}/apps/notes/{switch}", "application/json", {"on": on}) for switch, on in switches]
    assert phone.change_app("notes", change) == (200, {"ok": True, "app": row}) and sent == want
    refuse[:] = ["still closing"]
    partial_err = {"error": "still closing", "app": row} if len(switches) > 1 else {"error": "still closing"}
    assert phone.change_app("notes", change) == (409, partial_err) and sent == want * 2
    if len(switches) > 1:
        refuse[:] = ["still closing"] * len(switches)
        assert phone.change_app("notes", change) == (409, {"error": "still closing"}) and sent == want * 3


def test_partial_local_failure_returns_refreshed_app_state(phone, monkeypatch):
    """If Local only turns off Cloudflare (200) and Tailscale refuses (409), the refreshed partial row comes back."""
    state = {"name": "notes", "cloudflare": True, "tailnet": True}
    monkeypatch.setattr(phone, "lodge_apps", lambda: [dict(state)])

    def fetch(req, timeout=None):
        if req.full_url.endswith("/cloudflare"):
            state["cloudflare"] = False
            return _LodgeSays(b"{}")
        raise phone.urllib.error.HTTPError(
            req.full_url, 409, "no", {}, io.BytesIO(json.dumps({"error": "tailscale busy"}).encode())
        )

    monkeypatch.setattr(phone.urllib.request, "urlopen", fetch)
    code, said = phone.change_app("notes", "local")
    assert code == 409 and said == {"error": "tailscale busy", "app": {"name": "notes", "cloudflare": False, "tailnet": True}}


def test_an_apps_last_lines_are_read_only_for_a_listed_app(phone, monkeypatch):
    monkeypatch.setattr(phone, "lodge_apps", lambda: [{"name": "notes"}])
    asked = _asked_lodge(phone, monkeypatch, json.dumps({"name": "notes", "lines": ["one", "two"]}).encode())
    assert phone.app_logs("notes") == (200, {"lines": ["one", "two"]})
    assert asked == [("GET", phone.LODGE_API + "/apps/notes/logs?tail=200")]
    assert phone.app_logs("other")[0] == 404 and phone.app_logs("../notes")[0] == 404 and len(asked) == 1


def test_an_app_is_listed_with_its_path_and_its_public_link_only_while_shared(phone, monkeypatch):
    rows = [{"name": "notes", "running": True, "url": "/app/notes/", "sharing": True, "tunnel_url": "https://x.trycloudflare.com"},
            {"name": "draft", "running": False, "url": "/app/draft/", "sharing": False, "tunnel_url": "https://old.trycloudflare.com"},
            {"name": "odd", "running": True, "url": "//elsewhere.example/"}]
    monkeypatch.setattr(phone, "LODGE_URL", "http://localhost:7777")
    _asked_lodge(phone, monkeypatch, json.dumps(rows).encode())
    got = {a["name"]: (a["url"], a["path"], a["shared"]) for a in phone.lodge_apps()}
    assert got == {"notes": ("", "/app/notes/", "https://x.trycloudflare.com"), "draft": ("", "/app/draft/", ""), "odd": ("", "", "")}


def test_an_app_is_listed_with_where_it_answers_and_the_tunnel_is_not_asked(phone, monkeypatch):
    rows = [{"name": "a", "configured_port": 4006, "port": None, "cloudflare": None, "cloudflare_on": True,
             "tailnet": True, "tailnet_on": False, "guests": 2, "shares": ["sam@example.com", "@team.org"],
             "tunnel_domain": "example.test", "app_url": "https://a.example.test", "access_status": "ok",
             "access_ready": True, "dns_ok": False, "sharing_enabled": False},
            {"name": "b", "configured_port": 99999, "guests": 5000, "cloudflare": False,
             "app_url": "http://not-https.example", "access_status": "weird", "dns_ok": True},
            {"name": "c", "configured_port": True, "guests": "3", "shares": "bad", "dns_ok": "nope"}]
    monkeypatch.setattr(phone, "LODGE_URL", "")
    asked = _asked_lodge(phone, monkeypatch, json.dumps(rows).encode())
    listed = {a["name"]: a for a in phone.lodge_apps()}
    got = {k: (a["port"], a["cloudflare"], a["tailnet"], a["guests"]) for k, a in listed.items()}
    assert got == {"a": (4006, True, False, 2), "b": (0, False, False, 1000), "c": (0, False, False, 0)}
    assert listed["a"]["shares"] == ["sam@example.com", "@team.org"]
    assert listed["a"]["access_status"] == "ok" and listed["a"]["access_ready"] is True and listed["a"]["dns_ok"] is False
    assert listed["a"]["sharing_enabled"] is False and listed["a"]["local_locked"] is False
    assert listed["b"]["local_locked"] is True and listed["b"]["app_url"] == "" and listed["b"]["access_status"] == "unset"
    assert listed["b"]["dns_ok"] is True and listed["c"]["dns_ok"] is None
    assert listed["c"]["shares"] == [] and listed["c"]["sharing_enabled"] is True
    assert asked == [("GET", phone.LODGE_API + "/apps")]


# --- wolves: scheduled wake-ups --------------------------------------------------------------------

def test_wolves_list_is_bounded_to_what_the_page_needs(phone, monkeypatch):
    raw = {
        "tz": "America/New_York",
        "channels": ["telegram", "slack", "carrier-pigeon"],
        "crons": [
            {"wolt": "softie", "name": "digest", "schedule": "0 8 * * *", "prompt": "write the digest",
             "notify": "telegram", "next_run": "2026-12-14T08:00:00-05:00", "last_run": None,
             "extra_field_the_lodge_sent": "should not reach the page"},
            {"wolt": "commie", "name": "bad", "at": "2026-01-01T09:00", "prompt": "", "error": "at is in the past"},
            {"not": "a cron"},
        ],
        "errors": [{"wolt": "astre", "error": "wolf.json is not valid JSON"}],
        "another_top_level_field": "ignored",
    }
    _asked_lodge(phone, monkeypatch, json.dumps(raw).encode())
    got = phone.wolves_list()
    assert got == {
        "tz": "America/New_York",
        "channels": ["telegram", "slack"],
        "crons": [
            {"wolt": "softie", "name": "digest", "schedule": "0 8 * * *", "at": None, "prompt": "write the digest",
             "notify": "telegram", "next_run": "2026-12-14T08:00:00-05:00", "last_run": None, "error": None},
            {"wolt": "commie", "name": "bad", "schedule": None, "at": "2026-01-01T09:00", "prompt": "",
             "notify": None, "next_run": None, "last_run": None, "error": "at is in the past"},
        ],
        "errors": [{"wolt": "astre", "error": "wolf.json is not valid JSON"}],
    }
    assert "extra_field_the_lodge_sent" not in json.dumps(got)


def test_wolves_list_is_502_when_the_lodge_is_unreachable_or_sends_nonsense(phone, monkeypatch):
    def boom(*a, **k):
        raise OSError("no route to host")
    monkeypatch.setattr(phone.urllib.request, "urlopen", boom)
    assert phone.wolves_list() is None
    _asked_lodge(phone, monkeypatch, b"[1, 2, 3]")  # a list, not the expected object
    assert phone.wolves_list() is None


def test_wolf_fires_keeps_only_what_classic_shows_and_bounds_the_fields(phone, monkeypatch):
    raw = {"fires": [
        {"owner": "softie", "cron": "digest", "event": "dispatched", "ts": "2026-12-13T08:00:00",
         "link": "https://example.test/tui?session=softie-digest-1", "secret": "drop me"},
        {"owner": "softie", "cron": "weekly", "event": "manual", "ts": "2026-12-13T09:00:00", "link": None},
        {"owner": "softie", "cron": "broken", "event": "manual", "ts": "2026-12-13T09:05:00", "error": "refused"},
        {"owner": "softie", "cron": "missed", "event": "missed", "ts": "2026-12-13T09:10:00"},
        {"not": "a fire"},
    ]}
    _asked_lodge(phone, monkeypatch, json.dumps(raw).encode())
    assert phone.wolf_fires(50) == [
        {"wolt": "softie", "name": "digest", "ts": "2026-12-13T08:00:00",
         "link": "https://example.test/tui?session=softie-digest-1", "manual": False},
        {"wolt": "softie", "name": "weekly", "ts": "2026-12-13T09:00:00", "link": None, "manual": True},
    ]


def test_wolf_fires_bounds_the_limit_and_falls_back_on_a_bad_one(phone, monkeypatch):
    asked = _asked_lodge(phone, monkeypatch, b'{"fires": []}')
    phone.wolf_fires(9999)
    phone.wolf_fires("not a number")
    phone.wolf_fires(-5)
    assert [u for _, u in asked] == [phone.LODGE_API + "/wolf/fires?limit=200",
                                     phone.LODGE_API + "/wolf/fires?limit=50",
                                     phone.LODGE_API + "/wolf/fires?limit=0"]


def test_the_owner_schedules_a_wolf_wake_up(phone, monkeypatch):
    asked = _asked_lodge(phone, monkeypatch, json.dumps(
        {"wolt": "softie", "name": "digest", "schedule": "0 8 * * *", "prompt": "write the digest"}).encode())
    data = {"wolt": "softie", "schedule": "0 8 * * *", "prompt": "write the digest",
            "junk": "must not reach the lodge", "name": "../etc/passwd"}  # a bad name is dropped, not sent
    code, said = phone.wolf_add(data)
    assert code == 200 and said["ok"] and said["cron"]["name"] == "digest"
    assert asked == [("POST", phone.LODGE_API + "/wolf/crons")]
    for bad in [{"schedule": "0 8 * * *", "prompt": "x"},  # no wolt
                {"wolt": "nobody", "schedule": "0 8 * * *", "prompt": "x"},  # not a wolt here
                {"wolt": "softie", "prompt": "x"},  # neither schedule nor at
                {"wolt": "softie", "schedule": "0 8 * * *", "at": "2026-01-01T09:00", "prompt": "x"},  # both
                {"wolt": "softie", "schedule": "0 8 * * *", "prompt": ""}]:  # empty prompt
        assert phone.wolf_add(bad)[0] in (400, 404)
    assert len(asked) == 1
    _asked_lodge(phone, monkeypatch, refuse=(409, "softie already has a cron named 'digest'"))
    assert phone.wolf_add({"wolt": "softie", "schedule": "0 8 * * *", "prompt": "x"}) == (
        409, {"error": "softie already has a cron named 'digest'"})


def test_wolf_add_sends_only_the_recognised_fields(phone, monkeypatch):
    class Capture:
        def __init__(self):
            self.body = None
        def __call__(self, req, timeout=None):
            self.body = json.loads(req.data)
            return _LodgeSays(json.dumps({"wolt": "softie", "name": "x", "prompt": "x"}).encode())
    cap = Capture()
    monkeypatch.setattr(phone.urllib.request, "urlopen", cap)
    phone.wolf_add({"wolt": "softie", "schedule": "0 8 * * *", "prompt": "x", "notify": "telegram",
                    "catch_up": False, "name": "digest", "admin": True, "owner": "someone-else"})
    assert cap.body == {"wolt": "softie", "schedule": "0 8 * * *", "prompt": "x", "notify": "telegram",
                        "catch_up": False, "name": "digest"}


def test_adding_a_wolf_is_502_when_the_lodge_s_200_has_no_usable_cron(phone, monkeypatch):
    _asked_lodge(phone, monkeypatch, b'{"ok": true}')  # 200, but not a cron (no wolt/name)
    assert phone.wolf_add({"wolt": "softie", "schedule": "0 8 * * *", "prompt": "x"}) == (
        502, {"error": "the lodge isn't answering"})


def test_the_owner_edits_or_moves_a_wolf_wake_up(phone, monkeypatch):
    asked = _asked_lodge(phone, monkeypatch, json.dumps(
        {"wolt": "commie", "name": "digest", "schedule": "0 9 * * *", "prompt": "write the digest"}).encode())
    code, said = phone.wolf_edit({"wolt": "softie", "name": "digest", "move_to": "commie", "schedule": "0 9 * * *"})
    assert code == 200 and said["cron"]["wolt"] == "commie"
    assert asked == [("PUT", f"{phone.LODGE_API}/wolf/crons/softie/digest")]
    for bad in [{"wolt": "nobody", "name": "digest"},
                {"wolt": "softie"},
                {"wolt": "softie", "name": "digest", "move_to": "nobody"},
                {"wolt": "softie", "name": "digest", "schedule": "0 9 * * *", "at": "2026-01-01T09:00"}]:
        assert phone.wolf_edit(bad)[0] in (400, 404)
    assert len(asked) == 1
    _asked_lodge(phone, monkeypatch, refuse=(404, "softie has no cron named 'digest'"))
    assert phone.wolf_edit({"wolt": "softie", "name": "digest", "prompt": "x"}) == (
        404, {"error": "softie has no cron named 'digest'"})


def test_editing_a_wolf_is_502_when_the_lodge_s_200_has_no_usable_cron(phone, monkeypatch):
    _asked_lodge(phone, monkeypatch, b'{"ok": true}')  # 200, but not a cron (no wolt/name)
    assert phone.wolf_edit({"wolt": "softie", "name": "digest", "prompt": "x"}) == (
        502, {"error": "the lodge isn't answering"})


def test_the_owner_removes_a_wolf_wake_up(phone, monkeypatch):
    asked = _asked_lodge(phone, monkeypatch, b'{"deleted": true}')
    assert phone.wolf_remove({"wolt": "softie", "name": "digest"}) == (200, {"ok": True})
    assert asked == [("DELETE", f"{phone.LODGE_API}/wolf/crons/softie/digest")]
    for bad in [{"wolt": "nobody", "name": "digest"}, {"wolt": "softie"}, {}]:
        assert phone.wolf_remove(bad)[0] in (400, 404)
    assert len(asked) == 1
    _asked_lodge(phone, monkeypatch, refuse=(404, "softie has no cron named 'digest'"))
    assert phone.wolf_remove({"wolt": "softie", "name": "digest"})[0] == 404


def test_the_owner_runs_a_wolf_wake_up_now(phone, monkeypatch):
    asked = _asked_lodge(phone, monkeypatch, json.dumps(
        {"session": "softie-digest-trial-ab12cd", "url": "https://example.test/tui?session=softie-digest-trial-ab12cd"}).encode())
    assert phone.wolf_fire({"wolt": "softie", "name": "digest"}) == (
        200, {"session": "softie-digest-trial-ab12cd", "url": "https://example.test/tui?session=softie-digest-trial-ab12cd"})
    assert asked == [("POST", f"{phone.LODGE_API}/wolf/crons/softie/digest/fire")]
    for bad in [{"wolt": "nobody", "name": "digest"}, {"wolt": "softie"}]:
        assert phone.wolf_fire(bad)[0] in (400, 404)
    assert len(asked) == 1
    _asked_lodge(phone, monkeypatch, refuse=(404, "softie has no cron named 'digest'"))
    assert phone.wolf_fire({"wolt": "softie", "name": "digest"})[0] == 404


def test_wolves_routes_are_owner_only_and_reach_the_lodge(door, monkeypatch):
    phone, ask = door
    cookie = log_in(phone, ask)
    monkeypatch.setattr(phone, "wolts", lambda: [{"wolt": "softie", "owner": ME, "creature": "raccoon"}])

    def fetch(url_or_req, timeout=None):
        if hasattr(url_or_req, "full_url"):
            return _LodgeSays(json.dumps({"wolt": "softie", "name": "digest", "prompt": "x"}).encode())
        return _LodgeSays(json.dumps({"tz": "UTC", "channels": [], "crons": [], "errors": []}).encode())
    monkeypatch.setattr(phone.urllib.request, "urlopen", fetch)

    assert ask("GET", "/api/wolves", **OTHER_SITE)[0] == 403
    code, _, body = ask("GET", "/api/wolves", Cookie=cookie)
    assert code == 200 and json.loads(body)["crons"] == []

    assert ask("GET", "/api/wolves/fires", **OTHER_SITE)[0] == 403
    code, _, body = ask("GET", "/api/wolves/fires", Cookie=cookie)
    assert code == 200 and json.loads(body) == {"fires": []}

    add = {"wolt": "softie", "schedule": "0 8 * * *", "prompt": "write the digest"}
    assert ask("POST", "/api/wolves/add", add, **OTHER_SITE)[0] == 403
    code, _, body = ask("POST", "/api/wolves/add", add, Cookie=cookie)
    assert code == 200 and json.loads(body)["ok"]

    edit = {"wolt": "softie", "name": "digest", "prompt": "write it earlier"}
    assert ask("POST", "/api/wolves/edit", edit, **OTHER_SITE)[0] == 403
    assert ask("POST", "/api/wolves/edit", edit, Cookie=cookie)[0] == 200

    fire = {"wolt": "softie", "name": "digest"}
    assert ask("POST", "/api/wolves/fire", fire, **OTHER_SITE)[0] == 403

    remove = {"wolt": "softie", "name": "digest"}
    assert ask("POST", "/api/wolves/remove", remove, **OTHER_SITE)[0] == 403


def test_the_owner_brings_back_only_a_wolt_the_lodge_lists_as_archived(phone, monkeypatch):
    asked = _asked_lodge(phone, monkeypatch, json.dumps([{"name": "maple", "type": "beaver", "display_name": None}, {"nope": 1}]).encode())
    assert phone.archived_wolts() == [{"wolt": "maple", "creature": "beaver"}]
    monkeypatch.setattr(phone, "archived_wolts", lambda: [{"wolt": "maple", "creature": "beaver"}])
    asked.clear()
    assert phone.unarchive_wolt("maple") == (200, {"ok": True})
    assert asked == [("POST", phone.LODGE_API + "/wolts/archived/maple/unarchive")]
    for wolt in ["softie", "../maple", None, ""]:
        assert phone.unarchive_wolt(wolt)[0] == 404
    assert len(asked) == 1
    _asked_lodge(phone, monkeypatch, refuse=(409, "wolts/maple already exists"))
    assert phone.unarchive_wolt("maple") == (409, {"error": "wolts/maple already exists"})
    monkeypatch.setattr(phone, "archived_wolts", lambda: None)
    assert phone.unarchive_wolt("maple")[0] == 502


def test_what_was_read_is_kept_by_the_lodge_and_only_moves_forward(phone):
    c, _ = new_chat(phone)
    with phone.db() as conn:
        newest = conn.execute("select coalesce(max(n), 0) from messages").fetchone()[0]
    assert newest >= 1 and phone.read_marks() == {} and phone.state(0)["read"] == {}
    assert phone.mark_read({c["thread"]: 1, "main": 10**9}) == (200, {"ok": True, "read": {c["thread"]: 1, "main": newest}})
    assert phone.mark_read({c["thread"]: 0})[1]["read"][c["thread"]] == 1  # never back
    assert phone.state(0)["read"] == {c["thread"]: 1, "main": newest}
    for bad in [None, {}, [], {"a b": 1}, {"../x": 1}, {"t": -1}, {"t": 1.5}, {"t": True}, {"t": "1"}, {"x" * 81: 1}]:
        assert phone.mark_read(bad)[0] == 400
    assert phone.state(0)["read"] == {c["thread"]: 1, "main": newest}


def test_the_page_may_frame_its_own_address_for_the_terminal_and_nothing_else(door):
    phone, ask = door
    cookie = log_in(phone, ask)
    (phone.DIST / "index.html").write_bytes(b"""<meta http-equiv="Content-Security-Policy" content="frame-src 'none'">""")
    body = ask("GET", "/", Cookie=cookie)[2]
    assert b"""content="frame-src 'self'">""" in body and b"none" not in body
    assert phone.state(0)["terminal_here"] is True and "lodge_url" not in phone.state(0)
    # a sealed page then goes through the wrapper, which may frame nothing
    assert "frame-src 'none'" in ask("GET", "/sealed.html", Cookie=cookie)[1]["Content-Security-Policy"]


def test_initial_talk_bind_keeps_working_and_omits_switch_notice(phone):
    import connector_protocol as wire

    session = "softie-warm-den-000001"
    c, _ = new_chat(phone)
    phone.keep(c["thread"], c["wolt"], session=None, next=session, page_origin="/wolt/softie/site/",
               working_until=time.time() + 300)
    before_msgs = len(phone.state(0)["messages"])
    eid = f"{phone.NAME}:{c['thread']}:m1"

    # Lodge ACKs and edits the internal :talk selection right before the wolt answers.
    ack_frame = {
        "event": eid + ":talk",
        "ack": wire.ack_to_wire(wire.Ack(text=f"now talking to {session}")),
    }
    edit_frame = {
        "event": eid + ":talk",
        "reply": wire.reply_to_wire(wire.Reply(text=f"now talking to {session}")),
    }
    asyncio.run(phone.on_ack(ack_frame))
    asyncio.run(phone.on_edit(edit_frame))

    updated = phone.chat(c["thread"])
    assert updated["session"] == session
    assert updated.get("next") is None
    assert updated.get("working_until") is not None
    assert phone.state(0)["working_in"] == {c["wolt"]: [c["thread"]]}
    assert phone.state(0)["messages"][before_msgs:] == []

    # Subsequent wolt reply lands in the thread and clears working_in.
    res = asyncio.run(phone.on_send({
        "method": "message",
        "text": "Here is my answer.",
        "sender_session": session,
        "route": {"chat_id": phone.route_of(updated)},
    }))
    assert res["status"] == "delivered"
    st = phone.state(0)
    assert st["working_in"] == {}
    wolt_msgs = [m for m in st["messages"] if m.get("thread") == c["thread"] and m.get("kind") == "wolt"]
    assert any("Here is my answer." in m["text"] for m in wolt_msgs)


def test_late_switch_ack_or_edit_does_not_repoint_bound_dm(phone):
    import connector_protocol as wire

    s1 = "softie-warm-den-000001"
    s2 = "softie-cool-log-000002"
    c, _ = new_chat(phone)
    phone.keep(c["thread"], "softie", session=s1, working_until=time.time() + 300)

    asyncio.run(phone.on_ack({
        "event": f"{phone.NAME}:{c['thread']}:pick1",
        "ack": wire.ack_to_wire(wire.Ack(text=f"now talking to {s2}")),
    }))
    asyncio.run(phone.on_edit({
        "event": f"{phone.NAME}:{c['thread']}:pick2",
        "reply": wire.reply_to_wire(wire.Reply(text=f"now talking to {s2}")),
    }))
    updated = phone.chat(c["thread"])
    assert updated["session"] == s1
    notices = [m for m in phone.state(0)["messages"] if m.get("thread") == c["thread"] and f"Now talking to {s2}" in m.get("text", "")]
    assert notices == []


def test_recent_skips_unresumable_and_falls_back_on_resume_error(phone, monkeypatch):
    s_stopped = "softie-stop-den-000001"
    s_archived = "softie-arch-den-000004"
    s_completed = "softie-done-den-000005"
    s_failed = "softie-fail-den-000006"
    s_unopen = "softie-nop-den-000002"
    s_rest = "softie-rest-den-000003"
    rows = [
        {"name": s_stopped, "wolt": "softie", "status": "stopped", "openable": True, "last_activity": 600},
        {"name": s_archived, "wolt": "softie", "status": "archived", "openable": True, "last_activity": 500},
        {"name": s_completed, "wolt": "softie", "status": "completed", "openable": True, "last_activity": 400},
        {"name": s_failed, "wolt": "softie", "status": "failed", "openable": True, "last_activity": 300},
        {"name": s_unopen, "wolt": "softie", "status": "resting", "openable": False, "last_activity": 200},
        {"name": s_rest, "wolt": "softie", "status": "resting", "openable": True, "last_activity": 100},
    ]
    _asked_lodge(phone, monkeypatch, json.dumps({"sessions": rows}).encode())
    monkeypatch.setattr(phone, "LODGE_URL", "http://localhost:7777")

    resumed = []
    monkeypatch.setattr(phone, "resume_session", lambda w, s: (resumed.append(s) or 200, {"ok": True}))
    assert phone.resolve_session_target("softie", "recent") == (200, s_rest)
    assert resumed == [s_rest]

    # When resume_session fails (409/502), "recent" falls back to fresh session "" while exact name still returns error.
    monkeypatch.setattr(phone, "resume_session", lambda w, s: (409, {"error": "session unresumable"}))
    assert phone.resolve_session_target("softie", "recent") == (200, "")
    assert phone.resolve_session_target("softie", s_rest) == (409, {"error": "session unresumable"})


def test_fresh_origin_sent_session_updated_on_notified_and_opener_queued(phone):
    import connector_protocol as wire

    s1 = "softie-warm-den-000001"
    c1, _ = new_chat(phone)
    phone.keep(c1["thread"], c1["wolt"], session=None, origin_sent_session="__fresh__")
    phone.lodge_line(phone.chat(c1["thread"]), f"🪵 {s1} notified\nhttps://example.test/tui")
    assert phone.chat(c1["thread"])["origin_sent_session"] == s1

    s2 = "softie-cool-log-000002"
    c2, _ = new_chat(phone)
    eid = f"{phone.NAME}:{c2['thread']}:open1"
    phone.keep(c2["thread"], c2["wolt"], session=None, opener_event=eid, opener_pending=True, origin_sent_session="__fresh__")
    asyncio.run(phone.on_say({
        "event": eid,
        "route": {"chat_id": phone.route_of(c2)},
        "reply": wire.reply_to_wire(wire.Reply(text=f"🪵 opener queued for {s2}")),
    }))
    assert phone.chat(c2["thread"])["origin_sent_session"] == s2



# --- phone.db's schema version ---------------------------------------------------------------

def test_phone_db_stamps_its_version_and_sets_up_each_file_once(phone, monkeypatch, tmp_path):
    calls = []
    real = phone.schema
    monkeypatch.setattr(phone, "schema", lambda c: (calls.append(1), real(c)))
    with phone.db() as conn:
        assert conn.execute("pragma user_version").fetchone() == (phone.PHONE_SCHEMA_VERSION,)
        assert conn.execute("pragma journal_mode").fetchone() == ("wal",)
    with phone.db():
        pass
    assert len(calls) == 1
    (tmp_path / "phone.db").unlink()  # a new file, maybe on the same inode: set up again
    for c in ("-wal", "-shm"):
        (tmp_path / f"phone.db{c}").unlink(missing_ok=True)
    with phone.db() as conn:
        assert conn.execute("select count(*) from messages").fetchone() == (0,)
    monkeypatch.setattr(phone, "DATA", tmp_path / "other")
    with phone.db():
        pass
    assert len(calls) == 3


def test_a_version_0_phone_db_upgrades_in_place(phone, tmp_path):
    old = sqlite3.connect(tmp_path / "phone.db")
    old.execute("create table messages(n integer primary key autoincrement, id text unique, cid text, at real, data text)")
    old.execute("create table kv(k text primary key, v text)")
    old.execute("insert into messages(id, data) values ('m1', '{}')")
    old.execute("insert into kv values ('read', '7')")
    old.commit()
    old.close()
    with phone.db() as conn:
        phone.schema(conn)  # twice: idempotent
        assert conn.execute("pragma user_version").fetchone() == (1,)
        assert conn.execute("select id from messages").fetchall() == [("m1",)]
        assert conn.execute("select v from kv where k='read'").fetchone() == ("7",)
        assert conn.execute("select count(*) from lodge_mail").fetchone() == (0,)


@pytest.mark.parametrize("version", [99, -1])
def test_a_phone_db_from_another_version_is_never_touched(phone, tmp_path, version):
    path = tmp_path / "phone.db"
    old = sqlite3.connect(path)
    old.execute("create table future(x)")
    old.execute(f"pragma user_version = {version}")
    old.commit()
    old.close()
    before = path.read_bytes()
    with pytest.raises(sqlite3.DatabaseError, match=f"unsupported phone.db schema version: found {version}, expected <= 1"):
        phone.db()
    assert path.read_bytes() == before
    assert not (tmp_path / "phone.db-wal").exists()


def test_a_version_1_phone_db_gains_a_missing_table_once(phone, monkeypatch, tmp_path):
    """A table added later is created on the first open of an older version-1 file, still once per file."""
    with phone.db() as conn:
        conn.execute("drop table wolt_actions")
    phone._SCHEMA_READY.clear()  # as a new process finds it
    calls = []
    real = phone.schema
    monkeypatch.setattr(phone, "schema", lambda c: (calls.append(1), real(c)))
    for _ in range(2):
        with phone.db() as conn:
            assert conn.execute("select count(*) from wolt_actions").fetchone() == (0,)
            assert conn.execute("pragma user_version").fetchone() == (1,)
    assert len(calls) == 1


def test_phone_db_is_the_owners_alone(phone, monkeypatch, tmp_path):
    """A lodge from before this rule: 0755 folder, 0644 database and sidecars, tightened on first open."""
    loose = tmp_path / "loose"
    loose.mkdir()
    old = sqlite3.connect(loose / "phone.db", isolation_level=None)
    old.execute("pragma journal_mode=wal")
    old.execute("create table kv(k text primary key, v text)")  # holds -wal and -shm open
    for path, mode in ((loose, 0o755), (loose / "phone.db", 0o644), (loose / "phone.db-wal", 0o644),
                       (loose / "phone.db-shm", 0o644)):
        path.chmod(mode)
    monkeypatch.setattr(phone, "DATA", loose)
    try:
        with phone.db():
            pass
        assert (loose.stat().st_mode & 0o777) == 0o700
        for name in ("phone.db", "phone.db-wal", "phone.db-shm"):
            assert ((loose / name).stat().st_mode & 0o777) == 0o600, name
    finally:
        old.close()


def _live_phone(tmp_path, monkeypatch, api_url):
    for var in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("WOLTSPACE_CONNECTOR_DATA", str(tmp_path))
    monkeypatch.setenv("WOLTSPACE_CONNECTOR_OWNERS", ME)
    spec = importlib.util.spec_from_file_location("phone_connector_wolts_test", SOURCE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.LODGE_API = api_url
    mod.GUIDE = tmp_path / "no-skill.md"
    mod.CLIENT = Lodge()
    mod.CLIENT.phone = mod
    mod.engines = lambda: {}
    return mod


def _mock_lodge_server(handler_cls):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def test_lock_not_held_across_stalled_wolts_at_three_sites(tmp_path, monkeypatch):
    entered = threading.Event()
    release = threading.Event()

    class SlowWolts(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/wolts":
                entered.set()
                release.wait(2.0)
                body = json.dumps([{"name": "pal", "type": "otter"}]).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            pass

    server, api = _mock_lodge_server(SlowWolts)
    try:
        mod = _live_phone(tmp_path, monkeypatch, api)

        def assert_lock_free():
            assert entered.wait(1.0), "/wolts was not called"
            t0 = time.monotonic()
            other = mod.keep("probe-" + uuid.uuid4().hex[:6], "pal")
            assert mod.chat(other["thread"])["wolt"] == "pal"
            assert (time.monotonic() - t0) < 0.1
            release.set()

        # 1. expire_opener via watch_opener (L1927)
        c1, _ = new_chat(mod, wolt="pal")
        mod.keep(c1["thread"], "pal", opener_pending=True, opener_event="ev1")
        mod.invalidate_wolts()
        entered.clear()
        release.clear()

        async def run_expire():
            await mod._warm_wolts()
            mod.expire_opener(c1["thread"], "ev1")

        t = threading.Thread(target=lambda: asyncio.run(run_expire()))
        t.start()
        assert_lock_free()
        t.join(timeout=3.0)
        assert any("Could not confirm" in x for x in texts(mod, c1["thread"]))

        # 2. _hand_in opener_waiting_wake notice (L2021)
        c2, m2 = new_chat(mod, wolt="pal", text="follow up")
        mod.keep(c2["thread"], "pal", opener_waiting_wake=True, opener_waiting_notice=None, chosen=True)
        mod.invalidate_wolts()
        entered.clear()
        release.clear()

        def run_hand_in():
            try:
                asyncio.run(mod._hand_in(mod.chat(c2["thread"]), m2))
            except mod.AwaitReceipt:
                pass

        t = threading.Thread(target=run_hand_in)
        t.start()
        assert_lock_free()
        t.join(timeout=3.0)
        assert any("Waiting for the session to start" in x for x in texts(mod, c2["thread"]))

        # 3. delivery_worker 180s opener_waiting_wake warning sweep (L1868)
        c3, _ = new_chat(mod, wolt="pal")
        mod.keep(c3["thread"], "pal", opener_waiting_wake=True, opener_wake_warned=None,
                 opener_wake_started=time.time() - 200, opener_expected="pal-warm-den-000001")
        mod.invalidate_wolts()
        entered.clear()
        release.clear()

        async def run_sweep():
            task = asyncio.create_task(mod.delivery_worker())
            try:
                await asyncio.to_thread(assert_lock_free)
                for _ in range(40):
                    if any("has not confirmed it started" in x for x in texts(mod, c3["thread"])):
                        break
                    await asyncio.sleep(0.05)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

        asyncio.run(run_sweep())
        assert any("has not confirmed it started" in x for x in texts(mod, c3["thread"]))
    finally:
        release.set()
        server.shutdown()
        server.server_close()


def test_event_loop_stays_responsive_while_wolts_stalls(tmp_path, monkeypatch):
    entered = threading.Event()
    release = threading.Event()

    class SlowWolts(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/wolts":
                entered.set()
                release.wait(2.0)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps([{"name": "pal", "type": "otter"}]).encode())
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            pass

    server, api = _mock_lodge_server(SlowWolts)
    try:
        mod = _live_phone(tmp_path, monkeypatch, api)
        c, _ = new_chat(mod, wolt="pal")

        async def run():
            send_task = asyncio.create_task(mod.on_send(notification(mod.route_of(c), "hi", session="pal-cool-den-000001")))
            for _ in range(50):
                if entered.is_set():
                    break
                await asyncio.sleep(0.01)
            assert entered.is_set()
            t0 = time.monotonic()
            await asyncio.sleep(0.01)
            elapsed = time.monotonic() - t0
            release.set()
            res = await send_task
            assert elapsed < 0.1
            assert res["status"] == "delivered"

        asyncio.run(run())
    finally:
        release.set()
        server.shutdown()
        server.server_close()


def test_cold_cache_first_on_notify_records_otter_creature(tmp_path, monkeypatch):
    class OtterWolts(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/wolts":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps([{"name": "pal", "type": "otter"}]).encode())
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            pass

    server, api = _mock_lodge_server(OtterWolts)
    try:
        mod = _live_phone(tmp_path, monkeypatch, api)
        c, _ = new_chat(mod, wolt="pal")
        res = asyncio.run(mod.on_send(notification(mod.route_of(c), "first line", session="pal-warm-den-000001")))
        assert res["status"] == "delivered"
        msgs = [m for m in mod.after(0) if m["id"] == res["message_id"]]
        assert msgs and msgs[0]["creature"] == "otter"
    finally:
        server.shutdown()
        server.server_close()


def test_create_wolt_and_set_look_invalidate_wolts_cache(tmp_path, monkeypatch):
    state = {"wolts": [{"name": "pal", "type": "raccoon"}]}

    class MutatingLodge(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/wolts":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(state["wolts"]).encode())
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            if self.path == "/sessions/new/create":
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length) or b"{}")
                state["wolts"].append({"name": body["name"], "type": body["type"]})
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"wolt": body["name"], "name": f"{body['name']}-a-b-000001"}).encode())
                return
            self.send_response(404)
            self.end_headers()

        def do_PATCH(self):
            if self.path == "/wolts/pal/settings":
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length) or b"{}")
                state["wolts"][0]["look"] = body["look"]
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"ok": True}).encode())
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            pass

    server, api = _mock_lodge_server(MutatingLodge)
    try:
        mod = _live_phone(tmp_path, monkeypatch, api)
        assert [w["wolt"] for w in mod.wolts()] == ["pal"]

        code, _ = mod.create_wolt("nunu", "otter")
        assert code == 200
        assert {w["wolt"] for w in mod.wolts()} == {"pal", "nunu"}

        code, _ = mod.set_look("pal", {"hat": "beret"})
        assert code == 200
        assert mod.wolts() and mod.wolt_card("pal").get("look") == {"hat": "beret"}
    finally:
        server.shutdown()
        server.server_close()


def test_wolts_error_keeps_last_known_card(tmp_path, monkeypatch):
    fail = {"status": 200}

    class FlakyWolts(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/wolts":
                if fail["status"] != 200:
                    self.send_response(fail["status"])
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps([{"name": "pal", "type": "otter"}]).encode())
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            pass

    server, api = _mock_lodge_server(FlakyWolts)
    try:
        mod = _live_phone(tmp_path, monkeypatch, api)
        assert mod.wolts() and mod.wolt_card("pal")["creature"] == "otter"

        fail["status"] = 500
        mod.invalidate_wolts()
        assert mod.wolts() and mod.wolt_card("pal")["creature"] == "otter"
    finally:
        server.shutdown()
        server.server_close()


def test_failing_wolts_never_fetches_on_the_loop(tmp_path, monkeypatch):
    mod = _live_phone(tmp_path, monkeypatch, "http://127.0.0.1:9")
    c, _ = new_chat(mod, wolt="pal")
    on_loop = []

    def failing(*a, **k):
        on_loop.append(threading.current_thread() is threading.main_thread())
        raise OSError("lodge timed out")

    monkeypatch.setattr(mod.urllib.request, "urlopen", failing)

    async def run():
        return await mod.on_send(notification(mod.route_of(c), "hi", session="pal-cool-den-000001"))

    asyncio.run(run())
    assert on_loop, "no /wolts fetch at all"
    assert not any(on_loop), f"urlopen calls on the loop thread: {on_loop}"


def test_wolt_created_outside_connector_accepted_on_first_notify_and_page_check(tmp_path, monkeypatch):
    state = {"wolts": [{"name": "pal", "type": "raccoon"}], "fetches": 0}

    class ExternalWoltLodge(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/wolts":
                state["fetches"] += 1
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(state["wolts"]).encode())
                return
            self.send_response(404)
            self.end_headers()

        def do_PATCH(self):
            if self.path == "/wolts/wolt-a/settings":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"ok": True}).encode())
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            pass

    server, api = _mock_lodge_server(ExternalWoltLodge)
    try:
        clock = [100.0]
        mod = _live_phone(tmp_path, monkeypatch, api)
        monkeypatch.setattr(mod.time, "monotonic", lambda: clock[0])
        # Warm cache with only "pal"
        assert [w["wolt"] for w in mod.wolts()] == ["pal"]
        assert state["fetches"] == 1

        # New wolt "nunu" created outside Phone appears in /wolts; first notify accepts it after min-refresh gap
        clock[0] += 2.5
        state["wolts"].append({"name": "nunu", "type": "otter"})
        res = asyncio.run(mod.on_send(notification("", "hello from nunu", session="nunu-warm-den-000001")))
        assert res["status"] == "delivered"
        assert state["fetches"] == 2
        msgs = [m for m in mod.after(0) if m["id"] == res["message_id"]]
        assert msgs and msgs[0]["creature"] == "otter"

        # Another wolt "wolt-a" created outside Phone; page check (set_look) accepts it
        clock[0] += 2.5
        state["wolts"].append({"name": "wolt-a", "type": "beaver"})
        code, _ = mod.set_look("wolt-a", {"hat": "beret"})
        assert code == 200
        assert state["fetches"] == 3

        # Truly absent wolt is refused after exactly one refresh (from warm cache)
        mod.wolts()
        clock[0] += 2.5
        before = state["fetches"]
        res_absent = asyncio.run(mod.on_send(notification("", "who?", session="ghost-warm-den-000001")))
        assert res_absent["status"] == "refused"
        assert state["fetches"] == before + 1

        # /group-open @wolt accepts a wolt created outside Phone after cache was warmed
        clock[0] += 2.5
        mod.CLIENT.welcome = {"features": ["fresh_chat", "session_follow_guard", "from_wolt"]}
        state["wolts"].append({"name": "wolt-b", "type": "otter"})
        c_pal, _ = new_chat(mod, wolt="pal")
        res_group = asyncio.run(mod.on_send(notification(
            mod.route_of(c_pal), "/group-open @wolt-b Sync\nhello wolt-b", session="pal-warm-den-000001"
        )))
        assert res_group["status"] == "delivered"
    finally:
        server.shutdown()
        server.server_close()


def test_miss_refresh_runs_off_the_loop_on_working_lodge(tmp_path, monkeypatch):
    calls = {"n": 0}

    class LateWoltLodge(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/wolts":
                calls["n"] += 1
                rows = [{"name": "pal", "type": "raccoon"}]
                if calls["n"] >= 2:
                    rows.append({"name": "nunu", "type": "otter"})
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(rows).encode())
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            pass

    server, api = _mock_lodge_server(LateWoltLodge)
    try:
        clock = [100.0]
        mod = _live_phone(tmp_path, monkeypatch, api)
        monkeypatch.setattr(mod.time, "monotonic", lambda: clock[0])
        on_loop = []
        real_urlopen = mod.urllib.request.urlopen

        def traced(*a, **k):
            on_loop.append(threading.current_thread() is threading.main_thread())
            return real_urlopen(*a, **k)

        monkeypatch.setattr(mod.urllib.request, "urlopen", traced)

        async def run():
            await mod._warm_wolts()
            clock[0] += 2.5
            return await mod.on_send(notification("", "hi", session="nunu-cool-den-000001"))

        res = asyncio.run(run())
        assert res["status"] == "delivered"
        assert on_loop == [False, False], f"expected two off-loop fetches (warm + miss), got: {on_loop}"
    finally:
        server.shutdown()
        server.server_close()


def test_min_refresh_caps_unknown_lookups_and_group_open(tmp_path, monkeypatch):
    state = {"fetches": 0}

    class CountingLodge(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/wolts":
                state["fetches"] += 1
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps([{"name": "pal", "type": "raccoon"}]).encode())
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            pass

    server, api = _mock_lodge_server(CountingLodge)
    try:
        clock = [100.0]
        mod = _live_phone(tmp_path, monkeypatch, api)
        monkeypatch.setattr(mod.time, "monotonic", lambda: clock[0])
        mod.CLIENT.welcome = {"features": ["fresh_chat", "session_follow_guard", "from_wolt"]}

        # Warm cache at t=100.0, then advance past 2s floor
        assert [w["wolt"] for w in mod.wolts()] == ["pal"]
        assert state["fetches"] == 1
        clock[0] += 2.5

        # Two unknown-name lookups within 2s make 1 fetch total
        assert not mod.known_wolt("ghost-1")
        assert not mod.known_wolt("ghost-2")
        assert state["fetches"] == 2

        # After the 2s gap, the next unknown lookup fetches again
        clock[0] += 2.5
        assert not mod.known_wolt("ghost-3")
        assert state["fetches"] == 3

        # invalidate_wolts() still forces a fetch at once (even within 2s)
        mod.invalidate_wolts()
        assert mod.wolts() and state["fetches"] == 4

        # /group-open with 3 unknown names after the 2s gap makes 1 fetch
        clock[0] += 2.5
        c_pal, _ = new_chat(mod, wolt="pal")
        res = asyncio.run(mod.on_send(notification(
            mod.route_of(c_pal), "/group-open @u1 @u2 @u3 Title\nhi", session="pal-warm-den-000001"
        )))
        assert res["status"] == "refused"
        assert state["fetches"] == 5
    finally:
        server.shutdown()
        server.server_close()


def _mock_lodge_routes(phone, monkeypatch, routes):
    """Mock urllib.request.urlopen by (method, path) -> (status, payload_or_exc)."""
    calls = []

    def fetch(req, timeout=None):
        method = req.get_method() if hasattr(req, "get_method") else "GET"
        url = req.full_url if hasattr(req, "full_url") else req
        path = url[len(phone.LODGE_API):] if url.startswith(phone.LODGE_API) else url
        calls.append((method, path))
        outcome = routes.get((method, path))
        if outcome is None:
            raise phone.urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b'{"error":"not found"}'))
        if isinstance(outcome, Exception):
            raise outcome
        status, payload = outcome
        body = json.dumps(payload).encode() if not isinstance(payload, bytes) else payload
        if status >= 400:
            raise phone.urllib.error.HTTPError(url, status, "err", {}, io.BytesIO(body))
        return _LodgeSays(body)

    monkeypatch.setattr(phone.urllib.request, "urlopen", fetch)
    return calls


def test_session_lookup_fallback_older_stopped_session(phone, monkeypatch):
    monkeypatch.setattr(phone, "wolt_sessions", lambda wolt="", earlier=False, **k: [])
    calls = _mock_lodge_routes(phone, monkeypatch, {
        ("GET", "/sessions/softie-old-1"): (200, {"name": "softie-old-1", "wolt": "softie", "status": "stopped"}),
        ("POST", "/sessions/softie-old-1/resume"): (200, {"name": "softie-old-1", "status": "running"}),
    })

    assert phone.resolve_session_target("softie", "softie-old-1") == (200, "softie-old-1")
    assert phone.resume_session("softie", "softie-old-1") == (200, {"ok": True})
    code, opened = phone.open_session_chat("softie-old-1", wolt="softie")
    assert code == 200 and opened["wolt"] == "softie" and opened["session"] == "softie-old-1" and opened["created"] is True
    with phone.db() as conn:
        first_msg = json.loads(conn.execute("select data from messages where id=?", (opened["thread"],)).fetchone()[0])["text"]
    assert "was working" in first_msg
    code2, opened2 = phone.open_session_chat("softie-old-1")
    assert code2 == 200 and opened2["wolt"] == "softie" and opened2["thread"] == opened["thread"] and opened2["created"] is False
    assert ("POST", "/sessions/softie-old-1/resume") in calls


def test_session_lookup_fallback_wrong_wolt(phone, monkeypatch):
    monkeypatch.setattr(phone, "wolt_sessions", lambda wolt="", earlier=False, **k: [])
    calls = _mock_lodge_routes(phone, monkeypatch, {
        ("GET", "/sessions/commie-old-1"): (200, {"name": "commie-old-1", "wolt": "commie", "status": "stopped"}),
    })

    assert phone.resolve_session_target("softie", "commie-old-1")[0] == 404
    assert phone.resume_session("softie", "commie-old-1")[0] == 404
    assert phone.open_session_chat("commie-old-1", wolt="softie")[0] == 404
    assert not any(m == "POST" for m, _ in calls)


def test_session_lookup_fallback_live_session(phone, monkeypatch):
    monkeypatch.setattr(phone, "wolt_sessions", lambda wolt="", earlier=False, **k: [])
    calls = _mock_lodge_routes(phone, monkeypatch, {
        ("GET", "/sessions/softie-live-1"): (200, {"name": "softie-live-1", "wolt": "softie", "status": "running", "alive": True}),
    })

    assert phone.resolve_session_target("softie", "softie-live-1") == (200, "softie-live-1")
    assert phone.resume_session("softie", "softie-live-1")[0] == 404
    code, opened = phone.open_session_chat("softie-live-1", wolt="softie")
    assert code == 200
    with phone.db() as conn:
        first_msg = json.loads(conn.execute("select data from messages where id=?", (opened["thread"],)).fetchone()[0])["text"]
    assert "is working" in first_msg
    assert not any(m == "POST" for m, _ in calls)


def test_session_lookup_fallback_missing_session(phone, monkeypatch):
    monkeypatch.setattr(phone, "wolt_sessions", lambda wolt="", earlier=False, **k: [])
    _mock_lodge_routes(phone, monkeypatch, {})

    assert phone.resolve_session_target("softie", "softie-missing-1")[0] == 404
    assert phone.resume_session("softie", "softie-missing-1")[0] == 404
    assert phone.open_session_chat("softie-missing-1", wolt="softie")[0] == 404


def test_session_lookup_fallback_lodge_error(phone, monkeypatch):
    monkeypatch.setattr(phone, "wolt_sessions", lambda wolt="", earlier=False, **k: [])
    for outcome in [(500, {"error": "boom"}), phone.urllib.error.URLError("down")]:
        _mock_lodge_routes(phone, monkeypatch, {("GET", "/sessions/softie-err-1"): outcome})
        assert phone.resolve_session_target("softie", "softie-err-1")[0] == 502
        assert phone.resume_session("softie", "softie-err-1")[0] == 502
        assert phone.open_session_chat("softie-err-1", wolt="softie")[0] == 502


def test_session_lookup_fallback_invalid_names_make_zero_requests(phone, monkeypatch):
    calls = []
    monkeypatch.setattr(phone, "wolt_sessions", lambda *a, **k: calls.append(("wolt_sessions", a, k)) or [])
    monkeypatch.setattr(phone.urllib.request, "urlopen", lambda *a, **k: calls.append(("urlopen", a, k)))

    for bad in ("../stop", None, ""):
        assert phone.lookup_session(bad) == (404, None)
        assert phone.resume_session("softie", bad)[0] == 404
        assert phone.open_session_chat(bad)[0] == 400
    assert phone.resolve_session_target("softie", "../stop")[0] == 400
    assert phone.resolve_session_target("softie", None) == (200, "")
    assert phone.resolve_session_target("softie", "") == (200, "")
    assert calls == []


def test_session_lookup_fallback_real_server_integration(phone, tmp_path, monkeypatch):
    from starlette.testclient import TestClient
    import sessions
    import server.app as server_app

    reg = sessions.SessionRegistry(tmp_path)
    for index in range(12):
        name = f"softie-old-{index}"
        reg._write("softie", name, {
            "name": name,
            "wolt": "softie",
            "status": "stopped",
            "created_at": index + 1,
            "last_activity": index + 1,
            "runtime": {},
        })

    monkeypatch.setattr(server_app, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(server_app, "get_idle_timeout", lambda: None)
    monkeypatch.setattr(sessions, "_tmux_sessions", lambda: set())
    monkeypatch.setattr(sessions, "sessions_with_agent_process", lambda: set())
    resumed = []
    monkeypatch.setattr(server_app, "resume_session", lambda name, prompt="": resumed.append(name) or {"name": name, "status": "running"})

    client = TestClient(server_app.app, base_url="http://localhost:7777", client=("127.0.0.1", 50000))
    lodge_view = client.get("/sessions?view=lodge").json()
    assert "softie-old-0" not in {s["name"] for s in lodge_view["sessions"]}
    assert client.get("/sessions/softie-old-0").status_code == 200

    def via_client(req, timeout=None):
        method = req.get_method() if hasattr(req, "get_method") else "GET"
        url = req.full_url if hasattr(req, "full_url") else req
        path = url[len(phone.LODGE_API):] if url.startswith(phone.LODGE_API) else url
        data = req.data if hasattr(req, "data") else None
        resp = client.request(method, path, content=data or b"")
        if resp.status_code >= 400:
            raise phone.urllib.error.HTTPError(url, resp.status_code, "err", {}, io.BytesIO(resp.content))
        return _LodgeSays(resp.content)

    monkeypatch.setattr(phone.urllib.request, "urlopen", via_client)
    monkeypatch.setattr(phone, "LODGE_URL", "https://home.example.org")

    code, opened = phone.open_session_chat("softie-old-0", wolt="softie")
    assert code == 200 and opened["wolt"] == "softie" and opened["session"] == "softie-old-0"
    assert phone.resume_session("softie", "softie-old-0") == (200, {"ok": True})
    assert phone.resolve_session_target("softie", "softie-old-0") == (200, "softie-old-0")
    assert resumed == ["softie-old-0", "softie-old-0"]


def _permission(phone, ask, monkeypatch, tmp_path):
    """A chat on a session whose terminal asks for a permission, through the hook's own route: the chat, a way to
    switch the mirror, the dialog's screen, and what the hook was answered."""
    import mirror
    for kept in (mirror.WAITING, mirror.SETTLED, mirror.HOLDING, mirror.TAPPED):
        kept.clear()
    monkeypatch.setattr(phone, "lodge_root", lambda: tmp_path)
    monkeypatch.setattr(mirror, "DRAWN", 0)
    screen, got = ["\u2500" * 40 + "\n Do you want to proceed?"], []
    monkeypatch.setattr(mirror.TmuxScreen, "__call__", lambda self, session: screen[0])
    switch = lambda state: (tmp_path / "woltspace.json").write_text(json.dumps({"chat_mirror": state}))  # noqa: E731
    switch({"permissions": True})
    c, _ = new_chat(phone)
    c = phone.keep(c["thread"], "softie", chosen=True, session="softie-test-chat-123456")
    event = {"session": c["session"], "hook_event_name": "PermissionRequest", "tool_name": "Bash", "tool_input": {"command": "ls"}}

    def hook():
        got.append(json.loads(ask("POST", "/hook/mirror", event, **{"Sec-Fetch-Site": None})[2]))
    thread = threading.Thread(target=hook, daemon=True)
    thread.start()
    until = time.time() + 5
    while not any("buttons: " in t for t in texts(phone, c["thread"])) and time.time() < until:
        time.sleep(0.01)
    allow, deny = texts(phone, c["thread"])[-1].rsplit("buttons: ", 1)[1].split(" | ")
    return c, switch, screen, (thread, got), allow, deny


def _drain(phone, c):
    with phone.db() as conn:
        conn.execute("update delivery set due=0")
    asyncio.run_coroutine_threadsafe(phone.drain_thread(c["thread"]), phone.LOOP).result(5)
    return [b.get("text") or b.get("caption") or k for k, _, _, b in phone.CLIENT.events]


def test_whatever_is_sent_while_a_permission_is_open_waits_and_a_tap_does_not(door, monkeypatch, tmp_path):
    phone, ask = door
    c, _, screen, (hook, got), allow, _ = _permission(phone, ask, monkeypatch, tmp_path)
    t = c["thread"]
    assert ask("POST", f"/api/files?thread={t}&name=a.txt&size=3&text=a+file", b"abc")[0] == 200
    assert ask("POST", f"/api/voice?thread={t}&seconds=1", b"ogg", **OGG)[0] == 200
    assert ask("POST", "/api/messages", {"text": "go on", "thread": t})[0] == 200
    assert _drain(phone, c) == [] == _drain(phone, c) and hook.is_alive()
    asked = next(m for m in phone.after(0) if "Permission needed" in m.get("text", ""))
    assert phone.react(asked["id"], "\U0001f44d")[0] == 200  # typed into the terminal, it would be a yes
    assert not asyncio.run(phone.deliver_reaction()) and not phone.CLIENT.events
    assert sum(line.startswith("Your message waits: ") for line in texts(phone, t)) == 1
    for _ in range(2):  # the page sends a tap again when its answer was lost
        assert ask("POST", "/api/messages", {"text": allow, "thread": t, "cid": "tap1"})[0] == 200
    hook.join(5)
    assert got == [{"ok": True, "decision": "allow"}] and "That request is no longer open." not in texts(phone, t)
    assert _drain(phone, c) == []  # its dialog is still up
    screen[0] = "\u276f "
    assert _drain(phone, c) == ["a file", "attachment", "go on"]
    assert asyncio.run(phone.deliver_reaction()) and "reacted" in phone.CLIENT.events[-1][3]["text"]


def test_a_button_is_never_typed_after_the_mirror_was_switched_off(door, monkeypatch, tmp_path):
    phone, ask = door
    c, switch, screen, (hook, got), _, deny = _permission(phone, ask, monkeypatch, tmp_path)
    switch({})
    hook.join(5)
    assert got == [{"ok": True}]  # let go: the terminal answers
    assert ask("POST", "/api/messages", {"text": deny, "thread": c["thread"]})[0] == 200
    assert ask("POST", "/api/messages", {"text": "no, wait", "thread": c["thread"]})[0] == 200
    assert _drain(phone, c) == []  # the dialog is still up, and Enter is its yes
    screen[0] = "\u276f "
    assert _drain(phone, c) == ["no, wait"]
    asked = next(m for m in phone.after(0) if "Permission needed" in m.get("text", ""))
    assert "buttons:" not in asked["text"]


def test_a_group_waits_for_the_member_whose_terminal_asks_and_for_no_other(phone, monkeypatch, tmp_path):
    import mirror
    for kept in (mirror.WAITING, mirror.HOLDING, mirror.UNTIL):
        kept.clear()
    monkeypatch.setattr(phone, "lodge_root", lambda: tmp_path)
    monkeypatch.setattr(mirror, "DRAWN", 0)
    asking, idle = "softie-test-chat-123456", "commie-test-chat-123456"
    screens = {asking: "\u2500" * 40 + "\n Do you want to proceed?"}
    monkeypatch.setattr(mirror.TmuxScreen, "__call__", lambda self, session: screens.get(session, ""))
    phone.CLIENT.welcome = {"features": ["from_wolt"]}
    root, _ = new_chat(phone)
    t = root["thread"]
    phone.keep(t, "softie", gid=t, lead="softie", members=["softie", "commie"], closed=False)
    slot = {w: uuid.uuid5(uuid.NAMESPACE_URL, t + "/" + w).hex for w in ("softie", "commie")}
    phone.keep(slot["softie"], "softie", parent=t, chosen=True, session="softie-old-chat-123456", next=asking)
    phone.keep(slot["commie"], "commie", parent=t, chosen=True, session=idle)
    phone.permissions_side().event({"session": asking, "hook_event_name": "PermissionRequest", "tool_name": "Bash"})

    def drain():
        with phone.db() as conn:
            conn.execute("update delivery set due=0")
        asyncio.run(phone.drain_thread(t))
        phone.DRAIN_LOCKS.clear(), phone.CHAT_LOCKS.clear()  # each belongs to the loop that made it

    def got(wolt):
        return [b["text"] for k, r, _, b in phone.CLIENT.events if k == "message" and r == phone.route_of({"thread": slot[wolt], "wolt": wolt})]
    m = phone.append("human", email=ME, text="hello all", thread=t, deliver=True)
    phone.keep(slot["softie"], "softie", next=None)  # the message keeps the session it was written for
    drain()
    assert not got("softie") and len(got("commie")) == 1
    phone.keep(slot["commie"], "commie", working_until=None)  # it answered
    phone.permissions_side().arm(idle)  # and now asks for a permission itself
    screens[idle] = screens[asking]
    drain()
    assert not got("softie") and len(got("commie")) == 1 and not phone.chat(slot["commie"]).get("working_until")
    assert [x.startswith("Your message waits: ") for x in texts(phone, t)] == [True]  # told once, by the one that waits
    # a reaction goes to the session that wrote, whichever the member has now
    mid = asyncio.run(phone.on_send(notification(phone.route_of({"thread": slot["softie"], "wolt": "softie"}), "done", asking)))["message_id"]
    phone.keep(slot["softie"], "softie", next=None)
    assert phone.react(mid, "\U0001f44d")[0] == 200
    assert not asyncio.run(phone.deliver_reaction())
    screens.clear()
    drain()
    assert len(got("softie")) == 1 and "hello all" in got("softie")[0] and len(got("commie")) == 1
    assert asyncio.run(phone.deliver_reaction()) and "reacted" in got("softie")[-1]
    with phone.db() as conn:
        assert not conn.execute("select count(*) from delivery_frames where n=?", (m["n"],)).fetchone()[0]
