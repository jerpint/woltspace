"""Where a message goes when its session has no chat: its own chat in the Lodge, else Telegram."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "container" / "lib"))

import chat_state
import connector_broker
import connector_registry
import outbox
from server import notify
from server.notification_types import Plugin

SESSION = "pal-quiet-fox-1a2b"
OGG = b"OggS" + b"\x00" * 23
WORDS = {"text": "The build is green."}


@pytest.fixture
def lodge(monkeypatch, tmp_path):
    """Telegram and the Lodge both set up and running; the owner has written in neither."""
    real = connector_registry.load_folder(ROOT / "container" / "connectors" / "phone", bundled=True)
    spec = SimpleNamespace(name="phone", manifest=real.manifest, codec=real.codec,
                           default_route_env="", launchable=True, bundled=True)
    state = SimpleNamespace(
        tmp=tmp_path, box=tmp_path / "outbox", up={"phone", "telegram"}, sent=[], spoken=[], fails={},
        env={"TELEGRAM_BOT_TOKEN": "token", "TELEGRAM_ALLOWED_USERS": "101,202", "OPENAI_API_KEY": "sk-test"},
        record={"name": SESSION, "wolt": "pal", "adapter": "lodge"},
    )

    def sender(adapter):
        async def send(message, destination, context):
            if adapter in state.fails:
                raise state.fails[adapter]
            state.sent.append((adapter, dict(destination), message))
        return Plugin(adapter, send, max_attachment_bytes=50 * 1024 * 1024, speech_format="opus")

    async def synthesize(text, speech_format, target, **settings):
        with target.open("xb") as audio:  # as the real one: never over an existing file
            audio.write(OGG)
        state.spoken.append(text)
        return len(OGG)

    monkeypatch.setattr(notify, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(notify, "SPACE_PLATFORM_DIR", tmp_path)
    monkeypatch.setattr(notify, "OUTBOX_DIR", state.box)
    monkeypatch.setattr(notify, "dotenv_env", lambda key: state.env.get(key, ""))
    monkeypatch.setattr(notify, "_connector_up", lambda name: name in state.up)
    monkeypatch.setattr(notify, "_declared", lambda adapter: spec if adapter == "phone" else None)
    monkeypatch.setattr(notify, "read_session_registry", lambda name: state.record)
    monkeypatch.setattr(notify, "append_chat_history", Mock())
    monkeypatch.setattr(notify, "synthesize", synthesize)
    for adapter in ("phone", "telegram"):
        monkeypatch.setitem(notify.SENDERS, adapter, sender(adapter))
    return state


def _owner_writes_in_the_lodge(lodge):
    chat_state.put(lodge.tmp, "phone", "c_1_other", {"active_wolt": "other"})


def _no_telegram(lodge):
    del lodge.env["TELEGRAM_ALLOWED_USERS"]


async def _notify(lodge, *args, session=SESSION):
    await notify.send_notification(session, "hello\n", None, *args)
    ((adapter, destination, message),) = lodge.sent
    return adapter, destination, message


THE_LODGE = ("phone", {"chat_id": "pal"})
TELEGRAM = ("telegram", {"chat_id": "101"})


@pytest.mark.asyncio
async def test_the_lodge_once_the_owner_has_written_there(lodge):
    _owner_writes_in_the_lodge(lodge)
    *where, message = await _notify(lodge)
    assert tuple(where) == THE_LODGE
    assert message.sender_session == SESSION  # what the Lodge opens the session's own chat by


@pytest.mark.asyncio
async def test_telegram_while_the_owner_has_never_written_in_the_lodge(lodge):
    assert (await _notify(lodge))[:2] == TELEGRAM


@pytest.mark.asyncio
async def test_a_chat_on_another_connector_is_not_use_of_the_lodge(lodge):
    chat_state.put(lodge.tmp, "telegram", "101", {"active_wolt": "pal"})
    assert (await _notify(lodge))[:2] == TELEGRAM


@pytest.mark.asyncio
async def test_the_lodge_when_no_telegram_is_set_up(lodge):
    _no_telegram(lodge)
    assert (await _notify(lodge))[:2] == THE_LODGE


@pytest.mark.asyncio
async def test_the_owner_can_keep_telegram_first(lodge):
    _owner_writes_in_the_lodge(lodge)
    (lodge.tmp / "woltspace.json").write_text(json.dumps({"notify": {"default": "telegram"}}))
    assert (await _notify(lodge))[:2] == TELEGRAM


@pytest.mark.asyncio
async def test_telegram_first_without_a_telegram_is_still_the_lodge(lodge):
    _no_telegram(lodge)
    (lodge.tmp / "woltspace.json").write_text(json.dumps({"notify": {"default": "telegram"}}))
    assert (await _notify(lodge))[:2] == THE_LODGE


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["{", "[]", '{"notify": "telegram"}', '{"notify": {"default": "lodge"}}'])
async def test_any_other_setting_changes_nothing(lodge, text):
    _owner_writes_in_the_lodge(lodge)
    (lodge.tmp / "woltspace.json").write_text(text)
    assert (await _notify(lodge))[:2] == THE_LODGE


@pytest.mark.asyncio
async def test_telegram_when_the_lodge_page_is_down(lodge):
    _owner_writes_in_the_lodge(lodge)
    lodge.up.discard("phone")
    assert (await _notify(lodge))[:2] == TELEGRAM


@pytest.mark.asyncio
async def test_telegram_when_use_of_the_lodge_cannot_be_read(lodge, monkeypatch):
    monkeypatch.setattr(chat_state, "used", Mock(side_effect=OSError("disk")))
    assert (await _notify(lodge))[:2] == TELEGRAM


@pytest.mark.asyncio
@pytest.mark.parametrize("record", [
    None,
    {"name": SESSION, "wolt": "", "adapter": "lodge"},
    {"name": "another", "wolt": "pal", "adapter": "lodge"},
    {"name": SESSION, "wolt": "pal", "adapter": "telegram"},  # started there, its chat since lost
    {"name": SESSION, "wolt": "pal", "adapter": "slack"},
])
async def test_only_a_wolt_s_session_that_no_other_chat_app_started(lodge, record):
    _owner_writes_in_the_lodge(lodge)
    lodge.record = record
    assert (await _notify(lodge))[:2] == TELEGRAM


@pytest.mark.asyncio
async def test_a_session_with_no_adapter_on_record_has_its_lodge_chat(lodge):
    _owner_writes_in_the_lodge(lodge)
    del lodge.record["adapter"]
    assert (await _notify(lodge))[:2] == THE_LODGE


@pytest.mark.asyncio
async def test_the_lodge_s_own_notices_stay_on_telegram(lodge):
    _owner_writes_in_the_lodge(lodge)
    assert (await _notify(lodge, session=""))[:2] == TELEGRAM


@pytest.mark.asyncio
async def test_a_session_started_from_telegram_keeps_its_chat(lodge):
    _owner_writes_in_the_lodge(lodge)
    lodge.record = {"name": SESSION, "wolt": "pal", "adapter": "telegram", "chat_id": "-100777"}
    assert (await _notify(lodge))[:2] == ("telegram", {"chat_id": "-100777"})


# --- when the Lodge does not take it ---------------------------------------------------

@pytest.mark.asyncio
async def test_a_message_the_lodge_refuses_goes_to_telegram(lodge):
    _owner_writes_in_the_lodge(lodge)
    lodge.fails["phone"] = notify.NotDelivered("phone refused: no chat for this notification")
    assert (await _notify(lodge))[:2] == TELEGRAM


@pytest.mark.asyncio
async def test_a_refused_voice_note_is_spoken_again_for_telegram(lodge):
    _owner_writes_in_the_lodge(lodge)
    lodge.fails["phone"] = notify.NotDelivered("phone refused")
    adapter, _, message = await _notify(lodge, (), WORDS)
    assert adapter == "telegram"
    assert [a.kind for a in message.attachments] == ["voice"]
    assert not list(lodge.box.iterdir())


@pytest.mark.asyncio
async def test_a_message_that_may_have_arrived_is_not_sent_twice(lodge):
    _owner_writes_in_the_lodge(lodge)
    lodge.fails["phone"] = RuntimeError("phone ambiguous: phone did not answer in 30s")
    with pytest.raises(RuntimeError, match="ambiguous"):
        await notify.send_notification(SESSION, "hello\n")
    assert lodge.sent == []


@pytest.mark.asyncio
async def test_a_refusal_with_no_telegram_is_reported(lodge):
    _no_telegram(lodge)
    lodge.fails["phone"] = notify.NotDelivered("phone refused")
    with pytest.raises(notify.NotDelivered):
        await notify.send_notification(SESSION, "hello\n")


@pytest.mark.asyncio
@pytest.mark.parametrize("status, certain", [
    ("refused", True), ("failed", False), ("ambiguous", False),
])
async def test_only_a_refusal_is_certainly_not_delivered(lodge, monkeypatch, status, certain):
    async def send(*args, **kwargs):
        raise connector_broker.SendFailed(status, "why")

    monkeypatch.setattr(connector_broker, "_BROKER", SimpleNamespace(send=send))
    sender = notify._socket_sender(notify._declared("phone"))
    message = notify.OutboundMessage("hello", None, (), SESSION)
    with pytest.raises(RuntimeError) as error:
        await sender.send(message, {"chat_id": "pal"}, None)
    assert isinstance(error.value, notify.NotDelivered) is certain


# --- files, voice, and nowhere to go -----------------------------------------------------

@pytest.mark.asyncio
async def test_a_file_and_a_voice_note_go_to_the_session_s_own_lodge_chat(lodge):
    _owner_writes_in_the_lodge(lodge)
    source = lodge.tmp / "report.html"
    source.write_text("<p>hi</p>")
    await notify.send_notification(SESSION, "a page\n", None, [{"id": outbox.stage(source, lodge.box), "name": "report.html"}])
    await notify.send_notification(SESSION, "a note\n", None, (), WORDS)
    assert [(adapter, to) for adapter, to, _ in lodge.sent] == [THE_LODGE] * 2
    assert [m.attachments[0].kind for _, _, m in lodge.sent] == ["file", "voice"]


@pytest.mark.asyncio
async def test_nowhere_to_go_names_the_lodge_first(lodge):
    _no_telegram(lodge)
    lodge.up.discard("phone")
    with pytest.raises(notify.NoNotificationTarget) as error:
        await notify.send_notification(SESSION, "hello\n")
    text = str(error.value)
    assert text.index("Lodge") < text.index("Telegram")


def test_use_of_the_lodge_reads_only(tmp_path):
    assert chat_state.used(tmp_path, "phone") is False
    assert not list(tmp_path.iterdir())  # asking never creates a database
    chat_state.put(tmp_path, "phone", "c_1_pal", {"active_wolt": "pal"})
    assert chat_state.used(tmp_path, "phone") is True
    assert chat_state.used(tmp_path, "slack") is False
