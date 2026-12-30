"""A restored copy wakes up quiet, and loses nothing for it.

Each test backs a small lodge up, restores it, and reads the copy through the
code that would have acted on it: the retry worker, the held-message claim, the
wolf.
"""

import json
import os
import sqlite3
import tarfile
import time
from datetime import timedelta
from pathlib import Path

import pytest

import held_messages
import inbox_outcome_retry as retry
import lodge_db
import wolfcore
from container.creatures import wolf
from woltspace import backup


@pytest.fixture
def lodge(tmp_path):
    root = tmp_path / "wolts"
    (root / "pal" / "wolt").mkdir(parents=True)
    (root / "pal" / "wolt" / "wolt.json").write_text(json.dumps({"name": "pal"}))
    with lodge_db.write(root):
        pass
    return root


def _restore(lodge, tmp_path, **kwargs):
    archive = backup.create_backup(lodge, out_dir=tmp_path / "out", tag="t", **kwargs).archive
    return backup.restore_backup(archive, to=tmp_path / "back")


def test_unsent_notices_are_kept_but_never_sent_by_the_copy(lodge, tmp_path):
    retry.enqueue(lodge, 7, "blocked", None, "session_ended", "a notice", {"adapter": "phone"})
    restored = _restore(lodge, tmp_path)

    sent = []
    retry.retry_once(restored.wolts_dir, lambda *args: sent.append(args), lambda exc: True)
    assert sent == []
    # The queue itself, opened by its own code from where the restore put it.
    with retry._db(restored.target / "restore-quarantine") as conn:
        assert conn.execute("SELECT line, state FROM pending").fetchall() == [("a notice", "pending")]
    assert "unsent notices are in" in "\n".join(backup.disarm_lines(restored))
    # The source still has its own.
    retry.retry_once(lodge, lambda *args: sent.append(args), lambda exc: True)
    assert sent == [("a notice", {"adapter": "phone"})]


def test_the_retry_queue_is_backed_up_mid_write(lodge, tmp_path):
    """A send under way leaves a rollback journal: neither it nor its half-done rows travel."""
    retry.enqueue(lodge, 7, "blocked", None, None, "committed", None)
    db = lodge / backup.RETRY_DB
    writer = sqlite3.connect(db, isolation_level=None)
    try:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("DELETE FROM pending")
        assert Path(f"{db}-journal").stat().st_size
        result = backup.create_backup(lodge, out_dir=tmp_path / "out")
    finally:
        writer.close()
    with tarfile.open(result.archive) as tar:
        names = tar.getnames()
        (tmp_path / "copy.db").write_bytes(tar.extractfile(f"wolts/{backup.RETRY_DB}").read())
    assert f"wolts/{backup.RETRY_DB}-journal" not in names
    with sqlite3.connect(tmp_path / "copy.db") as conn:
        assert conn.execute("SELECT line FROM pending").fetchall() == [("committed",)]


def test_an_unreadable_retry_queue_never_stops_a_backup(lodge, tmp_path):
    (lodge / backup.RETRY_DB).write_text("not a database, and long enough to be read as one" * 20)
    result = backup.create_backup(lodge, out_dir=tmp_path / "out")
    assert [item["path"] for item in result.manifest["unreadable"]] == [backup.RETRY_DB]


def test_a_held_message_still_waits_for_its_wolt_choice(lodge, tmp_path):
    now = time.time()
    with lodge_db.write(lodge) as conn:
        assert held_messages.hold(conn, "slack", "c1", "u1", "e1", "hello", now) == "held"
        conn.execute("INSERT INTO connector_events VALUES ('slack', 'e1', ?)", (now,))
    restored = _restore(lodge, tmp_path)

    with lodge_db.write(restored.wolts_dir) as conn:
        assert held_messages.claim(conn, "slack", "c1", "u1", None, now).text == "hello"
        # What was already accepted is still known, so a resend is no second message.
        assert conn.execute("SELECT count(*) FROM connector_events").fetchone()[0] == 1


def _fired(root, monkeypatch, now, *, catching_up):
    fired = []
    monkeypatch.setattr(wolf, "WOLTS_DIR", root)
    monkeypatch.setattr(wolf, "fire_cron", lambda entry: fired.append(entry["name"]) or True)
    monkeypatch.setattr(wolf, "server_answers", lambda: True)
    monkeypatch.setattr(wolf, "_warned", set())
    lookback = wolf.CATCH_UP_WINDOW if catching_up else timedelta(0)
    wolf.check_and_fire(wolfcore.load_all(root)[0], now, lookback=lookback)
    return fired


def test_a_job_due_before_the_restore_does_not_run_and_a_later_one_does(lodge, tmp_path, monkeypatch):
    now = wolfcore.now_local()
    earlier = now - timedelta(hours=2)
    crons = [
        {"name": "daily", "schedule": f"{earlier.minute} {earlier.hour} * * *", "prompt": "x"},
        {"name": "once", "at": earlier.isoformat(), "prompt": "x"},
        {"name": "next", "at": (now + timedelta(hours=1)).isoformat(), "prompt": "x"},
    ]
    (lodge / "pal" / "wolt" / "wolf.json").write_text(json.dumps({"crons": crons}))
    copy = _restore(lodge, tmp_path).wolts_dir

    assert _fired(copy, monkeypatch, now, catching_up=True) == []
    assert _fired(copy, monkeypatch, now, catching_up=False) == []
    # Making the copy the machine's lodge does not set them off either.
    (copy / backup.RESTORED_MARKER).unlink()
    assert _fired(copy, monkeypatch, now, catching_up=True) == []
    # Nothing was dropped or stamped as run.
    assert json.loads((copy / "pal" / "wolt" / "wolf.json").read_text())["crons"] == crons
    assert wolfcore.read_last_run(copy, "pal", "daily") is None
    # What falls due after the restore runs, caught up or on time.
    assert _fired(copy, monkeypatch, now + timedelta(hours=25), catching_up=True) == ["daily", "next"]
    # The source is as it was.
    assert _fired(lodge, monkeypatch, now, catching_up=True) == ["daily", "once"]


def test_no_link_in_the_copy_leads_out_of_it(lodge, tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    memory = lodge / "pal" / "wolt"
    (memory / "inside").symlink_to("wolt.json")
    (memory / "absolute").symlink_to(lodge / "pal" / "wolt" / "wolt.json")
    (memory / "out").symlink_to(outside, target_is_directory=True)
    (memory / "climb").symlink_to("../../../elsewhere")
    (memory / "chain").symlink_to("out")
    restored = _restore(lodge, tmp_path)
    back = restored.wolts_dir / "pal" / "wolt"

    assert os.readlink(back / "inside") == "wolt.json"
    # Into the old lodge: the copy's own file now, wherever the copy is moved.
    assert os.readlink(back / "absolute") == "wolt.json"
    assert not [name for name in ("out", "climb", "chain") if os.path.lexists(back / name)]
    listed = json.loads((restored.target / "restore-quarantine" / "symlinks.json").read_text())
    assert {item["path"]: item["target"] for item in listed} == {
        "pal/wolt/out": str(outside), "pal/wolt/climb": "../../../elsewhere", "pal/wolt/chain": "out"}
    assert "links set aside: 3" in "\n".join(backup.disarm_lines(restored))


@pytest.mark.parametrize("name", ["restore-quarantine", "wolts/.space/wolf"])
def test_a_link_where_a_restore_writes_is_refused(tmp_path, name):
    archive = tmp_path / "evil.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        link = tarfile.TarInfo(name)
        link.type, link.linkname = tarfile.SYMTYPE, str(tmp_path)
        tar.addfile(link)
    with pytest.raises(ValueError, match="refusing archive"):
        backup.restore_backup(archive, to=tmp_path / "back")


def test_a_plaintext_backup_withholds_a_key_and_an_encrypted_one_keeps_it(lodge):
    for rel in ("pal/.ssh/id_work", "pal/.local/share/opencode/auth.json", "pal/.codex/auth.json", ".env"):
        (lodge / rel).parent.mkdir(parents=True, exist_ok=True)
        (lodge / rel).write_text("dummy")

    def withheld(**kwargs):
        return {item["path"] for item in backup.scan_tree(lodge, **kwargs).withheld}

    assert withheld() == {"pal/.ssh/id_work", "pal/.local/share/opencode/auth.json", "pal/.codex/auth.json", ".env"}
    assert withheld(encrypted=True) == {"pal/.codex/auth.json", ".env"}


def test_a_plaintext_backup_keeps_files_that_only_look_like_secrets(lodge):
    big, small = "x" * (backup.KEY_FILE_MAX_BYTES + 1), "dummy"
    kept = {
        "pal/.local/share/uv/tools/t/lib/python3.11/site-packages/certifi/cacert.pem": small,
        "pal/.git/refs/heads/fix.key": small,
        "pal/.git/logs/refs/heads/fix.key": small,
        "pal/ca-bundle.pem": big,
        "pal/talk.key": big,
    }
    withheld = {
        "pal/server.key": small,
        "pal/.git/deploy.key": small,       # not a ref: somebody put it there
        "pal/refs/tls.pem": small,
        "pal/store.p12": big,
        "pal/site-packages/.env": small,    # the older rules hold everywhere
    }
    for rel, text in {**kept, **withheld}.items():
        (lodge / rel).parent.mkdir(parents=True, exist_ok=True)
        (lodge / rel).write_text(text)

    scan = backup.scan_tree(lodge)
    assert {item["path"] for item in scan.withheld} == set(withheld)
    assert {f"{backup.ARCHIVE_ROOT}/{rel}" for rel in kept} <= {entry.arcname for entry in scan.entries}


@pytest.mark.parametrize("vault", ["me.opvault", "Me.agilekeychain"])
def test_a_vault_that_is_a_folder_is_withheld_whole(lodge, vault):
    band = lodge / "pal" / vault / "default" / "band_0.js"
    band.parent.mkdir(parents=True)
    band.write_text("dummy")

    scan = backup.scan_tree(lodge)
    assert scan.withheld == [{"path": f"pal/{vault}", "rule": "password-vault"}]
    assert not [entry for entry in scan.entries if vault in entry.arcname]
    assert backup.scan_tree(lodge, encrypted=True).withheld == []
