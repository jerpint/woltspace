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
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from creature_types import emoji_from
from env_compat import get_env
import wolf_watch
import wolfcore
from wolf_watch import DispatchError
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

# curl exits that mean the request was never sent (bad URL, no host, refused).
_CURL_NOT_SENT = range(1, 8)


def send_wolf_notify(message: str, channel: str | None = None, *,
                     route: str | None = None) -> bool:
    """Send a 🐺 wolf notification via the server. True when the lodge took it, or
    may have (no clear answer): a second try could tell the owner twice.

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
        if result.returncode and result.returncode not in _CURL_NOT_SENT:
            print(f"[wolf] notify: no clear answer (curl exit {result.returncode})", file=sys.stderr)
            return True
        resp = json.loads(result.stdout) if result.stdout else {}
        if resp.get("ok"):
            adapter = resp.get("adapter", "?")
            print(f"[wolf] notified via {adapter}: {message}")
            return True
        if resp.get("reason") == "ambiguous":
            print(f"[wolf] notify: {resp.get('error')}", file=sys.stderr)
            return True
        print(f"[wolf] notify failed: {resp.get('error', result.stdout)}", file=sys.stderr)
    except subprocess.TimeoutExpired:
        print("[wolf] notify: no answer in time", file=sys.stderr)
        return True
    except Exception as e:
        print(f"[wolf] notify error: {e}", file=sys.stderr)
    return False


def server_answers() -> bool:
    """Whether the lodge server is up: one short GET, never a wait."""
    try:
        result = subprocess.run(
            ["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "--max-time", "3", server_url("/health")],
            capture_output=True, text=True, timeout=5, check=False)
        return result.stdout.strip() == "200"
    except Exception as e:  # noqa: BLE001 - no answer, whatever the cause
        print(f"[wolf] health check error: {e}", file=sys.stderr)
        return False


# Failure notices the lodge did not take, as [arguments, waits left, not before]. A
# server that drops during a dispatch drops the notice too, so the loop tries again.
_unsent: list[list] = []
_NOTICE_WAITS = (0, 60, 300, 1800)  # seconds before each new try; then only the journal has it


def notify_cron_failure(owner: str, cron_name: str, reason: str, entry: dict | None = None,
                        *, maybe_started: bool = False) -> bool:
    """Tell the owner a cron did not run, or only may have. True when the lodge
    took it; otherwise it is kept for `resend_notices`."""
    notice = (owner, cron_name, reason, entry, maybe_started)
    if _send_cron_failure(*notice):
        return True
    _unsent.append([notice, list(_NOTICE_WAITS[1:]), time.monotonic() + _NOTICE_WAITS[0]])
    return False


def resend_notices():
    """Try the kept failure notices that are due once each, while the server answers."""
    for kept in [k for k in _unsent if time.monotonic() >= k[2]]:
        if not server_answers():
            return
        if _send_cron_failure(*kept[0]) or not kept[1]:
            _unsent.remove(kept)
        else:
            kept[2] = time.monotonic() + kept[1].pop(0)


def _send_cron_failure(owner: str, cron_name: str, reason: str, entry: dict | None,
                       maybe_started: bool) -> bool:
    """One try: on the cron's own channel, else the owning wolt's Lodge app chat
    if it has ever used one, else the lodge default."""
    outcome = "may have started" if maybe_started else "didn't run"
    message = f"{owner}'s {cron_name} {outcome}: {reason}"
    channel = wolfcore.notify_channel((entry or {}).get("notify"))
    if channel:
        sent = send_wolf_notify(message, channel)
    elif wolf_watch.wolt_uses_phone(WOLTS_DIR, owner):
        sent = send_wolf_notify(message, "phone", route=owner)
    else:
        return send_wolf_notify(message)
    return sent or send_wolf_notify(message)


def stop_session_api(session_name: str) -> bool:
    """Stop a session through the lodge. Best-effort: never raises."""
    try:
        result = subprocess.run(
            ["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "-X", "POST",
             server_url(f"/sessions/{urllib.parse.quote(session_name, safe='')}/stop")],
            capture_output=True, text=True, timeout=10, check=False,
        )
        return result.stdout.strip().startswith("2")
    except Exception as e:  # noqa: BLE001 - best-effort: a failed stop must not stop the retry
        print(f"[wolf] stop error for {session_name}: {e}", file=sys.stderr)
        return False


_watcher = wolf_watch.WatchTracker()


def dispatch_session(entry: dict) -> Optional[str]:
    """Spawn a session for the owning wolt. Returns the session URL if available."""
    try:
        return _dispatch_session_detail(entry)[1]
    except DispatchError:
        return None


def _dispatch_session_detail(entry: dict) -> tuple[str, str | None]:
    """Spawn a session for the owning wolt: (session name, session URL if known).
    Raises DispatchError, and tells nobody, when no session came back.

    Goes through the lodge's /sessions/new/lodge, i.e. start_session() — the
    single entry point for all session creation. The session runs in the
    wolt's directory, with the wolt's identity and skills.
    """
    prompt = entry.get("prompt", "")
    owner = entry.get("_owner", "")
    if not prompt:
        raise DispatchError("no prompt specified")
    if not owner:
        raise DispatchError("no _owner set")

    print(f"[wolf] dispatching session for {owner}: {prompt[:80]}")

    payload = json.dumps({"prompt": prompt, "wolt": owner})
    try:
        result = subprocess.run(
            ["curl", "-s", "-X", "POST", server_url("/sessions/new/lodge"),
             "-H", "Content-Type: application/json",
             "-d", payload],
            capture_output=True, text=True, timeout=10,
        )
    except subprocess.TimeoutExpired:
        raise DispatchError("no answer from the lodge server in time", maybe_started=True) from None
    except OSError as e:
        raise DispatchError(f"could not run curl: {e}") from e
    print(f"[wolf] session response: {result.stdout[:200]}")
    if result.returncode:
        raise DispatchError(f"no answer from the lodge server (curl exit {result.returncode})",
                            maybe_started=result.returncode not in _CURL_NOT_SENT)
    try:
        resp = dict(json.loads(result.stdout))
    except (ValueError, TypeError):  # not our JSON, e.g. a bare "Internal Server Error"
        resp = {"error": result.stdout.strip()}
    if not resp.get("name"):
        reason = resp.get("error") or resp.get("detail") or "the lodge server answered without a session"
        raise DispatchError(str(reason)[:wolf_watch.REASON_MAX_CHARS])
    session_name, session_url = resp["name"], resp.get("url")
    if not session_url and (tunnel_url := _get_tunnel_url()):
        session_url = f"{tunnel_url}/tui?session={session_name}"
    return session_name, session_url or None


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


def fire_cron(entry: dict) -> bool:
    """Execute a cron entry — dispatch a session, then ping the human on the
    channel the cron names in `notify`, if it names one. No channel = quiet:
    the run is in the journal (and on the lodge's wolves page) either way.

    A run that got no session is journaled as failed and always reaches the
    owner. False only when it surely did not start.
    """
    name = entry.get("name", "unnamed")
    owner = entry.get("_owner", "?")

    _log_job(name, "started", owner=owner)

    # Dispatch session for the owning wolt, and watch its first turn
    try:
        session, link = _dispatch_session_detail(entry)
    except DispatchError as e:
        print(f"[wolf] {owner}/{name} got no session: {e}", file=sys.stderr)
        _log_job(name, "failed", owner=owner, reason=str(e))
        notify_cron_failure(owner, name, str(e), entry, maybe_started=e.maybe_started)
        return e.maybe_started
    _watcher.add(entry, session)

    _log_job(name, "dispatched", owner=owner, link=link)

    channel = wolfcore.notify_channel(entry.get("notify"))
    if not channel:
        return True
    emoji = _get_wolt_emoji(owner)
    lines = (entry.get("prompt") or "").strip().splitlines()
    first = lines[0] if lines else ""
    if len(first) > 80:
        first = first[:79] + "…"
    notify_body = f"{emoji} {owner} woke up" + (f": {first}" if first else "")
    if link:
        notify_body = f"{notify_body}\n{link}"
    send_wolf_notify(notify_body, channel)
    return True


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


# One-offs that did not start, by (owner, name). They stay in wolf.json, always
# due, so each is held until its entry changes or the wolf restarts.
_held: dict[tuple, dict] = {}


def check_and_fire(crons: list[dict], now: datetime, *, lookback: timedelta = timedelta(0)) -> bool:
    """Fire every cron that is due at `now`. False if the lodge server is down:
    the crons still due are then left untouched, for the next catch-up.

    The loop looks at the current minute; a catch-up passes a `lookback`, to
    find the most recent match a down wolf or server missed, honouring each
    cron's `catch_up: false`. Either way the decision is `wolfcore.due_slot` —
    one rule. A bad entry is skipped, never fatal.
    """
    catching_up = bool(lookback)
    restored = wolfcore.restored_at(WOLTS_DIR)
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
        if slot is None or _held.get((owner, name)) == entry:
            continue
        one_off = bool(entry.get("at"))
        due = wolfcore.parse_at(entry["at"]) if one_off else slot
        if due.timestamp() <= restored:
            _skip(entry, "was due before this lodge was restored; give it a new time to run it")
            continue
        if not server_answers():
            print(f"[wolf] {name} (owner: {owner}) is due but the lodge server is down: will catch up",
                  file=sys.stderr)
            return False
        when = f"at {entry['at']}" if one_off else f"schedule: {entry.get('schedule')}"
        print(f"[wolf] {'catch-up' if catching_up else 'firing'}: {name} (owner: {owner}, {when})")
        set_last_run(owner, name, slot)
        if catching_up and not one_off:
            _log_job(name, "catch-up", owner=owner,
                     missed=slot.strftime(STAMP_FORMAT))
        started = fire_cron(entry)
        if one_off and started:
            remove_cron(owner, name, entry["at"])
        elif one_off:
            _held[(owner, name)] = entry
    return True


def catch_up(crons: list[dict], now: datetime, since: datetime | None = None) -> bool:
    """Fire any crons that were missed (most recent match, once), and any
    one-off whose time passed. False if the lodge server is still down.

    `since` is the minute the server was first found down; without it this is
    the start-up catch-up, which looks back over CATCH_UP_WINDOW.

    The start-up one is skipped while the old stamp files are still there: the
    boot import of them failed, so the DB knows no last runs and every cron
    would fire again. Missing one catch-up beats duplicating all of them; the
    next boot retries.
    """
    if since is not None:
        # Whole minutes, both ends included: due_slot counts minutes back from now.
        behind = now - since.replace(second=0, microsecond=0) + timedelta(minutes=1)
        return check_and_fire(crons, now, lookback=min(behind, CATCH_UP_WINDOW))
    from paths import space_wolf_dir
    state = space_wolf_dir(WOLTS_DIR)
    if (state / wolfcore.JOURNAL).exists() or any(state.glob("*/*.last")):
        print(f"[wolf] old stamps in {state} were not imported: no catch-up this boot",
              file=sys.stderr)
        return True
    return check_and_fire(crons, now, lookback=CATCH_UP_WINDOW)


_BOOT = datetime.min  # behind since before the wolf started


def look(now: datetime, behind: datetime | None) -> datetime | None:
    """One pass of the loop: catch up if behind, then the current minute.

    `behind` is when the wolf fell behind (_BOOT at start-up, None when up to
    date); returns the same for the next pass. Never waits for the server:
    other crons would miss their minute. The schedule is read again after a
    catch-up: a one-off that just fired is gone from it.
    """
    resend_notices()
    if behind and not catch_up(load_schedule(), now, None if behind is _BOOT else behind):
        return behind
    return None if check_and_fire(load_schedule(), now) else now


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

    try:
        crons = load_schedule()
        if crons:
            owners = set(c.get("_owner", "?") for c in crons)
            print(f"[wolf] found {len(crons)} crons from {len(owners)} wolts: {', '.join(sorted(owners))}")
        else:
            print("[wolf] no crons registered — wolf is idle")
    except Exception as e:
        print(f"[wolf] error reading crons: {e}", file=sys.stderr)

    behind = _BOOT  # anything missed while the wolf was down is caught up first
    while True:
        checked = time.monotonic()
        try:
            behind = look(wolfcore.now_local(), behind)
        except Exception as e:
            print(f"[wolf] error in run loop: {e}", file=sys.stderr)

        while (left := 30 - (time.monotonic() - checked)) > 0:
            if not _watcher.has_active():
                await asyncio.sleep(left)
                break
            await asyncio.sleep(min(wolf_watch.POLL_INTERVAL_SECONDS, left))
            try:
                await asyncio.to_thread(tick_watches)
            except Exception as e:  # noqa: BLE001 - a watch bug must never stop the scheduler
                print(f"[wolf] error in first-turn watch: {e}", file=sys.stderr)


# ── Fire by name ───────────────────────────────────────────────────

def fire_by_name(name: str, wolt: str = "") -> bool | None:
    """Fire a cron now, ignoring its schedule (the dog's `fire_wolf` tool).

    `wolt` narrows it when several wolts share a name; without it the first
    match fires. Journaled as a manual fire. None if there is no such cron,
    False if it surely did not start.
    """
    for entry in load_schedule():
        if entry.get("name") == name and (not wolt or entry.get("_owner") == wolt):
            print(f"[wolf] manually firing: {name} (owner: {entry.get('_owner', '?')})")
            _log_job(name, "manual", owner=entry.get("_owner", ""))
            return fire_cron(entry)
    print(f"[wolf] cron '{name}' not found", file=sys.stderr)
    return None


def run():
    asyncio.run(run_loop())


if __name__ == "__main__":
    run()
