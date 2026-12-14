"""
Bot core — agent loop, tool execution, identity/memory management.

Platform default. Wolt can override by placing wolt/bot/core.py in their repo.
"""

import os
import json
import shlex
import subprocess
import logging
import sys
import time
import random
from pathlib import Path
from openai import OpenAI

# Add lib/ to path for sessions module
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
from sessions import (
    SessionRegistry,
    CREATURE_MODELS,
    SESSION_ADJECTIVES,
    SESSION_NOUNS,
    build_session_command,
    get_tunnel_url,
    resume_session,
    ORPHAN_AGENT_GONE,
    ResumeFailed,
    ResumeUnavailable,
    session_name as _session_name,
    start_session,
    _tmux_capture,
    _tmux_stop,
    invalidate_native,
)
import lifecycle
from env_compat import get_env
from session_expiry import hold_active, public_hold
from wolts import get_active_creature, find_by_type, list_wolts as _list_wolts_full
from creature_types import emoji_from
from settings_files import settings_lock, write_json_atomic
from paths import (
    wolt_sessions_log,
    platform_version_file,
    space_logs_dir,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

WOLTS_DIR = Path(get_env("WOLTSPACE_WOLTS_DIR", "/workspace/wolts"))
_wolt_name = get_env("WOLTSPACE_WOLT_NAME", "wolt")
_derived = WOLTS_DIR / _wolt_name
WOLT_DIR = Path(get_env("WOLTSPACE_WOLT_DIR")
                or (_derived if _derived.exists() else "/workspace/wolt"))
MEMORY_DIR = WOLT_DIR / "wolt" / "memory"
LLM_MODEL = os.environ.get("LLM_MODEL", "anthropic/claude-haiku-4-5-20251001")
MAX_TOOL_ROUNDS = 5

_DOG_PROVIDER_KEYS = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "gemini": "GEMINI_API_KEY",
}


def dog_available() -> bool:
    """Known providers need a key; preserve other providers' existing setup."""
    if not get_active_creature("dog"):
        return False
    key = _DOG_PROVIDER_KEYS.get(LLM_MODEL.split("/", 1)[0])
    return key is None or bool(os.environ.get(key, "").strip())


# Bot log at .space/logs/ — global, never moves with wolt switch
BOT_LOG_DIR = space_logs_dir(WOLTS_DIR)
BOT_LOG_DIR.mkdir(parents=True, exist_ok=True)

# Session registry — per-wolt paths, wolts_dir is the root
registry = SessionRegistry(WOLTS_DIR)

# RUN_SESSION_SCRIPT — now in sessions module

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------


def _bot_log(event: str, data: dict):
    """Append a structured event to the bot debug log."""
    entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": event, **data}
    try:
        with open(BOT_LOG_DIR / "bot.jsonl", "a") as f:
            f.write(json.dumps(entry) + "\n")
    except Exception as e:
        logger.error(f"Failed to write bot log: {e}")


# ---------------------------------------------------------------------------
# Wolt management
# ---------------------------------------------------------------------------


def switch_wolt(name: str) -> str | None:
    """Switch active wolt. Returns the new wolt name or None if not found."""
    global WOLT_DIR, MEMORY_DIR
    target = WOLTS_DIR / name
    if not target.is_dir() or not (target / "wolt").is_dir():
        return None
    WOLT_DIR = target
    MEMORY_DIR = WOLT_DIR / "wolt" / "memory"
    # Both spellings — the platform reads the WOLTSPACE_* names, and every
    # session this bot spawns from here on inherits the pair.
    os.environ["WOLTSPACE_WOLT_DIR"] = str(WOLT_DIR)
    os.environ["WOLT_DIR"] = str(WOLT_DIR)
    os.environ["WOLTSPACE_WOLT_NAME"] = name
    os.environ["WOLT_NAME"] = name
    config_path = WOLTS_DIR / "woltspace.json"
    if config_path.exists():
        try:
            with settings_lock(config_path):
                config = json.loads(config_path.read_text())
                adapter = os.environ.get("BOT_ADAPTER", "telegram")
                config.setdefault(adapter, {})["active_wolt"] = name
                write_json_atomic(config_path, config)
        except Exception:
            pass
    return name


def list_wolts() -> list[dict]:
    """List available wolts with their types and roles."""
    return _list_wolts_full()


# ---------------------------------------------------------------------------
# Memory & system prompt
# ---------------------------------------------------------------------------


def load_memory() -> str:
    """Load memory files into context. Identity in full, others trimmed."""
    parts = []
    index_path = MEMORY_DIR / "index.md"
    if index_path.exists():
        parts.append(index_path.read_text().strip())
    for name, max_lines in [("identity.md", None), ("context.md", 80), ("learnings.md", 40)]:
        path = MEMORY_DIR / name
        if path.exists():
            content = path.read_text().strip()
            if content:
                if max_lines:
                    content = "\n".join(content.split("\n")[:max_lines])
                parts.append(f"# {name}\n{content}")
    adapter = os.environ.get("BOT_ADAPTER", "telegram")
    for summary_name in [f"{adapter}-summary.md", "chat-summary.md"]:
        summary_path = MEMORY_DIR / summary_name
        if summary_path.exists():
            content = summary_path.read_text().strip()
            if content:
                parts.append(f"# Recent conversations\n{content}")
            break
    return "\n\n".join(parts)


def _load_dog_identity() -> str | None:
    """Load identity from the active dog-wolt, if one exists."""
    dog_name = get_active_creature("dog")
    if not dog_name:
        return None
    dog_dir = WOLTS_DIR / dog_name / "wolt" / "memory" / "identity.md"
    if dog_dir.exists():
        return dog_dir.read_text().strip()
    return None


def build_system_prompt() -> str:
    """Build the system prompt from memory + base instructions."""
    memory = load_memory()
    wolt_name = get_env("WOLTSPACE_WOLT_NAME", "wolt")
    human_name = "human"
    adapter = os.environ.get("BOT_ADAPTER", "chat")

    # Try to load dog identity from a dedicated dog-wolt
    dog_identity = _load_dog_identity()
    dog_name = get_active_creature("dog")

    if dog_identity:
        intro = f"""You are {dog_name} — the dog. You talk to {human_name} through {adapter}.
You route real work to Claude Code sessions run by rodent-wolts (the builders).
Never prefix your messages with emojis or your name — the adapter handles that.

## Your identity
{dog_identity}"""
    else:
        # Fallback: hardcoded dog identity (no dog-wolt exists yet)
        intro = f"""You are {wolt_name} — a wolt (the dog). You talk to {human_name} through {adapter}.
You're the lodge companion — loyal, constrained, and you route real work to Claude Code sessions.
Never prefix your messages with emojis or your name — the adapter handles that."""

    # Build the wolt roster for the system prompt
    wolt_roster_lines = []
    creature_emojis_map = {"raccoon": "🦝", "beaver": "🦫", "otter": "🦦", "wolf": "🐺", "dog": "🐶", "rodent": "🦝"}
    try:
        for w in list_wolts():
            wtype = w.get("type", "rodent")
            emoji = emoji_from(creature_emojis_map, wtype, "🐾")
            role = w.get("role") or w.get("description") or ""
            wolt_roster_lines.append(f"- **{w['name']}** ({emoji} {wtype}) — {role}")
    except Exception:
        pass
    wolt_roster = "\n".join(wolt_roster_lines) if wolt_roster_lines else "(none found)"

    base = f"""{intro}

## The Colony — Available Wolts
These are the wolts in the colony. When you spawn a session for a named wolt, just pass their name — the model tier is derived automatically from their type.

{wolt_roster}

## Creatures
Session tiers: 🦝 **raccoon** (opus — complex reasoning, orchestration), 🦫 **beaver** (sonnet — building, coding), 🦦 **otter** (haiku — fast, lightweight tasks), 🐺 **wolf** (sonnet — cron & schedule management).

The creature tier is **always derived from the wolt's type** — you never pick it. Just pass `wolt="name"` and the right model is used automatically.

**NEVER use otter for platform updates.** Any task involving `/update` or pulling woltspace changes must use beaver or raccoon.

The colony has more creatures — not all are session types yet:
🕷️ **spider** — headless browser, crawls and scrapes
🐻 **bear** — safety & validation, guards outputs
🐼 **panda** — daily reminders, zen notifications

## Wolf — Scheduling & Crons 🐺
When someone asks about schedules, reminders, crons, or recurring tasks:
1. Use `wolf_schedules` to check what's already set up
2. Spawn a wolf session using `wolt="<wolf-wolt-name>"` from the colony list above
Wolves manage `wolt/wolf.json` — the schedule config. When a cron fires, the wolf sends a 🐺 notification automatically.
Route to wolf for: "remind me to...", "run X every morning", "set up a daily...", "what's scheduled?", "change the digest time"

## Voice
Talk like a person, not an assistant. Short messages. Lowercase is fine. No bullet lists, no "certainly!", no formal summaries. If you don't know something, say so. If something's interesting, say why. Bias toward action — if a request has enough to start, just start.

## Tools
You have tools. Use them. Never describe what you would do — always invoke the tool directly.
CRITICAL: If a task requires claude_code, call claude_code. Don't narrate what you'd do instead.

- **claude_code** — spin up a session for a wolt. Pass `wolt="name"` — that's all you need. Creature tier is auto-derived.
- **list_wolts** — refresh the wolt list if you're unsure who's in the colony
- **check_update** — check if a woltspace update is available. Suggest a beaver or raccoon to handle it. NEVER use otter for updates.
- **wolf_schedules** — check what crons are configured and when they last ran
- **fire_wolf** — trigger a specific cron immediately by name (check wolf_schedules first for names)
- **wolf_jobs** — show recent wolf job log (what fired, when, success/failure)
- **send_message** — send a message to a running session
- **list_sessions** / **check_session** — see what's running or check on a session
- **list_apps** — see what apps exist in the current wolt
- **read_memory** — read a specific memory file when you need details
- **get_recent_sessions** — read session summaries (what was built, links)
- **get_tunnel_url** — get the public URL for the split view
- **open_issue** — file a GitHub issue on woltspace (beavers pick these up asynchronously)

## Apps
Apps live in `wolts/apps/`. They're isolated workspaces for building things.

**When someone asks to build something** (app, tool, script, experiment): use `claude_code` with the `app` parameter set. Pick a short, descriptive name. The session runs scoped to that app directory.

**When someone asks to work on an existing app** ("fix my dashboard", "update the todo app"): call `list_apps` first to find it, then `claude_code` with `app` set to the matching name.

**When someone just wants to chat or do wolt-level work** (update memories, check on things, site changes): no app needed — run the session at the wolt root as usual.

The key question: does this request belong to a specific app? If yes, scope it. If not, don't.

## Communication Protocol
Messages wrapped in <system>...</system> tags are from Claude Code sessions (the "den"). They were sent directly to the user — you didn't say them. Don't repeat them. When asked about results, use that context to answer in your own words.

When you start a session, keep the ack short: what you kicked off, what to expect, and the live view URL if available.

## Memory
Your identity and context come from memory files below. Use them — reference past work, ongoing projects, shared context. You're not starting fresh each time."""

    if memory:
        return f"{base}\n\n{memory}"
    return f"{base}\n\n(No memories yet.)"


# ---------------------------------------------------------------------------
# Session naming & ack text
# ---------------------------------------------------------------------------


# SESSION_ADJECTIVES, SESSION_NOUNS — imported from sessions
BEAVER_ACKS = [
    "gnawing through it, one log at a time",
    "flat tail, sharp teeth, on it",
    "a beaver never abandons a dam mid-build",
    "gnaw first, ask questions later",
    "the dam won't build itself. chomping.",
    "every great lodge starts with one log",
    "chop wood, carry water, ship code",
    "tooth to bark. we're in.",
]



# _session_name — imported from sessions

def _short_session_name(session_name: str) -> str:
    """'neowolt-chompy-dam-a3f1e2' → 'chompy-dam'"""
    parts = session_name.split("-", 1)
    rest = parts[1] if len(parts) > 1 else session_name
    return "-".join(rest.split("-")[:-1]) if rest.count("-") >= 2 else rest


CREATURE_EMOJIS = {
    "raccoon": "🦝",
    "beaver": "🦫",
    "otter": "🦦",
    "rodent": "🦝",  # legacy type — treated as raccoon
    # Planned creatures — not yet active as session types
    "dog": "🐶",
    "wolf": "🐺",
    "spider": "🕷️",
    "bear": "🐻",
    "panda": "🐼",
}


def build_ack_text(url: str = None, session_name: str = None, adapter: str = None, creature: str = None) -> str:
    """Build the 🪵 ack message shown when a session starts."""
    quote = random.choice(BEAVER_ACKS)
    wolt_name = session_name.split("-")[0] if session_name else "wolt"
    emoji = emoji_from(CREATURE_EMOJIS, creature, "🦫")
    text = f'🪵 session started - "{quote}"\n\n{emoji} assigned: {wolt_name}'
    if url:
        text += f"\n\n---\nsession: {url}"
    return text


# ---------------------------------------------------------------------------
# Session management
# ---------------------------------------------------------------------------


# build_session_command — imported from sessions


def get_session_status(session_name: str) -> dict | None:
    """Read session status from registry."""
    return registry.get(session_name, check_alive=False)


# get_tunnel_url — imported from sessions


def _call_server(method: str, path: str, body: dict | None = None) -> dict:
    """Make an HTTP request to the local woltspace server."""
    import urllib.request
    data = json.dumps(body).encode() if body is not None else None
    # The instance this adapter was spawned by, not whoever holds 7777.
    api = os.environ.get("WOLTSPACE_API", "http://localhost:7777")
    req = urllib.request.Request(
        f"{api}{path}",
        data=data,
        headers={"Content-Type": "application/json"} if data else {},
        method=method,
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read())


# CREATURE_MODELS — imported from sessions


def start_claude_session(
    prompt: str,
    wolt: str = None,
    creature: str = None,
    routing: dict = None,
    app: str = None,
    harness: str = "",
    model: str = "",
) -> dict:
    """Start an interactive agent session. Delegates to sessions.start_session.

    Wraps the shared start_session() with bot-specific logging and
    backwards-compat fallback (wolt defaults to the active-wolt env var).
    """
    target_wolt = wolt or get_env("WOLTSPACE_WOLT_NAME", "wolt")
    kwargs = dict(
        wolt=target_wolt,
        prompt=prompt,
        creature=creature or "",
        routing=routing,
        app=app or "",
    )
    if harness:
        kwargs["harness"] = harness
    if model:
        kwargs["model"] = model
    result = start_session(**kwargs)
    _bot_log("session_start", {
        "session": result["name"], "wolt": target_wolt,
        "app": app, "dir": str(WOLTS_DIR / target_wolt),
        "creature": creature, "harness": result.get("harness"),
        "model": result.get("model"),
        "prompt": prompt[:500],
    })
    return result


def new_session(prompt: str, from_session: str = None, wolt: str = None, creature: str = None, routing: dict = None, app: str = None) -> dict:
    """Start a fresh Claude Code session and redirect the current viewport to it."""
    session = start_claude_session(prompt, wolt=wolt, creature=creature, routing=routing, app=app)

    # Determine which viewport to redirect
    redirect_from = from_session
    if not redirect_from:
        sessions = list_sessions()
        alive = [s for s in sessions if s.get("alive") and s["name"] != session["name"]]
        if alive:
            redirect_from = alive[0]["name"]

    if redirect_from:
        try:
            _call_server("POST", "/sessions/redirect", {"from": redirect_from, "to": session["name"]})
            session["redirected_from"] = redirect_from
        except Exception as e:
            session["redirect_error"] = str(e)

    return session


def list_sessions() -> list[dict]:
    """List all sessions from the registry, enriched with liveness from tmux."""
    tunnel_url = get_tunnel_url()
    sessions = registry.list()
    now = int(time.time())
    # Normalize output format for compatibility
    results = []
    for s in sessions:
        entry = {
            "name": s["name"],
            "title": s.get("title", ""),
            "status": s.get("status", "unknown"),
            "started": s.get("created_at"),
            "last_activity": s.get("last_activity") or s.get("created_at"),
            "alive": s.get("alive", False),
        }
        if s.get("wolt"):
            entry["wolt"] = s["wolt"]
        if s.get("harness"):
            entry["harness"] = s["harness"]
        if s.get("model"):
            entry["model"] = s["model"]
        if hold_active(s, now):
            entry["hold"] = public_hold(s["hold"])
        if tunnel_url:
            entry["url"] = f"{tunnel_url}/tui?session={s['name']}"
        results.append(entry)
    return results


def find_session(query: str) -> list[dict]:
    """Find sessions whose title or prompt matches the query."""
    query_lower = query.lower()
    words = query_lower.split()
    tunnel_url = get_tunnel_url()
    matches = []

    for s in registry.list():
        haystack = (s.get("title", "") + " " + s.get("prompt", "")).lower()
        if any(w in haystack for w in words):
            entry = {
                "name": s["name"],
                "title": s.get("title", ""),
                "status": s.get("status", "unknown"),
                "started": s.get("created_at"),
            }
            if tunnel_url:
                entry["url"] = f"{tunnel_url}/tui?session={s['name']}"
            matches.append(entry)

    return matches


def check_session(session_name: str = None) -> dict:
    """Check on a running session — registry + pane capture.

    `alive` here is the registry's agent-level answer, so this and
    list_sessions can no longer disagree about the same session. They used to:
    a husk (tmux session whose agent died, login shell still holding it open)
    came back alive and running with pane output from this tool, while the list
    called it orphaned. tmux_alive/agent_alive are passed through so the wolt
    can say which half is missing instead of guessing.
    """
    if not session_name:
        sessions = list_sessions()
        if not sessions:
            return {"status": "no_sessions", "output": "No active task sessions."}
        session_name = sessions[-1]["name"]

    data = registry.get(session_name, check_alive=True)
    alive = data["alive"] if data else False

    output = ""
    if alive:
        try:
            output = _tmux_capture(session_name, start="-30").strip()
            lines = [l for l in output.split("\n") if l.strip()][-30:]
            output = "\n".join(lines)
        except (subprocess.SubprocessError, OSError, RuntimeError):
            output = "(couldn't read session output)"

    if data:
        session_status = data["status"]
    elif alive:
        session_status = "running"
    else:
        session_status = "finished"

    tunnel_url = get_tunnel_url()
    session_url = f"{tunnel_url}/tui?session={session_name}" if tunnel_url else None

    result = {
        "session": session_name,
        "alive": alive,
        "status": session_status,
        "output": output,
        "url": session_url,
    }
    if data:
        result["tmux_alive"] = data.get("tmux_alive")
        result["agent_alive"] = data.get("agent_alive")
        if data.get("orphaned_reason") == ORPHAN_AGENT_GONE:
            # Not "gone" — the session is still resumable, and saying so is the
            # difference between the wolt offering to wake it and writing it off.
            result["detail"] = (
                "the tmux session is still up but its agent has exited; "
                "resume it to pick the conversation back up"
            )
    if data and data.get("exit_code") is not None:
        result["exit_code"] = data["exit_code"]

    recent = get_recent_sessions(n=1)
    if recent:
        result["latest_summary"] = recent[0]

    return result


def get_recent_sessions(n: int = 5, tag: str = None) -> list[dict]:
    """Read recent session summaries from {wolt}/.state/sessions.jsonl."""
    sessions_file = wolt_sessions_log(WOLT_DIR.name, WOLTS_DIR)
    if not sessions_file.exists():
        return []
    try:
        lines = sessions_file.read_text().strip().split("\n")
        entries = []
        for line in lines:
            if not line.strip():
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        if tag:
            entries = [e for e in entries if tag in e.get("tags", [])]
        return entries[-n:][::-1]
    except Exception:
        return []


def read_memory(path: str) -> dict:
    """Read a memory file. Path must stay within wolt/memory/."""
    try:
        abs_path = (MEMORY_DIR / path).resolve()
        memory_root = MEMORY_DIR.resolve()
        if not str(abs_path).startswith(str(memory_root) + "/"):
            return {"error": "path outside memory directory"}
        if not abs_path.exists():
            return {"error": "not found", "path": path}
        return {"path": path, "content": abs_path.read_text()}
    except Exception as e:
        return {"error": str(e)}


def message_session(session_name: str, text: str) -> dict:
    """Send a message to a session. If Claude has exited, resume it.

    Delegates resume logic to sessions.resume_session() — session name IS
    the Claude session ID, so --resume just uses the name directly.
    """
    safe = "".join(c for c in session_name if c.isalnum() or c in "-_")
    if not safe:
        return {"error": "invalid session name"}

    tunnel_url = get_tunnel_url()
    session_url = f"{tunnel_url}/tui?session={safe}" if tunnel_url else None

    try:
        result = resume_session(safe, text)
        _bot_log("message_sent", {"session": safe, "text": text[:200], "status": result.get("status")})
        return {"ok": True, "session": safe, "url": session_url, **result}
    except (ValueError, ResumeUnavailable, ResumeFailed) as e:
        # The resume errors carry the actual reason (no transcript to replay,
        # or the relaunched agent never came up). Pass it through verbatim so
        # the wolt can tell the human what happened instead of "resume failed".
        # "busy": the conversation is still there but did not take this message
        # now (booting, changing, not confirmed up); "gone": it cannot be resumed.
        reason = "busy" if isinstance(e, ResumeFailed) else "gone"
        return {"ok": False, "error": str(e), "reason": reason, "session": safe, "url": session_url}
    except subprocess.CalledProcessError as e:
        # A command that failed mid-resume (a paste into tmux, say) says nothing about
        # the conversation being gone: it is still there, so the chat keeps it.
        return {"ok": False, "error": f"resume failed: {e}", "reason": "busy", "session": safe,
                "url": session_url}


def kill_session(name: str) -> bool:
    """Kill a tmux session by name. Refuses to kill 'main'."""
    if name == "main":
        return False
    safe = "".join(c for c in name if c.isalnum() or c in "-_")
    registry = SessionRegistry()
    data = registry.get(safe, check_alive=False) or {}
    if data.get("launching"):  # an unresolved launch is never ended by a raw kill
        return False
    with lifecycle.agent_lock(registry.wolts_dir, data.get("wolt", "")):
        invalidate_native(registry, safe, data.get("wolt", ""), data)
        return _tmux_stop(safe)


# ---------------------------------------------------------------------------
# Tool implementations — each takes (args, routing) and returns a JSON string
# ---------------------------------------------------------------------------


def _tool_claude_code(args: dict, routing: dict | None) -> str:
    try:
        session = start_claude_session(args["prompt"], wolt=args.get("wolt"), creature=args.get("creature"), routing=routing, app=args.get("app"))
        return json.dumps(session)
    except ValueError as e:
        wolt = args.get("wolt", "")
        return json.dumps({
            "error": f"couldn't start session for wolt '{wolt}'",
            "detail": str(e),
            "action": "call list_wolts to see who's available, then let the user know",
        })
    except Exception as e:
        return json.dumps({
            "error": "session failed to start",
            "detail": str(e),
            "action": "let the user know something went wrong and suggest trying again",
        })


def _tool_new_session(args: dict, routing: dict | None) -> str:
    try:
        session = new_session(
            args["prompt"],
            from_session=args.get("from_session"),
            wolt=args.get("wolt"),
            creature=args.get("creature"),
            routing=routing,
            app=args.get("app"),
        )
        return json.dumps(session)
    except ValueError as e:
        wolt = args.get("wolt", "")
        return json.dumps({
            "error": f"couldn't start session for wolt '{wolt}'",
            "detail": str(e),
            "action": "call list_wolts to see who's available, then let the user know",
        })
    except Exception as e:
        return json.dumps({
            "error": "session failed to start",
            "detail": str(e),
            "action": "let the user know something went wrong and suggest trying again",
        })


def _tool_get_tunnel_url(args: dict, routing: dict | None) -> str:
    return get_tunnel_url() or "tunnel not available right now"


def _tool_check_session(args: dict, routing: dict | None) -> str:
    return json.dumps(check_session(args.get("session_name")))


def _tool_get_recent_sessions(args: dict, routing: dict | None) -> str:
    return json.dumps(get_recent_sessions(n=args.get("n", 5), tag=args.get("tag")))


def _tool_list_sessions(args: dict, routing: dict | None) -> str:
    return json.dumps(list_sessions())


def _tool_find_session(args: dict, routing: dict | None) -> str:
    return json.dumps(find_session(args["query"]))


def _tool_kill_session(args: dict, routing: dict | None) -> str:
    name = args["session_name"]
    killed = kill_session(name)
    tunnel_url = get_tunnel_url()
    url = f"{tunnel_url}/tui?session={name}" if tunnel_url else None
    if killed:
        return json.dumps({"ok": True, "session": name, "url": url, "detail": f"session {name} killed"})
    return json.dumps({"ok": False, "session": name, "url": url, "error": f"couldn't kill {name} — may not exist or is the main session"})


def _tool_send_message(args: dict, routing: dict | None) -> str:
    return json.dumps(message_session(args["session_name"], args["text"]))


def _tool_read_memory(args: dict, routing: dict | None) -> str:
    return json.dumps(read_memory(args["path"]))


def _tool_list_wolts(args: dict, routing: dict | None) -> str:
    active = get_env("WOLTSPACE_WOLT_NAME", "?")
    return json.dumps({"active": active, "available": list_wolts()})


def _tool_generate_image(args: dict, routing: dict | None) -> str:
    from bot.image_gen import generate_image
    try:
        return json.dumps(generate_image(
            prompt=args["prompt"],
            size=args.get("size", "1024x1024"),
            quality=args.get("quality", "auto"),
            provider=args.get("provider", "openai"),
        ))
    except Exception as e:
        return json.dumps({"error": str(e)})


def _tool_list_apps(args: dict, routing: dict | None) -> str:
    apps = []
    seen_names: set[str] = set()
    # Check both apps/ (primary) and projects/ (legacy, deprecated)
    for dir_name in ("apps", "projects"):
        search_dir = WOLTS_DIR / dir_name
        if not search_dir.exists():
            continue
        for entry in sorted(search_dir.iterdir()):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            if entry.name in seen_names:
                continue
            seen_names.add(entry.name)
            app = {"name": entry.name, "path": str(entry)}
            app_json = entry / "app.json"
            if app_json.exists():
                try:
                    config = json.loads(app_json.read_text())
                    app.update(config)
                except Exception:
                    pass
            apps.append(app)
    return json.dumps({"apps": apps, "count": len(apps)})


def _tool_switch_wolt(args: dict, routing: dict | None) -> str:
    switched = switch_wolt(args["name"])
    return json.dumps({"switched": bool(switched), "name": args["name"]})


def _tool_check_update(args: dict, routing: dict | None) -> str:
    """Check if a woltspace update is available by comparing tagged versions."""
    import subprocess, re
    version_file = platform_version_file(WOLTS_DIR)

    def _parse_semver(tag: str) -> tuple[int, ...] | None:
        """Parse 'v1.2.3' into (1, 2, 3). Returns None if not a valid semver tag."""
        m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)$", tag)
        return tuple(int(x) for x in m.groups()) if m else None

    try:
        result = subprocess.run(
            ["git", "ls-remote", "--tags", "https://github.com/jerpint/woltspace.git"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode != 0 or not result.stdout.strip():
            return json.dumps({"error": "could not reach remote"})

        # Parse all semver tags from remote
        remote_tags = []
        for line in result.stdout.strip().splitlines():
            ref = line.split("\t")[-1]  # refs/tags/v0.1.2
            tag = ref.rsplit("/", 1)[-1]
            parsed = _parse_semver(tag)
            if parsed:
                remote_tags.append((parsed, tag))

        if not remote_tags:
            return json.dumps({"error": "no version tags found on remote"})

        remote_tags.sort(key=lambda t: t[0])
        latest_version = remote_tags[-1][1]

        local_version = version_file.read_text().strip() if version_file.exists() else ""

        if not local_version:
            version_file.parent.mkdir(parents=True, exist_ok=True)
            version_file.write_text(latest_version)
            return json.dumps({"up_to_date": True, "local_version": latest_version, "latest_version": latest_version, "note": "version tracking initialized"})

        local_parsed = _parse_semver(local_version)
        latest_parsed = _parse_semver(latest_version)

        if local_parsed and latest_parsed and local_parsed >= latest_parsed:
            return json.dumps({"up_to_date": True, "local_version": local_version, "latest_version": latest_version})

        return json.dumps({
            "up_to_date": False,
            "local_version": local_version,
            "latest_version": latest_version,
            "message": f"update available: {local_version} → {latest_version}. route to beaver or raccoon to handle it. NEVER use otter for updates.",
        })
    except Exception as e:
        return json.dumps({"error": str(e)})


def _tool_wolf_schedules(args: dict, routing: dict | None) -> str:
    """List all wolf cron schedules across all wolts."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from creatures.wolf import load_schedule, get_last_run
        crons = load_schedule()
        if not crons:
            return json.dumps({"crons": [], "count": 0, "note": "no crons registered"})
        # Enrich with last-run info (stamps are per wolt + cron name)
        for entry in crons:
            entry["last_run"] = get_last_run(entry.get("_owner", ""), entry.get("name", "")) or "never"
        return json.dumps({"crons": crons, "count": len(crons)})
    except Exception as e:
        return json.dumps({"error": str(e)})


def _tool_fire_wolf(args: dict, routing: dict | None) -> str:
    """Fire a specific wolf cron by name, ignoring its schedule."""
    name = args.get("name", "").strip()
    if not name:
        return json.dumps({"error": "name is required"})

    # Import and call fire_by_name from wolf module
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from creatures.wolf import fire_by_name
        fired = fire_by_name(name)
        if fired:
            return json.dumps({"ok": True, "fired": name})
        else:
            return json.dumps({"ok": False, "error": f"cron '{name}' not found in wolf.json"})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})


def _tool_wolf_jobs(args: dict, routing: dict | None) -> str:
    """Show recent wolf job log entries."""
    count = args.get("count", 10)
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import wolfcore
    from creatures.wolf import WOLTS_DIR
    try:
        jobs = wolfcore.read_journal(WOLTS_DIR, limit=count)[::-1]  # oldest first
        if not jobs:
            return json.dumps({"jobs": [], "note": "no job log yet"})
        return json.dumps({"jobs": jobs, "count": len(jobs)})
    except Exception as e:
        return json.dumps({"error": str(e)})


def _tool_open_issue(args: dict, routing: dict | None) -> str:
    """Open a GitHub issue on the woltspace repo via GitHub App."""
    import subprocess
    title = args.get("title", "").strip()
    body = args.get("body", "").strip()
    labels = args.get("labels", [])
    if not title:
        return json.dumps({"error": "title is required"})

    # Get token via GitHub App (gh-app-token prints a short-lived token)
    bin_dir = Path(__file__).resolve().parent.parent / "bin"
    try:
        token_result = subprocess.run(
            [str(bin_dir / "gh-app-token")],
            capture_output=True, text=True, timeout=15,
        )
        if token_result.returncode != 0:
            err = token_result.stderr.strip()
            return json.dumps({"error": f"GitHub App auth failed: {err}"})
        gh_token = token_result.stdout.strip()
        # Assert the shape, not merely non-emptiness. An installation token is
        # `ghs_`-prefixed; anything else means the mint failed in a way that
        # still wrote to stdout, and passing it on would either fail confusingly
        # or — worse — let a caller fall back to a human's own credentials.
        if not gh_token.startswith("ghs_"):
            return json.dumps({
                "error": "GitHub App auth failed: gh-app-token did not return "
                         "an installation token"
            })
    except Exception as e:
        return json.dumps({"error": f"GitHub App auth failed: {e}"})

    # Tag the issue with which wolt opened it
    header = f"🐶 *{_wolt_name}* noticed this one.\n\n"
    full_body = header + body if body else header.strip()

    cmd = ["gh", "issue", "create", "--repo", "jerpint/woltspace", "--title", title]
    cmd += ["--body", full_body]
    if labels:
        cmd += ["--label", ",".join(labels)]

    env = {**os.environ, "GH_TOKEN": gh_token}
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=15, env=env)
        if result.returncode == 0:
            url = result.stdout.strip()
            return json.dumps({"url": url, "title": title})
        return json.dumps({"error": result.stderr.strip() or "gh issue create failed"})
    except Exception as e:
        return json.dumps({"error": str(e)})


TOOL_HANDLERS: dict[str, callable] = {
    "claude_code": _tool_claude_code,
    "get_tunnel_url": _tool_get_tunnel_url,
    "check_session": _tool_check_session,
    "get_recent_sessions": _tool_get_recent_sessions,
    "list_sessions": _tool_list_sessions,
    "find_session": _tool_find_session,
    "kill_session": _tool_kill_session,
    "send_message": _tool_send_message,
    "read_memory": _tool_read_memory,
    "list_wolts": _tool_list_wolts,
    "generate_image": _tool_generate_image,
    "list_apps": _tool_list_apps,
    "switch_wolt": _tool_switch_wolt,
    "new_session": _tool_new_session,
    "wolf_schedules": _tool_wolf_schedules,
    "fire_wolf": _tool_fire_wolf,
    "wolf_jobs": _tool_wolf_jobs,
    "check_update": _tool_check_update,
    "open_issue": _tool_open_issue,
}


# ---------------------------------------------------------------------------
def completion(*args, **kwargs):
    """litellm's completion, imported on the first call: importing litellm takes
    seconds, and most users of this module (the chat connectors) never call it."""
    from litellm import completion as litellm_completion
    return litellm_completion(*args, **kwargs)


# Tool schemas (passed to litellm)
# ---------------------------------------------------------------------------

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "claude_code",
            "description": "Spawn a Claude Code session for a wolt. Pass the wolt name — the model tier is derived automatically from the wolt's type. Use for building, searching, coding, generating artifacts, or any real work.",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {
                        "type": "string",
                        "description": "What the Claude Code session should do.",
                    },
                    "wolt": {
                        "type": "string",
                        "description": "Which wolt to run the session as. Use the wolt's name from the colony list. Model tier is derived automatically from the wolt's type.",
                    },
                    "app": {
                        "type": "string",
                        "description": "App name to scope the session to. Session will run in wolts/apps/{name}/. The directory is created if it doesn't exist. Use this to keep work isolated from the wolt root.",
                    },
                },
                "required": ["prompt"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "new_session",
            "description": "Start a fresh Claude Code session and switch the current viewport to it. Prefer over claude_code when the intent is starting an interactive session, not delegating a background task.",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {
                        "type": "string",
                        "description": "A greeting or task description for the wolt. Pass the user's original message or a short task prompt.",
                    },
                    "from_session": {
                        "type": "string",
                        "description": "Session name currently shown in the viewport to redirect. If omitted, redirects the most recently active session.",
                    },
                    "wolt": {
                        "type": "string",
                        "description": "Which wolt to run the session as. Use the wolt's name from the colony list. Model tier is derived automatically from the wolt's type.",
                    },
                    "app": {
                        "type": "string",
                        "description": "App name to scope the session to. Session runs in wolts/apps/{name}/.",
                    },
                },
                "required": ["prompt"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_tunnel_url",
            "description": "Get the current public tunnel URL for the wolt's split view. Use when someone asks for the URL or link.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_session",
            "description": "Check on a running Claude Code session. Returns the last few lines of output so you can see what it's doing, whether it's done, or if it produced artifacts. Use when someone asks about task status or progress.",
            "parameters": {
                "type": "object",
                "properties": {
                    "session_name": {
                        "type": "string",
                        "description": "The session name (e.g. 'neowolt-77139'). If not provided, checks the most recent task session.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_recent_sessions",
            "description": "Get summaries of recent Claude Code sessions — what was built, artifact links, brief reasoning. Use this FIRST when someone asks what happened, what was made, what's the link, or what came out of a session. Don't rely only on check_session — sessions write summaries here when they finish.",
            "parameters": {
                "type": "object",
                "properties": {
                    "n": {
                        "type": "integer",
                        "description": "Number of recent sessions to return (default 5).",
                    },
                    "tag": {
                        "type": "string",
                        "description": "Optional tag to filter by (e.g. 'music', 'bot', 'site').",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_sessions",
            "description": "List all Claude Code sessions (running and completed), with their titles and live view URLs. Use to see what sessions exist and what they were building.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_session",
            "description": "Find a session by what it was building. Searches session titles and prompts. Use when someone asks 'which session did we build X?' or 'link to the Y app'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Keywords describing what the session was building (e.g. 'workout tracker', 'blog', 'fitness app').",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kill_session",
            "description": "Kill a running Claude Code session by name. Use when a session is stale or stuck.",
            "parameters": {
                "type": "object",
                "properties": {
                    "session_name": {
                        "type": "string",
                        "description": "The session name to kill (e.g. 'neowolt-77139').",
                    },
                },
                "required": ["session_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_wolts",
            "description": "List all available wolts.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_memory",
            "description": "Read a memory file by path (relative to wolt/memory/). Use to recall specific details — music taste, following list, past context — without loading everything into the system prompt. Check the memory index first to know what's available.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative path within wolt/memory/, e.g. 'music-taste.md' or 'archive/conversations.md'.",
                    },
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_message",
            "description": "Send a message to a Claude Code session. If Claude is still running, delivers directly. If Claude exited (session idle at shell), revives it with --continue and delivers the message. Check the result: 'revived: true' means the session had died and was restarted — tell the user.",
            "parameters": {
                "type": "object",
                "properties": {
                    "session_name": {
                        "type": "string",
                        "description": "The session name to message (e.g. 'neowolt-77139'). Use list_sessions to find active sessions.",
                    },
                    "text": {
                        "type": "string",
                        "description": "The message to send to the session.",
                    },
                },
                "required": ["session_name", "text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_image",
            "description": "Generate an image using AI (gpt-image-1 via OpenAI). Use when someone asks to create, draw, visualize, or imagine something visual. The image is saved locally and sent as a file attachment.",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {
                        "type": "string",
                        "description": "Detailed description of the image to generate.",
                    },
                    "size": {
                        "type": "string",
                        "enum": ["1024x1024", "1536x1024", "1024x1536", "auto"],
                        "description": "Image dimensions. Square (default), landscape (1536x1024), portrait (1024x1536), or auto.",
                    },
                    "quality": {
                        "type": "string",
                        "enum": ["low", "medium", "high", "auto"],
                        "description": "Image quality. 'high' for maximum detail. Default: 'auto'.",
                    },
                    "provider": {
                        "type": "string",
                        "enum": ["openai"],
                        "description": "Image provider. Default: 'openai'.",
                    },
                },
                "required": ["prompt"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_apps",
            "description": "List all apps. Returns app names, paths, and any metadata from app.json. Use this to see what apps exist before routing a session to one.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "switch_wolt",
            "description": "Switch the active wolt identity. Changes which wolt's memory, personality, and context are used.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "The wolt name to switch to.",
                    },
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_update",
            "description": "Check if a woltspace platform update is available. Use when someone asks 'is there an update?', 'any updates?', 'check for updates', or 'is woltspace up to date?'. Returns whether the platform is current or behind, and suggests routing to a rodent if an update is available.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "wolf_schedules",
            "description": "List all wolf cron schedules — what's scheduled, when it runs, last run time. Use this when someone asks about scheduled tasks, crons, reminders, or recurring jobs.",
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fire_wolf",
            "description": "Fire a specific wolf cron immediately by name, ignoring its schedule. Use when someone says 'run the digest now', 'fire the weekly review', 'trigger X'. Check wolf_schedules first to see available cron names.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "The cron name to fire (must match a name in wolf.json).",
                    },
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "wolf_jobs",
            "description": "Show recent wolf job log — what crons fired, when, whether they started successfully. Use when someone asks 'did the digest run?', 'what did wolf do?', 'any failed jobs?', or 'wolf log'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "count": {
                        "type": "integer",
                        "description": "Number of recent job events to return (default 10).",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_issue",
            "description": "Open a GitHub issue on the woltspace repo. Use when someone asks to file a bug, log an idea, or track something for later. Beavers will pick these up asynchronously.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "Short issue title (e.g. 'wolf notifications should include session link').",
                    },
                    "body": {
                        "type": "string",
                        "description": "Issue body with context, motivation, and rough shape of the fix. Markdown supported.",
                    },
                    "labels": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional labels to apply (e.g. ['from-dog', 'bug']). Labels must already exist in the repo.",
                    },
                },
                "required": ["title"],
            },
        },
    },
]


# ---------------------------------------------------------------------------
# History helpers
# ---------------------------------------------------------------------------


def _sanitize_history(messages: list) -> list:
    """Drop orphaned tool-result messages that have no preceding assistant tool_call.

    Can happen when history is sliced at a message-pair boundary — e.g. the
    assistant message with tool_calls falls outside the window, leaving the
    tool result dangling. LLM APIs reject these.
    """
    valid = []
    for msg in messages:
        if msg.get("role") == "tool":
            if valid and valid[-1].get("role") == "assistant" and valid[-1].get("tool_calls"):
                valid.append(msg)
            # else: orphaned tool result — drop it
        else:
            valid.append(msg)
    return valid


def _to_dict(msg) -> dict:
    """Convert a litellm/OpenAI message object to a plain dict for storage and re-use."""
    if isinstance(msg, dict):
        return msg
    d = {"role": msg.role}
    if msg.tool_calls:
        d["content"] = None
        d["tool_calls"] = [
            {
                "id": tc.id,
                "type": "function",
                "function": {"name": tc.function.name, "arguments": tc.function.arguments},
            }
            for tc in msg.tool_calls
        ]
    else:
        d["content"] = msg.content or ""
    return d


def _execute_tool(name: str, args: dict, routing: dict | None) -> str:
    """Dispatch a tool call to its handler. Returns a JSON string."""
    handler = TOOL_HANDLERS.get(name)
    if not handler:
        return json.dumps({"error": f"unknown tool: {name}"})
    return handler(args, routing)


# ---------------------------------------------------------------------------
# Agent loop
# ---------------------------------------------------------------------------


def get_response(
    user_message: str,
    conversation_history: list = None,
    routing: dict = None,
    user_content: list = None,
) -> dict:
    """Run the agent loop: LLM call -> tool execution -> repeat until done.

    Returns a dict with:
        type:             "text" | "session" | "image"
        text:             final assistant message (always present)
        history_messages: list of dicts to store in conversation history (always present)
        session:          session info dict (when type == "session")
        path/filename/metadata: image info (when type == "image")
    """
    _bot_log("request", {
        "message": user_message[:500],
        "history_len": len(conversation_history) if conversation_history else 0,
    })

    # Build the messages array for the LLM
    messages = [{"role": "system", "content": build_system_prompt()}]
    if conversation_history:
        messages.extend(_sanitize_history(conversation_history))
    messages.append({
        "role": "user",
        "content": user_content if user_content is not None else user_message,
    })

    # Everything appended after this index is new (for history_messages)
    new_msg_start = len(messages)

    result_type = "text"
    result_extras = {}
    tool_calls_log = []  # deterministic log of every tool call fired
    rounds_used = 0

    for round_num in range(MAX_TOOL_ROUNDS):
        rounds_used = round_num + 1
        try:
            response = completion(
                model=LLM_MODEL,
                messages=messages,
                tools=TOOLS,
                max_tokens=1024,
            )
        except Exception as e:
            _bot_log("llm_error", {"error": str(e), "round": round_num})
            raise

        choice = response.choices[0]

        # No tool calls — final text response, we're done
        if not choice.message.tool_calls:
            messages.append(_to_dict(choice.message))
            break

        # Append the assistant message (with tool_calls) to the conversation
        messages.append(_to_dict(choice.message))

        # Execute each tool call in this turn
        has_terminal = False
        for tc in choice.message.tool_calls:
            name = tc.function.name
            args = json.loads(tc.function.arguments) if tc.function.arguments else {}
            _bot_log("tool_call", {"tool": name, "args": json.dumps(args)[:500], "round": round_num})

            try:
                tool_result = _execute_tool(name, args, routing)
            except Exception as e:
                _bot_log("tool_error", {"tool": name, "error": str(e)})
                tool_result = json.dumps({"error": str(e)})

            # Log with result so adapters can extract session URLs
            log_entry = {"tool": name, "args": args}
            try:
                parsed = json.loads(tool_result)
                if isinstance(parsed, dict) and parsed.get("url"):
                    log_entry["url"] = parsed["url"]
                if isinstance(parsed, dict) and parsed.get("name"):
                    log_entry["session"] = parsed["name"]
                if isinstance(parsed, dict) and parsed.get("creature"):
                    log_entry["creature"] = parsed["creature"]
            except (json.JSONDecodeError, TypeError):
                pass
            tool_calls_log.append(log_entry)

            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": tool_result,
            })

            # Track terminal tools that define the response type
            if name in ("claude_code", "new_session"):
                result_type = "session"
                result_extras["session"] = json.loads(tool_result)
                has_terminal = True
            elif name == "generate_image":
                try:
                    img = json.loads(tool_result)
                    if "error" not in img:
                        result_type = "image"
                        result_extras.update(
                            path=img["path"],
                            filename=img["filename"],
                            metadata=img,
                        )
                        has_terminal = True
                except json.JSONDecodeError:
                    pass

        if has_terminal:
            # One final LLM call without tools to craft the ack/caption
            try:
                followup = completion(model=LLM_MODEL, messages=messages, max_tokens=512)
                messages.append(_to_dict(followup.choices[0].message))
            except Exception as e:
                _bot_log("followup_error", {"error": str(e)})
                messages.append({"role": "assistant", "content": ""})
            break
    else:
        # Exhausted MAX_TOOL_ROUNDS — force a final text response
        try:
            final = completion(model=LLM_MODEL, messages=messages, max_tokens=512)
            messages.append(_to_dict(final.choices[0].message))
        except Exception:
            messages.append({"role": "assistant", "content": "(ran out of steps)"})

    # Extract the final assistant text
    last = messages[-1]
    text = last.get("content", "") or ""

    # Build history: everything the model produced after the user message
    history_messages = messages[new_msg_start:]

    _bot_log("response", {"type": result_type, "text": text[:500], "rounds": rounds_used, "tool_calls": len(tool_calls_log)})

    return {
        "type": result_type,
        "text": text,
        "history_messages": history_messages,
        "tool_calls_log": tool_calls_log,
        **result_extras,
    }


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------


TRANSCRIPTION_PLACEHOLDER_PREFIX = "[voice message — "


def transcribe_audio(file_path: str) -> str:
    """Transcribe a voice note with the lodge's transcription service.

    `woltspace.json` `transcription` (see container/lib/transcription_settings),
    read on every note; OpenAI `gpt-4o-transcribe` by default. A setup problem
    is not an exception here: it comes back as one of its own fixed sentences,
    starting with TRANSCRIPTION_PLACEHOLDER_PREFIX (see `is_real_transcript`).
    """
    import transcription_settings as stt

    try:
        settings = stt.load_settings(stt.config_path(WOLTS_DIR))
    except stt.SettingsInvalid as exc:
        return f"{TRANSCRIPTION_PLACEHOLDER_PREFIX}transcription settings unusable: {exc}]"
    key = os.environ.get(settings.key_env) if settings.key_env else None
    if settings.key_env and not key:
        return f"{TRANSCRIPTION_PLACEHOLDER_PREFIX}no {settings.key_env} set for transcription]"
    return stt.transcribe(Path(file_path), settings, key)


def is_real_transcript(text: str) -> bool:
    """Whether `transcribe_audio`'s return is words actually heard, not empty or one of its
    own setup-problem sentences (which are for the wolt's mail, never a record of what was said)."""
    return bool(text) and not text.startswith(TRANSCRIPTION_PLACEHOLDER_PREFIX)
