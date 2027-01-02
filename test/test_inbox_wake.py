"""The agent lifecycle lock, the launch marker and its publication, and the inbox
wake (lifecycle.py, sessions.py, inbox_wake.py): real lodge.db, real flock, a
fake tmux and a fake native transport."""

import json
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import pytest

from inbox_support import limits, rows, wolt

import inbox
import inbox_wake
import lifecycle
import sessions
from session_runtime import RuntimeHandle

LOCK = lifecycle._HELD


def held(root, name="pal"):
    """True while this thread holds the agent's lifecycle lock."""
    key = str(Path(root) / ".space" / "run" / "lifecycle" / f"{name}.lock")
    return bool(LOCK.__dict__.get("counts", {}).get(key))


@pytest.fixture
def lodge(tmp_path, monkeypatch):
    """A lodge with the inbox on, the wolt pal (auto policy), a fake tmux and transport."""
    (tmp_path / ".space").mkdir()
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "external")  # auto policy, whatever ran before
    (tmp_path / "woltspace.json").write_text(json.dumps({"inbox": {"enabled": True, "native_hints": True}}))
    wolt(tmp_path, "pal")
    for module, attr in ((sessions, "WOLTS_DIR"),):
        monkeypatch.setattr(module, attr, tmp_path)
    # no real recheck timer outlives its test (the timers fixture holds them to fire by hand)
    monkeypatch.setattr(inbox_wake, "_timer", lambda delay, fire: None)
    for table in (inbox_wake._RECHECKS, inbox_wake._TIMERS, inbox_wake._HINTS):
        table.clear()
    calls = types.SimpleNamespace(spawned=[], stopped=[], delivered=[], prepared=[], retired=[])

    def spawn(name, cwd, command):
        record = sessions.SessionRegistry(tmp_path).get(name, check_alive=False)
        calls.spawned.append((name, dict(record.get("launching") or {}), held(tmp_path)))
        return RuntimeHandle(woltspace_session_id=name, tmux_session_name=name, pane_id="%1")

    monkeypatch.setattr(sessions, "_tmux_spawn", spawn)
    monkeypatch.setattr(sessions, "_tmux_stop", lambda data: calls.stopped.append(data) or True)
    monkeypatch.setattr(sessions, "_tmux_alive", lambda data: True)
    monkeypatch.setattr(sessions, "harness_install_problem", lambda *a, **k: None)
    monkeypatch.setattr(sessions, "ensure_site", lambda wolt: None)
    monkeypatch.setattr(sessions, "get_tunnel_url", lambda: "")
    native = types.SimpleNamespace(
        prepare=lambda root, name, harness, attempt: calls.prepared.append(attempt) or {
            "kind": harness, "addr": str(root / ".space" / name / attempt), "attempt": attempt},
        retire=lambda locator: calls.retired.append(locator["attempt"]),
        deliver=lambda record, hint: calls.delivered.append((record.get("name"), hint, held(tmp_path)))
        or ("submitted", "ok"))
    monkeypatch.setitem(sys.modules, "native_adapters", native)
    lodge = types.SimpleNamespace(root=tmp_path, calls=calls, registry=sessions.SessionRegistry(tmp_path),
                                  store=inbox.Store(tmp_path, limits()))
    monkeypatch.setattr(inbox, "LIMITS", limits())
    return lodge


def record(lodge, name):
    return lodge.registry.get(name, check_alive=False)


# -- the lock -------------------------------------------------------------------

def test_the_lock_is_reentrant_and_another_process_waits_for_it(lodge):
    holder = ("import fcntl, os, sys, time; fd = os.open(sys.argv[1], os.O_RDWR);"
              " fcntl.flock(fd, fcntl.LOCK_EX); print('held', flush=True); time.sleep(30)")
    with lifecycle.agent_lock(lodge.root, "pal"):
        with lifecycle.agent_lock(lodge.root, "pal"):
            assert held(lodge.root)
        assert held(lodge.root)
    assert not held(lodge.root)
    path = lodge.root / ".space" / "run" / "lifecycle" / "pal.lock"
    other = subprocess.Popen([sys.executable, "-c", holder, str(path)], stdout=subprocess.PIPE, text=True)
    try:
        assert other.stdout.readline().strip() == "held"
        with pytest.raises(lifecycle.LifecycleBusy):
            with lifecycle.agent_lock(lodge.root, "pal", wait=0.3):
                pass
        with lifecycle.agent_lock(lodge.root, "nunu", wait=0.3):  # per agent
            pass
    finally:
        other.kill()
        other.wait()
    with lifecycle.agent_lock(lodge.root, "pal", wait=0.3):
        pass


def test_a_child_started_under_the_lock_does_not_keep_it(lodge):
    with lifecycle.agent_lock(lodge.root, "pal"):
        child = subprocess.Popen(["sleep", "30"])
    try:
        probe = subprocess.run([sys.executable, "-c", (
            "import fcntl, os, sys; fd = os.open(sys.argv[1], os.O_RDWR);"
            " fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)"),
            str(lodge.root / ".space" / "run" / "lifecycle" / "pal.lock")], timeout=10)
        assert probe.returncode == 0
    finally:
        child.kill()
        child.wait()


# -- the launch marker and its publication ----------------------------------------

def test_a_start_marks_the_attempt_before_the_spawn_and_publishes_it_in_one_write(lodge):
    started = sessions.start_session(wolt="pal", prompt="hi", name="pal-a-b-c")
    (name, marker, locked), = lodge.calls.spawned
    assert name == started["name"] == "pal-a-b-c" and locked
    assert marker["attempt"] and marker["native"]["attempt"] == marker["attempt"]
    assert Path(marker["native"]["addr"]).parent.name == name
    data = record(lodge, name)
    assert "launching" not in data and data["attempt"] == marker["attempt"]
    assert data["native"] == marker["native"] and data["runtime"]["pane_id"] == "%1"


def test_publication_needs_the_exact_attempt(lodge):
    sessions.start_session(wolt="pal", name="pal-a-b-c")
    attempt = sessions.mark_launching(lodge.registry, "pal-a-b-c", "pal", "claude", "native")
    assert not sessions.publish_runtime(lodge.registry, "pal-a-b-c", "pal", "other", {"x": 1})
    assert record(lodge, "pal-a-b-c")["launching"]["attempt"] == attempt
    assert sessions.publish_runtime(lodge.registry, "pal-a-b-c", "pal", attempt, {"x": 1})
    assert not sessions.publish_runtime(lodge.registry, "pal-a-b-c", "pal", attempt, {"y": 2})
    assert record(lodge, "pal-a-b-c")["runtime"] == {"x": 1}


def test_with_the_inbox_off_there_is_no_locator_and_the_command_is_unchanged(lodge, monkeypatch):
    (lodge.root / "woltspace.json").write_text("{}")
    sessions.start_session(wolt="pal", name="pal-a-b-c")
    assert lodge.calls.spawned[0][1] == {} and "native" not in record(lodge, "pal-a-b-c")  # no marker at all
    assert not lodge.calls.prepared


@pytest.fixture
def unresolved(lodge, monkeypatch):
    """A start whose spawn never returned: the attempt stays marked."""
    def lost(name, cwd, command):
        raise subprocess.TimeoutExpired("tmux", 10)
    monkeypatch.setattr(sessions, "_tmux_spawn", lost)
    monkeypatch.setattr(sessions, "_tmux_exists", lambda where: None)  # tmux did not answer either
    with pytest.raises(subprocess.TimeoutExpired):
        sessions.start_session(wolt="pal", name="pal-a-b-c")
    assert record(lodge, "pal-a-b-c")["launching"]
    return "pal-a-b-c"


@pytest.mark.parametrize("end", [sessions.stop_session, sessions.archive_session, sessions.delete_session])
def test_an_unresolved_launch_is_cleaned_up_but_never_settled(lodge, unresolved, end):
    before = record(lodge, unresolved)
    with pytest.raises(lifecycle.LifecycleUnknown):
        end(unresolved)
    assert lodge.calls.stopped  # the cleanup was still attempted
    after = record(lodge, unresolved)
    assert after["status"] == before["status"] == "running" and after["launching"] == before["launching"]


def test_no_reaper_adoption_or_relaunch_settles_an_unresolved_launch(lodge, unresolved, monkeypatch):
    monkeypatch.setattr(sessions, "_tmux_sessions", lambda: set())
    assert lodge.registry.reconcile() == []
    report = lodge.registry.adopt_runtime_sessions()
    assert {"session": unresolved, "wolt": "pal", "reason": "unresolved launch"} in report["unchanged"]
    seen = record(lodge, unresolved)
    assert sessions.stop_and_settle(lodge.registry, unresolved, seen, lambda s: True,
                                    lambda r: r.update(status="stopped"), wolt="pal") is None
    with pytest.raises(sessions.ResumeFailed, match="unresolved launch"):
        with sessions._relaunch(lodge.registry, unresolved, "pal", "claude"):
            pass
    assert record(lodge, unresolved)["status"] == "running" and record(lodge, unresolved)["launching"]


def test_a_relaunch_is_a_new_attempt_and_its_wait_runs_after_the_lock(lodge, monkeypatch):
    first = sessions.start_session(wolt="pal", name="pal-a-b-c")["name"]
    old = record(lodge, first)
    waits = []
    monkeypatch.setattr(sessions, "_tmux_alive", lambda data: False)
    monkeypatch.setattr(sessions, "_await_agent", lambda *a, **k: waits.append(held(lodge.root)) or True)
    lodge.registry.update(first, harness_session_id="conv-1")
    assert sessions.resume_session(first)["status"] == "respawned"
    new = record(lodge, first)
    assert new["attempt"] != old["attempt"] and new["native"]["attempt"] == new["attempt"]
    assert lodge.calls.retired == [old["attempt"]]  # retired before the replacement
    assert lodge.calls.spawned[-1][2] and waits == [False]


def test_stop_retires_the_locator_before_tmux_stops(lodge, monkeypatch):
    name = sessions.start_session(wolt="pal", name="pal-a-b-c")["name"]
    order = []
    monkeypatch.setattr(sessions, "_tmux_stop", lambda data: order.append(("stop", list(lodge.calls.retired))))
    sessions.stop_session(name)
    assert order == [("stop", [record(lodge, name).get("attempt")])]
    assert record(lodge, name)["status"] == "stopped" and "native" not in record(lodge, name)


# -- the wake ---------------------------------------------------------------------

@pytest.fixture
def wake(lodge, monkeypatch):
    """The wake's view of sessions, controlled: live session and fake starts."""
    state = types.SimpleNamespace(live=None, starts=[])

    def start(**kw):
        state.starts.append((kw, held(lodge.root)))
        sessions.SessionRegistry(lodge.root).create(kw["name"], wolt=kw["wolt"])
        sessions.SessionRegistry(lodge.root).update(kw["name"], attempt="a1", runtime={"x": 1})
        return {"name": kw["name"]}
    monkeypatch.setattr(sessions, "resolve_active_session", lambda wolt, registry=None: state.live)
    monkeypatch.setattr(sessions, "start_session", start)
    return state


def mail(lodge, key="k1", to="pal", human=True, route=None):
    return lodge.store.admit("telegram", key, to, "hello", human=human, route=route)


def wake_state(lodge):
    return json.loads(rows(lodge.root, "SELECT wake FROM inbox_mailboxes WHERE wolt='pal'")[0][0] or "{}")


def test_no_session_reserves_and_starts_one_with_the_fixed_fetch_instruction(lodge, wake):
    mail(lodge)
    inbox_wake._wake(str(lodge.root), "pal")
    (kw, locked), = wake.starts
    assert locked and kw["prompt"] == inbox_wake.START.format(sender=" from your human") and "hello" not in kw["prompt"]
    assert wake_state(lodge)["reserved"]["session"] == kw["name"]
    assert rows(lodge.root, "SELECT state FROM inbox_messages") == [("queued",)]  # no claim, no ack


def test_a_live_session_gets_one_hint_after_the_lock_and_custody_is_unchanged(lodge, wake):
    mail(lodge)
    wake.live = "pal-live"
    lodge.registry.create("pal-live", wolt="pal")
    for result in ("submitted", "unknown", "failed", "unavailable", "pending"):
        lodge.calls.delivered.clear()
        inbox_wake._REPEATS.clear()  # each a first hint
        sys.modules["native_adapters"].deliver = (
            lambda record, hint, r=result: lodge.calls.delivered.append((record["name"], hint, held(lodge.root)))
            or (r, "x"))
        inbox_wake._wake(str(lodge.root), "pal")
        (name, hint, locked), = lodge.calls.delivered
        assert name == "pal-live" and not locked and "woltspace inbox fetch" in hint and "hello" not in hint
    assert not wake.starts
    assert rows(lodge.root, "SELECT state, body FROM inbox_messages") == [("queued", b"hello")]


@pytest.mark.parametrize("why", ["off", "nothing_queued", "archived"])
def test_nothing_happens_without_eligible_mail(lodge, wake, why):
    status = mail(lodge)
    if why == "off":
        (lodge.root / "woltspace.json").write_text("{}")
        inbox_wake.notify_admitted(lodge.root, status)
        time.sleep(0.2)
    else:
        if why == "nothing_queued":
            with sessions.lodge_db.write(lodge.root) as conn:
                conn.execute("UPDATE inbox_messages SET state='acknowledged', acked_at=?", (time.time(),))
        else:
            lodge.store.set_state("pal", "archived")
        inbox_wake._wake(str(lodge.root), "pal")
    assert not wake.starts and not lodge.calls.delivered


def test_a_burst_coalesces_into_one_wake_and_never_raises(lodge, monkeypatch):
    runs, gate = [], threading.Event()
    monkeypatch.setattr(inbox_wake, "_run", lambda root, wolt, once=False, lane=None: (runs.append(wolt), gate.wait(5)))
    statuses = [mail(lodge, f"k{i}") for i in range(8)]
    for status in statuses:
        inbox_wake.notify_admitted(lodge.root, status)
    gate.set()
    deadline = time.monotonic() + 5
    while inbox_wake._PENDING and time.monotonic() < deadline:
        time.sleep(0.05)
    assert runs == ["pal", "pal"]  # the one running, then one for everything that came meanwhile
    monkeypatch.setattr(inbox, "enabled", lambda root: 1 / 0)
    inbox_wake.notify_admitted(lodge.root, statuses[0])  # logged, never raised


def test_a_session_that_ended_without_an_ack_does_not_hold_later_mail(lodge, wake):
    mail(lodge, human=False)
    inbox_wake._wake(str(lodge.root), "pal")
    name = wake.starts[0][0]["name"]
    lodge.registry.update(name, status="completed")
    mail(lodge, "k2", human=False)
    inbox_wake._wake(str(lodge.root), "pal")  # all mail brings the wolt up
    assert len(wake.starts) == 2 and "inhibited" not in wake_state(lodge)


def test_progress_lets_the_next_mail_start_a_fresh_session(lodge, wake):
    mail(lodge)
    inbox_wake._wake(str(lodge.root), "pal")
    name = wake.starts[0][0]["name"]
    with sessions.lodge_db.write(lodge.root) as conn:
        conn.execute("INSERT INTO inbox_readers(hash, mailbox, session, created_at, acks)"
                     " VALUES (x'01', 1, ?, 0, 1)", (name,))
    lodge.registry.update(name, status="completed")
    mail(lodge, "k2")
    inbox_wake._wake(str(lodge.root), "pal")
    assert len(wake.starts) == 2 and "inhibited" not in wake_state(lodge)


@pytest.mark.parametrize("ending", ["stopped", "unresolved"])
def test_a_stop_does_not_hold_the_wolt_but_an_unresolved_launch_waits(lodge, wake, ending):
    mail(lodge, human=False)
    inbox_wake._wake(str(lodge.root), "pal")
    name = wake.starts[0][0]["name"]
    if ending == "stopped":
        sessions.stop_session(name)  # the owner's explicit stop: that conversation only
    else:
        lodge.registry.update(name, status="running", launching={"attempt": "a2"})
    mail(lodge, "k2", human=False)
    inbox_wake._wake(str(lodge.root), "pal")
    if ending == "stopped":
        assert len(wake.starts) == 2 and wake.starts[1][0]["name"] != name
    else:
        assert len(wake.starts) == 1 and "inhibited" not in wake_state(lodge)
        with pytest.raises(lifecycle.LifecycleUnknown):
            inbox_wake.rearm(lodge.root, "pal")


def test_a_policy_that_is_not_auto_inhibits_instead_of_starting(lodge, wake, monkeypatch):
    def refuse(**kw):
        raise PermissionError("not auto")
    monkeypatch.setattr(sessions, "start_session", refuse)
    mail(lodge)
    inbox_wake._wake(str(lodge.root), "pal")
    assert wake_state(lodge)["inhibited"] == "not_startable"


def test_boot_reconcile_wakes_every_agent_with_queued_mail(lodge, monkeypatch):
    woken = []
    monkeypatch.setattr(inbox_wake, "_schedule", lambda root, wolt, **k: woken.append(wolt))
    wolt(lodge.root, "nunu")
    mail(lodge)
    mail(lodge, "k2", "nunu")
    inbox_wake.reconcile(lodge.root)
    assert sorted(woken) == ["nunu", "pal"]


def test_rearm_is_refused_while_any_launch_of_the_agent_is_unresolved(lodge, unresolved):
    mail(lodge)
    with pytest.raises(lifecycle.LifecycleUnknown):
        inbox_wake.rearm(lodge.root, "pal")
    assert record(lodge, unresolved)["launching"]


# -- native wiring after publication, and definite launch failures ----------------

def test_the_child_prepares_after_publication_and_the_engine_gets_the_attempt(lodge, monkeypatch, tmp_path):
    """run-session.sh prepares in the child, after publish_runtime cleared the marker."""
    monkeypatch.delitem(sys.modules, "native_adapters")
    sessions.start_session(wolt="pal", name="pal-a-b-c")
    row = record(lodge, "pal-a-b-c")
    assert "launching" not in row and row["native"]["attempt"] == row["attempt"]
    command = sessions.prepare_session_command("pal-a-b-c", "spawn", "hi")
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "claude").write_text('#!/bin/sh\nenv | grep ^WOLTSPACE_NATIVE_ > "$OUT"; printf "%s\\n" "$@" >> "$OUT"\n')
    (fake / "claude").chmod(0o755)
    out = tmp_path / "engine.txt"
    subprocess.run(["bash", "-c", command], env={"PATH": f"{fake}:/usr/bin:/bin", "OUT": str(out)},
                   check=True, timeout=30)
    seen = out.read_text().splitlines()
    assert f"WOLTSPACE_NATIVE_ATTEMPT={row['attempt']}" in seen
    assert f"WOLTSPACE_NATIVE_DIR={row['native']['addr']}" in seen
    settings = Path(seen[seen.index("--settings") + 1])
    assert settings.parent == Path(row["native"]["addr"]) and settings.is_file()


def test_a_failed_new_session_is_a_definite_non_start(lodge, monkeypatch):
    def refused(name, cwd, command):
        raise subprocess.CalledProcessError(1, ["tmux", "new-session"])
    monkeypatch.setattr(sessions, "_tmux_spawn", refused)
    with pytest.raises(subprocess.CalledProcessError):
        sessions.start_session(wolt="pal", name="pal-a-b-c")
    row = record(lodge, "pal-a-b-c")
    assert "launching" not in row and (row["status"], row["stop_reason"]) == ("stopped", "launch_failed")
    assert lodge.calls.retired == lodge.calls.prepared  # its attempt is retired
    sessions.delete_session("pal-a-b-c")  # settles normally: nothing UNKNOWN left


def test_a_failed_resume_paste_keeps_the_prior_runtime_and_raises(lodge, monkeypatch):
    sessions.start_session(wolt="pal", name="pal-a-b-c")
    lodge.registry.update("pal-a-b-c", harness_session_id="conv-1")
    before = record(lodge, "pal-a-b-c")
    monkeypatch.setattr(sessions, "resolve_agent_handle", lambda *a, **k: None)
    monkeypatch.setattr(sessions, "_runtime", lambda: types.SimpleNamespace(handle_is_alive=lambda h: True))

    def broken(target, text, settle=0.0):
        raise subprocess.CalledProcessError(1, ["tmux", "paste-buffer"])
    monkeypatch.setattr(sessions, "_tmux_paste", broken)
    with pytest.raises(sessions.ResumeFailed, match="could not be pasted"):
        sessions.resume_session("pal-a-b-c")
    after = record(lodge, "pal-a-b-c")
    assert "launching" not in after and after["runtime"] == before["runtime"]
    assert after["status"] == before["status"] == "running" and "stop_reason" not in after
    assert len(lodge.calls.retired) == 2  # the old attempt before the paste, the failed one after


# -- a1c8ea5: hints despite an inhibition, once per attempt, human mail, owner notice ---------

@pytest.fixture
def notices(monkeypatch):
    """The owner's lines (outcome: how, seqs, session or reason, chat) and the senders' notices."""
    told = types.SimpleNamespace(lines=[], senders=[])
    monkeypatch.setitem(sys.modules, "inbox_notice", types.SimpleNamespace(
        notice=lambda root, wolt, reason, owner, session=None: told.senders.append((wolt, reason, owner)),
        outcome=lambda root, wolt, *, seqs, how, session=None, reason=None, chat=None:
        told.lines.append((how, seqs, session or reason, chat))))
    return told


def seqs(lodge):
    return [seq for seq, in rows(lodge.root, "SELECT seq FROM inbox_messages WHERE priority=0 ORDER BY seq")]


def test_an_inhibited_wolt_with_a_live_session_still_gets_its_hint(lodge, wake, notices):
    mail(lodge)
    lodge.store.set_wake("pal", {**wake_state(lodge), "inhibited": "not_startable"})
    lodge.registry.create("pal-live", wolt="pal")
    wake.live = "pal-live"
    inbox_wake._wake(str(lodge.root), "pal")
    assert [d[0] for d in lodge.calls.delivered] == ["pal-live"] and not wake.starts
    assert notices.lines == [("hinted", seqs(lodge), "pal-live", None)] and not notices.senders


def test_once_hints_each_attempt_once_and_retries_while_nothing_was_placed(lodge, wake):
    mail(lodge)
    lodge.registry.create("pal-live", wolt="pal")
    lodge.registry.update("pal-live", attempt="a1")
    wake.live = "pal-live"
    results = iter([("pending", "not_ready")] + [("submitted", "ok")] * 3)
    sys.modules["native_adapters"].deliver = lambda record, hint: (
        lodge.calls.delivered.append(record["attempt"]) or next(results))
    for _ in range(3):
        inbox_wake._wake(str(lodge.root), "pal", once=True)
    assert lodge.calls.delivered == ["a1", "a1"]  # retried after not_ready, then never again
    lodge.registry.update("pal-live", attempt="a2")  # a resume: a new attempt
    inbox_wake._wake(str(lodge.root), "pal", once=True)
    assert lodge.calls.delivered == ["a1", "a1", "a2"]
    mail(lodge, "k2")
    inbox_wake._wake(str(lodge.root), "pal")  # a new arrival hints regardless
    assert len(lodge.calls.delivered) == 4


@pytest.mark.parametrize("human", [True, False])
def test_any_mail_starts_the_wolt_in_its_own_mode_when_nothing_is_resumable(lodge, wake, human):
    mail(lodge, human=human)
    inbox_wake._wake(str(lodge.root), "pal")
    (kw, _), = wake.starts
    assert not kw.get("require_auto")  # its own recorded mode: never refused for not being auto


def test_the_owner_is_told_whenever_mail_neither_hints_nor_starts(lodge, wake, notices, monkeypatch):
    def refuse(**kw):
        raise PermissionError("prompt mode")
    monkeypatch.setattr(sessions, "start_session", refuse)
    mail(lodge, human=False)  # agent mail only: no owner line, its sender's notice
    inbox_wake._wake(str(lodge.root), "pal")
    assert notices.lines == [] and notices.senders == [("pal", "not_startable", False)]
    mail(lodge, "k2")
    inbox_wake._wake(str(lodge.root), "pal")  # not_startable, retried for the owner's mail, refused again
    inbox_wake._wake(str(lodge.root), "pal")  # a repeat wake, a resend, a ready call: no second line
    k2, = seqs(lodge)
    assert notices.lines == [("blocked", [k2], "not_startable", None)]
    mail(lodge, "k3")  # new owner mail: its own line
    lodge.registry.create("pal-x", wolt="pal")
    lodge.registry.update("pal-x", launching={"attempt": "a9"})
    inbox_wake._wake(str(lodge.root), "pal")
    inbox_wake._wake(str(lodge.root), "pal")  # same mail, a changed reason: still its one line
    assert notices.lines[1:] == [("blocked", [k2 + 1], "launch_unknown", None)]


# -- readiness pickup: announce, validate, schedule once ---------------------------------

def test_only_the_sessions_own_reader_for_its_current_attempt_schedules_a_pickup(lodge, monkeypatch):
    scheduled = []
    monkeypatch.setattr(inbox_wake, "_schedule", lambda root, wolt, once=False, lane=None: scheduled.append((wolt, once)))
    for name in ("pal-a", "pal-b"):
        lodge.registry.create(name, wolt="pal")
        lodge.registry.update(name, attempt=f"{name}-1", runtime={"x": 1})
    store = inbox.Store(lodge.root, limits(name_chars=64))
    token = store.grant("pal-a", "pal")
    assert inbox_wake.ready(lodge.root, token, "pal-a", "pal-a-1") and scheduled == [("pal", True)]
    assert not inbox_wake.ready(lodge.root, token, "pal-b", "pal-b-1")  # not its own session
    assert not inbox_wake.ready(lodge.root, token, "pal-a", "pal-a-0")  # a stale attempt
    assert not inbox_wake.ready(lodge.root, "t" * 43, "pal-a", "pal-a-1")  # no reader
    lodge.registry.update("pal-a", launching={"attempt": "pal-a-2"})
    assert not inbox_wake.ready(lodge.root, token, "pal-a", "pal-a-1")  # a relaunch in flight
    assert scheduled == [("pal", True)]
    lodge.registry.update("pal-a", launching=None)
    assert inbox_wake.ready(lodge.root, token, "pal-a", "pal-a-1", "turn_end")  # a plain wake
    assert not inbox_wake.ready(lodge.root, token, "pal-a", "pal-a-1", "other")
    assert not inbox_wake.ready(lodge.root, token, "pal-b", "pal-b-1", "turn_end")  # not its own
    assert scheduled == [("pal", True), ("pal", False)]


def test_a_published_ready_file_announces_itself_once_and_a_failure_is_ignored(tmp_path, monkeypatch):
    import http.server
    import native_adapters
    calls = []

    class Lodge(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append((self.path, self.headers["X-Woltspace-Inbox-Token"],
                          json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Lodge)
    threading.Thread(target=server.handle_request, daemon=True).start()
    monkeypatch.setenv("WOLTSPACE_API", f"http://127.0.0.1:{server.server_address[1]}")
    monkeypatch.setenv("WOLTSPACE_INBOX_TOKEN", "tok")
    monkeypatch.setenv("WOLTSPACE_WOLT_SESSION", "pal-a")
    assert native_adapters.write_ready(tmp_path, {"attempt": "a1", "kind": "claude"})
    server.server_close()
    assert calls == [("/inbox/ready", "tok", {"session": "pal-a", "attempt": "a1"})]
    monkeypatch.setenv("WOLTSPACE_API", "http://127.0.0.1:9")  # nobody there: still published
    assert native_adapters.write_ready(tmp_path, {"attempt": "a2", "kind": "claude"})


def test_a_resume_that_finds_the_agent_running_schedules_a_pickup(lodge, monkeypatch):
    sessions.start_session(wolt="pal", name="pal-a-b-c")
    picked = []
    monkeypatch.setattr(inbox_wake, "schedule_pickup", lambda root, wolt: picked.append(wolt))
    monkeypatch.setattr(sessions, "resolve_agent_handle",
                        lambda data, harness, include_launching=False: RuntimeHandle("pal-a-b-c", "pal-a-b-c"))
    monkeypatch.setattr(sessions, "_paste_into_live_agent", lambda *a: True)
    monkeypatch.setattr(sessions, "_await_input_ready", lambda *a, **k: True)
    assert sessions.resume_session("pal-a-b-c", "hello")["status"] == "delivered"
    assert picked == ["pal"]


@pytest.mark.parametrize("human", [True, False])
@pytest.mark.parametrize("inhibited", ["not_startable", "stopped", "no_progress"])
def test_no_earlier_inhibition_holds_new_mail(lodge, wake, notices, inhibited, human):
    mail(lodge, human=human)
    lodge.store.set_wake("pal", {"inhibited": inhibited})
    inbox_wake._wake(str(lodge.root), "pal")
    assert len(wake.starts) == 1 and not any(kw.get("require_auto") for kw, _ in wake.starts)


def test_whichever_comes_later_of_publication_and_readiness_hints_once(lodge, monkeypatch):
    scheduled = []
    monkeypatch.setattr(inbox_wake, "_schedule", lambda root, wolt, once=False, lane=None: scheduled.append((wolt, once)))
    store = inbox.Store(lodge.root, limits(name_chars=64))
    early = []

    def spawn(name, cwd, command):  # the backend says ready before its publication
        attempt = record(lodge, name)["launching"]["attempt"]
        early.append(inbox_wake.ready(lodge.root, store.grant(name, "pal"), name, attempt))
        return RuntimeHandle(name, name, "%1")
    monkeypatch.setattr(sessions, "_tmux_spawn", spawn)
    sessions.start_session(wolt="pal", name="pal-a-b-c")
    assert early == [False] and scheduled == [("pal", True)]  # refused while launching; publication schedules
    mail(lodge)  # publication before ready: the pickup finds the backend not ready, which counts for nothing
    monkeypatch.setattr(sessions, "resolve_active_session", lambda wolt, registry=None: "pal-a-b-c")
    results = iter([("pending", "not_ready"), ("submitted", "claimed")])
    sys.modules["native_adapters"].deliver = (
        lambda record_, hint: lodge.calls.delivered.append(record_["attempt"]) or next(results))
    inbox_wake._wake(str(lodge.root), "pal", once=True)  # the publication's pickup
    token = store.grant("pal-a-b-c", "pal")
    assert inbox_wake.ready(lodge.root, token, "pal-a-b-c", record(lodge, "pal-a-b-c")["attempt"])
    inbox_wake._wake(str(lodge.root), "pal", once=True)  # the ready call's pickup
    inbox_wake._wake(str(lodge.root), "pal", once=True)  # a repeat: this attempt is hinted
    assert len(lodge.calls.delivered) == 2


@pytest.mark.parametrize("result", [("unknown", "timeout"), ("failed", "OSError"), ("pending", "not_ready")])
def test_only_a_hint_that_reached_the_engine_counts_once(lodge, wake, result):
    mail(lodge)
    lodge.registry.create("pal-live", wolt="pal")
    lodge.registry.update("pal-live", attempt="a1")
    wake.live = "pal-live"
    sys.modules["native_adapters"].deliver = lambda record_, hint: lodge.calls.delivered.append(1) or result
    inbox_wake._wake(str(lodge.root), "pal", once=True)
    inbox_wake._wake(str(lodge.root), "pal", once=True)
    assert len(lodge.calls.delivered) == 2 and "hinted" not in wake_state(lodge)



# -- resume first (owner, 29 Oct): mail resumes a resting wolt in its own mode, no paste --------

@pytest.fixture
def resting(lodge, monkeypatch):
    """A resting prompt-mode session of pal with a conversation to resume; tmux gone."""
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)  # no pickup thread racing the test
    sessions.start_session(wolt="pal", name="pal-rest", execution_policy="prompt")
    lodge.registry.update("pal-rest", status="resting", harness_session_id="conv-1")
    sent = types.SimpleNamespace(spawned=[], input=[])
    monkeypatch.setattr(sessions, "_tmux_alive", lambda data: False)
    monkeypatch.setattr(sessions, "_await_agent", lambda *a, **k: True)
    monkeypatch.setattr(sessions, "_tmux_spawn", lambda name, cwd, command: sent.spawned.append(command)
                        or RuntimeHandle(name, name, "%2"))
    for typing in ("_tmux_paste", "_tmux_send_keys", "deliver_message"):
        if hasattr(sessions, typing):
            monkeypatch.setattr(sessions, typing, lambda *a, **k: sent.input.append(a))
    monkeypatch.setattr(sessions, "resolve_active_session", lambda wolt, registry=None: None)
    return sent


def test_agent_mail_resumes_a_resting_prompt_mode_wolt_with_no_input_and_a_pickup(lodge, resting, monkeypatch):
    picked = []
    monkeypatch.setattr(inbox_wake, "_schedule", lambda root, wolt, once=False, lane=None: picked.append((wolt, once)))
    monkeypatch.setattr(sessions, "start_session", lambda **kw: pytest.fail("a new session instead of a resume"))
    mail(lodge, human=False)
    inbox_wake._wake(str(lodge.root), "pal")
    (command,) = resting.spawned
    assert "--resume" in command and "pal-rest" in command and resting.input == []  # nothing typed or pasted
    assert command.endswith("pal-rest --resume")  # no prompt rides along either
    row = record(lodge, "pal-rest")
    assert row["status"] == "running" and row["execution_policy"]["mode"] == "prompt"  # its own mode
    assert wake_state(lodge)["reserved"]["session"] == "pal-rest"
    assert picked == [("pal", True)]  # the post-publication pickup hints once the backend is ready


@pytest.mark.parametrize("human", [True, False])
def test_mail_resumes_another_resting_session_never_the_stopped_one(lodge, resting, monkeypatch, human):
    monkeypatch.setattr(sessions, "start_session", lambda **kw: pytest.fail("a new session while one can resume"))
    lodge.registry.create("pal-old", wolt="pal")  # newer and resumable, but the owner stopped it
    lodge.registry.update("pal-old", status="resting", harness_session_id="conv-old", wake_inhibit=True,
                          last_activity=int(time.time()) + 100)
    mail(lodge, human=human)
    inbox_wake._wake(str(lodge.root), "pal")
    (command,) = resting.spawned
    assert command.endswith("pal-rest --resume") and resting.input == []
    assert record(lodge, "pal-old")["status"] == "resting"


def test_mail_with_only_stopped_sessions_starts_one_and_rearm_keeps_the_mark(lodge, resting, monkeypatch):
    started = []
    monkeypatch.setattr(sessions, "start_session", lambda **kw: started.append(kw) or {})
    sessions.stop_session("pal-rest")
    mail(lodge, human=False)
    inbox_wake._wake(str(lodge.root), "pal")
    assert resting.spawned == [] and len(started) == 1  # a new one, never the stopped conversation
    inbox_wake.rearm(lodge.root, "pal")
    assert record(lodge, "pal-rest")["wake_inhibit"]  # still never auto-resumed


def test_a_definite_resume_failure_moves_on_and_an_unknown_one_holds(lodge, resting, monkeypatch):
    started, calls = [], []
    monkeypatch.setattr(sessions, "start_session", lambda **kw: started.append(kw) or {})

    def refused(name, prompt="", **kw):  # e.g. an expired conversation: nothing launched
        calls.append(name)
        raise sessions.ResumeFailed("the engine refused the conversation")
    monkeypatch.setattr(sessions, "resume_session", refused)
    mail(lodge, human=False)
    inbox_wake._wake(str(lodge.root), "pal")
    assert calls == ["pal-rest"] and record(lodge, "pal-rest")["resume_failed"] and started == []
    mail(lodge, "k2", human=False)
    inbox_wake._wake(str(lodge.root), "pal")  # never that conversation again: a new session
    assert calls == ["pal-rest"] and len(started) == 1


def test_an_unknown_resume_outcome_never_starts_a_second_worker(lodge, resting, monkeypatch):
    monkeypatch.setattr(sessions, "start_session", lambda **kw: pytest.fail("a second worker after an unknown resume"))

    def lost(name, prompt="", **kw):  # the relaunch was marked, then its tmux call timed out
        lodge.registry.update(name, status="running", launching={"attempt": "r1"})
        raise subprocess.TimeoutExpired("tmux", 10)
    monkeypatch.setattr(sessions, "resume_session", lost)
    mail(lodge, human=False)
    inbox_wake._wake(str(lodge.root), "pal")
    assert "resume_failed" not in record(lodge, "pal-rest")
    mail(lodge, "k2", human=False)
    inbox_wake._wake(str(lodge.root), "pal")  # launch_unknown holds



@pytest.mark.parametrize("age, result", [(0, None), (inbox_wake.SETTLE + 1, ("submitted", "ok")),
                                         (inbox_wake.SETTLE + 1, ("pending", "not_ready"))])
def test_a_running_reservation_is_waited_for_until_it_is_due_then_hinted(lodge, wake, age, result):
    """resolve_active_session lists only sessions whose agent the process table shows (wake.live
    None here): a running reserved session it misses is waited for, but never forever. A hint
    that is not placed yet is no reason to give up on it: nothing else starts."""
    mail(lodge)
    lodge.registry.create("pal-r", wolt="pal")  # running
    lodge.store.set_wake("pal", {**wake_state(lodge), "reserved": {"session": "pal-r", "at": int(time.time()) - age}})
    sys.modules["native_adapters"].deliver = lambda record_, hint: lodge.calls.delivered.append(1) or result
    for _ in range(2):
        inbox_wake._wake(str(lodge.root), "pal")
    # every pass tries until a hint is placed; the same mail is not hinted again at once
    assert len(lodge.calls.delivered) == {None: 0, ("submitted", "ok"): 1, ("pending", "not_ready"): 2}[result]
    assert [o["how"] for o in wake_state(lodge).get("outcomes", [])] == (["hinted"] if result == ("submitted", "ok") else [])
    assert not wake.starts and "hint_unreachable" not in record(lodge, "pal-r")


def test_a_ready_file_unreadable_for_a_moment_gives_nothing_up(lodge, wake):
    """unavailable/bad_ready (an OSError reading the ready file) is not the end of the attempt:
    nothing is marked, nothing starts, and once it reads again the same attempt is hinted."""
    mail(lodge)
    lodge.registry.create("pal-r", wolt="pal")
    lodge.registry.update("pal-r", attempt="a1")
    lodge.store.set_wake("pal", {**wake_state(lodge), "reserved": {"session": "pal-r", "at": 0, "failed": True}})
    results = iter([("unavailable", "bad_ready"), ("submitted", "ok")])
    sys.modules["native_adapters"].deliver = lambda record_, hint: lodge.calls.delivered.append(1) or next(results)
    inbox_wake._wake(str(lodge.root), "pal")
    assert "hint_unreachable" not in record(lodge, "pal-r") and not wake.starts
    mail(lodge, "k2")
    inbox_wake._wake(str(lodge.root), "pal", once=True)  # e.g. the pickup of its ready announce
    assert len(lodge.calls.delivered) == 2 and not wake.starts
    assert [o["how"] for o in wake_state(lodge)["outcomes"]] == ["blocked", "hinted"]

def test_a_failed_resume_left_running_without_an_endpoint_is_given_up_once_and_another_starts(
        lodge, resting, monkeypatch):
    """The resume relaunched, then a lodge.db write failed: the session runs, its agent is in
    the process table (resolve_active_session finds it), but its attempt has no rewake endpoint
    (native None). The real transport says unavailable: that attempt is never hinted again."""
    starts = []

    def start(**kw):
        starts.append(kw["name"])
        lodge.registry.create(kw["name"], wolt="pal")
        lodge.registry.update(kw["name"], attempt="a-new")
        return {"name": kw["name"]}
    monkeypatch.setattr(sessions, "start_session", start)
    monkeypatch.setattr(sessions, "resolve_active_session", lambda wolt, registry=None: (
        "pal-rest" if record(lodge, "pal-rest")["status"] == "running" else None))

    def lost(name, prompt="", **kw):
        lodge.registry.update(name, status="running", native=None)
        raise inbox.Unavailable("store_failed")
    monkeypatch.setattr(sessions, "resume_session", lost)
    monkeypatch.delitem(sys.modules, "native_adapters")  # the real transport
    import native_adapters
    real = native_adapters.deliver
    seen = []
    monkeypatch.setattr(native_adapters, "deliver", lambda record_, hint: seen.append(record_["name"]) or real(record_, hint))
    mail(lodge, human=False)
    inbox_wake._wake(str(lodge.root), "pal")
    assert wake_state(lodge)["reserved"]["failed"] and starts == [] and seen == []
    mail(lodge, "k2", human=False)
    inbox_wake._wake(str(lodge.root), "pal")  # due at once: one hint, unavailable, and this pass starts one
    assert seen == ["pal-rest"] and len(starts) == 1
    assert record(lodge, "pal-rest")["hint_unreachable"] == record(lodge, "pal-rest")["attempt"]
    # the first mail was never answered with a failure nobody knew of: both are the new session's
    assert [o["how"] for o in wake_state(lodge)["outcomes"]] == ["started", "started"]
    mail(lodge, "k3", human=False)
    inbox_wake._wake(str(lodge.root), "pal")  # that attempt is skipped; the new session is waited for
    assert seen == ["pal-rest"] and len(starts) == 1

@pytest.mark.parametrize("gap", ["stopped", "archived", "other_launching"])
def test_an_owners_stop_in_the_gap_before_the_relaunch_is_never_revived(lodge, resting, monkeypatch, gap):
    real = sessions.resume_session
    lodge.registry.create("pal-other", wolt="pal")

    def stop_first(name, prompt="", **kw):  # lands after the wake chose the session, before the relaunch
        if gap in ("stopped", "archived"):
            lodge.registry.update(name, status=gap, wake_inhibit=True)
        else:  # a manual launch of the agent elsewhere
            lodge.registry.update("pal-other", launching={"attempt": "m1"})
        return real(name, prompt, **kw)
    monkeypatch.setattr(sessions, "resume_session", stop_first)
    mail(lodge, human=False)
    inbox_wake._wake(str(lodge.root), "pal")
    assert resting.spawned == [] and "launching" not in record(lodge, "pal-rest")
    assert record(lodge, "pal-rest")["status"] == (gap if gap in ("stopped", "archived") else "resting")


def test_another_sessions_stop_in_the_gap_does_not_hold_the_resume(lodge, resting, monkeypatch):
    real = sessions.resume_session
    lodge.registry.create("pal-other", wolt="pal")

    def stop_other_first(name, prompt="", **kw):
        lodge.registry.update("pal-other", status="stopped", wake_inhibit=True)
        return real(name, prompt, **kw)
    monkeypatch.setattr(sessions, "resume_session", stop_other_first)
    mail(lodge, human=False)
    inbox_wake._wake(str(lodge.root), "pal")
    assert [c for c in resting.spawned if c.endswith("pal-rest --resume")]


# -- one owner line per human message, and the preferred session (P2, 29 Oct) -----------------

def test_a_coalesced_burst_answers_each_human_message_once(lodge, wake, notices):
    mail(lodge, "k1")
    mail(lodge, "k2")
    mail(lodge, "a1", human=False)
    inbox_wake._wake(str(lodge.root), "pal")  # one wake for the whole burst
    inbox_wake._wake(str(lodge.root), "pal")  # a repeat answers nothing again
    (kw, _), = wake.starts
    assert notices.lines == [("started", seqs(lodge), kw["name"], None)] and len(seqs(lodge)) == 2
    mail(lodge, "k3")
    wake.live = kw["name"]
    inbox_wake._wake(str(lodge.root), "pal")
    assert notices.lines[1:] == [("hinted", seqs(lodge)[2:], kw["name"], None)]


def test_a_first_message_a_reader_took_before_the_wake_is_answered_as_hinted_to_it(lodge, wake, notices,
                                                                                    monkeypatch):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    mail(lodge)  # the mailbox's first message sets the baseline
    lodge.registry.create("pal-live", wolt="pal")
    lodge.store.fetch(lodge.store.grant("pal-live", "pal"))  # the live session fetched it first
    inbox_wake._wake(str(lodge.root), "pal")
    inbox_wake._wake(str(lodge.root), "pal")
    assert notices.lines == [("hinted", seqs(lodge), "pal-live", None)] and not wake.starts


def test_mail_handled_before_the_accounting_began_is_never_answered(lodge, wake, notices, monkeypatch):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    lodge.registry.create("pal-live", wolt="pal")
    token = lodge.store.grant("pal-live", "pal")
    lodge.store.admit("telegram", "old", "pal", "hello", human=True)
    got = lodge.store.fetch(token)
    lodge.store.ack(token, got.seq, got.claim)  # handled by an earlier lodge
    queued = lodge.store.admit("telegram", "queued", "pal", "hello", human=True)
    import lodge_db
    with lodge_db.write(lodge.root) as conn:  # as an earlier lodge left it: no accounting yet
        conn.execute("UPDATE inbox_mailboxes SET wake=NULL")
    new = mail(lodge, "new")
    assert wake_state(lodge)["answered"] == queued.seq - 1  # below this message and any still queued
    mail(lodge, "next")
    assert wake_state(lodge)["answered"] == queued.seq - 1  # set once
    wake.live = "pal-live"
    inbox_wake._wake(str(lodge.root), "pal")
    assert notices.lines == [("hinted", [queued.seq, new.seq, new.seq + 1], "pal-live", None)]


def test_a_preferred_resting_session_is_resumed_before_another_live_one_is_hinted(lodge, resting, notices,
                                                                                    monkeypatch):
    lodge.registry.create("pal-live", wolt="pal")
    monkeypatch.setattr(sessions, "resolve_active_session", lambda wolt, registry=None: "pal-live")
    mail(lodge, route={"session": "pal-rest", "chat": None})
    inbox_wake._wake(str(lodge.root), "pal")
    (command,) = resting.spawned
    assert command.endswith("pal-rest --resume") and lodge.calls.delivered == []
    assert notices.lines == [("resumed", seqs(lodge), "pal-rest", None)]


def test_a_hint_not_placed_yet_is_answered_by_the_pickup_that_places_it(lodge, wake, notices):
    mail(lodge)
    lodge.registry.create("pal-live", wolt="pal")
    lodge.registry.update("pal-live", attempt="a1")
    wake.live = "pal-live"
    results = iter([("pending", "not_ready"), ("pending", "placed")])
    sys.modules["native_adapters"].deliver = lambda record_, hint: next(results)
    inbox_wake._wake(str(lodge.root), "pal")
    assert notices.lines == []  # not "notified": nothing reached the session yet
    inbox_wake._wake(str(lodge.root), "pal", once=True)  # the ready call's pickup
    assert notices.lines == [("hinted", seqs(lodge), "pal-live", None)]


def test_coalesced_mail_from_two_chats_is_answered_on_each_its_own(lodge, wake, notices, monkeypatch):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    telegram, slack = {"adapter": "telegram", "chat": "42"}, {"adapter": "slack", "chat": "D1"}
    mail(lodge, "k1", route={"session": None, "chat": telegram})
    mail(lodge, "k2", route={"session": None, "chat": slack})
    mail(lodge, "k3", route={"session": None, "chat": slack})
    inbox_wake._wake(str(lodge.root), "pal")
    (kw, _), = wake.starts
    k1, k2, k3 = seqs(lodge)
    assert notices.lines == [("started", [k1], kw["name"], telegram), ("started", [k2, k3], kw["name"], slack)]
    assert wake_state(lodge).get("chats", {}) == {}


@pytest.mark.parametrize("result", [("failed", "OSError"), ("unavailable", "no_adapters")])
def test_a_hint_that_cannot_be_delivered_is_the_owners_blocked_line(lodge, wake, notices, result):
    mail(lodge)
    lodge.registry.create("pal-live", wolt="pal")
    wake.live = "pal-live"
    sys.modules["native_adapters"].deliver = lambda record_, hint: result
    inbox_wake._wake(str(lodge.root), "pal")
    assert notices.lines == [("blocked", seqs(lodge), f"hint_{result[0]}", None)]


@pytest.mark.parametrize("crash", [RuntimeError("boom"), lifecycle.LifecycleBusy("pal")])
@pytest.mark.parametrize("worker", ["lane", "every"])
def test_a_wake_that_raises_still_answers_the_owner_with_an_error(lodge, notices, monkeypatch, crash, worker):
    """Only for the lane it failed in: the other lane's mail keeps waiting, unanswered."""
    monkeypatch.setattr(inbox_wake, "BUSY_RETRIES", 1)
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    lodge.registry.create("pal-a", wolt="pal")
    lodge.registry.update("pal-a", attempt="a1")
    lane = inbox_wake._lane

    def broken(store, registry, root, wolt, name, once, told, work, again):  # before any effect began
        if name is None:
            raise crash
        return lane(store, registry, root, wolt, name, once, told, work, again)
    monkeypatch.setattr(inbox_wake, "_lane", broken)
    monkeypatch.setattr(sessions, "resolve_active_session", lambda wolt, registry=None: "pal-a")
    plain, named = mail(lodge), mail(lodge, "k2", route={"session": "pal-a", "chat": None})
    key = (str(lodge.root), "pal", None if worker == "lane" else inbox_wake.EVERY)

    def run():
        inbox_wake._PENDING[key] = None  # as _schedule leaves it for its worker
        inbox_wake._worker(*key[:2], False, key[2])
    run()
    reason = "busy" if isinstance(crash, lifecycle.LifecycleBusy) else "error"
    failed = ("error", [plain.seq], reason, None)
    assert failed in notices.lines and notices.senders == [("pal", reason, False)]
    # the session's own lane was not the one that failed: hinted by the pass over every lane, else untouched
    reached = worker == "every"
    assert notices.lines == [("hinted", [named.seq], "pal-a", None), failed][not reached:]
    run()
    assert notices.lines.count(failed) == 1


def test_a_pass_that_fails_outside_every_lane_answers_nothing(lodge, notices, monkeypatch):
    monkeypatch.setattr(inbox_wake, "_wake", lambda root, wolt, once=False: (_ for _ in ()).throw(RuntimeError("boom")))
    mail(lodge)
    key = (str(lodge.root), "pal", inbox_wake.EVERY)
    inbox_wake._PENDING[key] = None
    inbox_wake._worker(*key[:2], False, key[2])
    assert notices.lines == [] and notices.senders == []  # pending, for the next wake or boot
    assert [m["seq"] for m in lodge.store.wake_facts("pal", None)["unanswered"]] == seqs(lodge)


def test_the_preferred_live_session_is_hinted_and_answered_on_its_chat(lodge, wake, notices, monkeypatch):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    for name in ("pal-s1", "pal-s2"):
        lodge.registry.create(name, wolt="pal")
    wake.live = "pal-s2"  # the newest live session
    chat = {"adapter": "telegram", "chat_id": "42"}
    mail(lodge, route={"session": "pal-s1", "chat": chat})
    assert wake_state(lodge)["prefer"]["session"] == "pal-s1"
    inbox_wake._wake(str(lodge.root), "pal")
    assert [d[0] for d in lodge.calls.delivered] == ["pal-s1"]
    assert notices.lines == [("hinted", seqs(lodge), "pal-s1", chat)] and _stale_prefer(lodge)


def test_the_preferred_resting_session_is_resumed_over_a_newer_one(lodge, resting, notices, monkeypatch):
    lodge.registry.create("pal-new", wolt="pal")
    lodge.registry.update("pal-new", status="resting", harness_session_id="conv-new",
                          last_activity=int(time.time()) + 100)
    mail(lodge, route={"session": "pal-rest", "chat": None})
    inbox_wake._wake(str(lodge.root), "pal")
    (command,) = resting.spawned
    assert command.endswith("pal-rest --resume") and resting.input == []
    assert notices.lines == [("resumed", seqs(lodge), "pal-rest", None)]


@pytest.mark.parametrize("stale, code", [("gone", "session_unknown"), ("stopped", "session_stopped")])
def test_mail_for_a_session_that_cannot_take_it_is_refused_never_given_to_another(lodge, resting, notices, stale, code):
    """A named session is a destination. One the lodge does not know, or one the owner stopped,
    takes no new mail, and no other session of the wolt is woken in its place."""
    if stale == "stopped":
        sessions.stop_session("pal-rest")
    lodge.registry.create("pal-new", wolt="pal")
    lodge.registry.update("pal-new", status="resting", harness_session_id="conv-new")
    with pytest.raises(inbox.Refused) as refused:
        mail(lodge, route={"session": "pal-gone" if stale == "gone" else "pal-rest",
                           "chat": {"adapter": "slack", "chat_id": "D1"}})
    assert refused.value.code == code
    assert rows(lodge.root, "SELECT count(*) FROM inbox_messages") == [(0,)]
    inbox_wake._wake(str(lodge.root), "pal")
    assert resting.spawned == [] and notices.lines == []


def test_a_resume_that_fails_is_the_owners_error_line(lodge, resting, notices, monkeypatch):
    def refused(name, prompt="", **kw):
        raise sessions.ResumeFailed("the engine refused the conversation")
    monkeypatch.setattr(sessions, "resume_session", refused)
    mail(lodge)
    inbox_wake._wake(str(lodge.root), "pal")
    assert notices.lines == [("error", seqs(lodge), "resume_failed", None)]


def test_every_message_an_agents_too_gets_its_outcome_recorded_in_a_bounded_ring(lodge, wake, notices, monkeypatch):
    monkeypatch.setattr(inbox_wake, "OUTCOMES", 3)
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)  # rearm's wake: not raced here
    mail(lodge, "a1", human=False)
    mail(lodge, "k1")
    inbox_wake._wake(str(lodge.root), "pal")
    (kw, _), = wake.starts
    a1, k1 = [seq for seq, in rows(lodge.root, "SELECT seq FROM inbox_messages ORDER BY seq")]
    assert wake_state(lodge)["outcomes"] == [{"seq": a1, "how": "started", "session": kw["name"]},
                                             {"seq": k1, "how": "started", "session": kw["name"]}]
    assert notices.lines == [("started", [k1], kw["name"], None)]  # the owner's line: human mail only
    mail(lodge, "a2", human=False)
    mail(lodge, "a3", human=False)
    sys.modules["native_adapters"].deliver = lambda record_, hint: ("failed", "OSError")
    wake.live = kw["name"]
    inbox_wake._wake(str(lodge.root), "pal")
    ring = wake_state(lodge)["outcomes"]
    assert [e["seq"] for e in ring] == [k1, k1 + 1, k1 + 2]  # the oldest dropped
    assert ring[-1] == {"seq": k1 + 2, "how": "blocked", "reason": "hint_failed"} and len(notices.lines) == 1
    inbox_wake.rearm(lodge.root, "pal")
    assert wake_state(lodge)["outcomes"] == ring


def _stale_prefer(lodge):
    """The named session's own lane answered its message; the wolt's cursor is not what moved."""
    wake = wake_state(lodge)
    return wake["prefer"]["seq"] <= wake["lanes"][wake["prefer"]["session"]]["answered"]


def test_a_wake_right_after_the_commit_answers_on_the_route_admitted_with_it(lodge, wake, notices, monkeypatch):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    telegram = {"adapter": "telegram", "chat": "42"}
    status = mail(lodge, route={"session": None, "chat": telegram})  # committed; its own notify paused
    inbox_wake._wake(str(lodge.root), "pal")  # another wake runs first
    (kw, _), = wake.starts
    assert notices.lines == [("started", [status.seq], kw["name"], telegram)]


def test_an_admission_between_a_wakes_read_and_its_write_keeps_its_route_and_preference(lodge, wake, notices,
                                                                                       monkeypatch):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    slack = {"adapter": "slack", "chat": "D1"}
    lodge.registry.create("pal-meant", wolt="pal")
    first = mail(lodge)
    late = []
    write = inbox.Store.set_wake

    def admission_lands_first(self, wolt, state, *lane, **how):  # paused: the answer has read, not written yet
        if not late and "outcomes" in state:
            late.append(mail(lodge, "k2", route={"session": "pal-meant", "chat": slack}))
        write(self, wolt, state, *lane, **how)
    monkeypatch.setattr(inbox.Store, "set_wake", admission_lands_first)
    inbox_wake._wake(str(lodge.root), "pal")
    monkeypatch.setattr(inbox.Store, "set_wake", write)
    (kw, _), = wake.starts
    stored = wake_state(lodge)
    assert stored["chats"] == {str(late[0].seq): slack}  # the wake's stale copy never dropped it
    assert stored["prefer"]["session"] == "pal-meant" and stored["prefer"]["seq"] == late[0].seq
    wake.live = kw["name"]
    inbox_wake._wake(str(lodge.root), "pal")
    # the late mail is for pal-meant: that session is hinted, not the one the first mail started
    assert notices.lines == [("started", [first.seq], kw["name"], None), ("hinted", [late[0].seq], "pal-meant", slack)]


def test_a_true_duplicate_admission_keeps_the_route_and_accounting_it_was_accepted_with(lodge, wake, notices):
    telegram, slack = {"adapter": "telegram", "chat": "42"}, {"adapter": "slack", "chat": "D1"}
    lodge.registry.create("pal-meant", wolt="pal")
    status = mail(lodge, route={"session": "pal-meant", "chat": telegram})
    before = wake_state(lodge)
    again = mail(lodge, route={"session": "pal-other", "chat": slack})  # a resend of the same event
    assert again.seq == status.seq and wake_state(lodge) == before
    assert again.session == status.session == "pal-meant"  # the first destination stands
    inbox_wake._wake(str(lodge.root), "pal")
    answered = wake_state(lodge)
    mail(lodge, route={"session": "pal-other", "chat": slack})  # and after its answer: nothing reopens
    inbox_wake._wake(str(lodge.root), "pal")
    assert wake.starts == []  # its own session is live: hinted, no second worker
    assert wake_state(lodge) == answered and notices.lines == [("hinted", [status.seq], "pal-meant", telegram)]


@pytest.mark.parametrize("adapter, chat", [("telegram", "4242"), ("slack", "D0000000001")])
def test_a_session_the_wake_starts_for_owner_mail_is_routed_to_its_chat_as_chat_lodge_did(lodge, monkeypatch,
                                                                                           adapter, chat):
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(lodge.root))
    from test_chat_lodge_inbox import ROOT  # noqa: F401 (puts container/ on the path for chat_lodge)
    import chat_lodge
    import connector_registry
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    monkeypatch.setattr(sessions, "_tmux_alive", lambda data: False)  # nothing live: a fresh start
    started = []
    real = sessions.start_session
    monkeypatch.setattr(sessions, "start_session", lambda **kw: started.append(kw) or real(**kw))
    mail(lodge, route={"session": None, "chat": {"adapter": adapter, "chat": chat}})
    inbox_wake._wake(str(lodge.root), "pal")
    side = chat_lodge.ChatLodge(connector_registry.spec(adapter), [])
    assert started[0]["routing"] == side._routing(chat)  # the routing its own spawn passed before the inbox
    if adapter == "telegram":  # notify's exact binding keeps the reply footer
        codec = connector_registry.spec(adapter).codec
        assert codec.matches(codec.canonical(chat), record(lodge, started[0]["name"]))


def test_a_session_the_wake_starts_for_agent_mail_only_is_unrouted(lodge, monkeypatch):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    monkeypatch.setattr(sessions, "_tmux_alive", lambda data: False)
    mail(lodge, human=False, route={"session": None, "chat": {"adapter": "telegram", "chat": "4242"}})
    inbox_wake._wake(str(lodge.root), "pal")
    (name, _, _), = lodge.calls.spawned
    assert not record(lodge, name).get("routing")


@pytest.mark.parametrize("again", [True, False])  # a later pickup (another session's ready) or a coalesced pass
def test_while_the_preferred_live_session_has_not_fetched_only_it_is_hinted(lodge, wake, notices, monkeypatch,
                                                                             again):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    for name in ("pal-s1", "pal-s2"):
        lodge.registry.create(name, wolt="pal")
        lodge.registry.update(name, attempt=f"{name}-a1")
    wake.live = "pal-s2"  # the newest live session
    mail(lodge, route={"session": "pal-s1", "chat": None})
    inbox_wake._wake(str(lodge.root), "pal")
    inbox_wake._wake(str(lodge.root), "pal", once=again)
    assert [d[0] for d in lodge.calls.delivered] == ["pal-s1"]  # once, and never pal-s2
    lodge.store.fetch(lodge.store.grant("pal-s1", "pal"))  # it took the message: the preference is spent
    mail(lodge, "k2")
    inbox_wake._wake(str(lodge.root), "pal")
    assert lodge.calls.delivered[-1][0] == "pal-s2"


@pytest.mark.parametrize("end", ["stopped", "died"])
def test_mail_for_a_session_that_ends_stays_with_it_and_the_owner_is_told(lodge, wake, notices, monkeypatch, end):
    scheduled = []
    monkeypatch.setattr(inbox_wake, "_schedule", lambda root, wolt, once=False, lane=None: scheduled.append((wolt, once)))
    for name in ("pal-s1", "pal-s2"):
        lodge.registry.create(name, wolt="pal")
        lodge.registry.update(name, attempt=f"{name}-a1")
    wake.live = "pal-s2"
    mail(lodge, route={"session": "pal-s1", "chat": None})
    inbox_wake._wake(str(lodge.root), "pal")
    if end == "stopped":
        sessions.stop_session("pal-s1")  # the owner's stop schedules a pickup
        assert scheduled == [("pal", True)]
    else:  # its tmux is gone: not live, not resumable (the vulture's settle schedules a pickup)
        monkeypatch.setattr(sessions, "_tmux_alive", lambda data: data.get("name") != "pal-s1")
    inbox_wake._wake(str(lodge.root), "pal", once=True)
    assert [d[0] for d in lodge.calls.delivered] == ["pal-s1"]  # mail for pal-s1 never goes to its sibling
    [queued] = seqs(lodge)
    assert rows(lodge.root, "SELECT session, state FROM inbox_messages") == [("pal-s1", "queued")]
    if end == "stopped":  # the owner hears once more: the message they were told about is held there
        assert notices.lines == [("hinted", [queued], "pal-s1", None), ("blocked", [queued], "session_stopped", None)]
        inbox_wake._wake(str(lodge.root), "pal")
        assert len(notices.lines) == 2 and wake_state(lodge)["lanes"]["pal-s1"]["stuck"] == "session_stopped"
    else:  # confirmed gone: told once, kept for it until its settle or a rearm
        assert notices.lines == [("hinted", [queued], "pal-s1", None), ("blocked", [queued], "session_unreachable", None)]
        inbox_wake._wake(str(lodge.root), "pal")
        assert len(notices.lines) == 2


def test_an_enrolled_send_naming_a_session_nudges_only_that_one(lodge, wake, notices, monkeypatch):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    wolt(lodge.root, "nunu")
    for name, owner in (("pal-s1", "pal"), ("pal-s2", "pal"), ("nunu-s9", "nunu")):
        lodge.registry.create(name, wolt=owner)
    wake.live = "pal-s2"  # the newest live session
    lodge.store.send(lodge.store.grant("nunu-s9", "nunu"), "pal", "k1", "hello", session="pal-s1")
    inbox_wake._wake(str(lodge.root), "pal")
    inbox_wake._wake(str(lodge.root), "pal", once=True)
    assert [d[0] for d in lodge.calls.delivered] == ["pal-s1"]


def test_an_enrolled_send_naming_another_wolts_session_is_refused(lodge, wake, notices, monkeypatch):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    wolt(lodge.root, "nunu")
    for name, owner in (("pal-s2", "pal"), ("nunu-s9", "nunu")):
        lodge.registry.create(name, wolt=owner)
    wake.live = "pal-s2"
    with pytest.raises(inbox.Refused) as refused:
        lodge.store.send(lodge.store.grant("nunu-s9", "nunu"), "pal", "k1", "hello", session="nunu-s9")
    assert refused.value.code == "session_not_wolts"
    inbox_wake._wake(str(lodge.root), "pal")
    assert lodge.calls.delivered == [] and rows(lodge.root, "SELECT count(*) FROM inbox_messages") == [(0,)]


# -- a busy engine gets no hint; the end of its turn does (bug note 5) -------------------------

def test_mail_for_a_busy_session_is_told_to_the_owner_at_once_and_hinted_at_its_turn_end(lodge, wake, notices,
                                                                                        monkeypatch):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    lodge.registry.create("pal-s1", wolt="pal")
    lodge.registry.update("pal-s1", attempt="a1")
    wake.live = "pal-s1"
    engine = types.SimpleNamespace(busy=True, placed=[])
    sys.modules["native_adapters"].deliver = lambda record_, hint: (
        ("pending", "busy") if engine.busy else engine.placed.append(hint) or ("submitted", "queued"))
    for key in ("k1", "k2", "k3"):  # a burst while its turn runs
        mail(lodge, key)
        inbox_wake._wake(str(lodge.root), "pal")
    assert engine.placed == [] and "hinted" not in wake_state(lodge)  # nothing to go stale
    assert notices.lines == [("busy", [seq], "pal-s1", None) for seq in seqs(lodge)]  # each its one line
    engine.busy = False  # the turn ends: its wake hints once, and adds no second line
    inbox_wake._wake(str(lodge.root), "pal")
    assert len(engine.placed) == 1 and len(notices.lines) == 3


def test_a_turn_end_after_the_session_took_its_mail_hints_nothing(lodge, wake, notices, monkeypatch):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    lodge.registry.create("pal-s1", wolt="pal")
    wake.live = "pal-s1"
    placed = []
    sys.modules["native_adapters"].deliver = lambda record_, hint: ("pending", "busy")
    mail(lodge)
    inbox_wake._wake(str(lodge.root), "pal")
    token = lodge.store.grant("pal-s1", "pal")
    got = lodge.store.fetch(token)  # during its turn, the agent takes the mail itself
    lodge.store.ack(token, got.seq, got.claim)
    sys.modules["native_adapters"].deliver = lambda record_, hint: placed.append(hint) or ("submitted", "queued")
    inbox_wake._wake(str(lodge.root), "pal")  # its turn end
    assert placed == [] and [line[0] for line in notices.lines] == ["busy"]


def test_a_pickup_that_finds_its_new_session_busy_sends_the_owner_no_second_line(lodge, wake, notices,
                                                                                  monkeypatch):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    mail(lodge)
    inbox_wake._wake(str(lodge.root), "pal")  # started: the message's one line
    (kw, _), = wake.starts
    wake.live = kw["name"]
    sys.modules["native_adapters"].deliver = lambda record_, hint: ("pending", "busy")  # its START turn runs
    inbox_wake._wake(str(lodge.root), "pal", once=True)  # the post-publication pickup
    assert [line[0] for line in notices.lines] == ["started"]


def test_a_hint_names_who_the_queued_mail_is_from_never_what_it_says(lodge, wake):
    for key, sender, human in (("k1", "pal-a", False), ("k2", "telegram", True), ("k3", "pal-a", False),
                               ("k4", "pal-b", False), ("k5", "pal-c", False)):
        lodge.store.admit(sender, key, "pal", "secret body", human=human)
    assert lodge.store.wake_facts("pal")["senders"] == ["pal-a", "pal-b", "pal-c"]  # agents, oldest first, once each
    hints = []
    sys.modules["native_adapters"].deliver = lambda record, hint: hints.append(hint) or ("submitted", "queued")
    wake.live = "pal-live"
    lodge.registry.create("pal-live", wolt="pal")
    inbox_wake._wake(str(lodge.root), "pal")
    assert hints[0].startswith("New inbox mail from your human, pal-a, pal-b, pal-c. Fetch your inbox")
    assert "secret body" not in hints[0]


def test_your_human_comes_first_never_in_the_count_and_other_names_keep_the_wolt_charset(lodge, wake):
    for n, sender in enumerate(("pal-a", "pal b\n`x`", "pal-c", "pal-d", "telegram")):
        lodge.store.admit(sender, f"k{n}", "pal", "secret body", human=sender == "telegram")
    hints = []
    sys.modules["native_adapters"].deliver = lambda record, hint: hints.append(hint) or ("submitted", "queued")
    wake.live = "pal-live"
    lodge.registry.create("pal-live", wolt="pal")
    inbox_wake._wake(str(lodge.root), "pal")
    assert hints[0].startswith("New inbox mail from your human, pal-a, pal-b--x-, pal-c and 1 more. Fetch")


@pytest.mark.parametrize("change", ["attempt", "retired", "gone"])
def test_a_hint_is_not_placed_when_the_session_changed_after_the_wake_read_it(lodge, wake, notices,
                                                                             monkeypatch, change):
    mail(lodge)
    lodge.registry.create("pal-live", wolt="pal")
    lodge.registry.update("pal-live", attempt="a1", native={"kind": "claude", "addr": "/x", "attempt": "a1"})
    wake.live = "pal-live"
    real = inbox_wake._sender

    def meanwhile(facts):  # runs after the lock, before the hint is placed
        if change == "attempt":
            lodge.registry.update("pal-live", attempt="a2")
        elif change == "retired":
            sessions.invalidate_native(lodge.registry, "pal-live", "pal", record(lodge, "pal-live"))
        else:
            lodge.registry.delete("pal-live")
        return real(facts)
    monkeypatch.setattr(inbox_wake, "_sender", meanwhile)
    inbox_wake._wake(str(lodge.root), "pal")
    assert lodge.calls.delivered == [] and notices.lines == []  # nothing placed; the new attempt's pickup hints


# -- #643 review: with the inbox off a launch is as on main; on, a provable non-start clears ------

def test_with_the_inbox_off_a_lost_spawn_leaves_no_marker_and_ends_as_on_main(lodge, monkeypatch):
    (lodge.root / "woltspace.json").write_text("{}")

    def lost(name, cwd, command):
        raise subprocess.TimeoutExpired("tmux", 10)
    monkeypatch.setattr(sessions, "_tmux_spawn", lost)
    monkeypatch.setattr(sessions, "_tmux_exists", lambda where: None)
    with pytest.raises(subprocess.TimeoutExpired):
        sessions.start_session(wolt="pal", name="pal-a-b-c")
    assert "launching" not in record(lodge, "pal-a-b-c")
    with sessions._relaunch(lodge.registry, "pal-a-b-c", "pal", "claude") as attempt:
        assert attempt == ""
    sessions.stop_session("pal-a-b-c")
    assert record(lodge, "pal-a-b-c")["status"] == "stopped"


def test_a_marker_left_from_inbox_on_days_holds_nothing_once_the_inbox_is_off(lodge, unresolved, monkeypatch):
    (lodge.root / "woltspace.json").write_text("{}")
    monkeypatch.setattr(sessions, "_tmux_sessions", lambda: set())
    assert lodge.registry.reconcile() == [unresolved]
    lodge.registry.update(unresolved, status="running")
    sessions.stop_session(unresolved)
    assert record(lodge, unresolved)["status"] == "stopped"


@pytest.mark.parametrize("error", [subprocess.TimeoutExpired("tmux", 10), OSError("no tmux"), RuntimeError("x")])
@pytest.mark.parametrize("exists", [False, None])
def test_any_failed_spawn_clears_the_marker_only_when_tmux_provably_has_no_such_session(lodge, monkeypatch,
                                                                                       error, exists):
    def lost(name, cwd, command):
        raise error
    monkeypatch.setattr(sessions, "_tmux_spawn", lost)
    monkeypatch.setattr(sessions, "_tmux_exists", lambda where: exists)
    with pytest.raises(type(error)):
        sessions.start_session(wolt="pal", name="pal-a-b-c")
    row = record(lodge, "pal-a-b-c")
    if exists is False:
        assert "launching" not in row and (row["status"], row["stop_reason"]) == ("stopped", "launch_failed")
        assert lodge.calls.retired == lodge.calls.prepared
    else:
        assert row["launching"] and row["status"] == "running" and not lodge.calls.retired


def test_rearm_refuses_a_name_that_is_not_a_wolt_before_any_lock_file(lodge):
    for bad in ("../x", "nobody", ""):
        with pytest.raises(inbox.Refused):
            inbox_wake.rearm(lodge.root, bad)
    assert not (lodge.root / ".space" / "run" / "x.lock").exists()
    assert not (lodge.root / ".space" / "run" / "lifecycle" / "nobody.lock").exists()


def test_the_wake_texts_say_an_ack_confirms_receipt_not_completion():
    for text in (inbox_wake.START, inbox_wake.HINT):
        assert "ACK confirms receipt, not task completion" in text and "woltspace inbox release" in text


# -- never ready (owner, 6 Nov): a native codex attempt's identity and its not-ready answer ---------

@pytest.fixture
def codex(lodge, wake, notices, monkeypatch):
    """pal-live: a running native codex attempt; its engine reports thread th-1 unless told otherwise."""
    native = sys.modules["native_adapters"]
    monkeypatch.setattr(native, "RETIRED", "retired", raising=False)
    addr = lodge.root / ".space" / "pal-live" / "a1"
    addr.mkdir(parents=True)
    lodge.registry.create("pal-live", wolt="pal")
    lodge.registry.update("pal-live", wolt="pal", attempt="a1", inbox_adapter="native",
                          native={"kind": "codex-app-server", "addr": str(addr), "attempt": "a1"})
    wake.live = "pal-live"
    engine = types.SimpleNamespace(state=("ready", "ready", {"session_id": "th-1"}), results=[], stored=[])
    monkeypatch.setattr(native, "state", lambda record: engine.state, raising=False)
    monkeypatch.setattr(native, "deliver", lambda record, hint: (
        engine.stored.append(sessions.stored_resume_id(lodge.registry.get("pal-live", check_alive=False)))
        or (engine.results.pop(0) if engine.results else ("submitted", "ok"))))
    engine.addr = addr
    return engine


def test_the_engine_reported_thread_is_stored_before_the_hint_relies_on_it(lodge, codex, notices):
    mail(lodge)
    used = record(lodge, "pal-live")["last_activity"]
    inbox_wake._wake(str(lodge.root), "pal", once=True)  # a publication pickup, before any ready call
    assert codex.stored == ["th-1"] and notices.lines == [("hinted", seqs(lodge), "pal-live", None)]
    assert record(lodge, "pal-live")["last_activity"] == used  # an adopted id is not use


@pytest.mark.parametrize("owner", ["self", "other"])
def test_a_thread_owned_elsewhere_is_refused_and_never_hinted(lodge, codex, notices, owner):
    if owner == "self":
        lodge.registry.update("pal-live", wolt="pal", harness_session_id="th-0")
    else:
        lodge.registry.create("pal-old", wolt="pal")
        lodge.registry.update("pal-old", wolt="pal", harness_session_id="th-1")
    mail(lodge)
    inbox_wake._wake(str(lodge.root), "pal")
    assert codex.stored == [] and notices.lines == [("blocked", seqs(lodge), "hint_unowned", None)]


@pytest.mark.parametrize("change", [None, "retired", "resting", "paste"])
def test_an_already_stored_thread_is_not_claimed_again_but_still_checked(lodge, codex, notices, monkeypatch, change):
    lodge.registry.update("pal-live", wolt="pal", harness_session_id="th-1")
    if change == "retired":
        (codex.addr / "retired").touch()
    elif change:
        lodge.registry.update("pal-live", wolt="pal", **({"status": change} if change == "resting" else {"inbox_adapter": change}))
    fresh, claims = record(lodge, "pal-live"), []
    monkeypatch.setattr(sessions, "claim_native_id", lambda *args: claims.append(1) or "stale")
    assert inbox_wake._claim_native(lodge.registry, "pal-live", "pal", fresh) == ("stale" if change else "accepted")
    assert claims == ([1] if change else [])  # the same id: no write transaction; anything else is judged there


def test_a_retired_attempt_neither_claims_nor_hints_nor_answers(lodge, codex, notices):
    (codex.addr / "retired").touch()
    mail(lodge)
    inbox_wake._wake(str(lodge.root), "pal")
    assert codex.stored == [] and notices.lines == [] and "outcomes" not in wake_state(lodge)
    assert not sessions.stored_resume_id(record(lodge, "pal-live"))


def test_not_ready_answers_once_and_the_late_ready_pickup_still_hints(lodge, codex, notices):
    codex.state = ("pending", "not_ready", None)
    codex.results = [("pending", "not_ready")] * 2
    mail(lodge)
    mail(lodge, "k2", human=False)
    inbox_wake._wake(str(lodge.root), "pal")
    inbox_wake._wake(str(lodge.root), "pal")  # a repeat wake: nothing new to answer
    k1, = seqs(lodge)
    assert notices.lines == [("queued_not_ready", [k1], "pal-live", None)]
    assert notices.senders == [("pal", "queued_not_ready", False)] and "hinted" not in wake_state(lodge)
    assert [o["how"] for o in wake_state(lodge)["outcomes"]] == ["queued_not_ready"] * 2
    codex.state = ("ready", "ready", {"session_id": "th-1"})  # the trust prompt was answered: ready, late
    inbox_wake._wake(str(lodge.root), "pal", once=True)
    assert codex.stored == ["", "", "th-1"] and len(notices.lines) == 1  # hinted, with no second line
    assert wake_state(lodge)["hinted"] == {"session": "pal-live", "attempt": "a1"}
    assert rows(lodge.root, "SELECT state FROM inbox_messages WHERE priority=0") == [("queued",)]  # no claim, no ack


def test_startup_mail_already_answered_gets_no_not_ready_warning(lodge, codex, notices):
    codex.state, codex.results = ("pending", "not_ready", None), [("pending", "not_ready")]
    mail(lodge)
    inbox_wake._answer(str(lodge.root), "pal", "started", session="pal-live")  # its start answered it
    inbox_wake._wake(str(lodge.root), "pal", once=True)  # the publication pickup finds it not ready
    assert [line[0] for line in notices.lines] == ["started"] and notices.senders == []


def test_a_native_codex_locator_is_left_to_its_supervisor(lodge, monkeypatch):
    found = []
    monkeypatch.setattr(sessions, "get_harness", lambda name: {
        "discover_session_id": lambda data, since, taken: found.append(data["name"]) or "r-1"})
    for name, fields in (("pal-n", {"launching": {"attempt": "a1", "native": {"kind": "codex-app-server"}}}),
                         ("pal-p", {"harness": "codex"})):
        lodge.registry.create(name, wolt="pal")
        lodge.registry.update(name, wolt="pal", **fields)
    used = record(lodge, "pal-p")["last_activity"]
    assert sessions.discover_session_id_for("pal-n", timeout=1) == "" and found == []
    assert sessions.discover_session_id_for("pal-p", timeout=1) == "r-1" and found == ["pal-p"]
    assert record(lodge, "pal-p")["last_activity"] == used  # a discovered id is not use


# -- lanes: mail for one session is that session's, in the wake as in the store ----------------

def destinations(lodge):
    return [(name, hint.split(". Fetch")[0]) for name, hint, _ in lodge.calls.delivered]


def test_two_chats_on_two_sessions_each_get_their_own_mail_and_their_own_line(lodge, wake, notices, monkeypatch):
    """The cutover scenario: the owner talks to pal-a on Telegram and to pal-b on Slack at once."""
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    for name in ("pal-a", "pal-b"):
        lodge.registry.create(name, wolt="pal")
        lodge.registry.update(name, attempt=f"{name}-1")
    wake.live = "pal-b"  # the newest live session: before lanes, it got every hint
    telegram, slack = {"adapter": "telegram", "chat_id": "42"}, {"adapter": "slack", "chat": "D1"}
    for_a = mail(lodge, "a1", route={"session": "pal-a", "chat": telegram})
    for_b = mail(lodge, "b1", route={"session": "pal-b", "chat": slack})
    inbox_wake._wake(str(lodge.root), "pal")
    assert sorted(d[0] for d in lodge.calls.delivered) == ["pal-a", "pal-b"]
    assert sorted(notices.lines) == sorted([("hinted", [for_a.seq], "pal-a", telegram),
                                            ("hinted", [for_b.seq], "pal-b", slack)])
    a, b = lodge.store.grant("pal-a", "pal"), lodge.store.grant("pal-b", "pal")
    assert lodge.store.fetch(b).seq == for_b.seq and lodge.store.fetch(b).seq == for_b.seq  # never pal-a's
    got = lodge.store.fetch(a)
    assert got.seq == for_a.seq
    lodge.store.ack(a, got.seq, got.claim)
    more = mail(lodge, "a2", route={"session": "pal-a", "chat": telegram})  # pal-b still holds its claim
    inbox_wake._wake(str(lodge.root), "pal")
    assert [d[0] for d in lodge.calls.delivered][2:] == ["pal-a"]
    assert notices.lines[2:] == [("hinted", [more.seq], "pal-a", telegram)]


def test_wolt_mail_and_session_mail_for_the_same_session_are_one_hint(lodge, wake, notices, monkeypatch):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    lodge.registry.create("pal-a", wolt="pal")
    lodge.registry.update("pal-a", attempt="a1")
    wake.live = "pal-a"
    named, plain = mail(lodge, "k1", route={"session": "pal-a", "chat": None}), mail(lodge, "k2")
    inbox_wake._wake(str(lodge.root), "pal")
    assert [d[0] for d in lodge.calls.delivered] == ["pal-a"] and wake.starts == []
    assert sorted(notices.lines) == [("hinted", [named.seq], "pal-a", None), ("hinted", [plain.seq], "pal-a", None)]
    state = wake_state(lodge)
    assert state["answered"] == plain.seq and state["lanes"]["pal-a"]["answered"] == named.seq
    assert sorted(o["seq"] for o in state["outcomes"]) == [named.seq, plain.seq]


def test_a_session_being_resumed_never_delays_the_hint_of_one_that_is_up(lodge, resting, notices, monkeypatch):
    lodge.registry.create("pal-up", wolt="pal")
    lodge.registry.update("pal-up", attempt="u1", native={"kind": "claude", "addr": "x", "attempt": "u1"})
    monkeypatch.setattr(inbox_wake, "_live", lambda registry, wolt, name: name if name == "pal-up" else None)
    monkeypatch.setattr(inbox_wake, "_gone", lambda registry, wolt, name: False)
    order = []
    resume = sessions.resume_session
    monkeypatch.setattr(sessions, "resume_session", lambda *a, **k: order.append(("resume", a[0])) or resume(*a, **k))
    sys.modules["native_adapters"].deliver = lambda record_, hint: order.append(("hint", record_["name"])) or (
        "submitted", "ok")
    mail(lodge, "k1", route={"session": "pal-rest", "chat": None})  # admitted first, sorts first by name
    mail(lodge, "k2", route={"session": "pal-up", "chat": None})
    inbox_wake._wake(str(lodge.root), "pal")
    assert order == [("hint", "pal-up"), ("resume", "pal-rest")]
    assert wake_state(lodge)["lanes"]["pal-rest"]["reserved"]["session"] == "pal-rest"
    assert sorted(line[:1] + line[2:3] for line in notices.lines) == [("hinted", "pal-up"), ("resumed", "pal-rest")]


def test_only_wolt_mail_starts_a_session_and_only_once(lodge, wake, notices, monkeypatch):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    lodge.registry.create("pal-a", wolt="pal")
    named = mail(lodge, "k1", route={"session": "pal-a", "chat": None})
    sessions.stop_session("pal-a")  # the stop that lands after the admission
    inbox_wake._wake(str(lodge.root), "pal")
    assert wake.starts == [] and lodge.calls.delivered == []  # nobody is brought up in its place
    assert notices.lines == [("blocked", [named.seq], "session_stopped", None)]
    assert notices.senders == [("pal", "session_stopped", False)]
    first, second = mail(lodge, "k2"), mail(lodge, "k3")
    inbox_wake._wake(str(lodge.root), "pal")
    (kw, _), = wake.starts  # one start for the wolt's own mail, none for the held one
    assert notices.lines[1:] == [("started", [first.seq, second.seq], kw["name"], None)]
    assert rows(lodge.root, "SELECT session, state FROM inbox_messages ORDER BY seq") == [
        ("pal-a", "queued"), (None, "queued"), (None, "queued")]
    assert wake_state(lodge)["lanes"]["pal-a"]["stuck"] == "session_stopped"


def test_a_stopped_sessions_mail_is_hinted_when_the_owner_resumes_it(lodge, wake, notices, monkeypatch):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    lodge.registry.create("pal-a", wolt="pal")
    named = mail(lodge, "k1", route={"session": "pal-a", "chat": None})
    lodge.registry.update("pal-a", status="stopped")
    inbox_wake._wake(str(lodge.root), "pal")
    lodge.registry.update("pal-a", status="running", attempt="a2")  # the owner resumed it: its ready pickup
    inbox_wake._wake(str(lodge.root), "pal", once=True)
    assert [d[0] for d in lodge.calls.delivered] == ["pal-a"]
    assert notices.lines == [("blocked", [named.seq], "session_stopped", None)]  # answered once already
    assert "stuck" not in wake_state(lodge)["lanes"]["pal-a"]


def test_an_unresolved_launch_holds_every_lane(lodge, resting, notices):
    lodge.registry.create("pal-other", wolt="pal")
    sessions.mark_launching(lodge.registry, "pal-other", "pal", "claude", "native")
    named = mail(lodge, "k1", route={"session": "pal-rest", "chat": None})
    plain = mail(lodge, "k2")
    inbox_wake._wake(str(lodge.root), "pal")
    assert resting.spawned == []
    assert sorted(notices.lines) == [("blocked", [named.seq], "launch_unknown", None),
                                     ("blocked", [plain.seq], "launch_unknown", None)]


def test_rearm_clears_every_lanes_reservation_and_keeps_its_cursor(lodge, resting, notices, monkeypatch):
    named = mail(lodge, "k1", route={"session": "pal-rest", "chat": None})
    inbox_wake._failed(str(lodge.root), "pal", "error", "pal-rest")
    assert notices.lines == [("error", [named.seq], "error", None)]
    lodge.store.set_wake("pal", {"reserved": {"session": "pal-rest", "at": 1}}, "pal-rest")
    inbox_wake.rearm(str(lodge.root), "pal")
    assert wake_state(lodge)["lanes"] == {"pal-rest": {"answered": named.seq}}


def test_a_notice_to_agent_senders_names_only_the_blocked_lanes_mail(lodge):
    wolt(lodge.root, "nunu")
    for name, owner in (("pal-a", "pal"), ("nunu-s9", "nunu")):
        lodge.registry.create(name, wolt=owner)
    token = lodge.store.grant("nunu-s9", "nunu")
    named = lodge.store.send(token, "pal", "k1", "hello", session="pal-a")
    plain = lodge.store.send(token, "pal", "k2", "hello")
    assert [m["seq"] for m in lodge.store.unnoticed_agent_mail("pal", "session_stopped", "pal-a")] == [named.seq]
    assert [m["seq"] for m in lodge.store.unnoticed_agent_mail("pal", "busy", None)] == [plain.seq]
    assert [m["seq"] for m in lodge.store.unnoticed_agent_mail("pal", "busy")] == [named.seq, plain.seq]


def _idle(seconds=5):
    deadline = time.monotonic() + seconds
    while inbox_wake._PENDING and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not inbox_wake._PENDING


def test_mail_acknowledged_before_any_wake_still_gets_its_outcome_after_a_restart(lodge, wake, notices, monkeypatch):
    """The session's cursor is set with the admission, so "nothing queued" is not "nothing to answer"."""
    monkeypatch.setattr(inbox_wake, "_schedule", inbox_wake._run)
    lodge.registry.create("pal-a", wolt="pal")
    chat = {"adapter": "telegram", "chat_id": "42"}
    first = mail(lodge, "k1", route={"session": "pal-a", "chat": chat})  # its notify never ran: the lodge went down
    token = lodge.store.grant("pal-a", "pal")
    got = lodge.store.fetch(token)
    lodge.store.ack(token, got.seq, got.claim)
    assert lodge.store.queued_wolts() == [] and lodge.store.wake_wolts() == ["pal"]
    inbox_wake.reconcile(lodge.root)  # boot
    assert notices.lines == [("hinted", [first.seq], "pal-a", chat)] and lodge.calls.delivered == []
    assert [o for o in wake_state(lodge)["outcomes"] if o["seq"] == first.seq] == [
        {"seq": first.seq, "how": "hinted", "session": "pal-a"}]
    inbox_wake.reconcile(lodge.root)
    assert len(notices.lines) == 1 and lodge.store.wake_wolts() == []  # answered once, and the lane is done


def test_an_answer_never_covers_mail_admitted_after_the_wake_read(lodge, wake, notices, monkeypatch):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    lodge.registry.create("pal-a", wolt="pal")
    lodge.registry.update("pal-a", attempt="a1")
    monkeypatch.setattr(inbox_wake, "_gone", lambda registry, wolt, name: False)
    first, late = mail(lodge, "k1", route={"session": "pal-a", "chat": None}), []
    sys.modules["native_adapters"].deliver = lambda record_, hint: late.append(
        mail(lodge, "k2", route={"session": "pal-a", "chat": None})) or ("submitted", "ok")
    inbox_wake._wake(str(lodge.root), "pal")
    assert notices.lines == [("hinted", [first.seq], "pal-a", None)]  # the late one is its own wake's
    assert wake_state(lodge)["lanes"]["pal-a"]["answered"] == first.seq
    assert [m["seq"] for m in lodge.store.wake_facts("pal", "pal-a")["unanswered"]] == [late[0].seq]


def test_a_session_stuck_in_its_resume_holds_no_other_lane(lodge, notices, monkeypatch):
    """A is blocked inside its resume. Live B is hinted meanwhile; resting C waits for that launch
    instead of being called unknown, and is resumed when A's ends. A's own outcome survives."""
    for name in ("pal-a", "pal-c"):
        sessions.start_session(wolt="pal", name=name, execution_policy="prompt")
        lodge.registry.update(name, status="resting", harness_session_id=f"conv-{name}")
    lodge.registry.create("pal-b", wolt="pal")
    lodge.registry.update("pal-b", attempt="b1", native={"kind": "claude", "addr": "x", "attempt": "b1"})
    monkeypatch.setattr(sessions, "resolve_active_session", lambda wolt, registry=None: "pal-b")
    monkeypatch.setattr(inbox_wake, "_gone", lambda registry, wolt, name: False)
    monkeypatch.setattr(inbox_wake, "_live", lambda registry, wolt, name: name if name == "pal-b" else None)
    entered, release, resumed = threading.Event(), threading.Event(), []

    def resume(name, prompt, only_resting=False, revived=None):
        resumed.append(name)
        if name == "pal-a":
            sessions.mark_launching(lodge.registry, name, "pal", "claude", "native")
            entered.set()
            assert release.wait(10)
            lodge.registry.update(name, launching=None)
        lodge.registry.update(name, status="running", attempt=f"{name}-2")
    monkeypatch.setattr(sessions, "resume_session", resume)
    for_a = mail(lodge, "a1", route={"session": "pal-a", "chat": None})
    inbox_wake.notify_admitted(lodge.root, for_a)
    assert entered.wait(5)
    for_b = mail(lodge, "b1", route={"session": "pal-b", "chat": None})
    plain = mail(lodge, "p1")
    for_c = mail(lodge, "c1", route={"session": "pal-c", "chat": None})
    for status in (for_b, plain, for_c):
        inbox_wake.notify_admitted(lodge.root, status)
    deadline = time.monotonic() + 5
    while len(notices.lines) < 2 and time.monotonic() < deadline:
        time.sleep(0.02)
    time.sleep(0.2)
    # while A is still inside its resume: B has both hints' outcomes, C and A have none, nobody is "unknown"
    assert sorted(notices.lines) == [("hinted", [for_b.seq], "pal-b", None), ("hinted", [plain.seq], "pal-b", None)]
    assert resumed == ["pal-a"] and (str(lodge.root), "pal") in inbox_wake._DEFERRED
    release.set()
    _idle()
    assert resumed == ["pal-a", "pal-c"]
    assert sorted(notices.lines) == [("hinted", [for_b.seq], "pal-b", None), ("hinted", [plain.seq], "pal-b", None),
                                     ("resumed", [for_a.seq], "pal-a", None), ("resumed", [for_c.seq], "pal-c", None)]
    assert not inbox_wake._RESUMING and not inbox_wake._DEFERRED


# -- the owner's message brings its conversation back: decided at admission, done by the wake --

def test_the_wake_resumes_a_session_the_owner_stopped_when_their_message_revived_it(lodge, resting, notices):
    sessions.stop_session("pal-rest")
    chat = {"adapter": "telegram", "chat_id": "42"}
    status = lodge.store.admit("connector:telegram", "k1", "pal", "hello", human=True,
                               route={"session": "pal-rest", "chat": chat}, revive="pal-fresh-000009")
    assert (status.session, status.revive) == ("pal-rest", "resume")
    again = lodge.store.admit("connector:telegram", "k1", "pal", "hello", human=True,
                              route={"session": "pal-rest", "chat": chat}, revive="pal-other-000010")
    assert (again.seq, again.session, again.revive) == (status.seq, "pal-rest", None)  # a resend decides nothing
    inbox_wake._wake(str(lodge.root), "pal")
    (command,) = resting.spawned
    assert command.endswith("pal-rest --resume") and record(lodge, "pal-rest")["status"] == "running"
    assert notices.lines == [("resumed", [status.seq], "pal-rest", chat)]
    assert "revive" not in wake_state(lodge)["lanes"]["pal-rest"]
    sessions.stop_session("pal-rest")  # a stop after it: an ordinary stop, and it wins
    inbox_wake._wake(str(lodge.root), "pal")
    assert len(resting.spawned) == 1 and notices.lines[1:] == [("blocked", [status.seq], "session_stopped", chat)]


def test_the_wake_resumes_an_orphaned_session_for_the_owners_message_and_a_later_stop_wins(lodge, resting, notices):
    """A session whose runtime went away under it (a restart) was ended by nobody: the owner's
    message to it resumes its conversation. A wolt's mail does not, and a stop since wins."""
    lodge.registry.update("pal-rest", status="orphaned", orphaned_reason="runtime_gone")
    with pytest.raises(inbox.Refused) as refused:  # no revive without the owner's word
        lodge.store.admit("wolt:nunu", "k0", "pal", "hello", route={"session": "pal-rest"})
    assert refused.value.code == "session_ended"
    chat = {"adapter": "telegram", "chat_id": "42"}
    status = lodge.store.admit("connector:telegram", "k1", "pal", "hello", human=True,
                               route={"session": "pal-rest", "chat": chat}, revive="pal-fresh-000009")
    assert (status.session, status.revive) == ("pal-rest", "resume")
    inbox_wake._wake(str(lodge.root), "pal")
    (command,) = resting.spawned
    assert command.endswith("pal-rest --resume") and record(lodge, "pal-rest")["status"] == "running"
    assert notices.lines == [("resumed", [status.seq], "pal-rest", chat)]
    lodge.registry.update("pal-rest", status="orphaned", orphaned_reason="runtime_gone")  # lost again
    again = lodge.store.admit("connector:telegram", "k2", "pal", "hello", human=True,
                              route={"session": "pal-rest", "chat": chat}, revive="pal-fresh-000010")
    assert again.revive == "resume"
    sessions.stop_session("pal-rest")  # the owner's later word
    inbox_wake._wake(str(lodge.root), "pal")
    assert len(resting.spawned) == 1 and record(lodge, "pal-rest")["status"] == "stopped"
    # nobody read the first message in this test, so both are still held for the session
    assert notices.lines[1:] == [("blocked", [status.seq, again.seq], "session_stopped", chat)]
    assert rows(lodge.root, "SELECT session, state FROM inbox_messages") == [("pal-rest", "queued")] * 2


def test_the_wake_starts_the_fresh_session_an_owners_message_was_readdressed_to(lodge, wake, notices, monkeypatch):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    lodge.registry.create("pal-old", wolt="pal")
    lodge.registry.update("pal-old", status="completed")
    lodge.registry.create("pal-b", wolt="pal")  # a live sibling: never the one
    wake.live = "pal-b"
    chat = {"adapter": "telegram", "chat": "42"}
    status = lodge.store.admit("connector:telegram", "k1", "pal", "hello", human=True,
                               route={"session": "pal-old", "chat": chat}, revive="pal-fresh-000009")
    assert (status.session, status.revive) == ("pal-fresh-000009", "start")
    assert lodge.store.fetch(lodge.store.grant("pal-b", "pal")) is None
    inbox_wake._wake(str(lodge.root), "pal")
    (kw, _), = wake.starts
    assert kw["name"] == "pal-fresh-000009" and kw["wolt"] == "pal" and "hello" not in kw["prompt"]
    assert notices.lines == [("started", [status.seq], "pal-fresh-000009", chat)] and lodge.calls.delivered == []
    assert "revive" not in wake_state(lodge)["lanes"]["pal-fresh-000009"]
    inbox_wake._wake(str(lodge.root), "pal")  # restart or a second wake: never a second session
    assert len(wake.starts) == 1
    got = lodge.store.fetch(lodge.store.grant("pal-fresh-000009", "pal"))
    assert got.seq == status.seq


def test_a_revival_admitted_just_before_a_restart_is_carried_out_at_boot(lodge, wake, notices, monkeypatch):
    monkeypatch.setattr(inbox_wake, "_schedule", inbox_wake._run)
    lodge.registry.create("pal-old", wolt="pal")
    lodge.registry.update("pal-old", status="completed")
    status = lodge.store.admit("connector:telegram", "k1", "pal", "hello", human=True,
                               route={"session": "pal-old", "chat": None}, revive="pal-fresh-000009")
    inbox_wake.reconcile(lodge.root)  # the lodge went down before the admission's own wake
    assert [kw["name"] for kw, _ in wake.starts] == ["pal-fresh-000009"]
    assert notices.lines == [("started", [status.seq], "pal-fresh-000009", None)]


@pytest.fixture
def timers(monkeypatch):
    """Recheck timers, held: fire them by hand."""
    held = []
    monkeypatch.setattr(inbox_wake, "_timer", lambda delay, fire: held.append(fire))
    for table in (inbox_wake._RECHECKS, inbox_wake._TIMERS, inbox_wake._HINTS):
        table.clear()
    return held


def test_a_stop_after_the_owners_message_is_newer_than_it_and_wins(lodge, resting, notices):
    """The message asked for the session back out of the stop it saw. Stopped again before the
    wake got to it (resumed by hand and stopped, or just stopped again): that stop is the
    owner's later word. Nothing is relaunched and the mail stays queued for its session."""
    sessions.stop_session("pal-rest")
    chat = {"adapter": "telegram", "chat_id": "42"}
    status = lodge.store.admit("connector:telegram", "k1", "pal", "hello", human=True,
                               route={"session": "pal-rest", "chat": chat}, revive="pal-fresh-000009")
    assert status.revive == "resume" and wake_state(lodge)["lanes"]["pal-rest"]["seen"]["stop"]
    sessions.stop_session("pal-rest")
    inbox_wake._wake(str(lodge.root), "pal")
    assert resting.spawned == [] and record(lodge, "pal-rest")["status"] == "stopped"
    assert not record(lodge, "pal-rest").get("resume_failed")  # nothing failed: it stays resumable
    assert notices.lines == [("blocked", [status.seq], "session_stopped", chat)]
    assert rows(lodge.root, "SELECT session, state FROM inbox_messages") == [("pal-rest", "queued")]
    again = lodge.store.admit("connector:telegram", "k2", "pal", "hello", human=True,
                              route={"session": "pal-rest", "chat": chat}, revive="pal-fresh-000010")
    assert again.revive == "resume"  # their next message sees this stop, and brings it back
    inbox_wake._wake(str(lodge.root), "pal")
    assert len(resting.spawned) == 1 and record(lodge, "pal-rest")["status"] == "running"


def test_a_stop_that_lands_at_the_relaunch_itself_wins_under_the_launchers_lock(lodge, resting, notices, monkeypatch):
    real = sessions.resume_session
    sessions.stop_session("pal-rest")
    status = lodge.store.admit("connector:telegram", "k1", "pal", "hello", human=True,
                               route={"session": "pal-rest", "chat": None}, revive="pal-fresh-000009")

    def stop_first(name, prompt="", **kw):  # after the wake chose it, before the relaunch takes the lock
        lodge.registry.update(name, stop="a-later-stop", finished_at=int(time.time()) + 5)
        return real(name, prompt, **kw)
    monkeypatch.setattr(sessions, "resume_session", stop_first)
    inbox_wake._wake(str(lodge.root), "pal")
    assert resting.spawned == [] and "launching" not in record(lodge, "pal-rest")
    assert not record(lodge, "pal-rest").get("resume_failed")
    assert notices.lines == [("blocked", [status.seq], "session_stopped", None)]
    assert rows(lodge.root, "SELECT session, state FROM inbox_messages") == [("pal-rest", "queued")]


@pytest.mark.parametrize("launch", ["start", "fresh", "resume"])
def test_a_launcher_that_publishes_its_attempt_and_then_raises_is_not_a_known_failure(lodge, notices, monkeypatch,
                                                                                     timers, launch):
    """Once the launcher was called, an exception no longer says nothing happened. No error is
    answered, nothing is marked failed, no second session is started: the lane is looked at
    again and the registry says what became of the attempt."""
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    monkeypatch.setattr(inbox_wake, "_gone", lambda registry, wolt, name: False)
    monkeypatch.setattr(sessions, "resolve_active_session", lambda wolt, registry=None: None)
    calls = []

    def start(**kw):
        calls.append(kw["name"])
        lodge.registry.create(kw["name"], wolt=kw["wolt"])
        lodge.registry.update(kw["name"], attempt="a1", runtime={"x": 1})
        raise RuntimeError("lost after the launch")

    def resume(name, prompt="", **kw):
        calls.append(name)
        lodge.registry.update(name, status="running", attempt="a2", runtime={"x": 1})
        raise sessions.ResumeFailed("lost after the launch")
    monkeypatch.setattr(sessions, "start_session", start)
    monkeypatch.setattr(sessions, "resume_session", resume)
    lane = None
    if launch == "start":
        sent = mail(lodge)
    elif launch == "fresh":
        lodge.registry.create("pal-old", wolt="pal")
        lodge.registry.update("pal-old", status="completed")
        sent = lodge.store.admit("connector:telegram", "k1", "pal", "hello", human=True,
                                 route={"session": "pal-old", "chat": None}, revive="pal-fresh-000009")
        lane = "pal-fresh-000009"
    else:
        lodge.registry.create("pal-a", wolt="pal")
        lodge.registry.update("pal-a", status="resting", harness_session_id="conv-a", attempt="a1")
        sent = mail(lodge, route={"session": "pal-a", "chat": None})
        lane = "pal-a"
    key = (str(lodge.root), "pal", lane)
    inbox_wake._PENDING[key] = None
    inbox_wake._worker(*key[:2], False, lane)
    assert notices.lines == [] and notices.senders == [] and len(calls) == 1 and len(timers) == 1
    assert [m["seq"] for m in lodge.store.wake_facts("pal", lane)["unanswered"]] == [sent.seq]  # the cursor stands
    assert not any(r.get("resume_failed") for r in lodge.registry.records(wolt="pal"))
    name = calls[0]
    monkeypatch.setattr(sessions, "resolve_active_session", lambda wolt, registry=None: name)
    timers.pop()()
    inbox_wake._wake(str(lodge.root), "pal")  # the look after it: the session is there, and is hinted
    assert len(calls) == 1 and notices.lines == [("hinted", [sent.seq], name, None)]


def test_a_read_that_fails_before_the_resume_leaves_no_resuming_marker(lodge, resting, notices, monkeypatch, timers):
    """The worker marks the session as being resumed, then reads the registry. That read failing
    must not leave the marker: later wakes would take the session for one in mid-resume and
    leave its mail waiting until the lodge restarts."""
    lodge.registry.update("pal-rest", attempt="a1")
    sent = mail(lodge, route={"session": "pal-rest", "chat": None})
    real, failed = sessions.SessionRegistry.get, []

    def get(self, name=None, *a, **kw):
        if name == "pal-rest" and (str(lodge.root), "pal-rest") in inbox_wake._RESUMING and not failed:
            failed.append(1)
            raise OSError("the registry could not be read just then")
        return real(self, name, *a, **kw)
    monkeypatch.setattr(sessions.SessionRegistry, "get", get)
    key = (str(lodge.root), "pal", "pal-rest")
    inbox_wake._PENDING[key] = None
    inbox_wake._worker(*key[:2], False, "pal-rest")
    assert failed and not inbox_wake._RESUMING and resting.spawned == []
    assert notices.lines == [("error", [sent.seq], "error", None)]  # known to have done nothing
    assert rows(lodge.root, "SELECT session, state FROM inbox_messages") == [("pal-rest", "queued")]
    again = mail(lodge, "k2", route={"session": "pal-rest", "chat": None})
    inbox_wake._wake(str(lodge.root), "pal")  # a later wake resumes that same session
    assert len(resting.spawned) == 1 and record(lodge, "pal-rest")["status"] == "running"
    assert notices.lines[1:] == [("resumed", [again.seq], "pal-rest", None)] and not inbox_wake._RESUMING


def test_a_worker_that_gives_up_behind_another_hint_says_so_once(lodge, wake, notices, monkeypatch, timers):
    """A hint in flight that never finishes: the lane behind it is rechecked, and when the
    rechecks are spent the owner gets one line and the mail stays queued."""
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    monkeypatch.setattr(inbox_wake, "_gone", lambda registry, wolt, name: False)
    monkeypatch.setattr(inbox_wake, "FLIGHT_WAIT", 0.01)
    lodge.registry.create("pal-a", wolt="pal")
    lodge.registry.update("pal-a", attempt="a1")
    named = mail(lodge, "k1", route={"session": "pal-a", "chat": None})
    inbox_wake._HINTS[(str(lodge.root), "pal-a")] = {"attempt": "a1", "mark": None, "result": None,
                                                     "done": threading.Event()}
    for look in range(inbox_wake.RECHECKS):
        inbox_wake._wake(str(lodge.root), "pal")
        assert notices.lines == [] and len(timers) == 1
    inbox_wake._wake(str(lodge.root), "pal")  # the budget is spent
    assert notices.lines == [("queued_not_ready", [named.seq], "pal-a", None)]
    assert rows(lodge.root, "SELECT session, state FROM inbox_messages") == [("pal-a", "queued")]
    inbox_wake._wake(str(lodge.root), "pal")
    assert len(notices.lines) == 1  # said once


# -- one operation per session across workers; failures bounded; a wait with no callback rechecked --

def test_a_paste_session_busy_for_long_is_looked_at_slowly_and_gets_the_hint_when_ready(lodge, wake, notices,
                                                                                       monkeypatch):
    """A paste engine sends no turn-end. After the quick looks, the lane keeps being looked at,
    slower and slower up to SLOW_CAP, without a second line, and the hint goes in once the
    session takes input again. Then the budget starts over."""
    held = []
    monkeypatch.setattr(inbox_wake, "_timer", lambda delay, fire: held.append((delay, fire)))
    for table in (inbox_wake._RECHECKS, inbox_wake._TIMERS, inbox_wake._HINTS):
        table.clear()
    monkeypatch.setattr(inbox_wake, "_schedule", lambda root, wolt, **k: inbox_wake._wake(root, wolt))
    monkeypatch.setattr(inbox_wake, "_gone", lambda registry, wolt, name: False)
    lodge.registry.create("pal-a", wolt="pal")
    lodge.registry.update("pal-a", attempt="a1", inbox_adapter="paste")
    monkeypatch.setattr(inbox_wake, "_paste", lambda *a, **k: ("pending", "not_ready"))
    named = mail(lodge, "k1", route={"session": "pal-a", "chat": None})
    inbox_wake._wake(str(lodge.root), "pal")
    delays = []
    for look in range(inbox_wake.RECHECKS + 6):
        delay, fire = held.pop()
        delays.append(delay)
        fire()
    assert delays == [inbox_wake.RECHECK] * inbox_wake.RECHECKS + [30.0, 60.0, 120.0, 240.0, 300.0, 300.0]
    assert notices.lines == [("queued_not_ready", [named.seq], "pal-a", None)]  # said once, then quiet
    monkeypatch.setattr(inbox_wake, "_paste", lambda *a, **k: ("submitted", "ok"))
    held.pop()[1]()  # the next slow look: the input box is back
    assert wake_state(lodge)["lanes"]["pal-a"]["hinted"]["attempt"] == "a1" and not held
    assert len(notices.lines) == 1 and not inbox_wake._RECHECKS


def test_slow_looks_end_and_the_lane_waits_for_the_next_wake(lodge, wake, notices, monkeypatch):
    held = []
    monkeypatch.setattr(inbox_wake, "_timer", lambda delay, fire: held.append(fire))
    for table in (inbox_wake._RECHECKS, inbox_wake._TIMERS, inbox_wake._HINTS):
        table.clear()
    monkeypatch.setattr(inbox_wake, "SLOW_LOOKS", 3)
    monkeypatch.setattr(inbox_wake, "_schedule", lambda root, wolt, **k: inbox_wake._wake(root, wolt))
    monkeypatch.setattr(inbox_wake, "_gone", lambda registry, wolt, name: False)
    lodge.registry.create("pal-a", wolt="pal")
    lodge.registry.update("pal-a", attempt="a1", inbox_adapter="paste")
    monkeypatch.setattr(inbox_wake, "_paste", lambda *a, **k: ("pending", "not_ready"))
    mail(lodge, "k1", route={"session": "pal-a", "chat": None})
    inbox_wake._wake(str(lodge.root), "pal")
    looks = 1
    while held:
        held.pop()()
        looks += 1
    assert looks == 1 + inbox_wake.RECHECKS + 3 and len(notices.lines) == 1
    assert rows(lodge.root, "SELECT state FROM inbox_messages") == [("queued",)]  # custody kept


def test_workers_that_want_the_same_session_share_one_hint_and_later_mail_gets_its_own(lodge, wake, notices,
                                                                                      monkeypatch, timers):
    """The session's own lane, the wolt's lane and a pickup pass all pick pal-a at once."""
    lodge.registry.create("pal-a", wolt="pal")
    lodge.registry.update("pal-a", attempt="a1")
    wake.live = "pal-a"
    monkeypatch.setattr(inbox_wake, "_gone", lambda registry, wolt, name: False)
    entered, release, sent = threading.Event(), threading.Event(), []

    def deliver(record_, hint):
        sent.append(record_["attempt"])
        entered.set()
        assert release.wait(10)
        return "submitted", "ok"
    sys.modules["native_adapters"].deliver = deliver
    named, plain = mail(lodge, "k1", route={"session": "pal-a", "chat": None}), mail(lodge, "k2")
    inbox_wake.notify_admitted(lodge.root, named)
    assert entered.wait(5)
    inbox_wake.notify_admitted(lodge.root, plain)  # the wolt's lane: the same session
    inbox_wake._schedule(str(lodge.root), "pal", once=False)  # a turn end's pass over every lane
    time.sleep(0.3)
    assert sent == ["a1"] and notices.lines == []  # one in flight; nobody answered on a guess
    late = mail(lodge, "k3")  # after that hint went out: not covered by it
    release.set()
    _idle()
    inbox_wake.notify_admitted(lodge.root, late)
    _idle()
    # the first hint answers the two messages committed before it and never the late one, which
    # takes a second hint (from its own wake, or from the pass if that reached the lane after it)
    assert sent[:2] == ["a1", "a1"] and len(sent) <= 3  # a third: late's own wake after the pass already hinted for it
    answered = [seq for how, seqs_, session_, _ in notices.lines for seq in seqs_]
    assert sorted(answered) == [named.seq, plain.seq, late.seq] and {line[0] for line in notices.lines} == {"hinted"}
    first = next(line for line in notices.lines if named.seq in line[1])
    assert first == ("hinted", [named.seq], "pal-a", None)


def test_a_hint_to_an_earlier_attempt_never_answers_for_the_next(lodge, wake, notices, monkeypatch, timers):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    lodge.registry.create("pal-a", wolt="pal")
    lodge.registry.update("pal-a", attempt="a1")
    wake.live = "pal-a"
    monkeypatch.setattr(inbox_wake, "_gone", lambda registry, wolt, name: False)
    named, plain = mail(lodge, "k1", route={"session": "pal-a", "chat": None}), mail(lodge, "k2")
    told = {}
    inbox_wake._wake_lane(lodge.store, lodge.registry, str(lodge.root), "pal", "pal-a", False, told)
    lodge.registry.update("pal-a", attempt="a2")  # a turn ended and it relaunched between the two lanes
    inbox_wake._wake_lane(lodge.store, lodge.registry, str(lodge.root), "pal", None, False, told)
    assert [d[0] for d in lodge.calls.delivered] == ["pal-a", "pal-a"]  # the new attempt gets its own hint
    assert notices.lines == [("hinted", [named.seq], "pal-a", None), ("hinted", [plain.seq], "pal-a", None)]


def test_a_failure_before_any_effect_answers_only_the_mail_that_wake_read(lodge, wake, notices, monkeypatch, timers):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    first, late = mail(lodge), []

    def start(store, registry, wolt, facts, work=None):  # a second admission lands while the first wake is at work
        late.append(mail(lodge, "k2"))
        raise RuntimeError("boom")
    monkeypatch.setattr(inbox_wake, "_start", start)
    key = (str(lodge.root), "pal", None)
    inbox_wake._PENDING[key] = None
    inbox_wake._worker(*key[:2], False, None)
    assert notices.lines == [("error", [first.seq], "error", None)] and timers == []
    assert [m["seq"] for m in lodge.store.wake_facts("pal", None)["unanswered"]] == [late[0].seq]


@pytest.mark.parametrize("effect", ["hint", "resume"])
def test_a_failure_after_an_effect_began_answers_nothing_and_is_looked_at_again(lodge, wake, notices, monkeypatch,
                                                                              timers, effect):
    """An exception after a hint went out or a resume began does not say whether it arrived."""
    scheduled = []
    monkeypatch.setattr(inbox_wake, "_schedule", lambda root, wolt, once=False, lane=None: scheduled.append(lane))
    monkeypatch.setattr(inbox_wake, "_gone", lambda registry, wolt, name: False)
    lodge.registry.create("pal-a", wolt="pal")
    lodge.registry.update("pal-a", attempt="a1", **({} if effect == "hint" else {
        "status": "resting", "harness_session_id": "conv-a"}))
    sys.modules["native_adapters"].deliver = lambda record_, hint: 1 / 0
    monkeypatch.setattr(sessions, "resume_session", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
    named = mail(lodge, "k1", route={"session": "pal-a", "chat": None})
    key = (str(lodge.root), "pal", "pal-a")
    inbox_wake._PENDING[key] = None
    try:
        inbox_wake._worker(*key[:2], False, "pal-a")
    except KeyboardInterrupt:  # the worker itself died inside the resume
        inbox_wake._PENDING.pop(key, None)
        assert notices.lines == [] and not inbox_wake._RESUMING
        return
    assert notices.lines == [] and notices.senders == []  # nothing claimed either way
    assert [m["seq"] for m in lodge.store.wake_facts("pal", "pal-a")["unanswered"]] == [named.seq]
    assert len(timers) == 1 and not inbox_wake._HINTS
    timers.pop()()
    assert scheduled == ["pal-a"]  # the lane's own recheck


def test_a_session_never_ready_for_a_paste_is_rechecked_then_said_once(lodge, wake, notices, monkeypatch, timers):
    monkeypatch.setattr(inbox_wake, "_schedule", lambda *a, **k: None)
    monkeypatch.setattr(inbox_wake, "_gone", lambda registry, wolt, name: False)
    lodge.registry.create("pal-a", wolt="pal")
    lodge.registry.update("pal-a", attempt="a1", inbox_adapter="paste")
    monkeypatch.setattr(inbox_wake, "_paste", lambda *a, **k: ("pending", "not_ready"))
    named = mail(lodge, "k1", route={"session": "pal-a", "chat": None})
    for look in range(inbox_wake.RECHECKS):
        inbox_wake._wake(str(lodge.root), "pal")
        assert notices.lines == [] and len(timers) == 1  # one timer per lane, however many looks
    timers.pop()()
    inbox_wake._wake(str(lodge.root), "pal")  # the budget is spent
    assert notices.lines == [("queued_not_ready", [named.seq], "pal-a", None)]
    assert rows(lodge.root, "SELECT session, state FROM inbox_messages") == [("pal-a", "queued")]  # custody kept
    monkeypatch.setattr(inbox_wake, "_paste", lambda *a, **k: ("submitted", "ok"))
    inbox_wake._wake(str(lodge.root), "pal")  # a later look reaches it
    assert len(notices.lines) == 1 and wake_state(lodge)["lanes"]["pal-a"]["hinted"]["attempt"] == "a1"


# -- mail left queued after its hint: hinted again slowly, then said once, never at every turn end ------

@pytest.fixture
def turns(lodge, wake, notices, monkeypatch):
    """pal-a is live and its engine reports turn ends. Wakes run at once; the clock and timers go by hand."""
    t = types.SimpleNamespace(now=0.0, timers=[])
    monkeypatch.setattr(inbox_wake, "_clock", lambda: t.now)
    monkeypatch.setattr(inbox_wake, "_timer", lambda delay, fire: t.timers.append((delay, fire)))
    monkeypatch.setattr(inbox_wake, "_schedule", lambda root, wolt, once=False, lane=inbox_wake.EVERY:
                        inbox_wake._run(root, wolt, once, lane))
    store = inbox.Store(lodge.root, limits(name_chars=64))
    for name in ("pal-a", "pal-b"):
        lodge.registry.create(name, wolt="pal")
        lodge.registry.update(name, attempt="a1", runtime={"x": 1})
    t.tokens = {name: store.grant(name, "pal") for name in ("pal-a", "pal-b")}
    wake.live = "pal-a"

    def end(times=1, attempt="a1"):
        for _ in range(times):
            assert inbox_wake.ready(lodge.root, t.tokens["pal-a"], "pal-a", attempt, "turn_end")
        return [name for name, *_ in lodge.calls.delivered]
    t.end = end
    return t


def test_turn_ends_over_and_over_hint_once_for_the_same_mail_and_at_once_for_newer(lodge, turns):
    mail(lodge)
    assert turns.end(20) == ["pal-a"]
    assert [delay for delay, _ in turns.timers] == [30]  # one look later, not one per turn end
    turns.now = 29
    assert turns.end() == ["pal-a"]
    mail(lodge, "k2")
    assert turns.end(20) == ["pal-a"] * 2
    turns.now = 30
    turns.timers[0][1]()  # the first mail's timer: the newer hint has its own wait
    assert len(lodge.calls.delivered) == 2 and [delay for delay, _ in turns.timers] == [30, 30]


@pytest.mark.parametrize("then", ["newer mail", "a new attempt"])
def test_mail_never_taken_is_hinted_ever_more_slowly_then_said_once_and_newer_mail_still_hints(lodge, turns, notices,
                                                                                               then):
    first = mail(lodge)
    turns.end()
    waits = []
    for hints in [*range(2, 11), 10]:  # the last wait is the tenth hint's own, before anything is said
        turns.end(2)  # held back: these arm the one timer
        (delay, fire), = turns.timers
        turns.timers.clear()
        waits.append(delay)
        turns.now += delay
        assert len(notices.lines) == 1
        fire()  # no turn end comes any more: the timer alone brings the next hint
        assert len(lodge.calls.delivered) == hints
    assert waits == [30, 60, 120, 240, 480, 900, 900, 900, 900, 900]
    assert len(lodge.calls.delivered) == inbox_wake.REPEAT_HINT_MAX == 10
    turns.now += 10_000
    turns.end(20)
    assert len(lodge.calls.delivered) == 10 and turns.timers == []
    assert notices.lines == [("hinted", [first.seq], "pal-a", None), ("blocked", [first.seq], "no_progress", None)]
    assert notices.senders == [("pal", "no_progress", False)]
    assert rows(lodge.root, "SELECT state FROM inbox_messages") == [("queued",)]
    if then == "newer mail":
        mail(lodge, "k2")
        turns.end(5)
    else:
        lodge.registry.update("pal-a", attempt="a2")
        turns.end(5, attempt="a2")
    assert len(lodge.calls.delivered) == 11 and [delay for delay, _ in turns.timers] == [30]  # the count starts over


def test_a_busy_answer_is_no_hint_so_the_turns_end_hints_at_once(lodge, turns):
    place = sys.modules["native_adapters"].deliver
    sys.modules["native_adapters"].deliver = lambda record, hint: ("pending", "busy")
    mail(lodge)
    assert turns.end() == []
    sys.modules["native_adapters"].deliver = place
    assert turns.end(5) == ["pal-a"]


@pytest.mark.parametrize("how", ["took one of two", "gave it back", "rearm"])
def test_progress_or_a_rearm_starts_the_count_over(lodge, turns, how):
    mail(lodge)
    if how == "took one of two":
        mail(lodge, "k2")
    assert turns.end(3) == ["pal-a"]
    if how == "rearm":
        inbox_wake.rearm(lodge.root, "pal")
    else:
        got = lodge.store.fetch(turns.tokens["pal-a"])
        if how == "took one of two":
            lodge.store.ack(turns.tokens["pal-a"], got.seq, got.claim)
        else:
            turns.end()  # nothing queued
            lodge.store.release(turns.tokens["pal-a"], got.seq, got.claim)
        turns.end()
    assert turns.end(3) == ["pal-a"] * 2


def test_each_session_has_its_own_count_whatever_lanes_its_mail_is_in(lodge, turns):
    mail(lodge, "wolt")  # the wolt's own mail goes to pal-a too
    mail(lodge, "a", route={"session": "pal-a", "chat": None})
    assert turns.end(5) == ["pal-a"]  # two lanes, one hint
    mail(lodge, "b", route={"session": "pal-b", "chat": None})
    assert turns.end(5) == ["pal-a", "pal-b"]  # newer mail for pal-b is not newer mail for pal-a
    got = lodge.store.fetch(turns.tokens["pal-b"])
    lodge.store.ack(turns.tokens["pal-b"], got.seq, got.claim)
    assert turns.end(5) == ["pal-a", "pal-b"]  # nor is pal-b's progress pal-a's


def test_a_hint_to_one_session_never_stands_for_older_mail_another_was_not_hinted_for(lodge, turns):
    place = sys.modules["native_adapters"].deliver
    sys.modules["native_adapters"].deliver = lambda record, hint: (
        ("pending", "busy") if record["name"] == "pal-b" else place(record, hint))
    mail(lodge, "b", route={"session": "pal-b", "chat": None})
    mail(lodge, "a", route={"session": "pal-a", "chat": None})
    assert turns.end(3) == ["pal-a"]
    sys.modules["native_adapters"].deliver = place  # pal-b's turn is over
    assert turns.end(3) == ["pal-a", "pal-b"]


@pytest.mark.parametrize("lift", ["the window moves on", "the owner writes", "a rearm", "a new attempt"])
def test_an_attempt_gets_so_many_hints_in_a_window_however_fast_it_takes_new_mail(lodge, turns, notices, caplog, lift):
    lodge.store = inbox.Store(lodge.root, limits(keys=60))
    token, sent = turns.tokens["pal-a"], []
    for i in range(25):  # one every 10 s; each one it was hinted for, it takes
        turns.now = i * 10
        sent.append(lodge.store.admit("iwcl", f"m{i}", "pal", "hello", human=False))
        inbox_wake.notify_admitted(lodge.root, sent[-1])
        if i < 20:
            got = lodge.store.fetch(token)
            lodge.store.ack(token, got.seq, got.claim)
            turns.end()  # with nothing queued
    assert turns.end(5) == ["pal-a"] * 20 == ["pal-a"] * inbox_wake.HINT_CAP
    assert [round(delay) for delay, _ in turns.timers] == [400]  # one look, when the first hint is 600 s old
    assert [r.message for r in caplog.records if "capped" in r.message] == [
        "inbox hints to pal-a capped: 20 in 600s; its mail stays queued"]
    waiting = [m["seq"] for m in lodge.store.wake_facts("pal", None)["unanswered"]]
    assert waiting == [m.seq for m in sent[20:]]  # never recorded as hinted
    attempt = "a1"
    if lift == "the window moves on":
        turns.now = 600
        turns.timers[0][1]()
    elif lift == "the owner writes":
        owner = mail(lodge, "owner")
        inbox_wake.notify_admitted(lodge.root, owner)
        assert notices.lines == [("hinted", [owner.seq], "pal-a", None)]
        lodge.store.admit("iwcl", "late", "pal", "hello", human=False)  # others' newer mail still waits
    elif lift == "a rearm":
        inbox_wake.rearm(lodge.root, "pal")
    else:
        attempt = "a2"
        lodge.registry.update("pal-a", attempt=attempt)
    assert turns.end(5, attempt=attempt) == ["pal-a"] * 21  # hinted at once, and once


def test_a_window_that_ran_out_with_no_hint_since_is_forgotten_with_the_queue(lodge, turns):
    place = sys.modules["native_adapters"].deliver
    mail(lodge)
    assert turns.end() == ["pal-a"]
    turns.now = inbox_wake.HINT_WINDOW
    sys.modules["native_adapters"].deliver = lambda record, hint: ("pending", "busy")
    mail(lodge, "k2")
    turns.end()  # looked at, and not hinted: no hint is left in the window
    for _ in range(2):
        got = lodge.store.fetch(turns.tokens["pal-a"])
        lodge.store.ack(turns.tokens["pal-a"], got.seq, got.claim)
    turns.end()  # with nothing queued
    assert inbox_wake._WINDOWS.get((str(lodge.root), "pal", "pal-a")) is None
    sys.modules["native_adapters"].deliver = place
    mail(lodge, "k3")
    assert turns.end(3) == ["pal-a"] * 2
