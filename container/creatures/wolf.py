"""
🐺 Wolf — Distributed Cron Scheduler

Each wolt registers its own schedule in wolt/wolf.json. The wolf discovers
all schedules, fires crons on time, and spawns sessions for the owning wolt.

Schedule config: {each_wolt}/wolt/wolf.json   (per-wolt)
Last-run state:  the lodge DB's wolf_runs     (lodge-global — one scheduler
                 serves every wolt, so the stamps and the job journal that keep
                 a cron from firing twice cannot live inside one of them)

This module is the loop and the dispatch. What a cron means, when it is due,
and how wolf.json is read and written live in `lib/wolfcore.py`, shared with
the lodge API. Times are the lodge machine's local time.

Usage:
  python -m creatures.wolf              # Run as the background service

Managing crons is `woltspace wolf ...` (list/add/set/rm/run/runs), a client of
the lodge's /wolf/crons API.
"""

import asyncio
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from creature_types import emoji_from
from env_compat import get_env
import wolf_watch
import wolfcore
from wolfcore import CATCH_UP_WINDOW, STAMP_FORMAT, CronError, cron_matches  # noqa: F401

WOLTS_DIR = Path(get_env("WOLTSPACE_WOLTS_DIR", "/workspace/wolts"))


def _dialable_host(host: str) -> str:
    """A bind address turned into one a caller can actually connect to.

    Mirrors `RuntimeLayout.dialable_host`, duplicated rather than imported
    because the wolf runs from `container/` with no `woltspace` package on its
    path. Wildcards become loopback; an IPv6 literal gets its brackets, without
    which the URL below is unparseable.
    """
    raw = (host or "").strip().strip("[]")
    if raw in {"", "0.0.0.0"}:
        return "127.0.0.1"
    if raw == "::":
        return "[::1]"
    return f"[{raw}]" if ":" in raw else raw


def server_url(path: str = "") -> str:
    """The control plane this wolf reports to.

    WOLTSPACE_API is the whole address, stamped by the connector that spawned
    us, and it is the answer whenever it is set. Behind it: host and port
    assembled by hand, for a wolf launched by something older than the stamp.

    Both halves matter. The port has to follow the instance — a native
    `woltspace start --port 8080` is an ordinary thing to do, and a wolf
    hardcoded to 7777 would fire every cron into a closed socket. So does the
    *host*: a plane bound to a LAN address or to `::` was never on 127.0.0.1
    either, and loopback-by-assumption silently dropped every callback.
    """
    api = (os.environ.get("WOLTSPACE_API") or "").strip().rstrip("/")
    if api:
        return f"{api}{path}"
    host = _dialable_host(os.environ.get("WOLTSPACE_HOST", ""))
    port = (os.environ.get("WOLTSPACE_PORT") or os.environ.get("PORT") or "7777").strip()
    return f"http://{host}:{port}{path}"


def _get_tunnel_url() -> Optional[str]:
    """Read tunnel URL from .space/platform/tunnel.json."""
    try:
        from paths import tunnel_state_file
        state = json.loads(tunnel_state_file().read_text())
        url = state.get("url", "").strip()
        return url if url else None
    except Exception:
        return None


# ── Config & State ──────────────────────────────────────────────────

def _log_job(name: str, event: str, **kwargs):
    """One event in the lodge's wolf journal."""
    try:
        wolfcore.append_journal(WOLTS_DIR, name, event, **kwargs)
    except Exception as e:
        print(f"[wolf] log error: {e}", file=sys.stderr)


def load_schedule() -> list[dict]:
    """Every wolt's crons, merged. Each is tagged `_owner` (the wolt name) and
    `_owner_dir` (its path). An unreadable wolf.json is logged and skipped."""
    crons, errors = wolfcore.load_all(WOLTS_DIR)
    for wolt, error in errors:
        print(f"[wolf] error reading {wolt}/wolt/wolf.json: {error}", file=sys.stderr)
    return crons


def get_last_run(owner: str, name: str) -> Optional[str]:
    """The last-run stamp (YYYY-MM-DD-HH:MM, local) for one wolt's cron."""
    return wolfcore.read_last_run(WOLTS_DIR, owner, name)


def set_last_run(owner: str, name: str, dt: datetime):
    """Record that one wolt's cron fired for this minute."""
    wolfcore.write_last_run(WOLTS_DIR, owner, name, dt)


# ── Actions ─────────────────────────────────────────────────────────

def send_wolf_notify(message: str, channel: str | None = None, *,
                     route: str | None = None) -> bool:
    """Send a 🐺 wolf notification via the server. True when the lodge took it.

    `channel` names the adapter (telegram, slack, phone); without one the
    lodge's own default applies, which is what failures use: those always
    reach someone. `route` is a connector's own route text (phone: a wolt).
    """
    full_message = f"🐺 *Howl*\n\n{message}"

    # Use the notify endpoint directly (no session context needed)
    body = {"message": full_message, "session": ""}
    if channel:
        body["adapter"] = channel
        if route:
            body["route"] = route
    payload = json.dumps(body)
    try:
        result = subprocess.run(
            ["curl", "-s", "-X", "POST", server_url("/notify"),
             "-H", "Content-Type: application/json",
             "-d", payload],
            capture_output=True, text=True, timeout=10,
        )
        resp = json.loads(result.stdout) if result.stdout else {}
        if resp.get("ok"):
            adapter = resp.get("adapter", "?")
            print(f"[wolf] notified via {adapter}: {message}")
            return True
        print(f"[wolf] notify failed: {resp.get('error', result.stdout)}", file=sys.stderr)
    except Exception as e:
        print(f"[wolf] notify error: {e}", file=sys.stderr)
    return False


def notify_cron_failure(owner: str, cron_name: str, reason: str, entry: dict | None = None) -> bool:
    """Tell the owner a cron did not run: on the cron's own channel, else the
    owning wolt's Lodge app chat, falling back to the lodge default."""
    message = f"{owner}'s {cron_name} didn't run: {reason}"
    channel = wolfcore.notify_channel((entry or {}).get("notify"))
    if channel:
        sent = send_wolf_notify(message, channel)
    else:
        sent = send_wolf_notify(message, "phone", route=owner)
    return sent or send_wolf_notify(message)


def stop_session_api(session_name: str) -> bool:
    """Stop a session through the lodge. Best-effort: never raises."""
    try:
        result = subprocess.run(
            ["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "-X", "POST",
             server_url(f"/sessions/{session_name}/stop")],
            capture_output=True, text=True, timeout=10, check=False,
        )
        return result.stdout.strip().startswith("2")
    except Exception as e:  # noqa: BLE001 - best-effort: a failed stop must not stop the retry
        print(f"[wolf] stop error for {session_name}: {e}", file=sys.stderr)
        return False


# The session the last dispatch_session spawned, for fire_cron's watch.
_last_dispatched_session: str | None = None
_watcher = wolf_watch.WatchTracker()


def dispatch_session(entry: dict) -> Optional[str]:
    """Spawn a session for the owning wolt. Returns the session URL if available."""
    return _dispatch_session_detail(entry)[1]


def _take_last_dispatched() -> str | None:
    """The session the last dispatch spawned, cleared for the next one."""
    global _last_dispatched_session
    session, _last_dispatched_session = _last_dispatched_session, None
    return session


def _dispatch_session_detail(entry: dict) -> tuple[str | None, str | None]:
    """Spawn a session for the owning wolt: (session name, session URL), each if known.

    Goes through the lodge's /sessions/new/lodge, i.e. start_session() — the
    single entry point for all session creation. The session runs in the
    wolt's directory, with the wolt's identity and skills.
    """
    prompt = entry.get("prompt", "")
    owner = entry.get("_owner", "")
    if not prompt:
        print(f"[wolf] {entry.get('name', '?')}: no prompt specified", file=sys.stderr)
        return None, None
    if not owner:
        print(f"[wolf] {entry.get('name', '?')}: no _owner set", file=sys.stderr)
        return None, None

    print(f"[wolf] dispatching session for {owner}: {prompt[:80]}")

    payload = json.dumps({"prompt": prompt, "wolt": owner})
    try:
        result = subprocess.run(
            ["curl", "-s", "-X", "POST", server_url("/sessions/new/lodge"),
             "-H", "Content-Type: application/json",
             "-d", payload],
            capture_output=True, text=True, timeout=10,
        )
        print(f"[wolf] session response: {result.stdout[:200]}")
        resp = json.loads(result.stdout) if result.stdout else {}
        session_name = resp.get("name") or None
        session_url = resp.get("url")
        global _last_dispatched_session
        _last_dispatched_session = session_name
        if not session_url and session_name:
            tunnel_url = _get_tunnel_url()
            if tunnel_url:
                session_url = f"{tunnel_url}/tui?session={session_name}"
        return session_name, session_url or None
    except Exception as e:
        print(f"[wolf] session dispatch error: {e}", file=sys.stderr)
        send_wolf_notify(f"cron '{entry.get('name', '?')}' failed to dispatch: {e}")
        return None, None


def remove_cron(wolt_name: str, cron_name: str, at: str | None = None):
    """Delete a one-off cron from the wolt's wolf.json after firing — only if
    it still carries the `at` that fired (see wolfcore.remove_entry)."""
    try:
        if wolfcore.remove_entry(WOLTS_DIR, wolt_name, cron_name, at):
            print(f"[wolf] removed one-off cron '{cron_name}' from {wolt_name}/wolt/wolf.json")
    except Exception as e:
        print(f"[wolf] failed to remove cron '{cron_name}' from {wolt_name}: {e}", file=sys.stderr)


CREATURE_EMOJI = {
    "raccoon": "🦝", "beaver": "🦫", "otter": "🦦", "rodent": "🦫",
}


def _get_wolt_emoji(wolt_name: str) -> str:
    """Get the creature emoji for a wolt by reading its wolt.json."""
    try:
        wolt_json = WOLTS_DIR / wolt_name / "wolt" / "wolt.json"
        data = json.loads(wolt_json.read_text())
        return emoji_from(CREATURE_EMOJI, data.get("type", ""), "🐾")
    except Exception:
        return "🐾"


def fire_cron(entry: dict):
    """Execute a cron entry — dispatch a session, then ping the human on the
    channel the cron names in `notify`, if it names one. No channel = quiet:
    the run is in the journal (and on the lodge's wolves page) either way."""
    name = entry.get("name", "unnamed")
    owner = entry.get("_owner", "?")

    _log_job(name, "started", owner=owner)

    # Dispatch session for the owning wolt, and watch its first turn
    _take_last_dispatched()
    link = dispatch_session(entry)
    session = _take_last_dispatched()
    if session:
        _watcher.add(entry, session)

    _log_job(name, "dispatched", owner=owner, link=link)

    channel = wolfcore.notify_channel(entry.get("notify"))
    if not channel:
        return
    emoji = _get_wolt_emoji(owner)
    lines = (entry.get("prompt") or "").strip().splitlines()
    first = lines[0] if lines else ""
    if len(first) > 80:
        first = first[:79] + "…"
    notify_body = f"{emoji} {owner} woke up" + (f": {first}" if first else "")
    if link:
        notify_body = f"{notify_body}\n{link}"
    send_wolf_notify(notify_body, channel)


# ── Main loop ───────────────────────────────────────────────────────

# Entries already reported as unreadable, so a broken cron is logged once per
# change rather than every 30 seconds.
_warned: set[tuple] = set()


def _skip(entry: dict, reason: str):
    key = (entry.get("_owner"), entry.get("name"), entry.get("schedule"), entry.get("at"), reason)
    if key not in _warned:
        _warned.add(key)
        print(f"[wolf] skipping {entry.get('_owner', '?')}/{entry.get('name', '?')}: {reason}",
              file=sys.stderr)


def check_and_fire(crons: list[dict], now: datetime, *, catching_up: bool = False):
    """Fire every cron that is due at `now`.

    The loop looks at the current minute; `catching_up` (once, at start-up)
    looks back over CATCH_UP_WINDOW for the most recent match a down wolf
    missed, honouring each cron's `catch_up: false`. Either way the decision is
    `wolfcore.due_slot` — one rule. A bad entry is skipped, never fatal.
    """
    lookback = CATCH_UP_WINDOW if catching_up else timedelta(0)
    for entry in crons:
        name = entry.get("name")
        owner = entry.get("_owner", "")
        if not name:
            continue
        if catching_up and not wolfcore.catches_up(entry):
            continue
        if not (wolfcore.NAME_RE.match(name) and wolfcore.NAME_RE.match(owner)):
            _skip(entry, "name must be letters, digits, '-' or '_' only")
            continue
        try:
            slot = wolfcore.due_slot(entry, now, get_last_run(owner, name), lookback)
        except CronError as e:
            _skip(entry, str(e))
            continue
        if slot is None:
            continue

        one_off = bool(entry.get("at"))
        when = f"at {entry['at']}" if one_off else f"schedule: {entry.get('schedule')}"
        print(f"[wolf] {'catch-up' if catching_up else 'firing'}: {name} (owner: {owner}, {when})")
        set_last_run(owner, name, slot)
        if catching_up and not one_off:
            _log_job(name, "catch-up", owner=owner,
                     missed=slot.strftime(STAMP_FORMAT))
        fire_cron(entry)
        if one_off:
            remove_cron(owner, name, entry["at"])


def catch_up(crons: list[dict], now: datetime):
    """Fire any crons that were missed while the wolf was down (most recent
    match within CATCH_UP_WINDOW, once), and any one-off whose time passed.

    Skipped while the old stamp files are still there: the boot import of them
    failed, so the DB knows no last runs and every cron would fire again.
    Missing one catch-up beats duplicating all of them; the next boot retries.
    """
    from paths import space_wolf_dir
    state = space_wolf_dir(WOLTS_DIR)
    if (state / wolfcore.JOURNAL).exists() or any(state.glob("*/*.last")):
        print(f"[wolf] old stamps in {state} were not imported: no catch-up this boot",
              file=sys.stderr)
        return
    check_and_fire(crons, now, catching_up=True)


def tick_watches(now: float | None = None) -> list[str]:
    """Advance every first-turn watch: retry a provider error once, then tell the owner."""
    if not _watcher.has_active():
        return []
    return _watcher.tick(
        time.time() if now is None else now, wolts_dir=WOLTS_DIR,
        inspect_fn=wolf_watch.inspect_run, stop_fn=stop_session_api,
        dispatch_fn=_dispatch_session_detail, notify_fn=notify_cron_failure, log_fn=_log_job)


async def run_loop():
    """Main wolf loop — checks crons every 30 seconds, watches more often while any run."""
    print("[wolf] 🐺 wolf scheduler starting (distributed mode)")
    print(f"[wolf] scanning {WOLTS_DIR}/*/wolt/wolf.json")

    # Catch up on anything missed while the wolf was down
    try:
        crons = load_schedule()
        if crons:
            owners = set(c.get("_owner", "?") for c in crons)
            print(f"[wolf] found {len(crons)} crons from {len(owners)} wolts: {', '.join(sorted(owners))}")
            catch_up(crons, wolfcore.now_local())
        else:
            print("[wolf] no crons registered — wolf is idle")
    except Exception as e:
        print(f"[wolf] catch-up error: {e}", file=sys.stderr)

    while True:
        checked = time.monotonic()
        try:
            crons = load_schedule()
            if crons:
                check_and_fire(crons, wolfcore.now_local())
        except Exception as e:
            print(f"[wolf] error in run loop: {e}", file=sys.stderr)

        while (left := 30 - (time.monotonic() - checked)) > 0:
            if not _watcher.has_active():
                await asyncio.sleep(left)
                break
            await asyncio.sleep(min(wolf_watch.POLL_INTERVAL_SECONDS, left))
            try:
                tick_watches()
            except Exception as e:  # noqa: BLE001 - a watch bug must never stop the scheduler
                print(f"[wolf] error in first-turn watch: {e}", file=sys.stderr)


# ── Fire by name ───────────────────────────────────────────────────

def fire_by_name(name: str, wolt: str = "") -> bool:
    """Fire a cron now, ignoring its schedule (the dog's `fire_wolf` tool).

    `wolt` narrows it when several wolts share a name; without it the first
    match fires. Journaled as a manual fire. True if found and fired.
    """
    for entry in load_schedule():
        if entry.get("name") == name and (not wolt or entry.get("_owner") == wolt):
            print(f"[wolf] manually firing: {name} (owner: {entry.get('_owner', '?')})")
            _log_job(name, "manual", owner=entry.get("_owner", ""))
            fire_cron(entry)
            return True
    print(f"[wolf] cron '{name}' not found", file=sys.stderr)
    return False


def run():
    asyncio.run(run_loop())


if __name__ == "__main__":
    run()
