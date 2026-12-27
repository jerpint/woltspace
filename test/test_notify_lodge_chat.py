"""A session started from the lodge, with no chat of its own, writes to its own chat in the Lodge."""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "container" / "lib"))

from server import notify

SESSION = "w-a-b-1"


@pytest.fixture
def lodge(monkeypatch, tmp_path):
    state = SimpleNamespace(
        record={"name": SESSION, "wolt": "w", "adapter": "lodge"}, up={"phone", "telegram"},
        env={"TELEGRAM_BOT_TOKEN": "token", "TELEGRAM_ALLOWED_USERS": "101"}, sent=[], tmp=tmp_path,
    )

    async def send(adapter, session, message, chat_id, *args, **kwargs):
        state.sent.append((adapter, session, chat_id, kwargs.get("session_record")))
        return {"adapter": adapter}

    lodge_page = SimpleNamespace(sender_wolt_route=True)
    monkeypatch.setattr(notify, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(notify, "dotenv_env", lambda key: state.env.get(key, ""))
    monkeypatch.setattr(notify, "read_session_registry", lambda name: state.record)
    monkeypatch.setattr(notify, "_connector_up", lambda name: name in state.up)
    monkeypatch.setattr(notify, "_send", send)
    real = notify._outbound
    monkeypatch.setattr(notify, "_outbound", lambda adapter: lodge_page if adapter == "phone" else real(adapter)
                        if adapter in notify.OUTBOUND else None)
    return state


def _switch(lodge, value='{"chat_mirror": {"enabled": true}}'):
    (lodge.tmp / "woltspace.json").write_text(value)


def _notify(lodge):
    lodge.sent.clear()
    asyncio.run(notify._route(SESSION, "hello", None, ()))
    return lodge.sent[0][:3]


def test_its_own_lodge_chat_with_the_switch_on(lodge):
    _switch(lodge)
    assert _notify(lodge) == ("phone", SESSION, "w")
    assert lodge.sent[0][3] == lodge.record  # the sender's record: the route naming its own wolt is its own


def test_the_default_chat_as_before_with_the_switch_off(lodge):
    assert _notify(lodge) == ("telegram", SESSION, "101")
    _switch(lodge, '{"chat_mirror": {"permissions": true}}')
    assert _notify(lodge) == ("telegram", SESSION, "101")


def test_the_default_chat_when_the_lodge_page_is_not_running(lodge):
    _switch(lodge)
    lodge.up.discard("phone")
    assert _notify(lodge) == ("telegram", SESSION, "101")


@pytest.mark.parametrize("record", [
    {"name": SESSION, "wolt": "w", "adapter": "telegram"},  # started from a chat elsewhere, its route since lost
    {"name": SESSION, "wolt": "", "adapter": "lodge"},
    {"name": "another", "wolt": "w", "adapter": "lodge"},
    None,
])
def test_only_a_session_the_lodge_started(lodge, record):
    _switch(lodge)
    lodge.record = record
    assert _notify(lodge) == ("telegram", SESSION, "101")
