"""Owner messages from a chat connector into the lodge inbox (RFC #615).

ChatLodge.handle on a real Store in a dummy root, with sessions, transcription
and the runtime's wake faked at their edges. With the inbox on, an owner's
message is queued for its wolt at human priority and then the wake is called;
with it off, delivery is today's.
"""

import asyncio
import json
import sys
from pathlib import Path

import pytest

from inbox_support import rows, session, wolt

ROOT = Path(__file__).resolve().parents[1]
for part in ("container", "container/lib"):
    sys.path.insert(0, str(ROOT / part))

import inbox  # noqa: E402

OWNER, CHAT, LIVE = "111", "4242", "pal-live-grove-000001"


class Out:
    def __init__(self):
        self.said = []
        self.transcribed_calls = []

    async def say(self, reply, photo=None):
        self.said.append(reply.text)

    async def transcribed(self, text):
        self.transcribed_calls.append(text)


@pytest.fixture
def lodge(tmp_path, monkeypatch):
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    # Imported here: bot.core makes its log folder under the data root on import.
    import chat_lodge
    import connector_registry
    wolt(tmp_path, "pal")
    session(tmp_path, LIVE)  # the chat's conversation: a named session must exist to take mail
    session(tmp_path, "pal-other-marsh-abc123")  # the one a replied-to notification names
    (tmp_path / "woltspace.json").write_text(json.dumps({"inbox": {"enabled": True}}))
    side = chat_lodge.ChatLodge(connector_registry.spec("telegram"), [OWNER])
    calls = {"pasted": [], "spawned": [], "woken": []}

    def notify_admitted(root, status):
        # What a reader would see at wake time: the row must already be committed.
        calls["woken"].append((status, rows(root, "SELECT state FROM inbox_messages WHERE key=?", status.key)))

    for name, value in [
        ("message_session", lambda name, text: calls["pasted"].append((name, text)) or {"ok": True, "url": ""}),
        ("start_claude_session", lambda **kw: calls["spawned"].append(kw) or {"name": LIVE}),
        ("transcribe_audio", lambda path: f"heard {Path(path).name}"),
        ("notify_admitted", notify_admitted), ("dog_available", lambda: False),
        ("get_tunnel_url", lambda: ""), ("_bot_log", lambda *a: None),
    ]:
        monkeypatch.setattr(chat_lodge, name, value)
    side._save_chat_state(CHAT, {"active_wolt": "pal", "active_session": LIVE})
    side.root, side.calls = tmp_path, calls
    return side


def handle(side, event_id="e1", sender=OWNER, kind="message", body=None):
    out = Out()
    event = {"id": event_id, "sender": sender, "kind": kind, "route": {"chat_id": CHAT},
             "body": body or {"text": "hello pal"}}
    asyncio.run(side.handle(event, out))
    return out.said


def queued(side):
    return rows(side.root, "SELECT sender, key, priority, body, state FROM inbox_messages ORDER BY seq")


def test_an_owner_message_is_queued_at_human_priority_instead_of_pasted(lodge):
    said = handle(lodge)
    [(sender, key, priority, body, state)] = queued(lodge)
    assert (sender, key, priority, state) == ("provider:connector:telegram", "telegram:e1", inbox.HUMAN, "queued")
    assert body.decode().startswith(f"[telegram message from human, chat_id={CHAT}]: hello pal\n")
    assert "WOLTSPACE_NOTIFY_" in body.decode()  # the session replies on today's path
    assert said == []  # the owner hears once, when the wake has decided
    assert lodge.calls["pasted"] == lodge.calls["spawned"] == []


def test_the_longest_message_the_lodge_app_hands_over_is_queued_whole(lodge):
    """The app keeps 8000 characters of the owner's words and hands them over with a page quote, a screen note or a
    group's earlier lines, and its guide line, on top: at most 30,000 bytes (LODGE_TAKES in the phone connector).
    The inbox takes that with the lodge's own lines around it, in any script of up to three bytes a character."""
    for n, text in enumerate(["q" * 4000 + "w" * 7990 + " the end." + "g" * 300, "\u8a00" * 10_000]):
        assert 12_000 < len(text.encode()) <= 30_000
        said = handle(lodge, event_id=f"long{n}", body={"text": text})
        body = queued(lodge)[-1][3].decode()
        assert said == [] and f"]: {text}\n" in body
        assert len(body.encode()) <= inbox.MAX_PAYLOAD_BYTES
        assert len(body.encode()) - len(text.encode()) < 2_000  # the lodge's own lines: far less than the room left for them


def test_a_reply_to_a_notification_is_queued_with_its_quote(lodge):
    notification = ("🦫 pal: shall I ship it?\n\n---\n"
                    "↩️ reply to this message to talk to this session directly\n"
                    "https://lodge.invalid/tui?session=pal-other-marsh-abc123")
    handle(lodge, body={"text": "yes ship it", "reply_to": {"from_bot": True, "text": notification}})
    [(_, _, priority, body, _)] = queued(lodge)
    assert priority == inbox.HUMAN
    assert "]: [replying to: 🦫 pal: shall I ship it?\n]\nyes ship it\n" in body.decode()
    assert "↩️" not in body.decode()
    assert lodge.calls["pasted"] == lodge.calls["spawned"] == []


def test_the_next_plain_message_goes_to_the_wolt_last_written_to(lodge):
    wolt(lodge.root, "nunu")
    lodge._save_chat_state(CHAT, {"active_wolt": "nunu", "active_session": "nunu-old-grove-000002"})
    notification = ("🦫 pal: done?\n\n---\n↩️ reply to this message to talk to this session directly\n"
                    "https://lodge.invalid/tui?session=pal-other-marsh-abc123")
    handle(lodge, body={"text": "yes", "reply_to": {"from_bot": True, "text": notification}})
    assert lodge._load_chat_state(CHAT) == {"active_wolt": "pal"}
    handle(lodge, event_id="e2", body={"text": "and one more"})
    assert [r[1] for r in rows(lodge.root, "SELECT seq, b.wolt FROM inbox_messages m JOIN inbox_mailboxes b"
                                           " ON b.id = m.mailbox ORDER BY seq")] == ["pal", "pal"]


def test_a_non_owner_queues_nothing_and_wakes_nobody(lodge):
    assert handle(lodge, sender="999") == ["🪵 not sent: this lodge does not know you as an owner."]
    assert not (lodge.root / ".space" / "lodge.db").exists() or queued(lodge) == []
    assert lodge.calls["woken"] == lodge.calls["pasted"] == []


def test_a_resent_event_is_the_message_already_queued(lodge):
    assert handle(lodge) == handle(lodge) == []
    [(seq, key)] = rows(lodge.root, "SELECT seq, key FROM inbox_messages")
    first, again = (s for s, _ in lodge.calls["woken"])
    assert first == again and (first.seq, first.key) == (seq, "telegram:e1")
    handle(lodge, event_id="e2")
    assert [r[1] for r in queued(lodge)] == ["telegram:e1", "telegram:e2"]


def test_a_resent_event_for_another_wolt_is_a_conflict_not_a_wake(lodge):
    handle(lodge)
    wolt(lodge.root, "nunu")
    lodge._save_chat_state(CHAT, {"active_wolt": "nunu", "active_session": "nunu-live-grove-000002"})
    assert handle(lodge) == ["🪵 not queued for nunu: conflict"]
    assert [r[1] for r in queued(lodge)] == ["telegram:e1"]
    assert len(lodge.calls["woken"]) == 1
    assert lodge.calls["pasted"] == lodge.calls["spawned"] == []


def test_a_voice_transcript_is_queued(lodge):
    uploads = lodge.uploads_dir
    uploads.mkdir(parents=True)
    (uploads / "note.ogg").write_bytes(b"dummy")
    handle(lodge, kind="attachment", body={"media": "voice", "path": str(uploads / "note.ogg")})
    [(_, _, priority, body, _)] = queued(lodge)
    assert priority == inbox.HUMAN
    assert "]: [voice message] heard note.ogg\n" in body.decode()


def test_what_was_on_screen_goes_above_the_words_of_a_voice_note(lodge):
    event = _voice_event(lodge, "e-screen")
    event["body"]["context"] = "[On screen]\nLesson 11\n[End on screen]\n\n"
    out = Out()
    asyncio.run(lodge.handle(event, out))
    [(_, _, _, body, _)] = queued(lodge)
    assert "[On screen]\nLesson 11\n[End on screen]\n\n[voice message] heard note.ogg\n" in body.decode()
    assert out.transcribed_calls == ["heard note.ogg"]  # the bubble shows the owner's words alone


def _voice_event(lodge, event_id):
    uploads = lodge.uploads_dir
    uploads.mkdir(parents=True, exist_ok=True)
    (uploads / "note.ogg").write_bytes(b"dummy")
    return {"id": event_id, "sender": OWNER, "kind": "attachment", "route": {"chat_id": CHAT},
            "body": {"media": "voice", "path": str(uploads / "note.ogg")}}


def test_a_voice_transcript_is_handed_back_to_the_connector(lodge):
    out = Out()
    asyncio.run(lodge.handle(_voice_event(lodge, "e-voice"), out))
    assert out.transcribed_calls == ["heard note.ogg"]


def test_a_misconfigured_transcription_is_not_handed_back_as_words_heard(lodge, monkeypatch):
    import chat_lodge
    monkeypatch.setattr(chat_lodge, "transcribe_audio",
                        lambda path: "[voice message — no OPENAI_API_KEY set for transcription]")
    out = Out()
    asyncio.run(lodge.handle(_voice_event(lodge, "e-voice-misconfigured"), out))
    assert out.transcribed_calls == []
    [(_, _, _, body, _)] = queued(lodge)  # the wolt still hears about it, as before this hook existed
    assert "no OPENAI_API_KEY set" in body.decode()


def test_a_broken_transcript_hook_does_not_stop_the_mail(lodge):
    class BrokenTranscribeOut(Out):
        async def transcribed(self, text):
            raise OSError("connector disconnected")
    out = BrokenTranscribeOut()
    asyncio.run(lodge.handle(_voice_event(lodge, "e-voice-broken"), out))
    [(_, _, _, body, _)] = queued(lodge)
    assert "]: [voice message] heard note.ogg\n" in body.decode()


def test_with_the_inbox_off_the_message_is_pasted_as_before(lodge):
    (lodge.root / "woltspace.json").unlink()
    assert handle(lodge) == [f"🪵 sent to {LIVE}\n{LIVE}"]
    [(name, text)] = lodge.calls["pasted"]
    assert name == LIVE and text.startswith(f"[telegram message from human, chat_id={CHAT}]: hello pal\n")
    assert not (lodge.root / ".space" / "lodge.db").exists() or queued(lodge) == []
    assert lodge.calls["woken"] == []


def test_the_wake_comes_after_the_commit_and_never_for_refused_mail(lodge):
    handle(lodge)
    [(status, seen)] = lodge.calls["woken"]
    assert (status.to, status.state, seen) == ("pal", "queued", [("queued",)])
    inbox.Store(lodge.root, inbox.LIMITS).set_state("pal", "archived")
    assert handle(lodge, event_id="e2") == ["🪵 not queued for pal: mailbox_archived"]
    assert len(lodge.calls["woken"]) == 1 and len(queued(lodge)) == 1
    assert lodge.calls["pasted"] == lodge.calls["spawned"] == []


def test_the_session_the_owner_meant_is_the_wake_s_first_choice_and_the_chat_keeps_it(lodge):
    handle(lodge)  # a plain message: the chat's own session
    notification = ("🦫 pal: done?\n\n---\n↩️ reply to this message to talk to this session directly\n"
                    "https://lodge.invalid/tui?session=pal-other-marsh-abc123")
    handle(lodge, event_id="e2", body={"text": "yes", "reply_to": {"from_bot": True, "text": notification}})
    # each with the conversation the chat was on as it went in: a later wake outcome moves it only from there
    chat = {"adapter": "telegram", "chat": CHAT, "was": LIVE}
    (first, _), (second, _) = lodge.calls["woken"]
    wake = inbox.Store(lodge.root, inbox.LIMITS).wake_facts("pal")["wake"]  # recorded with each message
    assert wake["prefer"]["session"] == "pal-other-marsh-abc123" and wake["prefer"]["seq"] == second.seq
    assert wake["chats"] == {str(first.seq): chat, str(second.seq): chat}
    assert lodge._load_chat_state(CHAT) == {"active_wolt": "pal", "active_session": LIVE}  # same wolt: kept



def destinations(side):
    return rows(side.root, "SELECT key, session FROM inbox_messages ORDER BY seq")


def test_a_chat_message_is_mail_for_the_session_the_chat_is_on(lodge):
    handle(lodge)
    notification = ("🦫 pal: done?\n\n---\n↩️ reply to this message to talk to this session directly\n"
                    "https://lodge.invalid/tui?session=pal-other-marsh-abc123")
    handle(lodge, event_id="e2", body={"text": "yes", "reply_to": {"from_bot": True, "text": notification}})
    assert destinations(lodge) == [("telegram:e1", LIVE), ("telegram:e2", "pal-other-marsh-abc123")]


AGAIN = ". Send /new to start a fresh session, or reply to a message from the session you want, then send it again."
OTHER = "pal-other-marsh-abc123"
NOTIFICATION = ("🦫 pal: done?\n\n---\n↩️ reply to this message to talk to this session directly\n"
                "https://lodge.invalid/tui?session=")


@pytest.mark.parametrize("path", ["plain", "reply"])
@pytest.mark.parametrize("status, how, more", [
    ("stopped", "resume", {"harness_session_id": "conv-1"}), ("stopped", "start", {}),  # nothing to resume
    ("stopped", "start", {"harness_session_id": "conv-1", "resume_failed": True}),
    ("archived", "start", {"harness_session_id": "conv-1"}), ("completed", "start", {}), ("resting", "start", {}),
    # lost with its runtime (a restart): nobody ended it, so it comes back like a stopped one
    ("orphaned", "resume", {"harness_session_id": "conv-1"}), ("orphaned", "start", {}),
    ("orphaned", "start", {"harness_session_id": "conv-1", "resume_failed": True})])
def test_the_owners_message_brings_its_conversation_back_and_no_sibling_reads_it(lodge, status, how, more, path):
    """A session the owner stopped is to be resumed; one that cannot come back is replaced by a
    fresh one. The decision is in the admission: the mail names its one session before anything
    is launched, the connector launches nothing, and a resent event is the same mail."""
    store = inbox.Store(lodge.root, inbox.LIMITS)
    target = LIVE if path == "plain" else OTHER
    sibling = store.grant(OTHER if path == "plain" else LIVE, "pal")  # awake and polling
    session(lodge.root, target, status=status, **more)
    body = {"text": "hello pal"} if path == "plain" else {
        "text": "yes", "reply_to": {"from_bot": True, "text": NOTIFICATION + OTHER}}
    said = handle(lodge, body=body)
    [(key, went)] = destinations(lodge)
    assert key == "telegram:e1" and len(lodge.calls["woken"]) == 1
    lane = json.loads(rows(lodge.root, "SELECT wake FROM inbox_mailboxes")[0][0])["lanes"][went]
    assert lane["revive"] == how and lodge.calls["pasted"] == lodge.calls["spawned"] == []
    if how == "resume":
        assert went == target and said == [f"🪵 {target} was not running. Resuming it for your message."]
    else:
        assert went.startswith("pal-") and went not in (LIVE, OTHER)
        assert rows(lodge.root, "SELECT count(*) FROM sessions WHERE name=?", went) == [(0,)]  # the wake starts it
        assert said == ["🪵 that session of pal can't take messages any more. Starting a fresh one for your message."]
    assert store.fetch(sibling) is None  # it never sees the message
    assert handle(lodge, body=body) == [] and destinations(lodge) == [(key, went)]  # a resent event


def test_a_wolts_message_or_a_stopping_session_revives_nothing(lodge):
    store = inbox.Store(lodge.root, inbox.LIMITS)
    session(lodge.root, LIVE, status="stopped")
    with pytest.raises(inbox.Refused) as refused:  # no revive without the caller's word: a reader's send has none
        store.send(store.grant(OTHER, "pal"), "pal", "k1", "hello", session=LIVE)
    assert refused.value.code == "session_stopped"
    assert handle(lodge, body={"text": "ping", "from_wolt": "nunu"}) == [] and destinations(lodge) == []
    session(lodge.root, LIVE, status="stopping")
    assert handle(lodge) == ["🪵 not sent: that session of pal is being stopped. Send it again in a moment."]
    assert destinations(lodge) == [] and lodge.calls["woken"] == [] and lodge.calls["spawned"] == []


def test_a_revival_never_takes_an_existing_sessions_name_or_another_wolts_session(lodge):
    store = inbox.Store(lodge.root, inbox.LIMITS)
    session(lodge.root, LIVE, status="completed")
    with pytest.raises(inbox.Invalid):
        store.admit("connector:telegram", "k1", "pal", "hello", human=True, route={"session": LIVE}, revive=OTHER)
    wolt(lodge.root, "nunu")
    session(lodge.root, "nunu-s1", wolt="nunu", status="stopped")
    with pytest.raises(inbox.Refused) as refused:
        store.admit("connector:telegram", "k2", "pal", "hello", human=True, route={"session": "nunu-s1"},
                    revive="pal-fresh-reed-000009")
    assert refused.value.code == "session_not_wolts" and destinations(lodge) == []


def test_fresh_chat_opener_is_queued_for_its_own_new_session_before_wake(lodge):
    lodge._save_chat_state(CHAT, {})
    sent = handle(lodge, event_id="fresh-e1", body={"text": "my first question", "fresh_wolt": "pal"})
    [(status, committed)] = lodge.calls["woken"]
    assert committed == [("queued",)]
    assert status.revive == "start" and status.session not in (LIVE, "pal-other-marsh-abc123")
    assert rows(lodge.root, "SELECT session FROM inbox_messages WHERE key=?", "fresh-chat:" + __import__("hashlib").sha256(b"fresh-e1").hexdigest()[:28]) == [(status.session,)]
    assert "my first question" in queued(lodge)[0][3].decode()
    assert lodge.calls["spawned"] == lodge.calls["pasted"] == []
    assert sent == [f"🪵 opener queued for {status.session}"]


def test_fresh_chat_retry_keeps_the_same_mail_and_session(lodge):
    lodge._save_chat_state(CHAT, {})
    handle(lodge, event_id="fresh-retry", body={"text": "hello", "fresh_wolt": "pal"})
    first = lodge.calls["woken"][-1][0]
    handle(lodge, event_id="fresh-retry", body={"text": "hello", "fresh_wolt": "pal"})
    second = lodge.calls["woken"][-1][0]
    assert (second.seq, second.session) == (first.seq, first.session)
    assert len(queued(lodge)) == 1


def test_fresh_chat_wakes_even_if_the_queued_notice_cannot_be_sent(lodge):
    lodge._save_chat_state(CHAT, {})
    class BrokenOut:
        async def say(self, reply, photo=None):
            raise OSError("connector disconnected")
    event = {"id": "fresh-broken-out", "sender": OWNER, "kind": "message", "route": {"chat_id": CHAT},
             "body": {"text": "hello", "fresh_wolt": "pal"}}
    with pytest.raises(OSError):
        asyncio.run(lodge.handle(event, BrokenOut()))
    [(status, committed)] = lodge.calls["woken"]
    assert committed == [("queued",)] and status.session


def test_fresh_chat_with_inbox_off_includes_the_opener_in_boot(lodge):
    (lodge.root / "woltspace.json").write_text('{"inbox":{"enabled":false}}')
    lodge._save_chat_state(CHAT, {})
    handle(lodge, event_id="fresh-no-inbox", body={"text": "first question", "fresh_wolt": "pal"})
    assert len(lodge.calls["spawned"]) == 1
    assert "]: first question" in lodge.calls["spawned"][0]["prompt"]
    assert not queued(lodge)


def test_two_fresh_chat_openers_reserve_different_sessions(lodge):
    lodge._save_chat_state(CHAT, {})
    handle(lodge, event_id="fresh-a", body={"text": "one", "fresh_wolt": "pal"})
    handle(lodge, event_id="fresh-b", body={"text": "two", "fresh_wolt": "pal"})
    first, second = (call[0] for call in lodge.calls["woken"])
    assert first.session != second.session
    assert first.revive == second.revive == "start"
    assert rows(lodge.root, "SELECT session FROM inbox_messages ORDER BY seq") == [(first.session,), (second.session,)]
