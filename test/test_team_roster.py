"""Team roster writes, mailbox lifecycle and the on-disk restore contract."""

import sqlite3
import tarfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import inbox
import lodge_db
import pytest
from inbox_support import reader as running_reader
from team_roster import RosterRefused, Store, active_role
from wolt_archive import archive_wolt, delete_archived_wolt, unarchive_wolt

from woltspace.backup import (
    _TEAM_TABLES,
    ARCHIVE_ROOT,
    RestoreRefused,
    create_backup,
    restore_backup,
)

# Test fixture for the app-port layout in the pinned #708 draft.
_APP_PORT_MIGRATION = (8, (
    """CREATE TABLE app_ports (
            name TEXT PRIMARY KEY NOT NULL,
            port INTEGER NOT NULL UNIQUE CHECK(port BETWEEN 1024 AND 65535)
        )""",
    """CREATE TABLE app_port_claims (
            name TEXT NOT NULL, port INTEGER NOT NULL,
            PRIMARY KEY(name, port)
        )""",
))


def _wolt(root, name):
    config = root / name / "wolt" / "wolt.json"
    config.parent.mkdir(parents=True)
    config.write_text("{}")


@pytest.fixture
def roster(tmp_path):
    root = tmp_path / "wolts"
    _wolt(root, "alpha")
    _wolt(root, "beta")
    return root, Store(root)


def _role(root, team, mailbox):
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        return active_role(conn, team, mailbox)


def test_migration_9_layout_matches_offline_restore(roster, monkeypatch):
    root, _ = roster
    monkeypatch.setattr(lodge_db, "_MIGRATIONS", [m for m in lodge_db._MIGRATIONS if m[0] not in (11, 12)])
    with closing(lodge_db.connect(root)) as conn:
        layout = dict(conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name LIKE 'team%'"
        ))
        assert layout == _TEAM_TABLES
        assert lodge_db.applied_migrations(conn) == [1, 2, 3, 4, 5, 6, 7, 9, 10]


@pytest.mark.parametrize("first", [8, 9])
def test_app_ports_and_roster_migrations_apply_in_either_order(roster, monkeypatch, first):
    root, store = roster
    migrations = lodge_db._MIGRATIONS
    combined = [*migrations, _APP_PORT_MIGRATION]
    monkeypatch.setattr(lodge_db, "_MIGRATIONS", [entry for entry in combined if entry[0] in range(1, 8) or entry[0] in (first, 10)])
    monkeypatch.setattr(lodge_db, "_BREAKING", {6, 8, 10} if first == 8 else {6, 10})
    team = None
    if first == 8:
        with lodge_db.write(root) as conn:
            conn.execute("INSERT INTO app_ports VALUES ('demo', 4001)")
    else:
        team = store.create("Workshop", lead="alpha")
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        assert lodge_db.applied_migrations(conn) == sorted([1, 2, 3, 4, 5, 6, 7, first, 10])

    monkeypatch.setattr(lodge_db, "_MIGRATIONS", combined)
    monkeypatch.setattr(lodge_db, "_BREAKING", {6, 8, 10})
    if team is None:
        team = store.create("Workshop", lead="alpha")
    else:
        with lodge_db.write(root) as conn:
            conn.execute("INSERT INTO app_ports VALUES ('demo', 4001)")
    lead = store.add_member(team, "alpha")
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        assert lodge_db.applied_migrations(conn) == sorted(version for version, _ in combined)
        assert conn.execute("SELECT value FROM meta WHERE key = 'min_schema'").fetchone()[0] == "10"
        assert conn.execute("SELECT port FROM app_ports WHERE name = 'demo'").fetchone()[0] == 4001
        assert active_role(conn, team, lead) == "lead"
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()


def test_create_change_and_remove_lead_in_caller_transactions(roster):
    root, store = roster
    team = store.create("Workshop", lead="alpha", members=["beta"])
    alpha = store.add_member(team, "alpha")
    beta = store.add_member(team, "beta")
    assert (_role(root, team, alpha), _role(root, team, beta)) == ("lead", "member")
    other = store.create("Other", lead="alpha")
    with pytest.raises(RosterRefused, match="active member"):
        store.set_lead(other, beta)
    with pytest.raises(RosterRefused, match="assign another lead"):
        store.remove_member(team, alpha)
    store.set_lead(team, beta)
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        conn.execute("BEGIN")
        assert active_role(conn, team, alpha) == "member"
        store.remove_member(team, alpha)
        assert active_role(conn, team, alpha) == "member"  # caller's snapshot
    with lodge_db.write(root) as conn:
        assert active_role(conn, team, beta) == "lead"
        assert active_role(conn, team, alpha) is None


@pytest.mark.parametrize(("first", "second"), [
    ("Workshop", "Workshop"),
    ("Workshop\nOne", "Workshop One"),
    ("Workshop [one]", "Workshop (one)"),
    ("x" * 59 + "aa", "x" * 59 + "bb"),
    ("Café", "Cafe\u0301"),
])
def test_create_refuses_duplicate_display_names(roster, first, second):
    root, store = roster
    team = store.create(first, lead="alpha")
    with pytest.raises(RosterRefused, match="already has that displayed name"):
        store.create(second, lead="beta")
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        assert [tuple(row) for row in conn.execute("SELECT id, name FROM teams")] == [(team, first)]
        assert not conn.execute("SELECT 1 FROM inbox_mailboxes WHERE wolt = 'beta'").fetchone()


def test_concurrent_create_with_matching_display_names(roster):
    _, store = roster
    start = Barrier(2)

    def create(name, lead):
        start.wait(timeout=5)
        try:
            return store.create(name, lead=lead)
        except RosterRefused as exc:
            assert "already has that displayed name" in str(exc)
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(create, "Workshop\nOne", "alpha")
        second = pool.submit(create, "Workshop One", "beta")
        assert (first.result() is None) != (second.result() is None)


def test_invalid_member_rolls_back_team_and_mailbox_creation(roster):
    root, store = roster
    with pytest.raises(RosterRefused, match="no such lodge wolt"):
        store.create("Workshop", lead="alpha", members=["missing"])
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        assert not conn.execute("SELECT id FROM teams").fetchall()
        assert not conn.execute("SELECT id FROM inbox_mailboxes").fetchall()
    with pytest.raises(sqlite3.IntegrityError):
        store.add_member(999, "alpha")
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        assert not conn.execute("SELECT id FROM inbox_mailboxes").fetchall()


def test_database_rejects_invalid_lead_and_lead_removal(roster):
    root, store = roster
    team = store.create("Workshop", lead="alpha")
    lead = store.add_member(team, "alpha")
    with pytest.raises(sqlite3.IntegrityError), lodge_db.write(root) as conn:
        conn.execute("UPDATE teams SET lead_mailbox = 999 WHERE id = ?", (team,))
    with pytest.raises(sqlite3.IntegrityError), lodge_db.write(root) as conn:
        conn.execute("DELETE FROM team_members WHERE team_id = ?", (team,))
    with pytest.raises(sqlite3.IntegrityError), lodge_db.write(root) as conn:
        conn.execute("INSERT INTO team_members(team_id, mailbox_id) VALUES (?, 999)", (team,))
    assert _role(root, team, lead) == "lead"


def test_concurrent_lead_change_and_removal_serialize(roster):
    root, store = roster
    team = store.create("Workshop", lead="alpha")
    alpha = store.add_member(team, "alpha")
    beta = store.add_member(team, "beta")
    start = Barrier(2)

    def race(operation):
        start.wait(timeout=5)
        try:
            operation(team, beta)
        except RosterRefused:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        change = pool.submit(race, store.set_lead)
        remove = pool.submit(race, store.remove_member)
        assert change.result() != remove.result()
        changed = change.result()
    assert _role(root, team, alpha) == ("member" if changed else "lead")
    assert _role(root, team, beta) == ("lead" if changed else None)


def test_archive_and_same_name_recreation(roster):
    root, store = roster
    team = store.create("Workshop", lead="alpha", members=["beta"])
    alpha = store.add_member(team, "alpha")
    beta = store.add_member(team, "beta")
    archive_wolt("beta", wolts_dir=root)
    assert _role(root, team, beta) is None
    with pytest.raises(RosterRefused, match="active member"):
        store.set_lead(team, beta)
    unarchive_wolt("beta", wolts_dir=root)
    assert _role(root, team, beta) == "member"
    archive_wolt("beta", wolts_dir=root)
    delete_archived_wolt("beta", wolts_dir=root)
    _wolt(root, "beta")
    new_beta = store.add_member(store.create("Other", lead="alpha"), "beta")
    assert new_beta > beta
    assert _role(root, team, new_beta) is None
    assert _role(root, team, beta) is None
    store.delete(team)
    replacement = store.create("Workshop", lead="alpha")
    assert replacement > team
    assert _role(root, team, alpha) is None
    assert _role(root, replacement, alpha) == "lead"
    assert _role(root, replacement, beta) is None
    with closing(lodge_db.connect(root, readonly=True)) as conn:
        assert not conn.execute("SELECT 1 FROM team_members WHERE team_id = ?", (team,)).fetchall()


@pytest.mark.parametrize(("schema", "floor"), [(7, 6), (7, 7), (9, 6), (9, 10), (11, 10)])
def test_backup_restore_disarms_inbox_and_keeps_passive_state(roster, tmp_path, monkeypatch, schema, floor):
    root, teams = roster
    roster_ids = None
    migrations = lodge_db._MIGRATIONS
    # 10 (session mail) is in every build this inbox code runs on; only the roster is left out
    kept = [m for m in migrations if m[0] <= schema or m[0] == 10]
    monkeypatch.setattr(lodge_db, "_MIGRATIONS", kept)
    monkeypatch.setattr(lodge_db, "_BREAKING", {6, floor})
    if schema >= 9:
        team = teams.create("Workshop", lead="alpha", members=["beta"])
        lead = teams.add_member(team, "alpha")
        member = teams.add_member(team, "beta")
        roster_ids = (team, lead, member)
    mail = inbox.Store(root, inbox.LIMITS)
    reader = running_reader(mail, "session-a", "alpha")
    mail.admit("test", "key", "alpha", "retained", human=True)  # the wolt's mail: any session takes it
    delivery = mail.fetch(reader)
    assert delivery is not None and delivery.body == "retained"
    facts = mail.wake_facts("alpha")
    assert facts is not None and facts["wake"]

    archive = create_backup(root, out_dir=tmp_path / "out").archive
    monkeypatch.setattr(lodge_db, "_MIGRATIONS", migrations)
    monkeypatch.setattr(lodge_db, "_BREAKING", {6})
    result = restore_backup(archive, to=tmp_path / "restored")
    copy = result.wolts_dir
    with closing(lodge_db.connect(copy, readonly=True)) as conn:
        assert lodge_db.applied_migrations(conn) == sorted(version for version, _ in kept)
        assert conn.execute("SELECT value FROM meta WHERE key = 'min_schema'").fetchone()[0] == str(floor)
        assert conn.execute("SELECT count(*) FROM inbox_readers WHERE revoked = 1").fetchone()[0] == 1
        assert conn.execute("SELECT state, reader FROM inbox_messages").fetchone()[:] == ("queued", None)
        assert not conn.execute("SELECT 1 FROM inbox_mailboxes WHERE wake IS NOT NULL").fetchall()
        if schema >= 9:
            assert roster_ids is not None
            team, lead, member = roster_ids
            assert conn.execute("SELECT name FROM teams WHERE id = ?", (team,)).fetchone()[0] == "Workshop"
            assert active_role(conn, team, lead) == "lead"
            assert active_role(conn, team, member) == "member"

    for _ in range(2):
        with closing(lodge_db.connect(copy)) as conn:
            assert lodge_db.applied_migrations(conn).count(9) == 1
            assert lodge_db.applied_migrations(conn).count(11) == 1
            assert not conn.execute("PRAGMA foreign_key_check").fetchall()
            if schema < 9:
                assert not conn.execute("SELECT id FROM teams").fetchall()
    restored_mail = inbox.Store(copy, inbox.LIMITS)
    with pytest.raises(inbox.Refused, match="reader_invalid"):
        restored_mail.fetch(reader)
    restored_reader = running_reader(restored_mail, "session-b", "alpha")
    restored_delivery = restored_mail.fetch(restored_reader)
    assert restored_delivery is not None and restored_delivery.body == "retained"
    source_delivery = mail.fetch(reader)
    assert source_delivery is not None and source_delivery.repeated  # the source was never disarmed


@pytest.fixture
def app_ports_only(roster, monkeypatch):
    root, _ = roster
    with monkeypatch.context() as draft:
        draft.setattr(lodge_db, "_MIGRATIONS",
                      [m for m in lodge_db._MIGRATIONS if m[0] < 8 or m[0] == 10] + [_APP_PORT_MIGRATION])
        draft.setattr(lodge_db, "_BREAKING", {6, 8})
        draft.setattr(lodge_db, "_build", lambda: "8.0.0")
        with lodge_db.write(root) as conn:
            conn.execute("INSERT INTO app_ports VALUES ('demo', 4001)")
            conn.execute("INSERT INTO app_port_claims VALUES ('other', 4001)")
        mail = inbox.Store(root, inbox.LIMITS)
        reader = running_reader(mail, "session-a", "alpha")
        mail.admit("test", "key", "alpha", "retained", human=True, route={"session": "session-a"})
        delivery = mail.fetch(reader)
        assert delivery is not None and delivery.body == "retained"
        facts = mail.wake_facts("alpha")
        assert facts is not None and facts["wake"]
    return root


@pytest.mark.parametrize("readonly", [False, True])
def test_live_open_refuses_unknown_breaking_floor_8(app_ports_only, readonly):
    db = lodge_db.path(app_ports_only)
    before = db.read_bytes()
    with (
        pytest.raises(lodge_db.SchemaTooNew) as exc,
        closing(lodge_db.connect(app_ports_only, readonly=readonly)),
    ):
        pytest.fail("opened an unsupported schema floor")
    assert str(exc.value) == (
        "lodge.db needs schema >= 8 (written by 8.0.0); "
        "this build does not know migration 8. Install that build or newer."
    )
    assert db.read_bytes() == before


def test_restore_refuses_unknown_breaking_floor_8_before_disarm(app_ports_only, tmp_path):
    archive = create_backup(app_ports_only, out_dir=tmp_path / "out").archive
    target = tmp_path / "restored"
    with tarfile.open(archive) as tar:
        member = tar.extractfile(f"{ARCHIVE_ROOT}/.space/lodge.db")
        assert member is not None
        with member:
            snapshot = member.read()
    with pytest.raises(RestoreRefused) as exc:
        restore_backup(archive, to=target)
    assert exc.value.code == "safe_state_unknown"
    assert lodge_db.path(target / "wolts").read_bytes() == snapshot


@pytest.mark.parametrize("ddl", [
    "ALTER TABLE team_members ADD COLUMN binding TEXT",
    "CREATE TABLE team_routes (session TEXT)",
    "ALTER TABLE team_posts ADD COLUMN binding TEXT",
    "DELETE FROM meta WHERE key = 'migration:11'",
    "ALTER TABLE sessions ADD COLUMN team_binding TEXT",
    "ALTER TABLE team_members RENAME TO team_members_future",
    "CREATE TRIGGER side_effect AFTER UPDATE ON teams BEGIN SELECT 1; END",
    "CREATE TRIGGER side_effect AFTER UPDATE ON team_posts BEGIN SELECT 1; END",
])
def test_restore_refuses_unknown_team_layout_before_disarm(roster, tmp_path, ddl):
    root, store = roster
    store.create("Workshop", lead="alpha")
    inbox.Store(root, inbox.LIMITS).grant("session-a", "alpha")
    with lodge_db.write(root) as conn:
        conn.execute(ddl)
    archive = create_backup(root, out_dir=tmp_path / "out").archive
    target = tmp_path / "restored"
    with pytest.raises(RestoreRefused) as exc:
        restore_backup(archive, to=target)
    assert exc.value.code == "safe_state_unknown"
    with closing(lodge_db.connect(target / "wolts", readonly=True)) as conn:
        assert conn.execute("SELECT revoked FROM inbox_readers").fetchone()[0] == 0
