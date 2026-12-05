"""The first inbox hint after a bare relaunch says where the wolt stands now; every other hint,
and the relaunch itself, stay as they were. test_inbox_wake's fake tmux and transport."""

import json
import sqlite3
import sys
from pathlib import Path

import inbox_wake
import pytest
import sessions
import team_roster
from test_inbox_paste import live
from test_inbox_wake import mail, record, wake_state

pytest_plugins = ["test_inbox_wake", "test_inbox_paste"]  # their lodge, notices and paste fixtures

TEAMS = "[Your teams"


@pytest.mark.parametrize("mode", ["paste", "native"])
def test_the_first_hint_after_a_bare_relaunch_carries_current_teams_once(lodge, paste, monkeypatch, mode):
    (lodge.root / "woltspace.json").write_text(json.dumps({
        "inbox": {"enabled": True, "native_hints": mode == "native"}, "teams": {"discovery": True}}))
    team_roster.Store(lodge.root).create("Current team", lead="pal")
    live(lodge, paste, "pal-rest")
    lodge.registry.update("pal-rest", status="resting", harness_session_id="conv-1")
    paste.live = None
    monkeypatch.setattr(sessions, "_tmux_alive", lambda data: False)
    monkeypatch.setattr(sessions, "_await_agent", lambda *a, **k: True)
    prepared = []
    native = sys.modules["native_adapters"]  # test_inbox_wake's fake: the command's native wiring too
    monkeypatch.setattr(native, "ASSETS", Path("/nonexistent"), raising=False)
    monkeypatch.setattr(native, "launch_env", lambda locator: {}, raising=False)

    def child_prepares():  # run-session.sh asks for the command late: during the pickup's wait for input
        if not prepared:
            prepared.append(sessions.prepare_session_command("pal-rest", "resume"))
    paste.during_quiet = child_prepares

    mail(lodge, human=False)
    inbox_wake._wake(str(lodge.root), "pal")  # resumes the resting session, with no prompt
    assert not paste.pastes and not lodge.calls.delivered
    due = record(lodge, "pal-rest")
    assert due["status"] == "running" and due["teams_due"] == due["attempt"]  # published together
    if mode == "native":
        child_prepares()

    paste.live = "pal-rest"
    inbox_wake._wake(str(lodge.root), "pal", once=True)  # its pickup
    inbox_wake._wake(str(lodge.root), "pal", once=True)  # one hint per attempt, as before
    mail(lodge, key="k2", human=False)
    inbox_wake._wake(str(lodge.root), "pal")
    (command,) = prepared
    assert TEAMS not in command  # the relaunch itself stays passive
    hints = [h for _, h, *_ in (paste.pastes if mode == "paste" else lodge.calls.delivered)]
    assert len(hints) == 2 and all("woltspace inbox fetch" in h for h in hints)
    assert hints[0].startswith(TEAMS) and '"Current team"' in hints[0] and TEAMS not in hints[1]
    assert "teams_due" not in record(lodge, "pal-rest")
    lodge.registry.update("pal-rest", teams_due="an-older-attempt")  # left from a launch since replaced
    mail(lodge, key="k3", human=False)
    inbox_wake._wake(str(lodge.root), "pal")
    last = (paste.pastes if mode == "paste" else lodge.calls.delivered)[-1][1]
    assert "woltspace inbox fetch" in last and TEAMS not in last


def test_a_failed_cleanup_never_changes_a_delivered_hint(lodge, paste, notices, monkeypatch):
    (lodge.root / "woltspace.json").write_text(json.dumps({"inbox": {"enabled": True}, "teams": {"discovery": True}}))
    team_roster.Store(lodge.root).create("Current team", lead="pal")
    row = live(lodge, paste, "pal-rest")
    lodge.registry.update("pal-rest", teams_due=row["attempt"])
    real_edit = sessions.SessionRegistry.edit

    def busy_after_the_paste(registry, *args, **kwargs):
        if paste.pastes:
            raise sqlite3.OperationalError("database is locked")
        return real_edit(registry, *args, **kwargs)
    monkeypatch.setattr(sessions.SessionRegistry, "edit", busy_after_the_paste)
    item = mail(lodge, human=False)
    inbox_wake._PENDING[(str(lodge.root), "pal", inbox_wake.EVERY)] = None
    inbox_wake._worker(str(lodge.root), "pal")  # the real worker: an escape here would record an error
    (_, hint, *_), = paste.pastes
    assert '"Current team"' in hint
    assert wake_state(lodge)["outcomes"][-1]["how"] == "hinted" and wake_state(lodge)["outcomes"][-1]["seq"] == item.seq
    assert record(lodge, "pal-rest")["teams_due"] == row["attempt"]  # left: the next hint shows it again
