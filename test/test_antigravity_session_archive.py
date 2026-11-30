"""Antigravity session archiving: ownership proof, WAL-safe SQLite snapshots,
symlink hardening, inert restore after index loss, safe deletion, and backup boundaries."""

import base64
import json
import os
import shutil
import sqlite3
import sys
import tarfile
import urllib.parse
from contextlib import closing
from pathlib import Path

import pytest
from harnesses import HARNESSES

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from woltspace import session_archive as sa
from woltspace.backup import create_backup
from woltspace.cli import main as cli_main

OWNED_REG = "11111111-2222-3333-4444-555566667777"
OWNED_SUM = "22222222-2222-3333-4444-555566667777"
PERSONAL = "33333333-2222-3333-4444-555566667777"
SECONDARY = "44444444-2222-3333-4444-555566667777"
MALFORMED = "55555555-2222-3333-4444-555566667777"


def _lodge(tmp_path):
    root = tmp_path / "wolts"
    (root / "gravy" / "wolt").mkdir(parents=True)
    (root / "gravy" / "wolt" / "wolt.json").write_text(
        json.dumps({"name": "gravy", "type": "beaver", "harness": "antigravity"})
    )
    (root / "wolt space" / "wolt").mkdir(parents=True)
    (root / "wolt space" / "wolt" / "wolt.json").write_text("{}")
    (root / "woltspace.json").write_text(json.dumps({"sessions": {"archive": True}}))
    return root


def _file_uri(path: Path) -> str:
    return "file://" + urllib.parse.quote(str(path.resolve()), safe="/")


def _write(path: Path, content: bytes | str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode() if isinstance(content, str) else content)
    return path


def _make_conv_db(path: Path, rows: list[tuple[int, str]], *, wal: bool = False, page_size: int | None = None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn:
        if page_size is not None:
            conn.execute(f"PRAGMA page_size = {page_size}")
        if wal:
            conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("CREATE TABLE IF NOT EXISTS steps (idx INTEGER PRIMARY KEY, body TEXT NOT NULL)")
        conn.executemany("INSERT OR REPLACE INTO steps(idx, body) VALUES (?, ?)", rows)
        conn.commit()


def _make_summaries_db(home: Path, entries: list[tuple[str, str]]):
    db = home / ".gemini" / "antigravity-cli" / "conversation_summaries.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db)) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS conversation_summaries "
            "(conversation_id TEXT PRIMARY KEY, workspace_uris TEXT NOT NULL)"
        )
        conn.executemany(
            "INSERT OR REPLACE INTO conversation_summaries(conversation_id, workspace_uris) VALUES (?, ?)",
            entries,
        )
        conn.commit()
    return db


def _register_in_lodge_db(root: Path, session_name: str, harness: str, cid: str, status: str = "stopped"):
    import lodge_db

    with lodge_db.write(root) as conn:
        record = {
            "name": session_name, "wolt": "gravy", "status": status,
            "harness": harness, "harness_session_id": cid,
        }
        conn.execute(
            "INSERT OR REPLACE INTO sessions"
            "(name, wolt, status, created_at, harness, harness_session_id, record, updated_at)"
            " VALUES (?, ?, ?, 1, ?, ?, ?, 1)",
            (session_name, "gravy", status, harness, cid, json.dumps(record)),
        )


def _populate_ag_session(base: Path, cid: str, rows: list[tuple[int, str]]):
    ag = base / ".gemini" / "antigravity-cli"
    _write(ag / "brain" / cid / ".system_generated" / "logs" / "transcript.jsonl",
           '{"type":"USER_INPUT","step_index":0,"content":"hi"}\n')
    _write(ag / "brain" / cid / ".system_generated" / "logs" / "transcript_full.jsonl",
           '{"type":"USER_INPUT","step_index":0,"content":"hi full"}\n')
    _write(ag / "brain" / cid / ".system_generated" / "logs" / "chunks" / "transcript" / "00000000.jsonl",
           '{"type":"USER_INPUT","step_index":0,"content":"chunk"}\n')
    _write(ag / "brain" / cid / ".system_generated" / "steps" / "1" / "output.txt", "step output")
    _write(ag / "brain" / cid / ".system_generated" / "tasks" / "task-1.log", "task log")
    _write(ag / "brain" / cid / ".system_generated" / "messages" / "m1.json", '{"msg":1}')
    _write(ag / "brain" / cid / "scratch" / "notes.md", "# scratch\n")
    _write(ag / "brain" / cid / ".user_uploaded" / "sample.bin", b"\x89PNG\r\n")
    _write(ag / "annotations" / f"{cid}.pbtxt", 'last_user_view_time { seconds: 1 }\n')
    _make_conv_db(ag / "conversations" / f"{cid}.db", rows)


def test_native_antigravity_archives_only_proved_lodge_sessions_with_full_inventory(tmp_path):
    root, home = _lodge(tmp_path), tmp_path / "home"
    outside = tmp_path / "outside-repo"
    outside.mkdir()
    link_into_lodge = tmp_path / "link-into-lodge"
    link_into_lodge.symlink_to(root / "gravy")

    # Registered in lodge.db (even though workspace is outside wolts_dir).
    _register_in_lodge_db(root, "gravy-reg-1", "antigravity", OWNED_REG)
    _populate_ag_session(home, OWNED_REG, [(1, "registered")])

    # Owned via conversation_summaries.db primary workspace (percent-encoded space).
    _populate_ag_session(home, OWNED_SUM, [(1, "summary")])
    # A .env in scratch must trip secret_rule and be skipped cleanly.
    _write(home / ".gemini/antigravity-cli/brain" / OWNED_SUM / "scratch" / ".env", "SECRET=1\n")

    # Unowned sessions: personal, secondary-only lodge URI, and malformed/hostile URIs.
    _populate_ag_session(home, PERSONAL, [(1, "personal")])
    _populate_ag_session(home, SECONDARY, [(1, "secondary")])
    _populate_ag_session(home, MALFORMED, [(1, "malformed")])

    foreign_uri = "file://remote.example" + urllib.parse.quote(str((root / "gravy").resolve()), safe="/")
    _make_summaries_db(home, [
        (OWNED_REG, json.dumps([_file_uri(outside), _file_uri(root / "gravy")])),
        (OWNED_SUM, json.dumps([_file_uri(root / "wolt space")])),
        (PERSONAL, json.dumps([_file_uri(outside)])),
        (SECONDARY, json.dumps([_file_uri(outside), _file_uri(root / "gravy")])),
        (MALFORMED, json.dumps([foreign_uri])),
        ("66666666-2222-3333-4444-555566667777", "{not json"),
        ("77777777-2222-3333-4444-555566667777", json.dumps([_file_uri(root / "gravy") + "?q=1"])),
        ("88888888-2222-3333-4444-555566667777", json.dumps(["file://" + str(link_into_lodge)])),
    ])

    # Shared / non-session top-level files must never be archived.
    ag = home / ".gemini" / "antigravity-cli"
    _write(ag / "settings.json", '{"agentMode":"auto"}\n')
    _write(ag / "history.jsonl", '{"prompt":"private"}\n')
    _write(ag / "daemon" / "state.txt", "daemon\n")
    _write(ag / "log" / "cli.log", "log\n")

    report = sa.refresh(root, HARNESSES, home=home)
    stored_keys = [line.split(" -> ")[0] for line in report.stored]

    # Owned sessions captured completely (including chunks, steps, tasks, messages, scratch, uploads, db, annotations).
    for cid in (OWNED_REG, OWNED_SUM):
        assert f"home:.gemini/antigravity-cli/conversations/{cid}.db" in stored_keys
        assert f"home:.gemini/antigravity-cli/annotations/{cid}.pbtxt" in stored_keys
        assert f"home:.gemini/antigravity-cli/brain/{cid}/.system_generated/logs/transcript.jsonl" in stored_keys
        assert f"home:.gemini/antigravity-cli/brain/{cid}/.system_generated/logs/transcript_full.jsonl" in stored_keys
        assert f"home:.gemini/antigravity-cli/brain/{cid}/.system_generated/logs/chunks/transcript/00000000.jsonl" in stored_keys
        assert f"home:.gemini/antigravity-cli/brain/{cid}/.system_generated/steps/1/output.txt" in stored_keys
        assert f"home:.gemini/antigravity-cli/brain/{cid}/.system_generated/tasks/task-1.log" in stored_keys
        assert f"home:.gemini/antigravity-cli/brain/{cid}/.system_generated/messages/m1.json" in stored_keys
        assert f"home:.gemini/antigravity-cli/brain/{cid}/scratch/notes.md" in stored_keys
        assert f"home:.gemini/antigravity-cli/brain/{cid}/.user_uploaded/sample.bin" in stored_keys

    # Personal, secondary-only, malformed, and shared files must NEVER be stored or listed.
    for forbidden in (PERSONAL, SECONDARY, MALFORMED, "settings.json", "conversation_summaries.db", "history.jsonl", "daemon"):
        assert not any(forbidden in k for k in stored_keys), f"leaked {forbidden}"
        assert not any(forbidden in s for s in report.skipped), f"leaked skip {forbidden}"

    # Only the known-owned .env was skipped.
    assert len(report.skipped) == 1
    assert f"brain/{OWNED_SUM}/scratch/.env" in report.skipped[0]

    # Second refresh stores nothing new (including deterministic SQLite snapshots).
    second = sa.refresh(root, HARNESSES, home=home)
    assert second.stored == []
    assert len(second.skipped) == 1


def test_sqlite_live_wal_commits_checkpoint_and_page_sizes_restore_cleanly(tmp_path):
    root, home = _lodge(tmp_path), tmp_path / "home"
    _register_in_lodge_db(root, "gravy-wal", "antigravity", OWNED_REG, status="running")
    _register_in_lodge_db(root, "gravy-ps", "antigravity", OWNED_SUM, status="stopped")

    ag = home / ".gemini" / "antigravity-cli"
    wal_db = ag / "conversations" / f"{OWNED_REG}.db"
    _make_conv_db(wal_db, [(1, "base")], wal=True)

    # Hold an open WAL writer with autocheckpoint off and commit WAL-only rows.
    writer = sqlite3.connect(wal_db)
    try:
        writer.execute("PRAGMA wal_autocheckpoint = 0")
        writer.execute("INSERT INTO steps(idx, body) VALUES (2, 'wal-only-row')")
        writer.commit()
        wal_sidecar = Path(f"{wal_db}-wal")
        assert wal_sidecar.exists() and wal_sidecar.stat().st_size > 0
        wal_size_before = wal_sidecar.stat().st_size

        # Different page size DB too.
        _make_conv_db(ag / "conversations" / f"{OWNED_SUM}.db", [(1, "ps8192")], page_size=8192)

        first = sa.refresh(root, HARNESSES, home=home)
        assert first.skipped == []
        stored_keys = [line.split(" -> ")[0] for line in first.stored]
        assert f"home:.gemini/antigravity-cli/conversations/{OWNED_REG}.db" in stored_keys
        # Sidecars are never stored as standalone archive entries, and WAL is not checkpointed/truncated.
        assert not any(k.endswith(("-wal", "-shm", "-journal")) for k in stored_keys)
        assert wal_sidecar.stat().st_size == wal_size_before

        # Unchanged live WAL DB stores nothing on second run.
        assert sa.refresh(root, HARNESSES, home=home).stored == []

        # Checkpoint + new commit creates a second version; old version stays under versions/.
        writer.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        writer.execute("INSERT INTO steps(idx, body) VALUES (3, 'after-checkpoint')")
        writer.commit()
        third = sa.refresh(root, HARNESSES, home=home)
        assert len(third.stored) == 1
    finally:
        writer.close()

    # Delete original ~/.gemini AND lodge.db completely, then verify listing + inert restore still work.
    shutil.rmtree(home / ".gemini")
    (root / ".space" / "lodge.db").unlink()

    rows = sa.listing(root, home=home)
    by_sid = {r["session"]: r for r in rows}
    assert set(by_sid) == {OWNED_REG, OWNED_SUM}

    restored, refused = sa.restore(root / sa.ARCHIVE, tmp_path / "back")
    assert refused == []
    assert not (home / ".gemini").exists()  # inert restore never touches active ~/.gemini

    latest_db = tmp_path / "back" / "home" / ".gemini/antigravity-cli/conversations" / f"{OWNED_REG}.db"
    v1_db = tmp_path / "back" / "versions" / "home" / ".gemini/antigravity-cli/conversations" / f"{OWNED_REG}.db.v1"
    ps_db = tmp_path / "back" / "home" / ".gemini/antigravity-cli/conversations" / f"{OWNED_SUM}.db"

    with closing(sqlite3.connect(v1_db)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT idx, body FROM steps ORDER BY idx").fetchall() == [
            (1, "base"), (2, "wal-only-row"),
        ]
    with closing(sqlite3.connect(latest_db)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT idx, body FROM steps ORDER BY idx").fetchall() == [
            (1, "base"), (2, "wal-only-row"), (3, "after-checkpoint"),
        ]
    with closing(sqlite3.connect(ps_db)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA page_size").fetchone()[0] == 8192
        assert conn.execute("SELECT idx, body FROM steps").fetchall() == [(1, "ps8192")]


def test_sqlite_busy_writer_corrupt_db_size_cap_and_missing_serialize_fail_cleanly(tmp_path, monkeypatch):
    root, home = _lodge(tmp_path), tmp_path / "home"
    _register_in_lodge_db(root, "gravy-corrupt", "antigravity", OWNED_REG)
    _register_in_lodge_db(root, "gravy-good", "antigravity", OWNED_SUM)

    ag = home / ".gemini" / "antigravity-cli"
    _write(ag / "conversations" / f"{OWNED_REG}.db", b"not a sqlite database at all")
    good_db = ag / "conversations" / f"{OWNED_SUM}.db"
    _make_conv_db(good_db, [(1, "ok")])

    # Corrupt DB is reported in skipped; sibling healthy DB still archives.
    report = sa.refresh(root, HARNESSES, home=home)
    assert any(OWNED_SUM in line for line in report.stored)
    assert len(report.skipped) == 1 and OWNED_REG in report.skipped[0]

    # Exclusive open transaction bounds wait via short timeout.
    blocker = sqlite3.connect(good_db, isolation_level=None)
    try:
        blocker.execute("BEGIN EXCLUSIVE")
        with pytest.raises((sqlite3.OperationalError, TimeoutError)):
            sa._snapshot_sqlite(good_db, home.resolve(), timeout=0.15)
    finally:
        blocker.execute("ROLLBACK")
        blocker.close()

    # Size cap refusal.
    with pytest.raises(OSError, match="size cap"):
        sa._snapshot_sqlite(good_db, home.resolve(), max_bytes=16)

    # Missing serialize() refusal.
    monkeypatch.setattr(sa, "_snapshot_sqlite", lambda *a, **k: (_ for _ in ()).throw(
        OSError("sqlite3.Connection.serialize is unavailable in this Python build")
    ))
    rep2 = sa.refresh(root, HARNESSES, home=home)
    assert any("serialize is unavailable" in s for s in rep2.skipped)


def test_symlinks_on_db_sidecar_parent_brain_and_summary_are_refused(tmp_path):
    root, home = _lodge(tmp_path), tmp_path / "home"
    outside = tmp_path / "outside"
    outside.mkdir()
    secret_db = outside / "secret.db"
    _make_conv_db(secret_db, [(1, "secret")])
    _write(outside / "secret.txt", "secret text")

    # 1. Symlinked conversation_summaries.db must fail closed and authorize nothing.
    real_sum = outside / "summaries.db"
    with closing(sqlite3.connect(real_sum)) as conn:
        conn.execute("CREATE TABLE conversation_summaries (conversation_id TEXT, workspace_uris TEXT)")
        conn.execute("INSERT INTO conversation_summaries VALUES (?, ?)",
                     (OWNED_SUM, json.dumps([_file_uri(root / "gravy")])))
        conn.commit()
    ag = home / ".gemini" / "antigravity-cli"
    ag.mkdir(parents=True)
    (ag / "conversation_summaries.db").symlink_to(real_sum)
    _populate_ag_session(home, OWNED_SUM, [(1, "via-symlink-summary")])
    rep_sum = sa.refresh(root, HARNESSES, home=home)
    assert rep_sum.stored == [] and rep_sum.skipped == []

    # 2. Known-owned DB symlink, sidecar symlink, and brain dir symlink must all be refused and reported.
    _register_in_lodge_db(root, "gravy-db-link", "antigravity", OWNED_REG)
    _register_in_lodge_db(root, "gravy-sidecar-link", "antigravity", SECONDARY)
    _register_in_lodge_db(root, "gravy-brain-link", "antigravity", PERSONAL)

    (ag / "conversations" / f"{OWNED_REG}.db").symlink_to(secret_db)

    sidecar_db = ag / "conversations" / f"{SECONDARY}.db"
    _make_conv_db(sidecar_db, [(1, "with-bad-wal")])
    Path(f"{sidecar_db}-wal").symlink_to(outside / "secret.txt")

    (ag / "brain" / PERSONAL).symlink_to(outside)

    rep = sa.refresh(root, HARNESSES, home=home)
    assert not any(OWNED_REG in s for s in rep.stored)
    assert not any(SECONDARY in s for s in rep.stored)
    assert not any(PERSONAL in s for s in rep.stored)
    assert any(OWNED_REG in s for s in rep.skipped)
    assert any(SECONDARY in s for s in rep.skipped)
    assert any(PERSONAL in s for s in rep.skipped)


def test_known_owned_unreadable_file_is_reported_while_unowned_stays_silent(tmp_path, monkeypatch):
    root, home = _lodge(tmp_path), tmp_path / "home"
    _register_in_lodge_db(root, "gravy-owned", "antigravity", OWNED_REG)
    ag = home / ".gemini" / "antigravity-cli"
    owned_file = _write(ag / "brain" / OWNED_REG / "scratch" / "blocked.md", "owned")
    unowned_file = _write(ag / "brain" / PERSONAL / "scratch" / "blocked.md", "personal")

    real_read = sa._read

    def failing_read(path):
        if path in (owned_file, unowned_file):
            raise PermissionError(13, "Permission denied")
        return real_read(path)

    monkeypatch.setattr(sa, "_read", failing_read)
    rep = sa.refresh(root, HARNESSES, home=home)
    assert len(rep.skipped) == 1
    assert OWNED_REG in rep.skipped[0] and "Permission denied" in rep.skipped[0]
    assert PERSONAL not in rep.skipped[0]


def test_root_per_wolt_layout_backup_boundary_and_encrypted_upload_roundtrip(tmp_path, monkeypatch):
    root = _lodge(tmp_path)
    # Per-wolt .gemini layout under <wolts_dir>/gravy/.gemini/antigravity-cli/
    _populate_ag_session(root / "gravy", OWNED_REG, [(1, "root-row")])
    rep = sa.refresh(root, HARNESSES)
    assert rep.skipped == []
    assert any(f"root:gravy/.gemini/antigravity-cli/conversations/{OWNED_REG}.db" in s for s in rep.stored)

    # Regular backups (slim and full) still exclude .space/session-archive.
    for full in (False, True):
        res = create_backup(root, out_dir=tmp_path / f"snap-{full}", tag=f"t-{full}", full=full)
        with tarfile.open(res.archive, "r:gz") as tar:
            names = tar.getnames()
        assert not any("session-archive" in n for n in names)

    # Encrypted upload -> decrypt -> restore round trip with opaque filenames.
    bin_dir = tmp_path / "age-bin"
    bin_dir.mkdir()
    age_header = b"age-encryption.org/v1\n"
    (bin_dir / "age").write_text(
        f"#!{sys.executable}\nimport base64, sys\n"
        f"sys.stdout.buffer.write({age_header!r} + base64.b64encode(sys.stdin.buffer.read()))\n"
    )
    (bin_dir / "age").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("WOLTSPACE_BACKUP_AGE_RECIPIENT", "age1test")

    out = tmp_path / "out"
    written = sa.write_out(root, out)
    assert len(written) >= 3
    names = [p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()]
    assert all("gravy" not in n and "antigravity" not in n and OWNED_REG not in n for n in names)

    plain = tmp_path / "plain"
    for sealed in out.rglob("*.age"):
        raw = sealed.read_bytes()
        assert raw.startswith(age_header)
        target = plain / sealed.relative_to(out).as_posix().removesuffix(".age")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(base64.b64decode(raw[len(age_header):]))
    _, refused = sa.restore(plain, tmp_path / "restored")
    assert refused == []
    restored_db = tmp_path / "restored/root/gravy/.gemini/antigravity-cli/conversations" / f"{OWNED_REG}.db"
    with closing(sqlite3.connect(restored_db)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT idx, body FROM steps").fetchall() == [(1, "root-row")]


def test_delete_refuses_active_wal_keeps_unplanned_files_and_scopes_before_per_source(tmp_path, monkeypatch):
    root, home = _lodge(tmp_path), tmp_path / "home"
    _register_in_lodge_db(root, "gravy-del", "antigravity", OWNED_REG, status="stopped")
    _populate_ag_session(home, OWNED_REG, [(1, "row")])

    ag = home / ".gemini" / "antigravity-cli"
    conv_db = ag / "conversations" / f"{OWNED_REG}.db"
    transcript = ag / "brain" / OWNED_REG / ".system_generated" / "logs" / "transcript.jsonl"
    os.utime(transcript, (1_600_000_000, 1_600_000_000))
    os.utime(conv_db, (1_800_000_000, 1_800_000_000))

    sa.refresh(root, HARNESSES, home=home)
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(root))
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "host")
    monkeypatch.setenv("HOME", str(home))

    # 1. --before deletes only the old transcript source, leaving newer DB intact.
    before_plan = sa.plan_delete(root, before=sa.datetime(2025, 1, 1, tzinfo=sa.UTC), home=home)
    assert f"home:.gemini/antigravity-cli/brain/{OWNED_REG}/.system_generated/logs/transcript.jsonl" in before_plan.sources
    assert f"home:.gemini/antigravity-cli/conversations/{OWNED_REG}.db" not in before_plan.sources

    # 2. A live WAL writer holds -wal/-shm sidecars; CLI and sa.delete() refuse deletion and leave everything intact.
    writer = sqlite3.connect(conv_db)
    try:
        writer.execute("PRAGMA journal_mode = WAL")
        writer.execute("PRAGMA wal_autocheckpoint = 0")
        writer.execute("INSERT INTO steps(idx, body) VALUES (2, 'live-writer')")
        writer.commit()
        wal = Path(f"{conv_db}-wal")
        assert wal.exists()
        plan = sa.plan_delete(root, session=OWNED_REG, home=home)
        assert conv_db in plan.engine_files
        assert cli_main(["backup", "sessions", "delete", "--session", OWNED_REG, "--yes"]) == 1
        assert conv_db.exists() and wal.exists() and transcript.exists()
        with pytest.raises(RuntimeError, match="active WAL/SHM/journal"):
            sa.delete(root, plan)
        assert conv_db.exists() and wal.exists()
    finally:
        writer.close()

    # 3. Once the writer closes and SQLite cleans up -wal/-shm (quiescent), delete removes only validated
    #    planned files and leaves unplanned siblings untouched (never recursive brain/ removal).
    assert not sa._sqlite_companions_present(conv_db)
    unplanned = _write(ag / "brain" / OWNED_REG / "scratch" / "added-after-plan.txt", "keep me")
    sa.delete(root, plan)
    assert not conv_db.exists() and not transcript.exists()
    assert unplanned.exists() and unplanned.read_text() == "keep me"


def test_malformed_urlparse_uri_rejects_only_that_summary_row(tmp_path):
    root, home = _lodge(tmp_path), tmp_path / "home"
    _register_in_lodge_db(root, "registered", "antigravity", OWNED_REG)
    _populate_ag_session(home, OWNED_REG, [(1, "good-reg")])
    _populate_ag_session(home, OWNED_SUM, [(1, "good-sum")])
    _populate_ag_session(home, MALFORMED, [(1, "bad-uri")])
    _make_summaries_db(home, [
        (MALFORMED, json.dumps(["file://[broken/path"])),
        (OWNED_SUM, json.dumps([_file_uri(root / "gravy")])),
    ])
    report = sa.refresh(root, HARNESSES, home=home)
    assert report.skipped == []
    assert any(OWNED_REG in p for p in report.stored)
    assert any(OWNED_SUM in p for p in report.stored)
    assert not any(MALFORMED in p for p in report.stored)


def test_before_refuses_to_delete_transcript_while_owning_db_has_live_wal(tmp_path, monkeypatch):
    root, home = _lodge(tmp_path), tmp_path / "home"
    _populate_ag_session(home, OWNED_SUM, [(1, "good")])
    _make_summaries_db(home, [(OWNED_SUM, json.dumps([_file_uri(root / "gravy")]))])
    ag = home / ".gemini/antigravity-cli"
    db = ag / "conversations" / f"{OWNED_SUM}.db"
    transcript = ag / "brain" / OWNED_SUM / ".system_generated/logs/transcript.jsonl"
    os.utime(transcript, (1_600_000_000, 1_600_000_000))
    os.utime(db, (1_800_000_000, 1_800_000_000))

    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(root))
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "host")
    monkeypatch.setenv("HOME", str(home))

    writer = sqlite3.connect(db)
    try:
        writer.execute("PRAGMA journal_mode = WAL")
        writer.execute("PRAGMA wal_autocheckpoint = 0")
        writer.execute("INSERT INTO steps(idx, body) VALUES (2, 'live')")
        writer.commit()
        assert Path(f"{db}-wal").exists()

        # Refresh captures transcript + WAL DB; --before selects only the old transcript,
        # NOT the newer DB, yet both CLI and sa.delete() must refuse because the owning DB is active.
        assert cli_main(["backup", "sessions", "delete", "--before", "2025-01-01", "--yes"]) == 1
        assert transcript.exists() and db.exists()

        plan = sa.plan_delete(root, before=sa.datetime(2025, 1, 1, tzinfo=sa.UTC), home=home)
        assert transcript in plan.engine_files and db not in plan.engine_files
        assert sa.active_sqlite_engine_files(plan, wolts_dir=root, home=home) == [db]
        with pytest.raises(RuntimeError, match="active WAL/SHM/journal"):
            sa.delete(root, plan, home=home)
        assert transcript.exists()
    finally:
        writer.close()

    # Once quiescent, refreshing the closed WAL-mode DB captures it with zero skipped,
    # creates ZERO source sidecars, and per-source --before deletes only the old transcript.
    assert not sa._sqlite_companions_present(db)
    quiescent_rep = sa.refresh(root, HARNESSES, home=home)
    assert quiescent_rep.skipped == []
    assert not sa._sqlite_companions_present(db)
    assert cli_main(["backup", "sessions", "delete", "--before", "2025-01-01", "--yes"]) == 0
    assert not transcript.exists() and db.exists()


def test_closed_quiescent_wal_db_archives_cleanly_without_creating_sidecars(tmp_path):
    root, home = _lodge(tmp_path), tmp_path / "home"
    _register_in_lodge_db(root, "gravy-qwal", "antigravity", OWNED_REG)
    ag = home / ".gemini/antigravity-cli"
    db = ag / "conversations" / f"{OWNED_REG}.db"
    _make_conv_db(db, [(1, "first"), (2, "second")], wal=True)
    # Closed WAL-mode DB retains header bytes 18..19 == 2,2 with no -wal/-shm sidecars.
    source_bytes = db.read_bytes()
    assert source_bytes[18:20] == b"\x02\x02"
    assert not sa._sqlite_companions_present(db)

    rep = sa.refresh(root, HARNESSES, home=home)
    assert rep.skipped == []
    assert rep.stored and any(OWNED_REG in s for s in rep.stored)
    assert not sa._sqlite_companions_present(db)
    assert db.read_bytes() == source_bytes
    # Deterministic second run writes nothing new and still leaves zero sidecars.
    rep2 = sa.refresh(root, HARNESSES, home=home)
    assert rep2.stored == [] and rep2.skipped == []
    assert not sa._sqlite_companions_present(db)
    assert db.read_bytes() == source_bytes

    _, refused = sa.restore(root / sa.ARCHIVE, tmp_path / "back")
    assert refused == []
    restored = tmp_path / "back/home/.gemini/antigravity-cli/conversations" / f"{OWNED_REG}.db"
    with closing(sqlite3.connect(restored)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT idx, body FROM steps ORDER BY idx").fetchall() == [
            (1, "first"), (2, "second"),
        ]


def test_directory_traversal_permission_error_reported_for_owned_and_silent_for_unowned(
    tmp_path, monkeypatch
):
    root, home = _lodge(tmp_path), tmp_path / "home"
    _register_in_lodge_db(root, "registered", "antigravity", OWNED_REG)
    _populate_ag_session(home, OWNED_REG, [(1, "owned")])
    _populate_ag_session(home, PERSONAL, [(1, "personal")])

    owned_dir = (home / ".gemini/antigravity-cli/brain" / OWNED_REG).resolve()
    personal_dir = (home / ".gemini/antigravity-cli/brain" / PERSONAL).resolve()
    real_scandir = os.scandir

    def denied_owned(path):
        if Path(path).resolve() in (owned_dir, personal_dir):
            raise PermissionError(13, "Permission denied", str(path))
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", denied_owned)
    report = sa.refresh(root, HARNESSES, home=home)
    assert len(report.skipped) == 1
    assert OWNED_REG in report.skipped[0] and "Permission denied" in report.skipped[0]
    assert PERSONAL not in report.skipped[0]

