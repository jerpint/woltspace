"""The lodge's side of a chat connector: one ChatLodge per connector (RFC #617).

A connector process sends typed events over its socket (connector_broker);
this module decides what they mean. It checks the sender against the lodge's
own owner list, runs commands and selections (lodge_commands), routes
messages and attachments (lodge_messages), asks the dog, and keeps each
chat's state and history. Nothing here is specific to one provider: Telegram
is just the first connector that uses it.

Services are this module's names, looked up at call time, so tests replace
them here (list_wolts, message_session, start_claude_session, ...).
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import random
import re
import secrets
import shutil
import sqlite3
import threading
import time
from contextlib import closing
from functools import partial
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from bot.core import (
    _bot_log, _sanitize_history, build_ack_text, dog_available, get_response,
    get_tunnel_url, is_real_transcript, kill_session, list_sessions, list_wolts,
    message_session, start_claude_session, transcribe_audio,
)
import chat_state
import held_messages
import inbox
import lodge_db
import lodge_commands as commands
import lodge_messages as messages
import outbox
from connector_contract import Ack, Reply
from creature_types import emoji_from
from env_compat import get_env
from harnesses import normalize_harness_name, platform_skill_invoke
from sessions import session_name as fresh_session_name
from notify_prompt import notify_reply_instruction
from paths import space_dir, space_outbox_dir
from sessions import resolve_active_session, wolt_harness
from skills_sync import wolt_skills_delivery
from wolts import get_active_creature, wolt_display_name, wolt_exists

logger = logging.getLogger(__name__)

MAX_HISTORY = 20
CREATURE_EMOJIS = {"raccoon": "🦝", "beaver": "🦫", "otter": "🦦", "dog": "🐶", "wolf": "🐺"}

DOG_ACK_MESSAGES = [
    "🐶 *tail wags vigorously*",
    "🐶 *perks ears*",
    "🐶 woof woof",
    "🐶 ...",
    "🐶 *sniffs curiously*",
    "🐶 *head tilt*",
    "🐶 *tippy taps*",
    "🐶 *play bows*",
    "🐶 *ears forward*",
    "🐶 *full body wiggle*",
]

# Footer format from notify:
#   ---
#   ↩️ reply to this message to talk to this session directly
#   {tunnel_url}/tui?session={session_name}
REPLY_FOOTER_MARKER = "↩️ reply to this message to talk to this session directly"

EXPIRED_TEXT = "🪵 your held message waited over 10 minutes for a wolt and was not delivered."

# What each kind of attachment is called in the message a session reads.
_MEDIA_LABEL = {"image": "image received", "video": "video received", "file": "file received"}


def notify_admitted(wolts_dir, status) -> None:
    """The wake for a wolt with new mail (inbox_wake, the runtime's): quick, never raises."""
    import inbox_wake
    inbox_wake.notify_admitted(wolts_dir, status)


def wolts_dir() -> Path:
    return Path(get_env("WOLTSPACE_WOLTS_DIR", "/workspace/wolts"))


# --- reply footers (the lodge writes them, so the lodge reads them) -------------

def parse_session_from_reply(reply_text: str) -> str | None:
    """The session named in a notification's footer, or None."""
    if not reply_text or REPLY_FOOTER_MARKER not in reply_text:
        return None
    lines = reply_text.split("\n")
    for i, line in enumerate(lines):
        if REPLY_FOOTER_MARKER in line and i + 1 < len(lines):
            url_line = lines[i + 1].strip()
            try:
                qs = parse_qs(urlparse(url_line).query)
                if "session" in qs:
                    return qs["session"][0]
            except Exception:
                pass
            if url_line.startswith("session="):
                return url_line.split("=", 1)[1]
    return None


def quote_reply(body: str, file_name: str | None, message: str, voice: bool = False) -> str:
    """Prefix a routed reply with what it replies to, without the reply footer."""
    footer = "---\n" + REPLY_FOOTER_MARKER
    quoted = body
    if quoted.startswith(footer):
        # A file or a voice note sent after its text carries the footer alone as its caption.
        quoted = ""
    else:
        footer_idx = quoted.find("\n" + footer)
        if footer_idx >= 0:
            quoted = quoted[:footer_idx]
    what = f"file {file_name}" if file_name else "voice note" if voice else ""
    if not quoted.strip():
        return f"[replying to {what}]\n{message}" if what else message
    if what:
        return f"[replying to {what}: {quoted[:200]}]\n{message}"
    return f"[replying to: {quoted[:200]}]\n{message}"


def photo_content(image_bytes: bytes, mime_type: str = "image/jpeg", caption: str = "") -> list:
    b64 = base64.b64encode(image_bytes).decode()
    content = [{"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{b64}"}}]
    content.append({"type": "text", "text": caption if caption else "What's in this image?"})
    return content


def format_tool_log(tc: dict) -> str:
    name = tc["tool"]
    creature = tc.get("creature") or tc.get("args", {}).get("creature", "")
    emoji = emoji_from(CREATURE_EMOJIS, creature, "")
    wolt = tc.get("args", {}).get("wolt", "")
    recipient = f"{emoji} {wolt}".strip()
    line = f"🪵 {recipient} — {name}" if recipient else f"🪵 {name}"
    url = tc.get("url", "")
    if url:
        line += f"\n{url}"
    return line



# The dog's tools change process-wide state (switch_wolt rewrites the active
# wolt's directories and environment), so two dogs must never run at once,
# even for different connectors. The call runs off the dispatch loop, one at
# a time.
_DOG_LOCK = threading.Lock()


def _dog_response(*args, **kwargs):
    with _DOG_LOCK:
        return get_response(*args, **kwargs)

# What the owner is told when the session a chat message is for can take no mail
# (inbox.Store._destination names the codes). Nothing is queued: they choose where it goes.
_AGAIN = ". Send /new to start a fresh session, or reply to a message from the session you want, then send it again."
_SESSION_GONE = {"session_unknown": "is gone" + _AGAIN, "session_not_wolts": "is gone" + _AGAIN,
                 "session_stopped": "was stopped" + _AGAIN, "session_unresumable": "can't be resumed" + _AGAIN,
                 "session_ended": "has ended" + _AGAIN,
                 "session_stopping": "is being stopped. Send it again in a moment."}


class ChatLodge:
    """Everything the lodge does for one connector's chats."""

    def __init__(self, spec, owners, *, help_tips: tuple[str, ...] = ()):
        self.spec = spec
        self.name = spec.name
        # Names compare without case: a connector may write "Ana" where the config says "ana".
        self.owners = frozenset(str(o).strip().casefold() for o in owners)
        self.help_tips = tuple(help_tips)
        self.wolts_dir = wolts_dir()
        self.data_dir = space_dir(self.wolts_dir) / self.name
        self.history_dir = self.data_dir / "history"
        # Where the connector saves what it downloads; nothing else it hands in is read.
        self.uploads_dir = self.data_dir / "uploads"

    # --- the event entry point ----------------------------------------------------

    async def handle(self, event: dict, out) -> None:
        """One event from the connector. Runs on the broker's dispatch thread."""
        if str(event.get("sender")).strip().casefold() not in self.owners:
            # The connector filters first; this catches its mistakes, not its lies.
            _bot_log(f"{self.name}_not_owner", {"kind": event.get("kind")})
            # Say so in the chat: a silent drop leaves the sender waiting on an answer that never comes.
            # Generic on purpose: a connector that forgot to filter must not tell a stranger about the config.
            await out.say(Reply("🪵 not sent: this lodge does not know you as an owner."))
            return
        route = dict(event["route"])
        body = event["body"]
        kind = event["kind"]
        sender = str(event["sender"])
        if kind == "command":
            args = list(body.get("args") or [])
            # /wolt <name> releases a held message, which then makes the switch; else as ever.
            if body["name"] == "wolt" and args and self._wolt_exists(args[0]) and \
                    await self._release_held(route, out, sender, args[0], None):
                return
            spawned: list[tuple[str, str]] = []
            reply = await commands.run_command(
                self.ports(route, spawned=spawned), self.chat(route), body["name"], args, tips=self.help_tips,
            )
            try:
                await out.say(reply)
            finally:
                # /new <wolt|engine> starts its session first; release held mail to the exact
                # (wolt, session) that spawn returned — never rereading shared chat_state after
                # outbound I/O, and preserving bare `/new` leaving held mail untouched.
                if body["name"] == "new" and args and spawned:
                    target_wolt, target_session = spawned[-1]
                    await self._release_held(route, out, sender, target_wolt, None, session=target_session)
        elif kind == "selection":
            spawned = []
            outcome = await commands.run_selection(
                self.ports(route, spawned=spawned), self.chat(route), body["action"],
            )
            choice, _, rest = body["action"].partition(":")
            try:
                await out.ack(outcome.ack or Ack())
                if outcome.edit is not None:
                    await out.edit(outcome.edit)
            finally:
                if choice == "neweng" and spawned:
                    target_wolt, target_session = spawned[-1]
                    await self._release_held(route, out, sender, target_wolt, None, session=target_session)
            wolt, _, generation = rest.partition(":")
            # Any pick of a wolt releases a held message: its own picker's (generation), or a plain one.
            if choice in ("hold", "wolt") and self._wolt_exists(wolt):
                await self._release_held(route, out, sender, wolt, generation if choice == "hold" else None)
        elif kind == "message" and body.get("fresh_wolt"):
            wolt = body["fresh_wolt"]
            if not self._wolt_exists(wolt):
                await out.say(Reply("🪵 not sent: that wolt is no longer available."))
                return
            if inbox.enabled(self.wolts_dir):
                await self._admit(route, out, event["id"], wolt, body["text"], fresh=True, guarded=bool(body.get("guard_session")))
            else:
                await messages.route_message(self._message_ports(route, out), self.chat(route), body["text"], target=wolt)
        elif kind == "message" and body.get("from_wolt"):
            await self.on_wolt_message(route, body, out, event.get("id"))
        elif kind == "message":
            await self.on_message(route, body, out, event.get("id"), sender)
        elif kind == "attachment":
            await self.on_attachment(route, body, out, event.get("id"), sender)

    async def on_wolt_message(self, route: dict, body: dict, out, event_id: str | None = None) -> None:
        """Another wolt's words in the owner's chat (a group the connector runs).

        They reach the chat's own wolt as that wolt's words, never as the
        owner's: the turn says who wrote them. They choose nothing: a chat with
        no wolt gets nothing, and they are never held, a command or the dog's.
        """
        chat = self.chat(route)
        author = str(body["from_wolt"])
        text = body.get("text") or ""
        if not self._wolt_exists(author) or not self._load_chat_state(chat).get("active_wolt"):
            _bot_log(f"{self.name}_wolt_message_dropped", {"chat_id": chat, "from_wolt": author})
            return
        _bot_log("message_received", {"chat_id": chat, "text": text[:100], "from_wolt": author})
        await messages.route_message(
            self._message_ports(route, out, event_id=event_id, author=author), chat, text)

    async def on_message(self, route: dict, body: dict, out, event_id: str | None = None,
                         sender: str | None = None) -> None:
        chat = self.chat(route)
        text = body.get("text") or ""
        _bot_log("message_received", {"chat_id": chat, "text": text[:100],
                                      "has_reply": body.get("reply_to") is not None})
        # In a group, only when addressed (mentioned, replied to) or already talking.
        if body.get("group") and not body.get("addressed"):
            state = self._load_chat_state(chat)
            if not (state.get("active_wolt") and state.get("active_session")):
                return
        # A mention asks the dog when there is one; otherwise it is routed as usual.
        if body.get("mention") and dog_available():
            await self._handle_dog(route, out, text)
            return
        await self._route(route, out, text, body.get("reply_to"), event_id=event_id, sender=sender,
                          guarded=bool(body.get("guard_session")),
                          allow_replace=not bool(body.get("no_replace")))

    async def on_attachment(self, route: dict, body: dict, out, event_id: str | None = None,
                            sender: str | None = None) -> None:
        media, path = body["media"], body["path"]
        if not self._inside_uploads(path):
            logger.error(f"{self.name}: attachment outside its uploads dir refused: {path}")
            await out.say(Reply("That file did not arrive where the lodge expects it, so it was not passed on."))
            return
        caption = body.get("caption") or ""
        if media == "voice":
            try:
                text = await asyncio.to_thread(transcribe_audio, path)
            except Exception as e:
                logger.error(f"Transcription failed: {e}")
                await out.say(Reply("Couldn't transcribe that voice message."))
                return
            logger.info(f"Transcribed: {text[:100]}")
            if is_real_transcript(text):
                # Best effort: a connector that keeps its own record of this chat (the Lodge
                # page) may want the words too, under the bubble the owner already sees. One
                # that does not is untouched; a failure here never holds back the mail below.
                try:
                    await out.transcribed(text)
                except Exception:
                    logger.exception(f"{self.name}: handing the transcript back to the connector failed")
            await self._route(route, out, f"{body.get('context') or ''}[voice message] {text}", body.get("reply_to"),
                              event_id=event_id, sender=sender,
                              allow_replace=not bool(body.get("no_replace")))
            return
        file_msg = (f"[{_MEDIA_LABEL[media]}] {body['name']} ({body['mime']}, {body['size']} bytes)"
                    f" saved at {path}")
        if caption:
            file_msg += f"\nCaption: {caption}"
        dog_content = None
        if media == "image":
            # With no wolt chosen, the dog sees the image itself.
            dog_content = {
                "message": f"[image] {caption}" if caption else "[image]",
                "content": photo_content(self._read_upload(path), body["mime"], caption),
            }
        await self._route(route, out, file_msg, body.get("reply_to"), dog_content, event_id, sender,
                          allow_replace=not bool(body.get("no_replace")))

    # --- chats ----------------------------------------------------------------------

    def chat(self, route: dict) -> str:
        """The chat key a route is stored under: its fields, written as text."""
        return self.spec.codec.format(route)

    def route_of(self, chat) -> dict:
        return self.spec.codec.parse(str(chat))

    def _inside_uploads(self, path: str) -> bool:
        """Only files the connector saved in its uploads dir reach a session.

        The connector is trusted code: this catches its mistakes (a path into
        the chat history beside it, a symlink out), it does not contain it.
        """
        try:
            resolved = Path(path).resolve(strict=True)
            return resolved.is_file() and resolved.is_relative_to(self.uploads_dir.resolve())
        except (OSError, ValueError):
            return False

    def _read_upload(self, path: str) -> bytes:
        return Path(path).read_bytes()

    def _wolt_exists(self, name: str) -> bool:
        return wolt_exists(name, self.wolts_dir)

    def _load_chat_state(self, chat) -> dict:
        """{active_wolt, active_session}; a wolt that is gone reads as no choice."""
        state = chat_state.get(self.wolts_dir, self.name, chat)
        if state.get("active_wolt") and not self._wolt_exists(state["active_wolt"]):
            state.pop("active_wolt")
            state.pop("active_session", None)
        return state

    def _save_chat_state(self, chat, state: dict) -> None:
        chat_state.put(self.wolts_dir, self.name, chat, state)

    def _forget_session(self, name: str) -> None:
        chat_state.forget_session(self.wolts_dir, self.name, name)

    # --- history --------------------------------------------------------------------

    def _history_file(self, chat) -> Path:
        return self.history_dir / f"{chat}.jsonl"

    def _load_history(self, chat) -> list:
        path = self._history_file(chat)
        if not path.exists():
            return []
        found = []
        for line in path.read_text().strip().split("\n")[-MAX_HISTORY * 2:]:
            try:
                found.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return _sanitize_history(found)

    def _append_history(self, chat, role: str, content: str) -> None:
        self._append_message(chat, {"role": role, "content": content})

    def _append_message(self, chat, msg: dict) -> None:
        self.history_dir.mkdir(parents=True, exist_ok=True)
        with open(self._history_file(chat), "a") as f:
            f.write(json.dumps({**msg, "ts": datetime.now(timezone.utc).isoformat()}) + "\n")

    # --- wolts and sessions ---------------------------------------------------------

    def _dog_name(self) -> str:
        return get_active_creature("dog") or get_env("WOLTSPACE_WOLT_NAME", "wolt")

    def _shown(self, wolt: str) -> str:
        return wolt_display_name(wolt, self.wolts_dir) if wolt else wolt

    def _creature_emoji(self, wolt: str) -> str:
        """The wolt's creature emoji from its wolt.json; 🦝 when it has none."""
        emoji = CREATURE_EMOJIS.get("raccoon", "🐾")
        wolt_json = self.wolts_dir / wolt / "wolt" / "wolt.json"
        if wolt_json.exists():
            try:
                emoji = emoji_from(CREATURE_EMOJIS, json.loads(wolt_json.read_text()).get("type", ""), "🐾")
            except (json.JSONDecodeError, OSError):
                pass
        return emoji

    def _session_emoji(self, session_name: str) -> str:
        wolt = commands.wolt_of(session_name)
        types_by_wolt = {commands.wolt_name(w): w.get("type", "") for w in list_wolts()}
        return emoji_from(commands.WOLT_TYPE_EMOJI, types_by_wolt.get(wolt, ""), "🦫")

    def _start_chat_prompt(self, wolt: str, *, harness: str = "") -> str:
        """The bare boot prompt: start-chat in this connector's mode."""
        resolved = normalize_harness_name(harness) if harness else wolt_harness(wolt)
        invoke = platform_skill_invoke(
            resolved, "start-chat",
            delivery=wolt_skills_delivery(self.wolts_dir / wolt))
        return f"{invoke} {self.name} {wolt}"

    def _routing(self, chat) -> dict:
        return {"adapter": self.name, **self.route_of(chat)}

    def _spawn_session(self, wolt: str, chat, prompt: str = "", *,
                       harness: str = "", model: str = "") -> dict:
        resolved = normalize_harness_name(harness) if harness else ""
        kwargs = dict(
            prompt=prompt or self._start_chat_prompt(wolt, harness=resolved),
            wolt=wolt,
            routing=self._routing(chat),
        )
        if resolved:
            kwargs["harness"] = resolved
        if model:
            kwargs["model"] = model
        return start_claude_session(**kwargs)

    def _session_message(self, text: str, chat, author: str | None = None) -> str:
        """A chat message as its session reads it, pasted or in the opening prompt.

        `author` is the wolt that wrote it, when it was not the owner.
        """
        fields = ", ".join(f"{k}={v}" for k, v in self.route_of(chat).items())
        who = f"wolt {author} (another wolt in this chat, not your human)" if author else "human"
        return f"[{self.name} message from {who}, {fields}]: {text}"

    @staticmethod
    def _as_said(text: str, author: str | None) -> str:
        """The chat's own record of a message: a wolt's words are marked as that wolt's."""
        return f"[from wolt {author}] {text}" if author else text

    def _reply_instruction(self, chat) -> str:
        return notify_reply_instruction(*self.spec.reply_args(self.route_of(chat)))

    def _spawn_session_with_message(self, wolt: str, chat, text: str, author: str | None = None) -> dict:
        """A session for an incoming message, the message in its opening prompt (#555)."""
        session = self._spawn_session(
            wolt, chat, f"{self._start_chat_prompt(wolt)}\n\n{self._session_message(text, chat, author)}")
        _bot_log(f"{self.name}_spawn_with_message", {
            "session": session["name"], "wolt": wolt, "text": text[:200]})
        self._append_history(chat, "user", self._as_said(text, author))
        self._append_message(chat, {"role": "assistant",
                                    "content": f"[delivered to session {session['name']}]"})
        return session

    # --- the lodge's services, over its API -----------------------------------------

    def _api(self) -> str:
        return get_env("WOLTSPACE_API", "http://localhost:7777")

    async def _fetch_apps(self) -> list[dict]:
        import httpx
        async with httpx.AsyncClient() as client:
            resp = await client.get(f"{self._api()}/apps", timeout=5)
            resp.raise_for_status()
            return resp.json()

    async def _app_action(self, name: str, action: str) -> bool:
        import httpx
        async with httpx.AsyncClient() as client:
            try:
                resp = await client.post(f"{self._api()}/apps/{name}/{action}", timeout=15)
                return resp.status_code < 400
            except Exception:
                return False

    async def _release_hold(self, name: str) -> bool:
        """The session rests at the next sweep only if nobody is using it."""
        import httpx
        async with httpx.AsyncClient() as client:
            try:
                resp = await client.delete(f"{self._api()}/sessions/{name}/hold", timeout=15)
                return resp.status_code < 400
            except Exception:
                return False

    async def _idle_setting(self, body: dict | None = None) -> tuple[int, dict]:
        import httpx
        url = f"{self._api()}/settings/session-expiry"
        async with httpx.AsyncClient() as client:
            resp = await (client.get(url, timeout=10) if body is None
                          else client.post(url, json=body, timeout=10))
        try:
            data = resp.json()
        except Exception:
            data = {}
        return resp.status_code, data if isinstance(data, dict) else {}

    def ports(self, route: dict, *, spawned: list[tuple[str, str]] | None = None) -> commands.Ports:
        """The lodge as the commands see it. Each name resolves at call time."""
        def _spawn(wolt, chat, harness="", model=""):
            session = (
                self._spawn_session(wolt, chat, harness=harness, model=model)
                if (harness or model) else self._spawn_session(wolt, chat)
            )
            if spawned is not None and isinstance(session, dict) and session.get("name"):
                spawned.append((wolt, session["name"]))
            return session

        return commands.Ports(
            list_wolts=lambda: list_wolts(),
            list_sessions=lambda: list_sessions(),
            tunnel_url=lambda: get_tunnel_url(),
            wolt_exists=lambda name: (self.wolts_dir / name / "wolt").is_dir(),
            shown=lambda name: self._shown(name),
            session_emoji=lambda name: self._session_emoji(name),
            load_chat=lambda chat: self._load_chat_state(chat),
            save_chat=lambda chat, state: self._save_chat_state(chat, state),
            forget_session=lambda name: self._forget_session(name),
            kill_session=lambda name: kill_session(name),
            spawn_session=_spawn,
            dog_available=lambda: dog_available(),
            dog_name=lambda: self._dog_name(),
            fetch_apps=lambda: self._fetch_apps(),
            app_action=lambda name, action: self._app_action(name, action),
            release_hold=lambda name: self._release_hold(name),
            idle_setting=lambda body=None: self._idle_setting(body),
            log_error=lambda message: logger.error(message),
        )

    # --- routing ----------------------------------------------------------------------

    def _message_ports(self, route: dict, out, wrapped: bool = True, event_id: str | None = None,
                       sender: str | None = None, author: str | None = None, guarded: bool = False,
                       allow_replace: bool = True) -> messages.MessagePorts:
        chat = self.chat(route)
        # With the inbox on, an owner's event is queued for its wolt instead of pasted.
        queue = event_id is not None and inbox.enabled(self.wolts_dir)
        return messages.MessagePorts(
            lodge=self.ports(route),
            say=lambda reply: out.say(reply),
            message_session=lambda name, text: message_session(name, text),
            frame=lambda text: f"{self._session_message(text, chat, author)}\n{self._reply_instruction(chat)}",
            resolve_live=lambda wolt: resolve_active_session(wolt),
            spawn_with_message=lambda wolt, text: self._spawn_session_with_message(wolt, chat, text, author),
            wolt_exists=lambda wolt: self._wolt_exists(wolt),
            creature_emoji=lambda wolt: self._creature_emoji(wolt),
            dog_available=lambda: not author and dog_available(),
            ask_dog=lambda text, content: self._ask_dog(route, out, text, content),
            remember_user=lambda text: self._append_history(chat, "user", self._as_said(text, author)),
            remember_delivery=lambda name: self._append_message(chat, {
                "role": "assistant", "content": f"[delivered to session {name}]"}),
            deliver=(lambda name, wolt, text: self._route_to_session(route, out, name, wolt, text, author))
            if wrapped else None,
            admit=(lambda wolt, text, session: self._admit(route, out, event_id, wolt, text, session, author,
                                                           guarded=guarded, allow_replace=allow_replace))
            if queue else None,
            hold=(lambda text: self._hold(route, out, sender, event_id, text))
            if event_id and sender and not author else None,
            waiting=None if author else (lambda: self._waiting(route, out)),
            allow_replace=allow_replace,
            log=lambda event, data: _bot_log(f"{self.name}_{event}", data),
            log_error=lambda message: logger.error(message),
        )

    async def _route_to_session(self, route: dict, out, session_name: str, wolt: str, text: str,
                                author: str | None = None):
        return await messages.deliver(self._message_ports(route, out, wrapped=False, author=author),
                                      session_name, wolt, text)

    def _reply_target(self, reply_to: dict | None, text: str) -> tuple[str | None, str | None]:
        """The session whose notification this replies to, and the message as it should read it.

        Only the bot's own messages count: in a group anyone can paste a footer.
        """
        if not reply_to or not reply_to.get("from_bot"):
            return None, None
        body = reply_to.get("text") or ""
        session = parse_session_from_reply(body)
        if not session:
            return None, None
        file_name = reply_to.get("file_name")
        # Cleaned as an outgoing name is: anyone can send a file under any name.
        file_name = outbox.display_name(file_name) if file_name else None
        return session, quote_reply(body, file_name, text, bool(reply_to.get("voice")))

    async def _admit(self, route: dict, out, event_id: str, wolt: str, text: str,
                     session: str | None = None, author: str | None = None, fresh: bool = False,
                     guarded: bool = False, allow_replace: bool = True) -> None:
        """Queue an owner message in the wolt's inbox at human priority.

        `author`: another wolt wrote it in the owner's chat. It is queued as
        that wolt's, and not at human priority.

        Only handle reaches this, after its owner check: agent mail never says
        human. The key is the connector's event id, and the reply instruction's
        delimiter comes from it, so a resent event builds the same body and
        gets the message already queued. Anything else under the key is a
        conflict. Custody starts when admit commits; a failure is told to the
        owner, never pasted instead. Otherwise the owner hears once, when the
        wake has decided (inbox_notice.outcome). `session`, the conversation the
        chat is on or the one replied to, is the mail's destination: only it may
        fetch. When it can no longer take mail, another session of the wolt
        must never read a message meant for this conversation, so nothing is
        queued for the wolt at large. The owner's own message brings its
        conversation back instead, decided inside the admission (Store.admit's
        revive) and carried out by the wake: a session they stopped is resumed,
        one that ended or cannot be resumed is replaced by a fresh one that
        only this mail starts. The owner is told which, once it is queued. A
        wolt's message in the owner's chat revives nothing: it is refused with
        the reason, as is anything while the session is still being stopped.
        """
        chat = self.chat(route)
        # Keep the fresh marker and a stable event digest within the inbox's key limit.
        key = "fresh-chat:" + hashlib.sha256(event_id.encode()).hexdigest()[:28] if fresh else f"{self.name}:{event_id}"
        store = inbox.Store(self.wolts_dir, inbox.LIMITS)
        try:
            requested = fresh_session_name(wolt) if fresh else session
            body, where = self._inbox_body(chat, key, wolt, text, requested, author)
            if guarded:
                where["chat"]["guard_session"] = True
            status = await asyncio.to_thread(partial(
                store.admit, f"connector:{self.name}", key, wolt, body, human=not author, route=where,
                revive=None if fresh or author or not where.get("session") else fresh_session_name(wolt),
                start_fresh=fresh, allow_replace=allow_replace))
        except inbox.InboxError as e:
            code = getattr(e, "code", "invalid")
            _bot_log(f"{self.name}_inbox_refused", {"wolt": wolt, "key": key, "code": code})
            if code in _SESSION_GONE:
                if not allow_replace and code != "session_stopping":
                    await out.say(Reply(
                        f"🪵 not sent: that session of {self._shown(wolt)} can't take messages any more. "
                        "Start a new chat to continue."))
                else:
                    await out.say(Reply(f"🪵 not sent: that session of {self._shown(wolt)} {_SESSION_GONE[code]}"))
            else:
                await out.say(Reply(f"🪵 not queued for {self._shown(wolt)}: {code}"))
            return
        if status.revive and not fresh:  # said once it is queued; the wake's own line names the session when it is up
            _bot_log(f"{self.name}_inbox_revived", {"wolt": wolt, "key": key, "how": status.revive,
                                                     "session": status.session})
            await out.say(Reply(
                f"🪵 {status.session} was not running. Resuming it for your message." if status.revive == "resume"
                else f"🪵 that session of {self._shown(wolt)} can't take messages any more. "
                     "Starting a fresh one for your message."))
        if fresh:
            try:
                await out.say(Reply(f"🪵 opener queued for {status.session}"))
            finally:
                # Mail is already in custody; even a disconnected connector must not suppress its wake.
                await self._admitted(chat, wolt, text, status, author)
            return
        await self._admitted(chat, wolt, text, status, author)

    def _inbox_body(self, chat, key: str, wolt: str, text: str, session: str | None,
                    author: str | None = None) -> tuple[str, dict]:
        """The queued body for an owner's message, and its route: the session it is for (its
        destination, judged by the store) and this chat. The reply delimiter comes from the key."""
        delimiter = "WOLTSPACE_NOTIFY_" + hashlib.sha256(key.encode()).hexdigest()[:16].upper()
        if delimiter in text.splitlines():
            raise inbox.Invalid("delimiter")
        reply = notify_reply_instruction(*self.spec.reply_args(self.route_of(chat)), delimiter=delimiter)
        # The conversation this chat is on as the message goes in: the wake's outcome moves the
        # chat only while it still is, never over a switch the owner made since.
        state = self._load_chat_state(chat)
        was = (state.get("active_session") or "") if state.get("active_wolt") == wolt else ""
        return f"{self._session_message(text, chat, author)}\n{reply}", {
            "session": session or None,
            "chat": {"adapter": self.name, "chat": chat, "was": was}}

    async def _admitted(self, chat, wolt: str, text: str, status, author: str | None = None) -> None:
        """After an owner's message commits to the inbox: history, the chat's wolt, the wake."""
        _bot_log(f"{self.name}_inbox_admitted", {"wolt": wolt, "seq": status.seq, "key": status.key})
        self._append_history(chat, "user", self._as_said(text, author))
        # The next plain message goes to the wolt last written to; its session is kept
        # while it is that wolt's, as the conversation the owner is in.
        state = self._load_chat_state(chat)
        if state.get("active_wolt") != wolt:
            state.pop("active_session", None)
        state["active_wolt"] = wolt
        self._save_chat_state(chat, state)
        try:
            await asyncio.to_thread(notify_admitted, self.wolts_dir, status)
        except Exception as e:
            # The mail is in custody either way; a lost wake leaves it pending.
            logger.error(f"{self.name}: wake for {wolt} failed: {type(e).__name__}")

    async def _route(self, route: dict, out, text: str, reply_to: dict | None = None,
                     dog_content=None, event_id: str | None = None, sender: str | None = None,
                     guarded: bool = False, allow_replace: bool = True) -> None:
        reply_session, reply_text = self._reply_target(reply_to, text)
        await messages.route_message(
            self._message_ports(route, out, event_id=event_id, sender=sender, guarded=guarded,
                                allow_replace=allow_replace),
            self.chat(route), text,
            reply_session=reply_session, reply_text=reply_text, dog_content=dog_content,
        )

    # --- a message held while the owner picks a wolt (held_messages) --------------------

    async def _hold(self, route: dict, out, sender: str, event_id: str, text: str) -> str | None:
        """Hold the message; its picker's generation, or None when another is held."""
        def write():
            with lodge_db.write(self.wolts_dir) as conn:
                return held_messages.hold(conn, self.name, self.chat(route), sender, event_id,
                                          self._portable(text), time.time())
        status = await asyncio.to_thread(write)
        if status == "waiting":
            return None
        if status == held_messages.EXPIRED:
            await out.say(Reply(EXPIRED_TEXT))
        return held_messages.generation(event_id)

    async def _waiting(self, route: dict, out) -> bool:
        """Whether a held message waits here; one that expired unseen is told now, once."""
        chat, now = self.chat(route), time.time()

        def check():  # a read, and a write only for an expired one: no lodge.db yet holds nothing
            if not lodge_db.path(self.wolts_dir).exists():
                return None
            with closing(lodge_db.connect(self.wolts_dir, readonly=True)) as conn:
                state = held_messages.waiting(conn, self.name, chat, now)
            if state == held_messages.EXPIRED:
                with lodge_db.write(self.wolts_dir) as conn:
                    state = state if held_messages.expire(conn, self.name, chat, now) else None
            return state
        state = await asyncio.to_thread(check)
        if state == held_messages.EXPIRED:
            await out.say(Reply(EXPIRED_TEXT))
        return state == "waiting"

    def _portable(self, text: str) -> str:
        """A held text naming the uploads dir as "%U" ("%" itself as "%25"), so a restored copy
        delivers its own file and the owner's own words come back unchanged (_local)."""
        return "%U".join(part.replace("%", "%25") for part in text.split(str(self.uploads_dir)))

    def _local(self, text: str) -> str:
        return re.sub("%(25|U)", lambda m: "%" if m[1] == "25" else str(self.uploads_dir), text)

    async def _release_held(self, route: dict, out, sender: str, wolt: str, generation: str | None,
                            session: str | None = None) -> bool:
        """The one way a held message leaves, after a click on its picker or /wolt <name>: to
        `wolt`, whatever the chat chooses meanwhile, never to the dog. Inbox on: taking it and
        queueing it commit together, and a refusal leaves it held. Inbox off: taken, then one
        attempt (lost if the lodge stops in between). True when there was a held message to
        take: the delivery switched the chat, or a refusal kept it as it was. `session` (from
        /new): the session it goes to, the one just started. A click whose message is gone still
        switches the chat to the wolt picked."""
        chat, now = self.chat(route), time.time()
        if inbox.enabled(self.wolts_dir):
            store, status = inbox.Store(self.wolts_dir, inbox.LIMITS), None

            def handoff():  # SQL only: no subprocess or network while the lodge's one write lock is held
                with lodge_db.write(self.wolts_dir, durable=True, busy_ms=inbox.LIMITS.busy_ms) as conn:
                    held = held_messages.claim(conn, self.name, chat, sender, generation, now)
                    if not isinstance(held, held_messages.Held):
                        return held, None
                    key = f"{self.name}:{held.event_id}"
                    body, where = self._inbox_body(chat, key, wolt, self._local(held.text), session)
                    return held, store.admit_within(conn, f"connector:{self.name}", key, wolt, body,
                                                    human=True, route=where)
            try:
                held, status = await asyncio.to_thread(handoff)
            except (inbox.InboxError, sqlite3.Error, OSError) as e:
                code = getattr(e, "code", "unavailable")
                _bot_log(f"{self.name}_held_refused", {"wolt": wolt, "code": code})
                await out.say(Reply(f"🪵 not queued for {self._shown(wolt)}: {code}. your message is still held."))
                return True
            if status is not None:
                await self._admitted(chat, wolt, self._local(held.text), status)
                return True
        else:
            def take():
                with lodge_db.write(self.wolts_dir) as conn:
                    return held_messages.claim(conn, self.name, chat, sender, generation, now)
            held = await asyncio.to_thread(take)
            if isinstance(held, held_messages.Held):
                ports, text = self._message_ports(route, out), self._local(held.text)
                if not (await messages.deliver(ports, session, wolt, text) if session
                        else await messages.route_message(ports, chat, text, target=wolt)):
                    await out.say(Reply("🪵 your held message was not delivered: send it again."))
                return True
        if held == held_messages.EXPIRED:
            await out.say(Reply(EXPIRED_TEXT + " send it again."))
        if generation is not None:  # its picker, tapped after its message went: still a choice of wolt
            commands.set_active_wolt(self.ports(route), chat, wolt)
            gone = "" if held == held_messages.EXPIRED else " your held message had already gone."
            await out.say(Reply(f"🪵 now talking to {self._shown(wolt)}.{gone}"))
        return False

    # --- the dog ------------------------------------------------------------------------

    def format_response(self, result: dict) -> str:
        if result["type"] == "session":
            if result.get("text"):
                text = result["text"]
            else:
                s = result["session"]
                text = build_ack_text(s.get("url"), s.get("name"), self.name, creature=s.get("creature"))
        elif result["type"] == "image":
            text = result.get("text", "") or result.get("caption", "") or result.get("filename", "image")
        else:
            text = result["text"]
        return f"🐶 {self._dog_name()}: {text}"

    async def _send_result(self, out, result: dict) -> None:
        """Tool call logs first, then the dog's answer."""
        for tc in result.get("tool_calls_log", []):
            try:
                await out.say(Reply(format_tool_log(tc)))
            except Exception:
                pass
        if result["type"] == "image":
            caption = result.get("text") or result.get("caption") or ""
            # A connector sends files from the outbox only: the image is staged there first.
            try:
                staged = await asyncio.to_thread(self._stage_image, Path(result["path"]))
            except (outbox.OutboxError, OSError) as e:
                logger.error(f"{self.name}: image not staged: {e}")
                await out.say(Reply(caption or "the image could not be sent"))
                return
            await out.say(Reply(caption), photo=str(staged))
        else:
            await out.say(Reply(self.format_response(result)))

    def _stage_image(self, source: Path) -> Path:
        """A copy of the image in a folder of its own in the outbox, under its own name (what a
        connector shows). The outbox is swept first, and image folders past its age limit go too."""
        box = space_outbox_dir(self.wolts_dir)
        outbox.sweep(box)
        cutoff = time.time() - outbox.MAX_ENTRY_AGE_SECONDS
        for old in box.glob("image-*"):
            if old.is_dir() and old.stat().st_mtime < cutoff:
                shutil.rmtree(old, ignore_errors=True)
        outbox.check_source(source)
        folder = box / f"image-{secrets.token_hex(8)}"
        folder.mkdir(mode=0o700, parents=True)
        staged = folder / outbox.display_name(source.name)
        shutil.copyfile(source, staged)
        return staged

    async def _dog_ack(self, out) -> None:
        try:
            await out.say(Reply(random.choice(DOG_ACK_MESSAGES)))
        except Exception:
            pass

    async def _ask_dog(self, route: dict, out, text: str, content=None) -> None:
        if content is not None:
            await self._photo_dog(route, out, content)
        else:
            await self._handle_dog(route, out, text)

    async def _photo_dog(self, route: dict, out, content: dict) -> None:
        """The dog looks at an image sent while no wolt is chosen."""
        chat = self.chat(route)
        await self._dog_ack(out)
        history = self._load_history(chat)
        try:
            result = await asyncio.to_thread(
                _dog_response, content["message"], conversation_history=list(history),
                routing=self._routing(chat), user_content=content["content"])
        except Exception as e:
            await out.say(Reply(f"photo error: {e}"))
            return
        self._append_history(chat, "user", content["message"])
        for msg in result["history_messages"]:
            self._append_message(chat, msg)
        await self._send_result(out, result)

    async def _handle_dog(self, route: dict, out, user_message: str) -> None:
        """The dog answers, for routing and admin."""
        chat = self.chat(route)
        if not dog_available():
            await messages.route_message(self._message_ports(route, out), chat, user_message)
            return
        await self._dog_ack(out)
        history = self._load_history(chat)
        try:
            result = await asyncio.to_thread(
                _dog_response, user_message, conversation_history=list(history),
                routing=self._routing(chat))
        except Exception as e:
            logger.error(f"Error getting response: {e}")
            await out.say(Reply("Something broke on my end. Try again in a sec."))
            return
        self._append_history(chat, "user", user_message)
        for msg in result["history_messages"]:
            self._append_message(chat, msg)
        await self._send_result(out, result)

        # If the dog spawned a session, this chat now talks to it.
        if result.get("type") == "session":
            session = result.get("session", {})
            session_name = session.get("name")
            wolt_name = session.get("wolt") or ""
            if session_name and wolt_name:
                state = self._load_chat_state(chat)
                state["active_wolt"] = wolt_name
                state["active_session"] = session_name
                self._save_chat_state(chat, state)
                emoji = emoji_from(CREATURE_EMOJIS, session.get("creature", ""), "🐾")
                handoff = f"{emoji} {wolt_name} is now active in this chat — messages go directly to this session"
                if session.get("url"):
                    handoff += f"\n{session['url']}"
                await out.say(Reply(handoff))
