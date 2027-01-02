"""
The inbox's waker: once mail has committed, see that the agent will look at it.

notify_admitted(wolts_dir, status) is the one post-commit port, for Telegram and
for the inbox's own send. Admission itself records, in the same write, the session
the mail is for (its destination) and the chat that hears how a human message
was answered (Store.admit's route). It never blocks, raises, claims or acknowledges: it
schedules one coalesced wake per agent on a background thread, so a burst is
one wake. A wake re-reads the agent's real mailbox and sessions under its
lifecycle lock, never the caller's seq or state.

A wake works lane by lane (_wake). A lane is one destination among the wolt's mail:
a session, or the wolt itself (mail that names none). Each lane has its own answered
cursor, reservation and hint record (the wolt's at the top of the wake state, a
session's under "lanes"), and only its own mail. Mail for a session is hinted to that
session, or resumes it, or waits for it: when it can take no mail any more (a stop
that came after the admission) the owner and the senders are told once and it stays
queued for that session; nothing else is hinted, resumed or started in its place
(_named). One session gets at most one hint per wake, whatever the lanes. The wolt's
own lane is the rest of this description:

- nothing queued, the mailbox not open, or the wake inhibited: nothing.
- a live session: a body-free hint naming the senders, sent after the lock is
  released, even while the wake is inhibited: an inhibition only ever stops a start.
  The hint goes the way the session's launch attempt recorded (inbox_adapter, chosen
  by inbox.native_hints at each real launch; a record without one but with a native
  locator is native, one with neither is unavailable), never another way:
  - paste (the default): once the agent takes input (_await_input_ready) and nobody
    has typed in the session for QUIET seconds (at most QUIET_CAP per pass; unknown
    activity waits the whole cap), the senders are read again and the hint is pasted
    with Enter by sessions.hint_live_agent, under the agent's lock, only into the same
    attempt's own pane. It can submit a human's unfinished draft; a running turn
    queues it. Not ready in time: looked at again (_later), quickly and then slowly, so a paste
    engine that sends no turn-end (Antigravity) still gets it once its input box is back.
  - native: native_adapters.deliver. A busy Claude or Codex engine gets the hint inside
    its running turn (a tool step's hook, a steer); any other busy engine (deliver says
    pending/busy) gets none: the owner hears it is busy. Either way the end of its turn
    (ready kind=turn_end) is a wake that hints once if mail is still queued.
  However often an attempt is looked at, mail it was already hinted for is hinted again only
  after a growing wait, and only so many times (_REPEATS), then the senders and the owner are
  told once; newer mail, or a queue the session has begun to take, is hinted at once. Over all
  of it, an attempt gets at most HINT_CAP hints in HINT_WINDOW seconds: what comes after them
  waits for the window to move on, except the owner's new mail.
  submitted, pending, unknown, unavailable and failed are transport facts; none changes
  custody, and none is retried here. Mail waits for the agent's own fetch and ack.
- no live session: all mail brings the wolt up (the owner's rule). The wolt's
  newest resting session is resumed without a prompt (the post-publication pickup
  and its backend's ready call hint it); with none, one fresh session, reserved
  by name first and started with the fixed fetch instruction. Either runs in the
  wolt's own recorded mode. A start's fetch instruction is that attempt's hint. The owner's explicit stop or archive of a session
  marks that record (wake_inhibit): that conversation is never auto-resumed, and
  nothing else. While any launch of the agent is unresolved, whoever made it,
  nothing starts and rearm refuses.

The owner gets exactly one line per human message, once a wake decides
(inbox_notice.outcome): hinted, resumed or started, or blocked or error, a crashed
wake included. Every message, an agent's too, gets that outcome recorded in the wake
state ("outcomes", the last 50); "answered" is the last message answered.

Inbox off: notify_admitted does nothing.
"""

from __future__ import annotations

import itertools
import logging
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path

import inbox
import lifecycle
import sessions

log = logging.getLogger("inbox_wake")
START = ("You have lodge inbox mail{sender}. Fetch your inbox (`woltspace inbox fetch`). ACK each message once "
         "received into your context (`woltspace inbox ack <seq> <claim>`); ACK confirms receipt, not task "
         "completion. Release a claim if you cannot accept it (`woltspace inbox release <seq> <claim>`). "
         "Fetch again for the next message, until fetch returns nothing.")
HINT = ("New inbox mail{sender}. Fetch your inbox (`woltspace inbox fetch`). ACK each message once received into "
        "your context (`woltspace inbox ack <seq> <claim>`); ACK confirms receipt, not task completion. "
        "Release a claim if you cannot accept it (`woltspace inbox release <seq> <claim>`). Fetch again "
        "for the next message (nonce {nonce}).")
BUSY_RETRIES, BUSY_PAUSE = 5, 2.0
QUIET, QUIET_CAP = 2.0, 5.0  # paste mode: seconds with no keystroke; the most one pass defers for typing
SENDERS = 3  # names in a hint; more are counted
TEAMS_BYTES = 8 * 1024  # the most a hint's "Your teams" block may add
OUTCOMES = 50  # per-message outcomes kept in the wake state
SETTLE = 120  # seconds a running reserved session the wake cannot see is waited for
EVERY = "*"  # a worker's lane: every lane of the wolt in one pass (never a session's name)
_GUARD = threading.Lock()
_PENDING: dict[tuple, str | None] = {}  # (root, wolt, lane) -> another wake was asked for meanwhile
_RESUMING: set[tuple[str, str]] = set()  # (root, session): a resume of ours is in flight
_DEFERRED: set[tuple[str, str]] = set()  # (root, wolt): a lane waits for such a resume to end
_HINTS: dict[tuple[str, str], dict] = {}  # (root, session): the one hint in flight to it, whoever sends it
FLIGHT_WAIT = 30.0  # seconds a lane waits for another's hint to the same session
RECHECK, RECHECKS = 10.0, 6  # a lane with no callback to wait for: seconds between looks, and how many
# then slower looks, so mail that nothing calls back for (a paste engine busy in a long command, with no
# turn-end signal) is not left until the next message: SLOW seconds, doubling up to SLOW_CAP, SLOW_LOOKS of them
SLOW, SLOW_CAP, SLOW_LOOKS = 30.0, 300.0, 150  # about twelve hours of looks at most
_RECHECKS: dict[tuple, int] = {}  # (root, wolt, lane): looks spent in a row
_TIMERS: set[tuple] = set()  # lanes with a recheck timer running
# mail an attempt was hinted for and left queued: seconds before the next hint, doubling up to the cap, and
# the most hints in all. Any engine: a turn end reported over and over must not become a hint each time
REPEAT_HINT_BASE, REPEAT_HINT_CAP, REPEAT_HINT_MAX = 30.0, 900.0, 10
_REPEATS: dict[tuple, dict] = {}  # (root, wolt, session): the hints in a row that moved nothing
HINT_CAP, HINT_WINDOW = 20, 600.0  # the most hints to one attempt in any so many seconds, whatever the mail
_WINDOWS: dict[tuple, dict] = {}  # (root, wolt, session): the attempt's latest hints; taking the mail does not clear it
_clock = time.monotonic


def notify_admitted(wolts_dir, status) -> None:
    """Called after Store admission committed. Never raises."""
    try:
        if status.state != "acknowledged" and inbox.enabled(wolts_dir):
            # its own lane only: mail for one session never waits behind another's resume or paste
            _schedule(str(wolts_dir), status.to, lane=getattr(status, "session", None))
    except Exception:
        log.exception("inbox wake not scheduled")


def ready(wolts_dir, token: str, session: str, attempt: str, kind: str = "ready") -> bool:
    """A native backend announced its attempt ready, or the end of a turn
    (native_adapters.announce_ready). Only the session's own reader, for its current,
    published, running attempt, schedules: on ready a pickup (one hint if this attempt never
    had one); on turn_end a plain wake, which hints once if mail is still queued (mail a busy
    session was not hinted for, and none for mail it took during the turn). False for
    anything stale or not its own."""
    if not inbox.enabled(wolts_dir) or kind not in ("ready", "turn_end"):
        return False
    owner = inbox.Store(wolts_dir, inbox.LIMITS).reader_session(token)
    record = sessions.SessionRegistry(wolts_dir).get(session, check_alive=False) or {}
    if (owner is None or owner[0] != session or record.get("wolt") != owner[1]
            or record.get("status") != "running" or record.get("launching") or record.get("attempt") != attempt):
        return False
    _schedule(str(wolts_dir), owner[1], once=kind == "ready")
    return True


def schedule_pickup(wolts_dir, wolt: str) -> None:
    """A resume that found the agent already running: its backend was ready before, so no
    ready call will come. One pickup hint for the attempt if it never had one."""
    if wolt and inbox.enabled(wolts_dir):
        _schedule(str(wolts_dir), wolt, once=True)


def reconcile(wolts_dir) -> None:
    """At boot: mail admitted just before a crash never got its wake, and mail a reader
    took before any wake answered it never got its outcome."""
    if inbox.enabled(wolts_dir):
        for wolt in inbox.Store(wolts_dir, inbox.LIMITS).wake_wolts():
            _schedule(str(wolts_dir), wolt)


def rearm(wolts_dir, wolt: str) -> dict:
    """The operator's explicit clear of the wake state, then a wake. Refused while any
    of the agent's launches is unresolved. An owner's stop mark stays: that
    conversation is never auto-resumed. A name that is not a wolt is refused before any lock."""
    import wolt_archive
    try:
        wolt_archive.check_wolt_name(wolt)
    except wolt_archive.ArchiveError:
        raise inbox.Refused("unknown_wolt") from None
    if not (Path(wolts_dir) / wolt / "wolt" / "wolt.json").is_file():
        raise inbox.Refused("unknown_wolt")
    with lifecycle.agent_lock(wolts_dir, wolt):
        store = inbox.Store(wolts_dir, inbox.LIMITS)
        facts = store.wake_facts(wolt)
        if facts is None:
            raise inbox.Refused("no_mailbox")
        registry = sessions.SessionRegistry(wolts_dir)
        for record in registry.records(wolt=wolt):  # any unresolved launch of the agent refuses it
            sessions.refuse_unresolved(record)
        store.set_wake(wolt, _kept(facts["wake"]), reset=True)
    _forget_hints(str(wolts_dir), wolt, windows=True)
    _schedule(str(wolts_dir), wolt)
    return {"wolt": wolt, "rearmed": True}


def _schedule(root: str, wolt: str, once: bool = False, lane: str | None = EVERY) -> None:
    """One worker per lane of an agent (an admission's own), and one for a pass over all
    of them (a pickup, a turn end, boot, rearm); what arrives meanwhile for the same one
    is one more pass ("all" outranks "once"). Workers of different lanes never wait for
    each other outside the agent's lifecycle lock, which no resume or paste is waited
    for under."""
    key = (root, wolt, lane)
    with _GUARD:
        if key in _PENDING:
            _PENDING[key] = "all" if not once or _PENDING[key] == "all" else "once"
            return
        _PENDING[key] = None
    threading.Thread(target=_worker, args=(root, wolt, once, lane), daemon=True,
                     name=f"inbox-wake-{wolt}").start()


def _worker(root: str, wolt: str, once: bool = False, lane: str | None = EVERY) -> None:
    key, busy = (root, wolt, lane), 0
    while True:
        try:
            _run(root, wolt, once, lane)
        except lifecycle.LifecycleBusy as exc:
            busy += 1
            if busy < BUSY_RETRIES:
                time.sleep(BUSY_PAUSE)
                continue
            log.warning("inbox wake for %s skipped: lifecycle busy", wolt)
            _crashed(root, wolt, "busy", exc)
        except Exception as exc:
            log.exception("inbox wake for %s failed; the mail stays queued", wolt)
            _crashed(root, wolt, "error", exc)
        with _GUARD:
            again = _PENDING[key]
            if again is None:
                del _PENDING[key]
                return
            _PENDING[key], busy, once = None, 0, again == "once"


def _run(root: str, wolt: str, once: bool = False, lane: str | None = EVERY) -> None:
    """What a worker does once: a pass over every lane, or one lane's own wake."""
    store = inbox.Store(root, inbox.LIMITS)
    if lane == EVERY:
        _wake(root, wolt, once=once)
    else:
        _wake_lane(store, sessions.SessionRegistry(root), root, wolt, lane, once, {})
    if not store.lanes(wolt):  # all of it taken: mail given back later is hinted at once again
        _forget_hints(root, wolt)


def _wake(root: str, wolt: str, *, once: bool = False) -> None:
    """One pass: every lane with work, each on its own mail. A lane is a destination: a
    session mail was sent to, or None, the wolt itself. Lanes whose session is live now go
    first, then a named session to resume, then the wolt's lane when it has to resume or
    start: bringing one session up never delays the hint of another that is up.
    once: hint a live session only if its current attempt has had none yet."""
    store, registry = inbox.Store(root, inbox.LIMITS), sessions.SessionRegistry(root)

    def rank(lane):
        if lane is None:
            return 0 if sessions.resolve_active_session(wolt, registry) else 2
        return 0 if _live(registry, wolt, lane) else 1
    told: dict = {}  # the sessions tried in this pass and what was answered: one hint each, whatever the lanes
    for lane in sorted(store.lanes(wolt), key=rank):
        try:
            _wake_lane(store, registry, root, wolt, lane, once, told)
        except lifecycle.LifecycleBusy:  # the worker retries the pass; in the end only this lane failed
            raise
        except Exception as exc:  # failed for this lane only: the others go on
            log.exception("inbox wake for %s failed in one lane; its mail stays queued", wolt)
            _crashed(root, wolt, "error", exc)


def _wake_lane(store, registry, root: str, wolt: str, lane: str | None, once: bool, told: dict,
               again: int = 0) -> None:
    """One lane's wake. Its bound is fixed first: the mailbox's highest seq now. Whatever it
    does answers mail up to that bound only; later mail has its own wake. An exception leaves
    here marked with the lane, the bound and whether an effect (a resume, a hint) had begun:
    before one, the failure is known and answered (_crashed); after one, nothing is."""
    work = {"effect": False, "upto": None}
    try:
        work["upto"] = store.high_water(wolt)
        _lane(store, registry, root, wolt, lane, once, told, work, again)
    except Exception as exc:
        exc.lane, exc.upto, exc.effect = lane, work["upto"], work["effect"]
        raise


def _lane(store, registry, root: str, wolt: str, lane: str | None, once: bool, told: dict, work: dict,
          again: int) -> None:
    hinted, live, upto = None, None, work["upto"]  # live: the session to hint, decided under the lock
    with lifecycle.agent_lock(root, wolt):
        facts = store.wake_facts(wolt, lane)
        if not facts or not facts["open"] or not facts["queued"]:
            taken = bool(facts and facts["unanswered"])  # a reader took them before any wake did
        else:
            taken = False
            if lane is None:  # the wolt's own mail: its newest live session
                live = sessions.resolve_active_session(wolt, registry) or _overdue(registry, wolt, facts["wake"])
                if live and _unreachable(registry.get(live, wolt=wolt, check_alive=False)):
                    live = _reachable(registry, wolt)  # never that attempt again: the newest other live one
                # All mail brings the wolt up (the owner's rule): with no live session it resumes or
                # starts one; only an unresolved launch holds it (in _start). A live session is hinted.
                how, what = (None, None) if live else _start(store, registry, wolt, facts, work)
            else:  # mail for one session: that session or nobody
                how, what, live = _named(store, registry, wolt, lane, facts, work)
            if how == "started":  # its START prompt is the published attempt's hint: its pickup adds none
                started = registry.get(what, wolt=wolt, check_alive=False) or {}
                if started.get("attempt") and not started.get("launching"):
                    hinted = {"session": what, "attempt": started["attempt"]}
            if live:
                record = registry.get(live, wolt=wolt, check_alive=False) or {}
                hinted = {"session": live, "attempt": record.get("attempt")}
                if once and facts["wake"].get("hinted") == hinted:
                    return
    if taken or not facts or not facts["open"] or not facts["queued"]:
        _rested(root, wolt, lane)
        if taken:
            _answer(root, wolt, lane=lane, upto=upto)
        return
    if how == "resume":  # outside the lock: resume relaunches under its own lock and waits after it
        name = what
        with _GUARD:
            if (root, name) in _RESUMING:
                return  # another worker is resuming it now: its pickup hints for this mail too
            _RESUMING.add((root, name))
        try:  # everything after the marker is inside its cleanup: no failure here leaves it behind
            # a failure of this read is still before any effect: the wake's failure, answered as one
            before_rec = registry.get(name, wolt=wolt, check_alive=False) or {}
            before = before_rec.get("attempt")
            try:
                work["effect"] = True  # from here its outcome is the launcher's to say, not an exception's
                # no prompt: nothing is pasted; the pickup hints. only_resting: an owner's stop or
                # archive that landed after the choice wins at the relaunch itself. An owner's
                # message to a session they stopped is their own resume of it, of that stop only
                # (revived): a stop since the message is newer, and wins there too
                resume_kw = {"only_resting": True,
                             "revived": facts["wake"].get("seen") if facts["wake"].get("revive") == "resume" else None}
                if sessions.resolve_harness(before_rec.get("harness")) == "antigravity":
                    resume_kw["inbox_wake"] = True
                sessions.resume_session(name, "", **resume_kw)
                how = "resumed"
                resumed = registry.get(name, wolt=wolt, check_alive=False) or {}
                if ((resumed.get("native") or {}).get("kind") == "antigravity-agentapi"
                        and resumed.get("attempt") and not resumed.get("launching")):
                    hinted = {"session": name, "attempt": resumed["attempt"]}
            except sessions.ResumeRefused as exc:  # turned away before any launch: nothing failed, nothing is marked
                log.info("inbox wake did not resume %s: %s", name, exc)
                work["effect"] = False
                if lane is None:  # the wolt's own mail: the next wake resumes another or starts one
                    _reserve(root, wolt, name, lane, failed=True)
                    how, what = "error", "resume_failed"
                else:  # mail for this session only: kept for it
                    now = registry.get(name, wolt=wolt, check_alive=False) or {}
                    stopped = now.get("status") in (sessions.STOPPING, "stopped", "archived") or now.get("wake_inhibit")
                    how, what = "blocked", "session_stopped" if stopped else "launch_unknown"
            except Exception as exc:
                log.warning("inbox wake could not resume %s: %s", name, exc)
                after = registry.get(name, wolt=wolt, check_alive=False) or {}
                if after.get("launching") or after.get("attempt") != before or after.get("status") == "running":
                    # a launch was published before it raised: whether the agent came up is the
                    # registry's to say, not this exception's. Nothing is answered, and the
                    # conversation is not marked failed; the reservation is due at once, so the
                    # look after this one hints that attempt or moves on
                    _reserve(root, wolt, name, lane, failed=True)
                    if not _later(root, wolt, lane):
                        _unready(root, wolt, lane, upto, name)
                    return
                _judge_failed_resume(root, registry, wolt, name)  # nothing was launched: failed for certain
                _reserve(root, wolt, name, lane, failed=True)  # not waited for: the next wake hints it or moves on
                how, what = "error", "resume_failed"
        finally:
            with _GUARD:
                _RESUMING.discard((root, name))
                waited = (root, wolt) in _DEFERRED
                _DEFERRED.discard((root, wolt))
            if waited:  # a lane held back by this launch gets its pass now
                _schedule(root, wolt)
    if not live:
        if how in ("blocked", "error"):  # neither a hint nor a start: outside the lock and any Store write
            _notice(root, wolt, what, lane)
            _answer(root, wolt, how, reason=what, lane=lane, upto=upto)
        elif how:
            _rested(root, wolt, lane)
            _answer(root, wolt, how, session=what, hinted=hinted, lane=lane, upto=upto)
        return

    def answer(result):
        """An outcome for this lane's mail up to its bound: (how, said), or None for a wait."""
        if result is not None:
            how, said = result
            if how in ("hinted", "busy"):
                _rested(root, wolt, lane)
            _answer(root, wolt, how, lane=lane, upto=upto, **said, **({"hinted": hinted} if how == "hinted" else {}))

    def covers(flight):
        """A hint already sent to this very attempt after all of this lane's mail was committed."""
        return flight["attempt"] == record.get("attempt") and flight["mark"] is not None and upto <= flight["mark"]
    if live in told and covers(told[live]):  # another lane of this pass hinted it: one hint, the same outcome
        return answer(told[live]["result"])
    key, span = (root, live), (facts["waiting"][0]["seq"], facts["waiting"][-1]["seq"])  # oldest, newest queued
    with _GUARD:  # one operation on a session at a time, whichever workers want it
        flight = _HINTS.get(key)
        held = None if flight else (_held_back(root, wolt, live, record.get("attempt"), lane, span)
                                    or _capped(root, wolt, live, record.get("attempt"), lane, facts["human_seq"]))
        if flight is None and not held:
            mine = _HINTS[key] = {"attempt": record.get("attempt"), "mark": None, "result": None,
                                  "done": threading.Event()}
    if held == "spent":  # the last hint had its wait too: said once, and the mail stays queued
        _notice(root, wolt, "no_progress", lane)
        return answer(("blocked", {"reason": "no_progress"}))
    if held == "capped":
        return  # a wait, unanswered: its timer looks again
    if held:  # an earlier hint to this attempt covers this mail: answered as that hint, none sent now
        return answer(("hinted", {"session": live}))
    if flight is not None:
        if flight["done"].wait(FLIGHT_WAIT) and covers(flight):
            return answer(flight["result"])
        if again < 2 and flight["done"].is_set():  # it did not cover this mail: this lane's own wake, afresh
            return _wake_lane(store, registry, root, wolt, lane, once, told, again + 1)
        if not _later(root, wolt, lane):
            _unready(root, wolt, lane, upto, live)
        return
    retry = False
    try:
        hint = HINT.format(sender=_sender(facts), nonce=uuid.uuid4().hex[:8])
        fresh = registry.get(live, wolt=wolt, check_alive=False)  # the fence: re-read just before placing
        if not fresh or any(fresh.get(k) != record.get(k) for k in ("attempt", "native", "launching",
                                                                    "inbox_adapter")):
            log.info("inbox hint for %s via %s: not placed, the session changed since the wake", wolt, live)
            return  # a wait, unanswered: its new attempt's ready pickup hints
        if _mode(fresh) == "native" and (claim := _claim_native(registry, live, wolt, fresh)) != "accepted":
            log.info("inbox hint for %s via %s: not placed, conversation %s", wolt, live, claim)
            if claim == "refused":
                answer(("blocked", {"reason": "hint_unowned"}))
            return  # stale: a wait, as above
        # every seq at or below the mark was committed before the hint goes out: the session's
        # fetch after it sees them all, whichever lane they are in
        mine["mark"], work["effect"] = store.high_water(wolt), True
        # the Teams block from the fence's read, inside this session's flight: a block another
        # lane's hint already showed (and cleared) is not shown again
        used_paste = _mode(fresh) == "paste"
        hint_body = "" if used_paste else _with_teams(root, fresh, hint)
        status, code = (_paste(store, registry, wolt, fresh, lane) if used_paste
                        else _deliver(fresh, hint_body))
        if (status, code) in (("pending", "paste"), ("pending", "pre_ready_paste")):
            log.info("inbox hint for %s via %s: %s (%s)", wolt, live, status, code)
            used_paste = True
            status, code = _paste(store, registry, wolt, fresh, lane)
            if (status, code) == ("pending", "native_ready"):
                used_paste = False
                if (claim := _claim_native(registry, live, wolt, fresh)) != "accepted":
                    status, code = ("unowned", claim) if claim == "refused" else (None, claim)
                else:
                    status, code = _deliver(fresh, hint_body)
        if status is None or code == "taken":  # changed under the lock; or a reader took the mail meanwhile
            log.info("inbox hint for %s via %s: not placed (%s)", wolt, live, code)
            mine["mark"] = None
            if code == "taken":
                _answer(root, wolt, lane=lane, upto=upto)
            return
        log.info("inbox hint for %s via %s: %s (%s)", wolt, live, status, code)
        if status == "submitted" or (status, code) == ("pending", "placed"):  # only a hint that reached the engine
            mine["result"] = ("hinted", {"session": live})
            _hint_sent(root, wolt, live, record.get("attempt"), lane, span, mine["mark"])
        elif (status, code) == ("unavailable", "no_native") and _mark_unreachable(root, registry, wolt, live,
                                                                                  facts["wake"], fresh):
            if lane is None:  # this lane brings the wolt up another way: resumes another session or starts one
                retry = True
            else:  # mail for this session only: nobody else takes it
                _notice(root, wolt, "session_unreachable", lane)
                mine["result"] = ("blocked", {"reason": "session_unreachable"})
        elif (status, code) == ("pending", "busy"):  # its turn end's wake hints, if mail is still queued
            mine["result"] = ("busy", {"session": live})
        elif (status, code) == ("pending", "not_ready") and _mode(fresh) == "native" and not used_paste:
            # no hinted: its ready call still picks up
            if facts["unanswered"] and not _boot_waiting(fresh):  # mail already answered (a start, a resume) gets no second outcome
                _notice(root, wolt, "queued_not_ready", lane)
                mine["result"] = ("queued_not_ready", {"session": live})
        elif status != "pending":
            mine["result"] = ("blocked", {"reason": f"hint_{status}"})
        elif (status, code) in (("pending", "not_ready_wait"), ("pending", "boot_pending")) and _waiting_for_boot(fresh, code):
            _later(root, wolt, lane)
            _rested(root, wolt, lane)
        elif not _later(root, wolt, lane):
            # pending, not placed, and no callback is promised (a paste the agent was not ready
            # for): looked at again a few times; then said once, and the mail stays queued
            if facts["unanswered"] and not _boot_waiting(fresh):
                _notice(root, wolt, "queued_not_ready", lane)
                mine["result"] = ("queued_not_ready", {"session": live})
        if mine["result"] is None or mine["result"][0] != "hinted":
            mine["mark"] = None  # nothing reached the engine: no other lane's mail is covered by it
        answer(mine["result"])
        if mine["result"] is not None and mine["result"][0] == "hinted":
            _teams_shown(registry, live, wolt, fresh)
    finally:
        with _GUARD:
            _HINTS.pop(key, None)
        told[live] = mine
        mine["done"].set()
    if retry:
        _wake_lane(store, registry, root, wolt, lane, False, told, again + 1)


def _stuck(entry: dict | None, attempt: str | None, lane: str | None, span: tuple[int, int]) -> bool:
    """This attempt was hinted for all of the lane's mail (span: its oldest and newest queued seq)
    and has taken none off its front since."""
    return (entry is not None and entry["attempt"] == attempt and span[1] <= entry["seq"]
            and span[0] <= entry["oldest"].setdefault(lane, span[0]))


def _held_back(root: str, wolt: str, live: str, attempt: str | None, lane: str | None,
               span: tuple[int, int]) -> str | None:
    """Under _GUARD. None: hint now. "held": the next hint is not due; one timer per entry looks
    again when it is, turn end or not. "spent": none is left, said to the caller once per lane."""
    key = (root, wolt, live)
    entry = _REPEATS.get(key)
    if not _stuck(entry, attempt, lane, span):
        return None
    if (left := entry["next_at"] - _clock()) <= 0:
        if entry["count"] < REPEAT_HINT_MAX:
            return None
        if lane in entry["told"]:
            return "held"
        entry["told"].add(lane)
        return "spent"
    if not entry["armed"]:
        entry["armed"] = True

        def fire():
            with _GUARD:
                if _REPEATS.get(key) is not entry:
                    return  # the count started over since
                entry["armed"] = False
            _schedule(root, wolt)
        _timer(left, fire)
    return "held"


def _capped(root: str, wolt: str, live: str, attempt: str | None, lane: str | None,
            human_seq: int | None) -> str | None:
    """Under _GUARD. "capped": this attempt had HINT_CAP hints within HINT_WINDOW, and the lane holds no
    owner's mail newer than the last of them. One timer per lane looks again when a hint is free."""
    key, now = (root, wolt, live), _clock()
    window = _WINDOWS.get(key)
    if window is None or window["attempt"] != attempt:
        return None
    times = window["times"] = [at for at in window["times"] if now - at < HINT_WINDOW]
    if len(times) < HINT_CAP:
        window["warned"] = False
        return None
    if human_seq is not None and human_seq > window["seq"]:
        return None
    if not window["warned"]:
        window["warned"] = True
        log.warning("inbox hints to %s capped: %d in %.0fs; its mail stays queued", live, len(times), HINT_WINDOW)
    if lane not in window["armed"]:
        window["armed"].add(lane)

        def fire():
            with _GUARD:
                if _WINDOWS.get(key) is not window:
                    return  # a new attempt or a rearm since
                window["armed"].discard(lane)
            _schedule(root, wolt, lane=lane)
        _timer(max(1.0, times[-HINT_CAP] + HINT_WINDOW - now), fire)
    return "capped"


def _hint_sent(root: str, wolt: str, live: str, attempt: str | None, lane: str | None, span: tuple[int, int],
               mark: int) -> None:
    """A hint reached the attempt and covers every seq up to mark: one more in a row, and the next
    waits twice as long. The count starts over when the lane was not stuck."""
    key = (root, wolt, live)
    with _GUARD:
        entry = _REPEATS.get(key)
        if not _stuck(entry, attempt, lane, span):
            entry = _REPEATS[key] = {"attempt": attempt, "oldest": {lane: span[0]}, "count": 0, "armed": False,
                                     "told": set()}
        entry["seq"], entry["count"] = mark, entry["count"] + 1
        window = _WINDOWS.get(key)
        if window is None or window["attempt"] != attempt:
            window = _WINDOWS[key] = {"attempt": attempt, "times": [], "armed": set(), "warned": False}
        window["times"].append(_clock())
        window["seq"] = mark
        entry["next_at"] = _clock() + min(REPEAT_HINT_BASE * 2 ** (entry["count"] - 1), REPEAT_HINT_CAP)


def _forget_hints(root: str, wolt: str, windows: bool = False) -> None:
    """The wolt's counts start over. windows: its hint windows too, and not only those that ran out."""
    with _GUARD:
        for key in [k for k in _REPEATS if k[:2] == (root, wolt)]:
            del _REPEATS[key]
        for key in [k for k, window in _WINDOWS.items() if k[:2] == (root, wolt)
                    and (windows or not window["times"] or _clock() - window["times"][-1] >= HINT_WINDOW)]:
            del _WINDOWS[key]


def _later(root: str, wolt: str, lane: str | None) -> bool:
    """A lane that waits on nothing that will call back is looked at again: RECHECKS times,
    RECHECK seconds apart, then SLOW_LOOKS more, SLOW seconds apart and doubling up to
    SLOW_CAP. One timer per lane. False once, when the quick looks are spent: the caller says
    so, once, and the slow looks go on quietly. When they are spent too, the budget starts
    over and the lane waits for the next wake."""
    key = (root, wolt, lane)
    with _GUARD:
        tries = _RECHECKS.get(key, 0)
        if tries >= RECHECKS + SLOW_LOOKS:
            _RECHECKS.pop(key, None)
            return True  # already said; nothing more is armed
        _RECHECKS[key] = tries + 1
        first_slow = tries == RECHECKS
        if key in _TIMERS:
            return not first_slow
        _TIMERS.add(key)

    def fire():
        with _GUARD:
            _TIMERS.discard(key)
        _schedule(root, wolt, lane=lane)
    _timer(RECHECK if tries < RECHECKS else min(SLOW * 2 ** (tries - RECHECKS), SLOW_CAP), fire)
    return not first_slow


def _unready(root: str, wolt: str, lane: str | None, upto: int | None, session: str | None = None) -> None:
    """The lane's rechecks are spent with nothing confirmed: said once, to the senders and
    the owner, and the mail stays queued. Mail a wake already answered gets no second line."""
    _notice(root, wolt, "queued_not_ready", lane)
    _answer(root, wolt, "queued_not_ready", session=session, reason="queued_not_ready", lane=lane, upto=upto)


def _timer(delay: float, fire) -> None:
    timer = threading.Timer(delay, fire)
    timer.daemon = True
    timer.start()


def _rested(root: str, wolt: str, lane: str | None) -> None:
    """The lane got somewhere: its recheck budget starts over."""
    with _GUARD:
        _RECHECKS.pop((root, wolt, lane), None)


def _named(store, registry, wolt: str, name: str, facts: dict,
           work: dict | None = None) -> tuple[str | None, str | None, str | None]:
    """Mail for one session. Returns (how, what, live): the session to hint when it is
    running; ("resume", name) once reserved in its own lane, when it rests and may be
    resumed; (None, None) while its resume settles; else ("blocked", why): the mail stays
    queued for it, and no other session is hinted, resumed or started in its place. why is
    launch_unknown, session_unreachable, or the store's code for a session that can no
    longer take mail (a stop that came after the admission)."""
    with _GUARD:
        if (str(store.root), name) in _RESUMING:
            return None, None, None  # a worker of ours is resuming it right now
    record = registry.get(name, wolt=wolt, check_alive=False)  # the stored status, not "orphaned"
    revive = facts["wake"].get("revive")  # the owner's message brought this conversation back (Store._revival)
    if not record:
        if revive != "start":
            return "blocked", "session_unknown", None
        if (held := _launching(str(store.root), wolt, registry.records(wolt=wolt))) is not None:
            return (None, None, None) if held else ("blocked", "launch_unknown", None)
        return _fresh(store, wolt, name, facts, work)
    status, reserved = record.get("status"), facts["wake"].get("reserved")
    if status == "running" and not record.get("launching"):
        if _unreachable(record):
            return "blocked", "session_unreachable", None
        if _gone(registry, wolt, name):
            if reserved and not _due(reserved):
                return None, None, None  # resumed for this mail, its agent not up yet: its ready pickup hints
            return "blocked", "session_unreachable", None  # kept for it: its settle or a rearm tries again
        return None, None, name  # an inconclusive probe is the transport's to judge, under its own gate
    if (held := _launching(str(store.root), wolt, registry.records(wolt=wolt))) is not None:
        return (None, None, None) if held else ("blocked", "launch_unknown", None)
    if _resumable(record) or (revive == "resume" and status in ("stopped", "resting", "orphaned")
                              and sessions.stop_seen(record) == facts["wake"].get("seen")  # no stop since
                              and sessions.stored_resume_id(record) and not record.get("resume_failed")):
        store.set_wake(wolt, {**_kept(facts["wake"]), "reserved": {"session": name, "at": int(time.time())}}, name)
        return "resume", name, None
    if status in (sessions.STOPPING, "stopped", "archived") or status == "resting" and record.get("wake_inhibit"):
        return "blocked", "session_stopped", None
    return "blocked", "session_unresumable" if status == "resting" else "session_ended", None


def _claim_native(registry, live: str, wolt: str, fresh: dict) -> str:
    """A native codex attempt's thread, reported by its own engine, becomes the session's
    conversation before any hint relies on it (sessions.claim_native_id); "accepted" when
    there is none to adopt yet."""
    import sqlite3

    import native_adapters
    if (fresh.get("native") or {}).get("kind") not in ("codex-app-server", "antigravity-agentapi"):
        return "accepted"
    status, _, ready = native_adapters.state(fresh)
    if status != "ready" or not (found := (ready or {}).get("session_id")):
        return "accepted"  # nothing to adopt yet: deliver judges the rest
    if sessions.stored_resume_id(fresh) == found and not sessions.claim_stale(fresh, fresh):
        return "accepted"  # already this attempt's conversation: no write
    try:
        return sessions.claim_native_id(registry, live, wolt, fresh, found)
    except sqlite3.IntegrityError:  # another session owns that conversation
        return "refused"


def _mode(record: dict) -> str | None:
    """The transport this attempt recorded; a legacy record with a locator is native."""
    mode = record.get("inbox_adapter")
    return mode if mode in ("paste", "native") else "native" if record.get("native") else None


def _boot_waiting(record: dict) -> bool:
    """True while a session still has a pending boot prompt within deliver_boot_prompt's window."""
    return sessions._boot_waiting(record)


def _waiting_for_boot(record: dict, code: str) -> bool:
    """True while a pending wait is still inside an active boot-prompt or startup grace window."""
    if _boot_waiting(record):
        return True
    # not_ready_wait without pending_boot_prompt is already time-bounded in native_adapters.deliver.
    return code == "not_ready_wait" and not (record.get("pending_boot_prompt") or "").strip()


def _native_ready(record: dict) -> bool:
    """True once this native attempt's ready.json is published and usable."""
    try:
        import native_adapters
    except ImportError:
        return False
    return native_adapters.state(record)[0] == "ready"


def _paste(store, registry, wolt: str, record: dict, lane: str | None = None) -> tuple[str | None, str]:
    """Paste mode: wait for input and for quiet, outside every lock; then re-read who the
    mail is from and hand the hint to sessions.hint_live_agent, which checks the session
    again under the locks."""
    if _boot_waiting(record):
        return "pending", "boot_pending"
    harness = sessions.resolve_harness(record.get("harness"))
    agy_native = (_mode(record) == "native"
                  and (record.get("native") or {}).get("kind") == "antigravity-agentapi")
    if agy_native:
        abort = lambda: _native_ready(record)
        ready = sessions._await_input_ready(record, harness, abort=abort)
        if ready is None:
            return ("pending", "native_ready") if abort() else ("pending", "not_ready")
    elif sessions._await_input_ready(record, harness) is None:
        return "pending", "not_ready"
    _quiet(sessions.RuntimeHandle.from_record(record).tmux_session_name)
    if agy_native and _native_ready(record):
        return "pending", "native_ready"
    facts = store.wake_facts(wolt, lane)  # the last chance to read it, before the paste
    if not facts or not facts["open"] or not facts["queued"]:
        return "pending", "taken"
    return sessions.hint_live_agent(registry, record, hint_text(registry.wolts_dir, record, facts))


def hint_text(root, record: dict, facts: dict) -> str:
    """The hint for this attempt. The first one to reach an attempt a bare relaunch marked
    (sessions._teams_due) says where the wolt stands now: one current "Your teams" block first."""
    return _with_teams(root, record, HINT.format(sender=_sender(facts), nonce=uuid.uuid4().hex[:8]))


def _with_teams(root, record: dict, hint: str) -> str:
    due = record.get("teams_due")
    teams = sessions._boot_teams(record, TEAMS_BYTES, root) if due and due == record.get("attempt") else ""
    return f"{teams}\n\n{hint}" if teams else hint


def _teams_shown(registry, live: str, wolt: str, seen: dict) -> None:
    """The attempt's due Teams block went out with this hint: later hints are plain. Best effort,
    after the outcome is recorded: if this write fails, the next hint shows the block again."""
    if seen.get("teams_due"):
        try:
            with registry.edit(live, wolt=wolt) as current:
                if current is not None and current.get("teams_due") == seen.get("attempt"):
                    current.pop("teams_due")
        except (sqlite3.Error, OSError) as exc:  # the lodge database, busy or unreachable
            log.info("inbox hint for %s via %s: teams mark left (%s)", wolt, live, type(exc).__name__)


def _quiet(tmux_name: str, clock=time.monotonic, now=time.time, sleep=time.sleep) -> None:
    """Return once tmux says nobody typed in the session for QUIET seconds, or at QUIET_CAP from
    now, one deadline: keys meanwhile never extend it. Unknown activity (no answer, no such
    session) waits; each probe gets only the time left. session_activity is coarse: it counts
    a client attaching, and an idle composer may still hold a draft."""
    deadline = clock() + QUIET_CAP
    while (left := deadline - clock()) > 0:
        try:
            stamp = sessions._runtime().last_keys(timeout=max(0.1, left)).get(tmux_name)
        except Exception:
            stamp = None
        if stamp is not None and now() - stamp >= QUIET:
            return
        sleep(max(0.0, min(0.5, deadline - clock())))


def _sender(facts: dict) -> str:
    """" from your human, pal-a": who the queued mail is from, never what it says. The owner
    always first and never counted in "and N more"; other names only in the wolt-name charset."""
    names = [re.sub(r"[^A-Za-z0-9_-]", "-", name)[:64] for name in facts.get("senders") or []]
    more = f" and {len(names) - SENDERS} more" if len(names) > SENDERS else ""
    names = (["your human"] if facts.get("human") else []) + names[:SENDERS]
    return f" from {', '.join(names)}{more}" if names else ""


def _resumable(record: dict | None) -> bool:
    return bool(record and record.get("status") == "resting" and sessions.stored_resume_id(record)
                and not record.get("wake_inhibit")  # a conversation the owner stopped is never auto-resumed
                and not record.get("resume_failed"))  # nor one whose resume failed for certain


def _gone(registry, wolt: str, name: str) -> bool:
    """A running record whose agent is confirmed gone (no tmux, or no agent process in it).
    An undetermined probe is not gone."""
    return (registry.get(name, wolt=wolt) or {}).get("agent_alive") is False


def _live(registry, wolt: str, name: str | None) -> str | None:
    record = registry.get(name, wolt=wolt) if name else None
    return name if record and record.get("status") == "running" and record.get("alive") else None


def _start(store, registry, wolt: str, facts: dict, work: dict | None = None) -> tuple[str | None, str | None]:
    """The wolt's own mail, no live session: wait for an unresolved launch or a reserved
    session still settling, then reserve the newest unmarked resting session to resume,
    or start one, in the wolt's own mode. Returns (how, what):
    ("blocked", launch_unknown or not_startable), ("resume", the session to resume
    after the lock), ("started", its name), or (None, None) while it waits."""
    wake, reserved = facts["wake"], facts["wake"].get("reserved")
    records = registry.records(wolt=wolt)
    if (held := _launching(str(store.root), wolt, records)) is not None:
        # an unresolved launch of this agent, whoever made it, may still start
        return (None, None) if held else ("blocked", "launch_unknown")
    resting = [r for r in records if _resumable(r)]
    if reserved:
        record = registry.get(reserved["session"], wolt=wolt, check_alive=False) or {}
        status = record.get("status")
        if status == sessions.STOPPING or status == "running" and not _unreachable(record):
            return None, None  # still settling: kept as it is
    keep = _kept(wake)
    if resting:  # its own conversation, in its own mode: resumed after the lock, without a prompt
        name = max(resting, key=lambda r: r.get("last_activity") or 0)["name"]
        store.set_wake(wolt, {**keep, "reserved": {"session": name, "at": int(time.time())}})
        return "resume", name
    name = sessions.session_name(wolt)
    store.set_wake(wolt, {**keep, "reserved": {"session": name, "at": int(time.time())}})
    chats = wake.get("chats", {})  # owner mail from a chat: the session answers there, as before the inbox
    owner = [chats[str(m["seq"])] for m in facts["unanswered"] if m["human"] and chats.get(str(m["seq"]))]
    routing = _routing(store.root, owner[-1]) if owner else None
    try:  # any mail starts the wolt in its own recorded mode, as Telegram did before the inbox
        _effect(work)
        sessions.start_session(wolt=wolt, prompt=START.format(sender=_sender(facts)), name=name, **({"routing": routing} if routing else {}))
    except (PermissionError, ValueError, sessions.HarnessNotInstalled) as exc:
        return "blocked", _inhibit(store, wolt, {**keep, "detail": str(exc)[:200]}, "not_startable")
    return "started", name


def _fresh(store, wolt: str, name: str, facts: dict,
           work: dict | None = None) -> tuple[str | None, str | None, str | None]:
    """The session an owner's message was readdressed to (revive "start") does not exist
    yet: started under exactly that name, for this lane's mail only, on the chat it came
    from. Its START prompt is its hint."""
    wake = facts["wake"]
    store.set_wake(wolt, {**_kept(wake), "reserved": {"session": name, "at": int(time.time())}}, name)
    chats = wake.get("chats", {})
    owner = [chats[str(m["seq"])] for m in facts["unanswered"] if m["human"] and chats.get(str(m["seq"]))]
    routing = _routing(store.root, owner[-1]) if owner else None
    try:
        _effect(work)
        sessions.start_session(wolt=wolt, prompt=START.format(sender=_sender(facts)), name=name,
                               **({"routing": routing} if routing else {}))
    except (PermissionError, ValueError, sessions.HarnessNotInstalled) as exc:
        log.warning("inbox wake could not start %s: %s", name, exc)
        return "blocked", "not_startable", None
    return "started", name, None


def _effect(work: dict | None) -> None:
    """The launcher is about to be called: from here an exception no longer says that nothing
    happened (a session may have been published before it), so the wake's failure is not
    answered as one (_crashed): the lane is looked at again and the registry says."""
    if work is not None:
        work["effect"] = True


def _launching(root: str, wolt: str, records: list[dict]) -> bool | None:
    """None: no launch of the agent is unresolved. True: each one is a resume of ours still
    in flight, so the lane waits and gets a pass when it ends (_DEFERRED). False: one is
    somebody else's or lost: launch_unknown."""
    launching = [r["name"] for r in records if r.get("launching")]
    if not launching:
        return None
    with _GUARD:
        if all((root, name) in _RESUMING for name in launching):
            _DEFERRED.add((root, wolt))
            return True
    return False


def _routing(root, chat: dict) -> dict | None:
    """The routing chat_lodge gave a session it started for a chat: the connector and the
    chat's own route, so notify's exact binding keeps its reply footer."""
    try:
        import connector_registry
        return {"adapter": chat["adapter"],
                **connector_registry.spec(chat["adapter"], root).codec.canonical(str(chat["chat"]))}
    except Exception:
        log.exception("inbox wake: no routing for a %s chat", chat.get("adapter"))
        return None


def _due(reserved: dict) -> bool:
    """A reservation no longer worth waiting for: its resume failed with the outcome unknown,
    or it was made SETTLE seconds ago."""
    return bool(reserved.get("failed")) or time.time() - reserved.get("at", 0) >= SETTLE


def _overdue(registry, wolt: str, wake: dict) -> str | None:
    """The reserved session resolve_active_session did not find live (its agent is not in the
    process table yet, or no longer), still running, once it is due: it is hinted on the live
    path. A stopping session and an unresolved launch are still waited for (_start)."""
    reserved = wake.get("reserved") or {}
    if not reserved.get("session") or not _due(reserved):
        return None
    record = registry.get(reserved["session"], wolt=wolt, check_alive=False) or {}
    return reserved["session"] if record.get("status") == "running" and not record.get("launching") else None


def _unreachable(record: dict | None) -> bool:
    """This attempt of the session was found unable to take any hint (_mark_unreachable)."""
    return bool(record) and "hint_unreachable" in record and record["hint_unreachable"] == record.get("attempt")


def _reachable(registry, wolt: str) -> str | None:
    """resolve_active_session's choice among the live sessions that can still be hinted."""
    alive = [r for r in registry.list(alive_only=True, wolt=wolt) if not _unreachable(r)]
    alive.sort(key=lambda r: (r.get("last_activity") or 0, r.get("created_at") or 0), reverse=True)
    return alive[0]["name"] if alive else None


def _mark_unreachable(root, registry, wolt: str, live: str, wake: dict, fresh: dict) -> bool:
    """The transport found no rewake endpoint at all on a due reserved session (no_native: e.g. a
    resume that failed partway left it running with native None): that attempt is never hinted
    or waited for again, if the record is still the one the hint was fenced on. Any other
    unavailability (a ready file unreadable for a moment) gives nothing up. A new attempt
    clears it."""
    reserved = wake.get("reserved") or {}
    if live != reserved.get("session") or not _due(reserved):
        return False
    with lifecycle.agent_lock(root, wolt), registry.edit(live, wolt=wolt) as current:
        if not current or current.get("launching") or any(
                current.get(k) != fresh.get(k) for k in ("attempt", "status", "native")):
            return False
        current["hint_unreachable"] = fresh.get("attempt")
    return True


def _reserve(root, wolt: str, name: str, lane: str | None = None, **mark) -> None:
    """Mark the lane's reservation (failed: due at once), only while `name` is still the
    one reserved. A new reservation replaces it, marks and all."""
    with lifecycle.agent_lock(root, wolt):
        store = inbox.Store(root, inbox.LIMITS)
        wake = (store.wake_facts(wolt, lane) or {}).get("wake") or {}
        if (wake.get("reserved") or {}).get("session") == name:
            store.set_wake(wolt, {**wake, "reserved": {**wake["reserved"], **mark}}, lane)


def _judge_failed_resume(root, registry, wolt: str, name: str) -> None:
    """A resume that failed DEFINITELY (nothing launched: the session is still resting,
    or its new tmux was refused) marks that conversation not auto-resumable, so the next
    wake resumes another or starts one. An UNKNOWN outcome (a launch still marked, or one
    that started) is left alone: it holds, with no second worker."""
    with lifecycle.agent_lock(root, wolt):
        if any(r.get("launching") for r in registry.records(wolt=wolt)):
            return
        with registry.edit(name, wolt=wolt) as current:
            if current and current.get("status") in ("resting", "stopped"):
                current["resume_failed"] = True


def _kept(wake: dict) -> dict:
    """What a reset of the wake state keeps: the answered mail and its outcomes (Store.set_wake
    keeps what admission recorded)."""
    return {k: wake[k] for k in ("answered", "outcomes") if k in wake}


def _answer(root, wolt: str, how: str | None = None, *, session=None, reason=None, hinted=None,
            lane: str | None = None, upto: int | None = None) -> None:
    """Every message of the lane no wake answered yet is answered now (one a reader already took: "hinted"
    to that reader's session) and recorded in the wake state's outcomes, under the lock; then
    the owner gets exactly one line per human message (inbox_notice.outcome), never retried,
    each on the chat it came from. how None: only those a reader
    already took. A human message waits until its admission's route is recorded. hinted: also
    record the hint this attempt had. upto: the last message the wake read; mail admitted
    after it is another wake's to answer. A session's lane that is blocked, or any lane whose
    hints are spent, also tells, once per reason, the mail answered earlier that still waits
    for it. Never raises."""
    try:
        store = inbox.Store(root, inbox.LIMITS)
        with lifecycle.agent_lock(root, wolt):
            facts = store.wake_facts(wolt, lane)
            if not facts:
                return
            wake = {**facts["wake"], **({"hinted": hinted} if hinted else {})}
            chats = dict(wake.get("chats", {}))
            seen = [m for m in facts["unanswered"] if upto is None or m["seq"] <= upto]
            mail = list(itertools.takewhile(lambda m: (how or m["session"]) and (
                not m["human"] or str(m["seq"]) in chats), seen))
            done = [("hinted", m["session"], None) if m["session"] else (how, session, reason) for m in mail]
            if mail:
                wake["answered"] = mail[-1]["seq"]
            if (lane is not None or reason == "no_progress") and how == "blocked" and wake.get("stuck") != reason:
                # mail a wake already answered (its session was hinted) that still waits for a
                # session now unable to take it: told once more, once per reason
                stuck = [m for m in facts["waiting"] if m["seq"] <= facts["wake"].get("answered", -1)]
                mail, done = stuck + mail, [(how, session, reason)] * len(stuck) + done
                wake["stuck"] = reason
            elif how in ("hinted", "resumed", "started"):
                wake.pop("stuck", None)
                if wake.get("revive"):
                    wake["revive"] = None  # done: Store.set_wake drops the order
            if mail:
                wake["outcomes"] = (wake.get("outcomes", []) + [  # the last OUTCOMES, for a sender who waits
                    {"seq": m["seq"], "how": h, **({"session": s} if s else {"reason": r})}
                    for m, (h, s, r) in zip(mail, done)])[-OUTCOMES:]
            if wake != facts["wake"]:
                store.set_wake(wolt, wake, lane)
        human = [(m["seq"], (*d, chats.get(str(m["seq"])))) for m, d in zip(mail, done) if m["human"]]
        if human:
            import inbox_notice
            for (h, sess, r, chat), group in itertools.groupby(human, lambda pair: pair[1]):
                inbox_notice.outcome(root, wolt, seqs=[seq for seq, _ in group], how=h, session=sess,
                                     reason=r, chat=chat)
    except Exception:
        log.exception("inbox answer for %s failed", wolt)


def _crashed(root, wolt: str, reason: str, exc: Exception) -> None:
    """A lane's wake ended in an exception. Known to have done nothing (it failed before any
    resume or hint began): its mail up to the wake's bound is answered with the failure.
    After an effect began, the exception says nothing about whether the session was reached:
    nothing is answered, and the lane is looked at again, where the session's attempt, a
    claim or an ack say what happened. One that names no lane or bound (it failed outside
    every lane) answers nothing: boot or the next wake finds the work."""
    lane, upto = getattr(exc, "lane", EVERY), getattr(exc, "upto", None)
    if lane == EVERY or upto is None:
        return
    if getattr(exc, "effect", False):
        if not _later(root, wolt, lane):
            _unready(root, wolt, lane, upto)
    else:
        _failed(root, wolt, reason, lane, upto)


def _failed(root, wolt: str, reason: str, lane: str | None, upto: int | None = None) -> None:
    """The senders and the owner are told a lane's mail (up to upto) could not be woken for."""
    _notice(root, wolt, reason, lane)
    _answer(root, wolt, "error", reason=reason, lane=lane, upto=upto)


def _inhibit(store, wolt: str, wake: dict, reason: str) -> str:
    store.set_wake(wolt, {**wake, "inhibited": reason})
    return reason


def _notice(root, wolt: str, reason: str, lane: str | None = None) -> None:
    """Mail cannot wake the wolt, or the session it is for: inbox_notice tells the agents
    whose mail in that lane waits (the owner's line is _answer's). Never raises."""
    try:
        import inbox_notice
        inbox_notice.notice(root, wolt, reason, owner=False, session=lane)
    except Exception:
        log.exception("inbox sender notice for %s failed", wolt)


def _deliver(record: dict | None, hint: str) -> tuple[str, str]:
    try:
        import native_adapters
    except ImportError:
        return "unavailable", "no_adapters"
    return native_adapters.deliver(record or {}, hint)
