"""A file, a voice note or a spoken message goes only to the lodge's own chats. Text goes anywhere."""

import dataclasses
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from starlette.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "container" / "lib"))

import chat_state
import outbox
import server.app as server_app
from server import notify
from server.notification_types import Plugin

OGG = b"OggS" + b"\x00" * 23
WORDS = {"text": "The build is green."}
NOTIFY_CHANNEL = "C0NOTIFY001"


def _refusal(adapter: str, chat: str) -> str:
    return (
        f"a file goes only to this lodge's own chats, and {adapter} {chat} is not one of "
        "them; send it to your own chat, or send text only"
    )


def _recorder(sent, adapter):
    async def send(message, destination, context):
        sent.append(SimpleNamespace(
            adapter=adapter, message=message, destination=dict(destination),
            route_state=dict(context.route_state),
        ))
    return send


@pytest.fixture
def lodge(monkeypatch, tmp_path):
    env = {
        "TELEGRAM_BOT_TOKEN": "telegram-token", "TELEGRAM_ALLOWED_USERS": "101,202",
        "SLACK_BOT_TOKEN": "slack-token", "SLACK_NOTIFY_CHANNEL": NOTIFY_CHANNEL,
        "OPENAI_API_KEY": "sk-test",
    }
    state = SimpleNamespace(
        box=tmp_path / "outbox", env=env, sent=[], history=Mock(), routing=None,
        tmp=tmp_path, spoken=[],
    )

    async def synthesize(text, speech_format, target, **settings):
        state.spoken.append(text)
        target.write_bytes(OGG)
        return len(OGG)

    monkeypatch.setattr(notify, "SPACE_PLATFORM_DIR", tmp_path)
    monkeypatch.setattr(notify, "OUTBOX_DIR", state.box)
    monkeypatch.setattr(notify, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(notify, "dotenv_env", lambda key: env.get(key, ""))
    # Telegram sends through its connector: here it is connected while the
    # lodge has a bot token, so the old "no token" cases are "not connected".
    monkeypatch.setattr(notify, "_connector_up",
                        lambda name: bool(env.get(f"{name.upper()}_BOT_TOKEN")))
    monkeypatch.setattr(notify, "read_session_registry", lambda name: state.routing)
    monkeypatch.setattr(notify, "append_chat_history", state.history)
    monkeypatch.setattr(notify, "SessionRegistry", lambda root: Mock())
    monkeypatch.setattr(notify, "synthesize", synthesize)
    for adapter, secret, route_state, speech_format in (
        ("telegram", "TELEGRAM_BOT_TOKEN", (), "opus"),
        ("slack", None, (), "mp3"),  # a folder connector: its token stays in its own process
    ):
        monkeypatch.setitem(notify.SENDERS, adapter, Plugin(
            adapter, _recorder(state.sent, adapter), secrets=(secret,) if secret else (),
            route_state=route_state, max_attachment_bytes=50 * 1024 * 1024,
            speech_format=speech_format,
        ))
    return state


def _file(lodge, name="report.html", kind=None) -> list[dict]:
    source = lodge.tmp / name
    source.write_bytes(OGG)
    entry = {"id": outbox.stage(source, lodge.box), "name": name}
    if kind:
        entry["kind"] = kind
    return [entry]


def _telegram(chat) -> dict:
    return {"adapter": "telegram", "chat_id": chat}


def _slack(channel) -> dict:
    return {"adapter": "slack", "route": channel}


def _left_in_the_outbox(lodge) -> list:
    return sorted(lodge.box.iterdir()) if lodge.box.exists() else []


async def _refused(lodge, explicit, attachments=(), speak=None) -> notify.AttachmentError:
    with pytest.raises(notify.AttachmentError) as error:
        await notify.send_notification("test-session", "hi\n", explicit, attachments, speak)
    assert error.value.reason == "attachment_destination"
    assert lodge.sent == []
    assert lodge.spoken == []
    lodge.history.assert_not_called()
    assert _left_in_the_outbox(lodge) == []
    return error.value


# --- The Lodge app: phone:<wolt> is the sender's own chat ------------------------

PHONE_SESSION = "pal-quiet-fox-1a2b"


@pytest.fixture
def phone(lodge, monkeypatch):
    import connector_registry

    real = connector_registry.load_folder(ROOT / "container" / "connectors" / "phone", bundled=True)
    spec = SimpleNamespace(name="phone", manifest=real.manifest, codec=real.codec,
                           default_route_env="", launchable=True, bundled=real.bundled)
    declared = notify._declared
    monkeypatch.setattr(notify, "_declared", lambda adapter: spec if adapter == "phone" else declared(adapter))
    monkeypatch.setitem(notify.SENDERS, "phone", Plugin(
        "phone", _recorder(lodge.sent, "phone"), max_attachment_bytes=50 * 1024 * 1024,
        speech_format="opus",
    ))
    lodge.env["PHONE_BOT_TOKEN"] = "up"  # the fixture's "connected" switch
    lodge.routing = {"name": PHONE_SESSION, "wolt": "pal", "adapter": "lodge"}
    return lodge


@pytest.mark.asyncio
async def test_a_voice_note_goes_to_the_sender_s_own_wolt_route_on_the_phone(phone):
    await notify.send_notification(PHONE_SESSION, "check-in\n", {"adapter": "phone", "route": "pal"},
                                   (), WORDS)

    (sent,) = phone.sent
    assert sent.destination == {"chat_id": "pal"}
    assert [a.kind for a in sent.message.attachments] == ["voice"]
    assert phone.spoken == [WORDS["text"]]


GROUP_THREAD = "0123456789abcdef0123456789abcdef"


@pytest.mark.asyncio
async def test_a_file_to_a_chat_route_naming_the_sender_s_wolt_goes_on_the_phone(phone):
    # A group of the owner's: the wolt's seat in it is c_<thread>_<wolt>, not its own DM.
    route = f"c_{GROUP_THREAD}_pal"
    await notify.send_notification(PHONE_SESSION, "a picture\n", {"adapter": "phone", "route": route},
                                   _file(phone))

    (sent,) = phone.sent
    assert sent.destination == {"chat_id": route}
    assert [a.kind for a in sent.message.attachments] == ["file"]


@pytest.mark.asyncio
@pytest.mark.parametrize("route", [
    f"c_{GROUP_THREAD}_other-wolt",   # another wolt's seat
    f"c_{GROUP_THREAD}_pal-x",        # a name that only starts like the sender's
    f"c_{GROUP_THREAD[:-1]}_pal",     # not a chat route
])
async def test_a_file_to_a_chat_route_naming_another_wolt_is_refused_on_the_phone(phone, route):
    with pytest.raises(notify.AttachmentError) as error:
        await notify.send_notification(PHONE_SESSION, "hi\n", {"adapter": "phone", "route": route},
                                       _file(phone))

    assert error.value.reason == "attachment_destination"
    assert phone.sent == []
    assert _left_in_the_outbox(phone) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [
    {"bundled": False},                     # a folder connector that says sender_session (guests, say)
    {"manifest": "without sender_session"},  # a bundled connector that does not
])
@pytest.mark.parametrize("route", ["pal", f"c_{GROUP_THREAD}_pal"])
async def test_a_wolt_route_is_not_the_owner_s_on_another_kind_of_connector(phone, monkeypatch, change, route):
    spec = notify._declared("phone")
    fields = {**vars(spec), **change}
    if "manifest" in change:
        fields["manifest"] = dataclasses.replace(
            spec.manifest, capabilities=spec.manifest.capabilities - {"sender_session"})
    monkeypatch.setattr(notify, "_declared", lambda adapter: SimpleNamespace(**fields))
    with pytest.raises(notify.AttachmentError):
        await notify.send_notification(PHONE_SESSION, "hi\n", {"adapter": "phone", "route": route},
                                       _file(phone))
    assert phone.sent == []


@pytest.mark.asyncio
async def test_a_file_to_a_chat_route_from_a_session_that_is_not_the_wolt_s_is_refused(phone):
    phone.routing = {"name": "someone-else-1a2b", "wolt": "pal", "adapter": "lodge"}
    with pytest.raises(notify.AttachmentError):
        await notify.send_notification(PHONE_SESSION, "hi\n",
                                       {"adapter": "phone", "route": f"c_{GROUP_THREAD}_pal"}, _file(phone))
    assert phone.sent == []


@pytest.mark.asyncio
async def test_a_file_to_another_wolt_s_route_on_the_phone_is_refused(phone):
    with pytest.raises(notify.AttachmentError) as error:
        await notify.send_notification(PHONE_SESSION, "hi\n", {"adapter": "phone", "route": "other-wolt"},
                                       _file(phone))

    assert error.value.reason == "attachment_destination"
    assert str(error.value) == _refusal("phone", "other-wolt")
    assert phone.sent == [] and phone.spoken == []
    assert _left_in_the_outbox(phone) == []


@pytest.mark.asyncio
async def test_a_wolt_name_is_still_a_stranger_s_telegram_chat(lodge):
    lodge.routing = {"name": "test-session", "wolt": "999", "adapter": "lodge"}

    error = await _refused(lodge, _telegram("999"), _file(lodge))

    assert str(error) == _refusal("telegram", "999")


# --- Telegram: the chats a file may go to -------------------------------------

@pytest.mark.parametrize("allowed, chat", [
    ("101,202", "101"), ("101,202", "202"), (" 101 , 202 ", "202"), ("101,202", 202),
])
@pytest.mark.asyncio
async def test_a_file_goes_to_a_chat_in_the_allowed_users(lodge, allowed, chat):
    lodge.env["TELEGRAM_ALLOWED_USERS"] = allowed

    await notify.send_notification("test-session", "hi\n", _telegram(chat), _file(lodge))

    (sent,) = lodge.sent
    assert sent.destination == {"chat_id": str(chat)}
    assert len(sent.message.attachments) == 1


@pytest.mark.parametrize("allowed", ["101,202", "", None])
@pytest.mark.parametrize("recorded, chat", [("-100777", "-100777"), (-100777, "-100777"), ("303", 303)])
@pytest.mark.asyncio
async def test_a_file_goes_to_the_session_s_own_telegram_chat_whatever_the_list_says(
    lodge, allowed, recorded, chat,
):
    if allowed is None:
        del lodge.env["TELEGRAM_ALLOWED_USERS"]
    else:
        lodge.env["TELEGRAM_ALLOWED_USERS"] = allowed
    lodge.routing = {"adapter": "telegram", "chat_id": recorded}

    await notify.send_notification("test-session", "hi\n", _telegram(chat), _file(lodge))

    assert lodge.sent[0].destination == {"chat_id": str(chat)}


@pytest.mark.asyncio
async def test_the_session_route_and_the_default_route_carry_a_file(lodge):
    await notify.send_notification("test-session", "hi\n", None, _file(lodge))      # first allowed user
    lodge.routing = {"adapter": "telegram", "chat_id": "-100777"}                  # a group, in no list
    await notify.send_notification("test-session", "hi\n", None, _file(lodge))

    assert [sent.destination for sent in lodge.sent] == [{"chat_id": "101"}, {"chat_id": "-100777"}]


@pytest.mark.parametrize("allowed, routing", [
    ("101,202", None),
    ("", None),
    (None, None),
    ("101,202", {"adapter": "telegram", "chat_id": "-100777"}),      # the session's chat is another
    ("101,202", {"adapter": "slack", "chat_id": "999"}),             # the same id on another adapter
    ("101,202", {"adapter": "telegram", "chat_id": ""}),
    ("101,202", {"adapter": "telegram"}),
    ("1010,9999", None),                                             # no entry is the chat itself
])
@pytest.mark.asyncio
async def test_a_file_to_any_other_telegram_chat_is_refused_and_removed(lodge, allowed, routing):
    if allowed is None:
        del lodge.env["TELEGRAM_ALLOWED_USERS"]
    else:
        lodge.env["TELEGRAM_ALLOWED_USERS"] = allowed
    lodge.routing = routing

    error = await _refused(lodge, _telegram("999"), _file(lodge))

    assert str(error) == _refusal("telegram", "999")


@pytest.mark.parametrize("speak", [False, True])
@pytest.mark.asyncio
async def test_a_file_goes_to_a_group_the_owner_routed_into_a_lodge_session(lodge, speak):
    # A session started from the lodge (or a wolf job) has no chat of its own;
    # the owner replies to it from a group, and the group now talks to it.
    lodge.routing = {"adapter": "lodge"}
    chat_state.put(lodge.tmp, "telegram", "-100777",
                   {"active_wolt": "test", "active_session": "test-session"})

    if speak:
        await notify.send_notification("test-session", "hi\n", _telegram("-100777"), (), WORDS)
    else:
        await notify.send_notification("test-session", "hi\n", _telegram("-100777"), _file(lodge))

    assert lodge.sent[0].destination == {"chat_id": "-100777"}
    assert len(lodge.sent[0].message.attachments) == 1


@pytest.mark.parametrize("adapter, chat, session", [
    ("telegram", "-100777", "other-session"),   # the group talks to another session
    ("slack", "-100777", "test-session"),       # the same id, on another connector
    ("telegram", "-100888", "test-session"),    # another group talks to this session
])
@pytest.mark.asyncio
async def test_a_group_routed_elsewhere_is_still_refused(lodge, adapter, chat, session):
    lodge.routing = {"adapter": "lodge"}
    chat_state.put(lodge.tmp, adapter, chat, {"active_wolt": "test", "active_session": session})

    error = await _refused(lodge, _telegram("-100777"), _file(lodge))

    assert str(error) == _refusal("telegram", "-100777")


@pytest.mark.parametrize("speak", [False, True])
@pytest.mark.asyncio
async def test_a_file_goes_to_a_connector_chat_the_owner_routed_into_a_lodge_session(lodge, speak):
    # A folder connector's explicit route keeps the session only for its own
    # bound chat (the footer link). A chat the owner routed to this session is
    # still this session's chat, so a file or a voice note goes there too.
    lodge.routing = {"adapter": "lodge"}
    chat_state.put(lodge.tmp, "slack", "D0ROUTED001",
                   {"active_wolt": "test", "active_session": "test-session"})

    if speak:
        await notify.send_notification("test-session", "hi\n", _slack("D0ROUTED001"), (), WORDS)
    else:
        await notify.send_notification("test-session", "hi\n", _slack("D0ROUTED001"), _file(lodge))

    assert lodge.sent[0].destination == {"chat_id": "D0ROUTED001"}
    assert len(lodge.sent[0].message.attachments) == 1
    assert not lodge.sent[0].message.session_link  # still no footer into a chat it was not born in


@pytest.mark.asyncio
async def test_a_connector_chat_routed_to_another_session_is_still_refused(lodge):
    lodge.routing = {"adapter": "lodge"}
    chat_state.put(lodge.tmp, "slack", "D0ROUTED001",
                   {"active_wolt": "test", "active_session": "other-session"})

    error = await _refused(lodge, _slack("D0ROUTED001"), _file(lodge))

    assert str(error) == _refusal("slack", "D0ROUTED001")


def test_a_lodge_with_no_chats_yet_has_no_routed_chats(tmp_path):
    assert chat_state.chats_of(tmp_path, "telegram", "test-session") == set()
    assert not (tmp_path / ".space" / "lodge.db").exists()


# --- Slack: the chats a file may go to -------------------------------------------

@pytest.mark.parametrize("channel", [NOTIFY_CHANNEL, ""])
@pytest.mark.asyncio
async def test_a_file_goes_to_the_notify_channel_named_or_by_default(lodge, channel):
    await notify.send_notification("test-session", "hi\n", _slack(channel), _file(lodge))

    assert lodge.sent[0].destination == {"chat_id": NOTIFY_CHANNEL}


@pytest.mark.parametrize("notify_channel", [NOTIFY_CHANNEL, ""])
@pytest.mark.asyncio
async def test_a_file_goes_to_the_session_s_own_slack_dm_from_an_old_threaded_record(lodge, notify_channel):
    lodge.env["SLACK_NOTIFY_CHANNEL"] = notify_channel
    lodge.routing = {"adapter": "slack", "chat_id": "D0SESSION01", "thread_ts": "1.2"}

    await notify.send_notification("test-session", "hi\n", _slack("D0SESSION01"), _file(lodge))
    await notify.send_notification("test-session", "hi\n", None, _file(lodge))

    assert [sent.destination for sent in lodge.sent] == [{"chat_id": "D0SESSION01"}] * 2


@pytest.mark.parametrize("notify_channel, routing", [
    (NOTIFY_CHANNEL, None),
    ("", None),
    (None, None),
    (NOTIFY_CHANNEL, {"adapter": "slack", "chat_id": "D0SESSION01"}),      # another chat
    (NOTIFY_CHANNEL, {"adapter": "telegram", "chat_id": "C0OTHER0001"}),   # another adapter
    (NOTIFY_CHANNEL, {"adapter": "slack", "chat_id": ""}),
])
@pytest.mark.asyncio
async def test_a_file_to_any_other_slack_channel_is_refused_and_removed(
    lodge, notify_channel, routing,
):
    if notify_channel is None:
        del lodge.env["SLACK_NOTIFY_CHANNEL"]
    else:
        lodge.env["SLACK_NOTIFY_CHANNEL"] = notify_channel
    lodge.routing = routing

    error = await _refused(lodge, _slack("C0OTHER0001"), _file(lodge))

    assert str(error) == _refusal("slack", "C0OTHER0001")


# --- everything that is not text -------------------------------------------------

@pytest.mark.parametrize("explicit, adapter, chat", [
    (_telegram("999"), "telegram", "999"), (_slack("C0OTHER0001"), "slack", "C0OTHER0001"),
])
@pytest.mark.asyncio
async def test_a_voice_note_to_another_chat_is_refused(lodge, explicit, adapter, chat):
    error = await _refused(lodge, explicit, _file(lodge, "note.ogg", "voice"))

    assert str(error) == _refusal(adapter, chat)


@pytest.mark.parametrize("explicit, adapter, chat", [
    (_telegram("999"), "telegram", "999"), (_slack("C0OTHER0001"), "slack", "C0OTHER0001"),
])
@pytest.mark.asyncio
async def test_a_spoken_message_to_another_chat_is_refused_before_anything_is_spoken(
    lodge, explicit, adapter, chat,
):
    error = await _refused(lodge, explicit, (), WORDS)

    assert str(error) == _refusal(adapter, chat)


@pytest.mark.parametrize("explicit", [_telegram("202"), _slack(NOTIFY_CHANNEL)])
@pytest.mark.asyncio
async def test_a_spoken_message_to_one_of_the_lodge_s_chats_is_spoken(lodge, explicit):
    await notify.send_notification("test-session", "hi\n", explicit, (), WORDS)

    assert lodge.spoken == ["The build is green."]
    assert lodge.sent[0].message.attachments[0].kind == "voice"


@pytest.mark.parametrize("explicit, destination", [
    (_telegram("999"), {"chat_id": "999"}),
    (_slack("C0OTHER0001"), {"chat_id": "C0OTHER0001"}),
])
@pytest.mark.asyncio
async def test_text_still_goes_to_a_chat_outside_every_list(lodge, explicit, destination):
    lodge.env.update(TELEGRAM_ALLOWED_USERS="", SLACK_NOTIFY_CHANNEL="")

    result = await notify.send_notification("test-session", "hi\n", explicit)

    (sent,) = lodge.sent
    assert sent.destination == destination
    assert sent.message.attachments == ()
    assert "attachments" not in result


# --- where the check sits ------------------------------------------------------

@pytest.mark.parametrize("explicit, secret", [
    (_telegram("999"), "TELEGRAM_BOT_TOKEN"), (_slack("C0OTHER0001"), "SLACK_BOT_TOKEN"),
])
@pytest.mark.asyncio
async def test_a_missing_token_is_reported_before_the_destination(lodge, explicit, secret):
    lodge.env[secret] = ""

    expected = f"{secret.split('_')[0].lower()} is not connected to the lodge"
    with pytest.raises(RuntimeError, match=f"^{expected}$"):
        await notify.send_notification("test-session", "hi\n", explicit, _file(lodge))

    assert lodge.sent == []


@pytest.mark.asyncio
async def test_the_destination_is_refused_before_the_size_is_looked_at(lodge, monkeypatch):
    monkeypatch.setitem(notify.SENDERS, "telegram", Plugin(
        "telegram", _recorder(lodge.sent, "telegram"), secrets=("TELEGRAM_BOT_TOKEN",),
        max_attachment_bytes=4,
    ))

    error = await _refused(lodge, _telegram("999"), _file(lodge))

    assert str(error) == _refusal("telegram", "999")


# --- the route -------------------------------------------------------------------

def test_the_route_answers_400_with_the_reason(lodge, monkeypatch):
    # The real send_notification runs here. The outbound transports are
    # replaced and must stay unreached: core refuses the destination first.
    telegram_send, telegram_send_document = AsyncMock(), AsyncMock()
    monkeypatch.setattr(notify, "telegram_send", telegram_send)
    monkeypatch.setattr(notify, "telegram_send_document", telegram_send_document)
    monkeypatch.setattr(server_app, "bot_log", Mock())
    attachments = _file(lodge)

    response = TestClient(server_app.app, base_url="http://localhost:7777").post(
        "/notify",
        json={
            "session": "test-session", "message": "hi", "adapter": "telegram",
            "chat_id": "999", "attachments": attachments,
        },
    )

    assert response.status_code == 400
    assert response.json() == {
        "ok": False, "error": _refusal("telegram", "999"), "reason": "attachment_destination",
    }
    telegram_send.assert_not_awaited()
    telegram_send_document.assert_not_awaited()
    assert lodge.sent == []
    assert _left_in_the_outbox(lodge) == []


@pytest.mark.parametrize("enabled", [False, True])
def test_folder_connector_gets_writer_only_when_it_declares_capability(monkeypatch, enabled):
    import asyncio
    import connector_broker
    from server.notification_types import OutboundMessage
    broker = SimpleNamespace(send=AsyncMock())
    monkeypatch.setattr(connector_broker, "current", lambda: broker)
    manifest = SimpleNamespace(can=lambda cap: enabled and cap == "sender_session")
    sender = notify._socket_sender(SimpleNamespace(name="phone", manifest=manifest))
    message = OutboundMessage("cross-chat", sender_session="pal-test-chat-123456")
    asyncio.run(sender.send(message, {"chat_id": "another"}, None))
    broker.send.assert_awaited_once_with("phone", {"chat_id": "another"}, "message", "cross-chat",
                                        **({"sender_session": message.sender_session} if enabled else {}))


@pytest.mark.parametrize("status, reason", [("ambiguous", "ambiguous"), ("failed", None)])
@pytest.mark.parametrize("adapter", ["telegram", "slack"])
def test_the_route_says_when_a_send_may_have_arrived(monkeypatch, status, reason, adapter):
    """Through the real senders: Telegram's own, and the one every folder connector shares."""
    import connector_broker
    from server.notification_types import OutboundMessage

    broker = SimpleNamespace(send=AsyncMock(side_effect=connector_broker.SendFailed(status, "timed out")))
    monkeypatch.setattr(connector_broker, "current", lambda: broker)
    manifest = SimpleNamespace(can=lambda cap: False)
    sender = (notify.SENDERS["telegram"] if adapter == "telegram"
              else notify._socket_sender(SimpleNamespace(name=adapter, manifest=manifest)))

    async def send(session, message, **_):
        await sender.send(OutboundMessage(message), {"chat_id": "1"}, SimpleNamespace(secrets={}))

    monkeypatch.setattr(server_app, "send_notification", send)
    response = TestClient(server_app.app, base_url="http://localhost:7777").post("/notify", json={"message": "hi"})
    assert response.status_code == 500 and broker.send.await_count == 1
    assert response.json() == {"error": f"{adapter} {status}: timed out", **({"reason": reason} if reason else {})}
