"""Notification system — send messages to the owner's chats (Telegram, Slack, ...).

Routing is explicit: the caller (rodent) tells us where to send via adapter flags.
Falls back to session registry lookup, then the sender's own chat in the Lodge,
then the Telegram default (_route has the order).
"""

import asyncio
import json
import logging
import mimetypes
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from secrets import token_hex

from .notification_senders import (
    telegram_send, telegram_sender,
    TELEGRAM_MAX_ATTACHMENT_BYTES, telegram_send_audio, telegram_send_document,
    telegram_send_voice,
)
from .notification_types import Attachment, OutboundMessage, Plugin, SendContext
from .speech import (
    DEFAULT_SPEECH_MODEL, DEFAULT_SPEECH_VOICE, SPEECH_FILES, SpeechError, synthesize,
    write_failure,
)
import chat_state
import conversation_log
import outbox
import voice_notes
from sessions import SessionRegistry

from .config import (
    STATE_DIR,
    SPACE_DIR,
    SPACE_PLATFORM_DIR,
    WOLTS_DIR,
    DEN_REPLY_FOOTER,
    dotenv_env,
)
from .state import sanitize_session

logger = logging.getLogger(__name__)

MAX_ATTACHMENTS = 1
# Where `notify --file` stages what it wants sent, and where core writes the
# audio of a message it has spoken. Core is the only server code that touches
# it, and it opens entries by id, never a path a caller names.
OUTBOX_DIR = SPACE_DIR / "outbox"


class AttachmentError(RuntimeError):
    """A file the request named, or the words it asked to have spoken, cannot be sent.

    `reason` is machine-readable.
    """

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


class NoNotificationTarget(RuntimeError):
    """Nowhere to deliver to — a configuration gap, not a platform failure.

    Its own type so the API can answer 409 instead of 500: an unconnected chat
    is the user's next step, and a 500 tells them woltspace is broken. The
    agent that hit this had to guess which it was.
    """


NO_TARGET = (
    "no notification target: the Lodge is not running, or the message names no session of a wolt. "
    "Send from a wolt's session with the Lodge running, or connect Telegram with the setup-telegram skill"
)


class NotDelivered(RuntimeError):
    """The connector was never asked, or said no: the message is certainly not in the chat.

    Only this may be sent somewhere else. A timeout, a lost connection or a
    `failed` send is not one: the message may have arrived, and sending it
    again elsewhere could show it twice.
    """


def read_session_registry(session: str) -> dict | None:
    """The session's registry record, or None."""
    return SessionRegistry(WOLTS_DIR).get(sanitize_session(session), check_alive=False)
    return None


def append_chat_history(adapter: str, chat_id: str, content: str):
    """Write notify messages into the bot's chat history."""
    from datetime import datetime, timezone

    outbound = _outbound(adapter)
    subdir = STATE_DIR / "chat"
    if outbound and outbound.history_subdir:
        subdir = subdir / outbound.history_subdir
    subdir.mkdir(parents=True, exist_ok=True)
    chat_file = subdir / f"{chat_id}.jsonl"

    clean = content.replace(DEN_REPLY_FOOTER, "")
    entry = {
        "role": "user",
        "content": f"<system>This message was sent by a Claude Code session directly to the user. It is context only — do not respond to it.</system>\n{clean}",
        "ts": datetime.now(timezone.utc).isoformat(),
    }
    with open(chat_file, "a") as f:
        f.write(json.dumps(entry) + "\n")


# Transport aliases are temporary compatibility patch points for existing tests.
# The providers own each implementation; these lambdas resolve patched names at call time.
SENDERS = {
    "telegram": Plugin(
        "telegram",
        telegram_sender(
            lambda *args: telegram_send(*args),
            lambda *args: telegram_send_document(*args),
            lambda *args: telegram_send_voice(*args),
            lambda *args: telegram_send_audio(*args),
        ),
        # Sent by the Telegram connector, over its socket: no secret here.
        secrets=(),
        max_attachment_bytes=TELEGRAM_MAX_ATTACHMENT_BYTES,
        speech_format="opus",
    ),
}


# --- how core reaches each connector's chats (RFC #617) -----------------------
# Everything that differs between connectors on the way out lives in one
# _Outbound per connector; _send and _route below only loop over them. Hooks
# read this module's names (dotenv_env, SPACE_PLATFORM_DIR) at call time.

@dataclass(frozen=True)
class _Outbound:
    # The key naming the destination in a send's result ("chat_id", "channel").
    route_key: str
    # (session, chat_id, thread_ts, routing, secrets) -> (destination, chat_id, session_link)
    destination: Callable
    # The chats the lodge is set up with, where files and voice may go.
    owner_chats: Callable[[], set]
    # (session, explicit, routing) -> {"session", "chat_id", "thread_ts", "routing"} or None
    explicit: Callable
    # (routing) -> (chat_id, thread_ts) when the session's record routes here, or None
    from_session: Callable
    history_subdir: str = ""
    # A last-resort destination when nothing else routes the message.
    default_chat: Callable[[], str | None] | None = None
    # The session record's own destination, in the form `destination` returns
    # it; None means its record's chat_id, as for the built-ins.
    bound_chat: Callable[[dict], str | None] | None = None
    # A connector told who sends (sender_session) puts a route naming the
    # sender's own wolt in that wolt's chat with the owner: its own chat.
    # This assumes such a connector's chat ids are wolt names (true for the
    # phone today); a connector whose chat ids are something else must not
    # turn it on, or a wolt name could match a real chat.
    # Also its c_<thread>_<wolt> routes (see _own_chat). Only a bundled connector's: a folder
    # connector may say sender_session too, and it may have guests whose chats are not the owner's.
    # A bundled connector that starts declaring sender_session takes this on: review that as a
    # decision of its own (every chat of that connector must be the owner's).
    sender_wolt_route: bool = False


def _tunnel_url() -> str:
    try:
        state = json.loads((SPACE_PLATFORM_DIR / "tunnel.json").read_text())
        return state.get("url", "").strip()
    except Exception:
        return ""


def _connector_up(name: str) -> bool:
    """Whether a folder connector is connected to this lodge's broker right now."""
    import connector_broker

    broker = connector_broker.current()
    return broker is not None and broker.connected(name)


def _telegram_destination(session, chat_id, thread_ts, routing, secrets):
    # Asked first, before a file is checked or words are spoken (and billed).
    if not _connector_up("telegram"):
        raise RuntimeError("telegram is not connected to the lodge")
    session_link = ""
    if session:
        tunnel_url = _tunnel_url()
        session_link = f"{tunnel_url}/tui?session={session}" if tunnel_url else f"session={session}"
    return {"chat_id": chat_id}, chat_id, session_link


def _telegram_allowed() -> list[str]:
    return [s.strip() for s in dotenv_env("TELEGRAM_ALLOWED_USERS").split(",") if s.strip()]


def _telegram_explicit(session, explicit, routing):
    chat_id = explicit.get("chat_id", "")
    if not chat_id:
        return None
    return {"session": session, "chat_id": str(chat_id), "thread_ts": None, "routing": None}


def _telegram_from_session(routing):
    chat_id = routing.get("chat_id", "")
    return (str(chat_id), routing.get("thread_ts")) if chat_id else None


def _telegram_default() -> str | None:
    allowed = _telegram_allowed()
    if dotenv_env("TELEGRAM_BOT_TOKEN") and allowed:
        return allowed[0]
    return None


# Keyed by connector name; a connector with a manifest must match it.
OUTBOUND = {
    "telegram": _Outbound(
        route_key="chat_id",
        destination=_telegram_destination,
        owner_chats=lambda: {e.strip() for e in dotenv_env("TELEGRAM_ALLOWED_USERS").split(",")},
        explicit=_telegram_explicit,
        from_session=_telegram_from_session,
        default_chat=_telegram_default,
    ),
}


# --- connectors that run from a folder (container/lib/connector_registry) -------
# A folder connector needs no entry above: its route codec builds its _Outbound,
# and it sends through its socket (connector_broker). Nothing of it is imported.

def _declared(adapter: str):
    import connector_registry

    if adapter in OUTBOUND:
        return None
    spec = connector_registry.spec(adapter, WOLTS_DIR)
    return spec if spec is not None and spec.launchable else None


def _declared_outbound(spec) -> _Outbound:
    codec = spec.codec

    def destination(session, route_text, thread_ts, routing, secrets):
        if not _connector_up(spec.name):
            raise NotDelivered(f"{spec.name} is not connected to the lodge")
        route = codec.canonical(route_text)
        session_link = ""
        if session:
            tunnel_url = _tunnel_url()
            session_link = f"{tunnel_url}/tui?session={session}" if tunnel_url else f"session={session}"
        return dict(route), route_text, session_link

    def explicit(session, explicit, routing):
        # No route named: the one the connector declares as its default, if set (SLACK_NOTIFY_CHANNEL).
        text = str(explicit.get("route", "") or (spec.default_route_env and dotenv_env(spec.default_route_env)))
        route = codec.canonical(text)
        # Exact binding: the session's own route keeps the session (and its link).
        exact = codec.matches(route, routing)
        return {"session": session if exact else "", "chat_id": text, "thread_ts": None,
                "routing": routing if exact else None}

    def from_session(routing):
        route = codec.from_record(routing)
        if not route:
            return None
        # Bare `notify` on the Lodge phone connector always lands in the sender's own
        # 1:1 chat via its wolt route, never in a group seat.
        if getattr(spec, "bundled", False) and spec.manifest.can("sender_session") and routing.get("wolt"):
            return (str(routing["wolt"]), None)
        return (codec.format(route), None)

    return _Outbound(
        route_key="route",
        destination=destination,
        # Its declared default route (SLACK_NOTIFY_CHANNEL) is the lodge's own, as it was.
        owner_chats=lambda: {dotenv_env(spec.default_route_env)} if spec.default_route_env else set(),
        explicit=explicit,
        from_session=from_session,
        history_subdir=spec.name,
        bound_chat=lambda record: (codec.format(codec.from_record(record))
                                   if codec.from_record(record) else None),
        sender_wolt_route=bool(getattr(spec, "bundled", False)) and spec.manifest.can("sender_session"),
    )


SOCKET_MAX_ATTACHMENT_BYTES = 50 * 1024 * 1024


def _socket_sender(spec) -> Plugin:
    """Send through a folder connector's socket: text, or one file or voice note."""
    import connector_broker

    async def send(message: OutboundMessage, destination, context: SendContext) -> None:
        broker = connector_broker.current()
        if broker is None:
            raise RuntimeError(f"{spec.name} is not connected to the lodge")
        text = message.text
        if message.session_link:
            text += f"\n\n---{DEN_REPLY_FOOTER}\n{message.session_link}"
        if len(message.attachments) > 1:
            raise RuntimeError(f"{spec.name} sender carries one file per message")
        extra, method = {}, "message"
        if message.attachments:
            attachment = message.attachments[0]
            method = "voice" if attachment.kind == "voice" else "document"
            extra = dict(path=str(attachment.path), filename=attachment.filename,
                         content_type=attachment.content_type)
        if manifest.can("sender_session") and message.sender_session:
            extra["sender_session"] = message.sender_session
        try:
            await broker.send(spec.name, destination, method, text, **extra)
        except connector_broker.SendFailed as exc:
            error = NotDelivered if exc.status == "refused" else RuntimeError
            raise error(f"{spec.name} {exc.status}: {exc}") from None
        except connector_broker.ConnectorUnavailable as exc:
            raise RuntimeError(str(exc)) from None

    manifest = spec.manifest
    return Plugin(
        spec.name, send, secrets=(),
        max_attachment_bytes=SOCKET_MAX_ATTACHMENT_BYTES if manifest.can("files") else 0,
        speech_format="opus" if manifest.can("voice_out") else "",
    )


def _outbound(adapter: str) -> _Outbound | None:
    if adapter in OUTBOUND:
        return OUTBOUND[adapter]
    spec = _declared(adapter)
    return _declared_outbound(spec) if spec else None


def _sender(adapter: str) -> Plugin:
    if adapter in SENDERS:
        return SENDERS[adapter]
    spec = _declared(adapter)
    if spec is None:
        raise KeyError(adapter)
    return _socket_sender(spec)


def _resolve_attachments(attachments) -> tuple[Attachment, ...]:
    """Turn the request's outbox ids into attachments, measured and named by core."""
    if (
        not isinstance(attachments, (list, tuple))
        or len(attachments) > MAX_ATTACHMENTS
        or not all(
            isinstance(entry, dict) and isinstance(entry.get("id"), str)
            for entry in attachments
        )
    ):
        raise AttachmentError(
            "attachment_invalid",
            "attachments must be a list with at most one {id, name} entry",
        )
    resolved = []
    for entry in attachments:
        try:
            path, size = outbox.resolve(OUTBOX_DIR, entry["id"])
        except outbox.OutboxError as exc:
            raise AttachmentError(exc.reason, str(exc)) from None
        filename = outbox.display_name(entry.get("name"))
        kind = entry.get("kind", "file")
        if kind not in ("file", "voice"):
            raise AttachmentError("attachment_invalid", 'attachment kind must be "file" or "voice"')
        if kind == "voice":
            # Read from the name alone: a voice note is one of a short list of types.
            content_type = voice_notes.voice_content_type(filename)
            if content_type is None:
                raise AttachmentError(
                    "voice_format_unsupported",
                    f"{filename} cannot be a voice note; "
                    f"send audio ending in {voice_notes.VOICE_SUFFIXES_TEXT}",
                )
        else:
            content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        resolved.append(Attachment(path, filename, size, content_type, kind))
    return tuple(resolved)


@dataclass(frozen=True)
class _Speech:
    """Words to say, and the outbox entry set aside for the audio."""

    text: str
    entry_id: str


def _speech_request(speak, attachments) -> _Speech | None:
    """The request's `speak` as words to say; AttachmentError says why not."""
    if speak is None:
        return None
    text = speak.get("text") if isinstance(speak, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise AttachmentError("speak_invalid", "speak must be {text} with the words to say")
    if attachments:
        raise AttachmentError("speak_invalid", "a spoken message cannot also carry a file")
    if len(text) > voice_notes.SPEECH_MAX_CHARS:
        raise AttachmentError(
            "speak_too_long",
            f"speech reads at most {voice_notes.SPEECH_MAX_CHARS} characters; "
            f"this text has {len(text)}",
        )
    return _Speech(text, token_hex(16))


def _wolt_speech(wolt: str) -> dict:
    """The sending wolt's own `speech` in its wolt.json; {} when it has none to read.

    `wolt` is the session record's, never the request's. A wolt.json that is
    missing or broken is not a speech problem: the lodge's settings stand.
    """
    if not wolt or wolt in (".", "..") or Path(wolt).name != wolt:
        return {}
    try:
        config = json.loads((WOLTS_DIR / wolt / "wolt" / "wolt.json").read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(config, dict):
        return {}
    import speech_settings

    try:
        return speech_settings.parse_wolt_speech(config.get("speech"))
    except speech_settings.SettingsInvalid as exc:
        raise SpeechError(
            "speech_not_configured",
            f"the speech settings in wolt.json are unusable ({exc}); send the message as text",
        ) from None


async def _spoken(speech: _Speech, sender: Plugin, adapter: str, wolt: str = "") -> Attachment:
    """Have the speech service say the words, into the outbox entry set aside for them.

    `wolt`, the sending session's, may pick its own voice and a hint on how to speak.
    """
    if not sender.speech_format or not sender.max_attachment_bytes:
        # Asked before the words are spoken: the audio travels as an attachment.
        raise AttachmentError("speech_unsupported", f"{adapter} cannot carry a spoken message")
    import speech_settings

    try:
        # Read on every spoken message. The older .env names still pick the
        # model and voice when the settings leave them out.
        settings = speech_settings.load_settings(
            speech_settings.config_path(WOLTS_DIR),
            model=dotenv_env("OPENAI_TTS_MODEL") or DEFAULT_SPEECH_MODEL,
            voice=dotenv_env("OPENAI_TTS_VOICE") or DEFAULT_SPEECH_VOICE,
        )
    except speech_settings.SettingsInvalid as exc:
        raise SpeechError(
            "speech_not_configured",
            f"the speech settings in woltspace.json are unusable ({exc}); send the message as text",
        ) from None
    # A wolt's own voice goes to any server (OpenAI presets fall back on Gemini);
    # its hint is an OpenAI field.
    wolt_speech = _wolt_speech(wolt)
    if settings.api != "speech" or settings.base_url != speech_settings.DEFAULT_BASE_URL:
        wolt_speech.pop("instructions", None)
    api_key = ""
    if settings.key_env:
        api_key = dotenv_env(settings.key_env)
        if not api_key:
            import transcription_settings as stt

            api_key = stt.read_env_key(WOLTS_DIR, settings.key_env)
    if settings.key_env and not api_key:
        raise SpeechError(
            "speech_not_configured",
            f"speaking needs {settings.key_env} in the lodge's .env; send the message as text",
        )
    try:
        OUTBOX_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError as exc:
        # Before the words are spoken: there would be nowhere to keep the audio.
        raise write_failure(exc) from None
    try:
        OUTBOX_DIR.chmod(0o700)  # as outbox.stage: mkdir leaves an existing dir alone
    except OSError:
        pass  # not ours to change; the audio is 0600 either way
    path = OUTBOX_DIR / speech.entry_id
    voice = speech_settings.resolve_voice(settings, wolt_speech.get("voice"))
    size = await synthesize(
        speech.text, sender.speech_format, path, api_key=api_key,
        model=settings.model, voice=voice,
        max_bytes=sender.max_attachment_bytes,
        url=settings.endpoint, key_env=settings.key_env, local=settings.local,
        instructions=wolt_speech.get("instructions"), api=settings.api,
    )
    filename, content_type = SPEECH_FILES[sender.speech_format]
    return Attachment(path, filename, size, content_type, "voice")


def _own_chats(adapter: str, session: str, session_record: dict | None) -> set[str]:
    """The chats that are this lodge's own: the ones it is set up with, and the session's.

    A session's chats are the one it started from, and any chat the owner now
    talks to it from (a reply routed into a lodge or wolf session, say), and on
    the phone the route naming its own wolt.
    """
    outbound = _outbound(adapter)
    chats = set(outbound.owner_chats())
    if session and session_record:
        chats |= chat_state.chats_of(WOLTS_DIR, adapter, session)
    if session_record and session_record.get("adapter") == adapter:
        if outbound.bound_chat is not None:
            # A declared connector's own route, read by its codec: exact, all fields.
            chats.add(outbound.bound_chat(session_record) or "")
        else:
            chats.add(str(session_record.get("chat_id") or ""))
    if outbound.sender_wolt_route and session and session_record and session_record.get("name") == session:
        # phone:<wolt> from that wolt's own session; another wolt's name stays a stranger's.
        chats.add(str(session_record.get("wolt") or ""))
    chats.discard("")
    return chats


def _own_chat(adapter: str, chat_id: str, session: str, session_record: dict | None) -> bool:
    """Whether a file may go to `chat_id`: one of the lodge's own chats (_own_chats), or, on the
    phone, a chat route that names the sender's own wolt (c_<thread>_<wolt>: its chat with the
    owner, or its seat in a group of the owner's). The connector still checks that the route is
    a chat of that wolt and that the wolt is still in the group; another wolt's route stays a
    stranger's here."""
    if chat_id in _own_chats(adapter, session, session_record):
        return True
    wolt = str((session_record or {}).get("wolt") or "")
    return bool(
        _outbound(adapter).sender_wolt_route and session and wolt
        and (session_record or {}).get("name") == session
        and re.fullmatch(r"c_[a-f0-9]{32}_" + re.escape(wolt), chat_id)
    )


async def _send(
    adapter: str, session: str, message: str, chat_id: str,
    thread_ts: str | None = None, routing: dict | None = None,
    attachments: tuple[Attachment, ...] = (), speech: _Speech | None = None,
    session_record: dict | None = None, sender_session: str | None = None,
) -> dict:
    """Resolve core context, dispatch a built-in, and persist its declared updates.

    `routing` is the session's record only when the route is the session's own
    thread, and carries its progress state. `session_record` is that record
    whatever the route, and is read only to tell whose chat this is.

    `session` is who the message is linked to, and an explicit route to a chat
    that is not the session's own leaves it blank so no footer points there.
    `sender_session` is who is sending, always: the own-chats check asks about
    the sender, or a chat the owner routed to it reads as a stranger's.
    """
    sender = _sender(adapter)
    secrets = {key: dotenv_env(key) for key in sender.secrets}
    destination, chat_id, session_link = _outbound(adapter).destination(
        session, chat_id, thread_ts, routing, secrets,
    )

    if (attachments or speech is not None) and not _own_chat(
        adapter, str(chat_id), sender_session if sender_session is not None else session, session_record,
    ):
        # Text may go to any chat a caller names. A file can be anything on this
        # machine, so it goes only where the lodge already talks to its human.
        raise AttachmentError(
            "attachment_destination",
            f"a file goes only to this lodge's own chats, and {adapter} {chat_id} is not "
            "one of them; send it to your own chat, or send text only",
        )

    speech_failure = None
    if speech is not None:
        # Only now that there is somewhere to send it: every spoken message is
        # an OpenAI request billed to the lodge's key, and its words leave the lodge.
        try:
            attachments = (await _spoken(
                speech, sender, adapter, (session_record or {}).get("wolt") or "",
            ),)
        except SpeechError as exc:
            if exc.reason != "speech_failed":
                raise
            # The service failed even after a retry. The words still reach the
            # human, as text, rather than nothing at all.
            speech_failure = str(exc)
            print(
                f"[notify] {time.strftime('%Y-%m-%dT%H:%M:%S%z')} speech failed, "
                f"sending text instead: session={session or '-'} {adapter}={chat_id}: {exc}"
            )
            message = f"{message.rstrip()}\n\n(voice note failed; sent as text)"

    for attachment in attachments:
        if sender.max_attachment_bytes == 0:
            raise AttachmentError("attachments_unsupported", f"{adapter} cannot carry files")
        if attachment.size > sender.max_attachment_bytes:
            raise AttachmentError(
                "attachment_too_large",
                f"{attachment.filename} is {attachment.size} bytes; "
                f"{adapter} accepts at most {sender.max_attachment_bytes}",
            )

    context = SendContext(
        secrets,
        {key: routing[key] for key in sender.route_state if routing and key in routing},
    )
    attempt = None
    if await asyncio.to_thread(conversation_log.enabled, WOLTS_DIR):
        # The text as it goes out, recorded before anything is sent: no record, no send
        # (conversation_log.Unavailable). The session is the caller's, whatever the route.
        attempt = await asyncio.to_thread(
            conversation_log.record_attempt, WOLTS_DIR, (session_record or {}).get("name") or session,
            adapter, message, time.time(),
        )
    try:
        await sender.send(
            OutboundMessage(message, session_link or None, attachments, (session_record or {}).get("name")), destination, context,
        )
        if attempt is not None:
            # The provider took it (not proof a human read it). Failing to say so leaves the
            # row unknown and never undoes the send. An error or a cancel during the send leaves
            # it unknown; a cancel here may still end accepted, as the worker thread finishes.
            try:
                await asyncio.to_thread(conversation_log.set_outcome, WOLTS_DIR, attempt, "accepted")
            except Exception as exc:
                logger.warning("Could not record a notify outcome (%s)", type(exc).__name__)
    finally:
        updates = {}
        for key, value in context.updates.items():
            if key in sender.route_state:
                updates[key] = value
            else:
                logger.warning("Ignored undeclared notification state key: %s", key)
        if updates and session and routing:
            SessionRegistry(WOLTS_DIR).update(session, wolt=routing.get("wolt", ""), **updates)
    append_chat_history(adapter, chat_id, message + "".join(
        f"\n[{'voice note' if a.kind == 'voice' else 'file'} sent: "
        f"{a.filename}, {a.content_type}, {a.size} bytes]"
        for a in attachments
    ))
    result = {"adapter": adapter, _outbound(adapter).route_key: chat_id}
    if attachments:
        # Metadata only: this dict is logged and returned to the caller. A voice
        # note is marked, so `notify` can tell it from audio that went as a document.
        result["attachments"] = [
            {"name": a.filename, "content_type": a.content_type, "size": a.size}
            | ({"kind": "voice"} if a.kind == "voice" else {})
            for a in attachments
        ]
    if speech_failure:
        result["speech_failed"] = speech_failure
    return result


async def _send_telegram(session: str, message: str, chat_id: str) -> dict:
    """Compatibility wrapper; routing and local state remain in core."""
    return await _send("telegram", session, message, chat_id)


async def send_notification(
    session: str, message: str, explicit: dict | None = None, attachments=(), speak=None,
) -> dict:
    """Send a notification. Explicit routing takes priority over session lookup.

    explicit dict can contain:
      {"adapter": "slack", "route": "D0000000001"}
      {"adapter": "telegram", "chat_id": "98765"}

    attachments is what the request carried: [{"id": <outbox entry>, "name": ...}],
    with "kind": "voice" on audio that is to arrive as a voice note.
    Every entry it names is removed from the outbox, whatever happens to the send.

    speak is the request's own value, expected {"text": <the words to say>}. The
    lodge has them spoken and sends the audio as a voice note with `message` as
    its text; that audio is removed from the outbox too.
    """
    try:
        outbox.sweep(OUTBOX_DIR)
    except Exception as exc:
        logger.warning("Could not sweep the outbox: %s", exc)
    speech = None
    try:
        speech = _speech_request(speak, attachments)
        return await _route(
            session, message, explicit, _resolve_attachments(attachments), speech,
        )
    finally:
        if isinstance(attachments, (list, tuple)):
            for entry in attachments:
                if isinstance(entry, dict):
                    outbox.discard(OUTBOX_DIR, entry.get("id"))
        if speech is not None:
            outbox.discard(OUTBOX_DIR, speech.entry_id)


LODGE_CHAT = "phone"  # the Lodge page's connector
# Sessions with no chat app of their own. One started from Telegram or Slack is not
# moved to the Lodge when its record has lost the chat: its owner writes there.
_CHATLESS = ("", "lodge", LODGE_CHAT)


def _prefers_telegram() -> bool:
    """woltspace.json `notify.default` is "telegram": the owner's way to keep Telegram the default."""
    try:
        return json.loads((WOLTS_DIR / "woltspace.json").read_text())["notify"]["default"] == "telegram"
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return False


def _lodge_in_use() -> bool:
    """Whether the owner has ever written in the Lodge. Its connector runs on every lodge, so
    being up does not mean that anyone reads it. False when that cannot be read."""
    try:
        return chat_state.used(WOLTS_DIR, LODGE_CHAT)
    except Exception as exc:
        logger.warning("Could not read whether the Lodge is in use (%s)", type(exc).__name__)
        return False


def _lodge_chat(session: str, routing: dict | None, telegram: bool) -> str:
    """The route (its own wolt's name) to the session's own chat in the Lodge, or "" when its words
    go to Telegram: the Lodge is not running, the session is not a chatless one with a wolt, or
    Telegram is set up and the owner has not used the Lodge, or prefers Telegram."""
    record = routing or {}
    wolt = str(record.get("wolt") or "")
    if not session or not wolt or record.get("name") != session or (record.get("adapter") or "") not in _CHATLESS:
        return ""
    outbound = _outbound(LODGE_CHAT)
    if outbound is None or not outbound.sender_wolt_route or not _connector_up(LODGE_CHAT):
        return ""
    return wolt if not telegram or (not _prefers_telegram() and _lodge_in_use()) else ""


async def _route(
    session: str, message: str, explicit: dict | None, attachments: tuple[Attachment, ...],
    speech: _Speech | None = None,
) -> dict:
    """Pick the destination: explicit route, then the session's, then its own chat in the Lodge, then Telegram."""
    routing = read_session_registry(session) if session else None

    # 1. Explicit routing — caller knows exactly where to send.
    if explicit and explicit.get("adapter"):
        adapter = explicit["adapter"]
        outbound = _outbound(adapter)
        plan = outbound.explicit(session, explicit, routing) if outbound else None
        if plan is not None:
            return await _send(
                adapter, plan["session"], message, plan["chat_id"], plan["thread_ts"],
                plan["routing"], attachments=attachments, speech=speech, session_record=routing,
                sender_session=session,
            )

    # 2. Session registry lookup — find routing from session metadata
    if session and routing:
        adapter = routing.get("adapter")
        outbound = _outbound(adapter)
        target = outbound.from_session(routing) if outbound else None
        if target is not None:
            chat_id, thread_ts = target
            return await _send(
                adapter, session, message, chat_id, thread_ts, routing,
                attachments=attachments, speech=speech, session_record=routing,
            )

    # A connector's default chat: today Telegram's first allowed user
    fallback = next(((adapter, chat_id) for adapter, outbound in OUTBOUND.items()
                     if outbound.default_chat and (chat_id := outbound.default_chat())), None)

    # 3. A session with no chat yet (started by a wolt, a schedule, the command line): its own chat in
    # the Lodge, which the Lodge opens on the session's first message.
    wolt = await asyncio.to_thread(_lodge_chat, session, routing, fallback is not None)
    if wolt:
        try:
            return await _send(
                LODGE_CHAT, session, message, wolt, attachments=attachments,
                speech=speech, session_record=routing,
            )
        except NotDelivered as exc:
            if fallback is None:
                raise
            logger.warning("The Lodge did not take a message, sending it to %s: %s", fallback[0], exc)
            if speech is not None:  # spoken again for the other chat, into the same outbox entry
                outbox.discard(OUTBOX_DIR, speech.entry_id)

    # 4. That default chat
    if fallback:
        adapter, chat_id = fallback
        return await _send(
            adapter, session, message, chat_id, attachments=attachments,
            speech=speech, session_record=routing,
        )

    raise NoNotificationTarget(NO_TARGET)
