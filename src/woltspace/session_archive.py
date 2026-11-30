"""The session archive: every engine session file, kept for good, under
<data root>/.space/session-archive/ (format v1).

Opt-in: only a lodge whose woltspace.json sets "sessions": {"archive": true}
archives. Each harness entry's "session_files" names where its sessions live,
under every wolt and, natively, under the owner's home; an engine whose store
is a database ("session_store") is reported, not archived. Natively a file is
taken only when the working folder recorded inside it is under the data root;
a file that does not say is skipped and reported, never guessed.

Each source (its origin, "root" or "home", and its relative path) gets an opaque
folder, the sha256 of that pair. In it every part is <source mtime UTC>-<sha256
of the whole content up to it>.gz (gzip, so the archive is kept compressed),
beside a .json naming the original path, capture time, digest and
length, and the digest of the whole content it continues. A JSONL file that only
grew stores just the complete lines added since its last part; anything else is
a whole new version, so an old version is never lost. Names come from content,
so a re-run never stores anything twice: every file is read and hashed each run,
and the parts' own metadata is the only catalog. Nothing in the archive is ever
deleted here.
"""

from __future__ import annotations

import fcntl
import gzip
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import tempfile
import time
import urllib.parse
import zlib
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from .backup import AGE_RECIPIENT_ENV, _encryption, sealed_file, secret_rule
from .backup import SESSION_ARCHIVE as ARCHIVE

FORMAT = "v1"
_SQLITE_COMPANIONS = ("-wal", "-shm", "-journal")
_SQLITE_MAX_BYTES = 256 * 1024 * 1024
_SQLITE_BACKUP_TIMEOUT = 30.0
_ANTIGRAVITY_SECTIONS = ("brain", "conversations", "annotations")


def _sessions(wolts_dir: Path) -> dict:
    try:
        sessions = json.loads((Path(wolts_dir) / "woltspace.json").read_text()).get("sessions")
    except (OSError, ValueError, AttributeError):
        return {}
    return sessions if isinstance(sessions, dict) else {}


def enabled(wolts_dir: Path) -> bool:
    """"sessions": {"archive": true}; an older "keep_days" without "archive" still counts."""
    sessions = _sessions(wolts_dir)
    return sessions.get("archive") is True if "archive" in sessions else "keep_days" in sessions


def keep_days_notice(wolts_dir: Path) -> str | None:
    if "keep_days" in _sessions(wolts_dir):
        return 'sessions.keep_days is no longer used; set "sessions": {"archive": true} in woltspace.json'
    return None


@dataclass
class Report:
    stored: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # "path: why"; any makes the command fail
    not_archived: list[str] = field(default_factory=list)  # engines whose store is a database


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write(path: Path, data: bytes) -> None:
    """0600 through a temporary file and one rename."""
    tmp = path.with_name(f".{path.name}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    os.replace(tmp, path)


def _read(path: Path) -> tuple[bytes, os.stat_result]:
    """One read of a regular file, never through a link: the digest names these bytes."""
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise OSError("not a regular file")
        return handle.read(), info


def _no_symlinks_under(path: Path, base: Path, *, include_leaf: bool = True) -> bool:
    """True when every path component below `base` down to `path` (or its parent)
    exists without traversing a symlink. Uses lstat on each component."""
    try:
        rel = path.relative_to(base)
    except ValueError:
        return False
    parts = rel.parts if include_leaf else rel.parent.parts
    cur = base
    for part in parts:
        cur = cur / part
        try:
            st = os.lstat(cur)
        except OSError:
            return False
        if stat.S_ISLNK(st.st_mode):
            return False
    return True


def _is_sqlite_sidecar(name: str) -> bool:
    return any(name.endswith(f".db{suffix}") for suffix in _SQLITE_COMPANIONS)


def _antigravity_section(rel: str) -> tuple[str, tuple[str, ...]] | None:
    """When `rel` is under `.gemini/antigravity-cli/<section>/...` (root or home),
    return `(section, tail_parts)` where `tail_parts` are the parts below `<section>`."""
    parts = PurePosixPath(rel).parts
    for i in range(2, len(parts)):
        if parts[i - 2:i] == (".gemini", "antigravity-cli") and parts[i] in _ANTIGRAVITY_SECTIONS:
            return parts[i], parts[i + 1:]
    return None


def _is_antigravity_rel(rel: str) -> bool:
    return _antigravity_section(rel) is not None


def _is_antigravity_db_rel(rel: str) -> bool:
    found = _antigravity_section(rel)
    if found is None:
        return False
    section, tail = found
    return section == "conversations" and len(tail) == 1 and tail[0].endswith(".db")


def _sqlite_companions_present(path: Path) -> list[Path]:
    """Any existing `-wal`, `-shm`, or `-journal` companion beside `path` (lstat)."""
    found = []
    for suffix in _SQLITE_COMPANIONS:
        companion = Path(f"{path}{suffix}")
        try:
            os.lstat(companion)
        except FileNotFoundError:
            continue
        except OSError:
            found.append(companion)
            continue
        found.append(companion)
    return found


def _validate_sqlite_companions(path: Path) -> tuple[int, int]:
    """Verify every existing SQLite companion beside `path` is a regular file
    (never a symlink). Returns `(wal_size, wal_mtime_ns)`."""
    wal_size, wal_mtime_ns = 0, 0
    for suffix in _SQLITE_COMPANIONS:
        companion = Path(f"{path}{suffix}")
        try:
            st = os.lstat(companion)
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            raise OSError(f"SQLite companion {companion.name} is not a regular file; refused")
        if suffix == "-wal":
            wal_size = st.st_size
            wal_mtime_ns = st.st_mtime_ns
    return wal_size, wal_mtime_ns


def _sqlite_ro_uri(path: Path) -> str:
    return f"file:{urllib.parse.quote(str(path), safe='/')}?mode=ro"


def _snapshot_sqlite(
    path: Path,
    base: Path,
    *,
    max_bytes: int = _SQLITE_MAX_BYTES,
    timeout: float = _SQLITE_BACKUP_TIMEOUT,
) -> tuple[bytes, int]:
    """Snapshot a live or quiescent SQLite DB into an in-memory DB and serialize it.

    Opens the source with `mode=ro` (never `wal_checkpoint`, never `immutable=1`;
    note SQLite may still map `-shm` on a live WAL database). Because Python's
    `sqlite3.connect` opens by pathname rather than an `O_NOFOLLOW` descriptor,
    this validates parents, leaf, and sidecars before opening and verifies
    `(st_dev, st_ino)` after open and after backup to catch replacement races.
    Returns `(sqlite_bytes, metadata_mtime_ns)`; callers must always hash bytes.
    """
    if not hasattr(sqlite3.Connection, "serialize"):
        raise OSError("sqlite3.Connection.serialize is unavailable in this Python build")
    if not _no_symlinks_under(path, base, include_leaf=True):
        raise OSError("reached through a link; not followed")
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise OSError("not a regular file")
    wal_size, wal_mtime_ns = _validate_sqlite_companions(path)
    if st.st_size > max_bytes or st.st_size + wal_size > max_bytes:
        raise OSError(f"SQLite database exceeds size cap ({max_bytes} bytes)")

    # Quiescent WAL fast path: opening a quiescent WAL-mode DB (header bytes
    # 18..19 == 2,2) directly with mode=ro makes SQLite create a fresh -shm/-wal
    # beside the source that mode=ro cannot unlink on close. When no sidecars
    # exist, read via O_NOFOLLOW, verify unchanged identity, and run SQLite's
    # backup() from a private temporary copy so the source directory stays
    # untouched while producing the exact same canonical :memory: snapshot.
    if not _sqlite_companions_present(path):
        raw, info = _read(path)
        if len(raw) > max_bytes:
            raise OSError(f"SQLite database exceeds size cap ({max_bytes} bytes)")
        if len(raw) >= 20 and raw[18:20] == b"\x02\x02" and not _sqlite_companions_present(path):
            now = os.lstat(path)
            if (
                stat.S_ISREG(now.st_mode)
                and (now.st_dev, now.st_ino) == (info.st_dev, info.st_ino)
                and now.st_size == info.st_size
                and now.st_mtime_ns == info.st_mtime_ns
            ):
                deadline = time.monotonic() + timeout
                with tempfile.TemporaryDirectory(prefix="woltspace-ag-db-") as tmpdir:
                    os.chmod(tmpdir, 0o700)
                    copy_path = Path(tmpdir) / "snapshot.db"
                    _write(copy_path, raw)
                    with closing(sqlite3.connect(copy_path, timeout=min(5.0, max(0.05, timeout)))) as src:
                        with closing(sqlite3.connect(":memory:")) as dest:
                            def _qprogress(_status: int, _remaining: int, _total: int) -> None:
                                if time.monotonic() > deadline:
                                    raise TimeoutError("SQLite backup exceeded deadline")

                            src.backup(dest, pages=256, sleep=0.05, progress=_qprogress)
                            check = dest.execute("PRAGMA quick_check").fetchone()
                            if not check or check[0] != "ok":
                                raise sqlite3.DatabaseError(f"SQLite quick_check failed: {check}")
                            data = dest.serialize()
                if len(data) > max_bytes:
                    raise OSError(f"SQLite snapshot exceeds size cap ({max_bytes} bytes)")
                return data, info.st_mtime_ns
        # Refresh stat/companion snapshot before falling through to live backup.
        st = os.lstat(path)
        wal_size, wal_mtime_ns = _validate_sqlite_companions(path)
        if st.st_size > max_bytes or st.st_size + wal_size > max_bytes:
            raise OSError(f"SQLite database exceeds size cap ({max_bytes} bytes)")

    deadline = time.monotonic() + timeout
    step_timeout = min(5.0, max(0.05, timeout))

    def _same_file() -> None:
        if not _no_symlinks_under(path, base, include_leaf=True):
            raise OSError("path changed to a link during SQLite snapshot; refused")
        now = os.lstat(path)
        if not stat.S_ISREG(now.st_mode) or (now.st_dev, now.st_ino) != (st.st_dev, st.st_ino):
            raise OSError("SQLite database changed identity during snapshot; refused")
        _validate_sqlite_companions(path)

    with closing(sqlite3.connect(_sqlite_ro_uri(path), uri=True, timeout=step_timeout)) as src:
        _same_file()
        with closing(sqlite3.connect(":memory:")) as dest:
            def _progress(_status: int, _remaining: int, _total: int) -> None:
                if time.monotonic() > deadline:
                    raise TimeoutError("SQLite backup exceeded deadline")

            src.backup(dest, pages=256, sleep=0.05, progress=_progress)
            _same_file()
            data = dest.serialize()

    if len(data) > max_bytes:
        raise OSError(f"SQLite snapshot exceeds size cap ({max_bytes} bytes)")
    _, post_wal_mtime_ns = _validate_sqlite_companions(path)
    mtime_ns = max(st.st_mtime_ns, wal_mtime_ns, post_wal_mtime_ns)
    return data, mtime_ns


def _parse_local_file_uri(uri: str, wolts_dir: Path) -> str | None:
    """Validate a local `file://` URI and return its decoded absolute path only
    when it is strictly contained inside `wolts_dir` with no symlink traversal."""
    if not isinstance(uri, str) or not uri:
        return None
    try:
        parsed = urllib.parse.urlparse(uri)
    except ValueError:
        return None
    if parsed.scheme.lower() != "file":
        return None
    if parsed.netloc.lower() not in ("", "localhost"):
        return None
    if parsed.query or parsed.fragment:
        return None
    decoded = urllib.parse.unquote(parsed.path)
    if not decoded or "\x00" in decoded or not os.path.isabs(decoded):
        return None
    if not _in_lodge(decoded, wolts_dir):
        return None
    # Reject symlinks at or below wolts_dir (handling OS-level parent links like /var -> /private/var).
    wolts_real = os.path.realpath(wolts_dir)
    cur = Path(os.path.normpath(decoded))
    while True:
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            pass
        except OSError:
            return None
        else:
            if stat.S_ISLNK(st.st_mode):
                return None
        if os.path.realpath(cur) == wolts_real:
            return os.path.realpath(decoded)
        parent = cur.parent
        if parent == cur:
            return None
        cur = parent


def _antigravity_lodge_db_ids(wolts_dir: Path) -> set[str]:
    """Antigravity conversation UUIDs registered in `<wolts_dir>/.space/lodge.db`."""
    db_path = wolts_dir / ".space" / "lodge.db"
    if not db_path.exists() and not db_path.is_symlink():
        return set()
    if not _no_symlinks_under(db_path, wolts_dir, include_leaf=True):
        return set()
    try:
        st = os.lstat(db_path)
        if not stat.S_ISREG(st.st_mode):
            return set()
        _validate_sqlite_companions(db_path)
        with closing(sqlite3.connect(_sqlite_ro_uri(db_path), uri=True, timeout=5.0)) as conn:
            now = os.lstat(db_path)
            if (now.st_dev, now.st_ino) != (st.st_dev, st.st_ino):
                return set()
            rows = conn.execute(
                "SELECT harness_session_id, record FROM sessions WHERE harness = 'antigravity'"
            ).fetchall()
    except (OSError, sqlite3.Error):
        return set()
    owned: set[str] = set()
    for col_id, raw_record in rows:
        candidate = col_id
        if not candidate and isinstance(raw_record, str):
            try:
                parsed = json.loads(raw_record)
            except ValueError:
                parsed = None
            if isinstance(parsed, dict):
                candidate = parsed.get("harness_session_id")
        if isinstance(candidate, str):
            low = candidate.strip().lower()
            if SESSION_ID.match(low):
                owned.add(low)
    return owned


def _antigravity_summary_ids(wolts_dir: Path, home: Path) -> set[str]:
    """Antigravity conversation UUIDs in `<home>/.gemini/antigravity-cli/conversation_summaries.db`
    whose primary workspace URI (`workspace_uris[0]`) resolves strictly inside `wolts_dir`."""
    db_path = home / ".gemini" / "antigravity-cli" / "conversation_summaries.db"
    if not db_path.exists() and not db_path.is_symlink():
        return set()
    if not _no_symlinks_under(db_path, home, include_leaf=True):
        return set()
    try:
        st = os.lstat(db_path)
        if not stat.S_ISREG(st.st_mode):
            return set()
        _validate_sqlite_companions(db_path)
        with closing(sqlite3.connect(_sqlite_ro_uri(db_path), uri=True, timeout=5.0)) as conn:
            now = os.lstat(db_path)
            if (now.st_dev, now.st_ino) != (st.st_dev, st.st_ino):
                return set()
            rows = conn.execute(
                "SELECT conversation_id, workspace_uris FROM conversation_summaries"
            ).fetchall()
    except (OSError, sqlite3.Error):
        return set()
    owned: set[str] = set()
    for cid, raw_uris in rows:
        if not isinstance(cid, str) or not isinstance(raw_uris, str):
            continue
        low = cid.strip().lower()
        if not SESSION_ID.match(low):
            continue
        try:
            uris = json.loads(raw_uris)
        except ValueError:
            continue
        if not isinstance(uris, list) or not uris or not isinstance(uris[0], str):
            continue
        if _parse_local_file_uri(uris[0], wolts_dir) is not None:
            owned.add(low)
    return owned


def _antigravity_owned_ids(wolts_dir: Path, home: Path) -> set[str]:
    """Conversation UUIDs proved to belong to this lodge (read once per refresh)."""
    return _antigravity_lodge_db_ids(wolts_dir) | _antigravity_summary_ids(wolts_dir, home)


def _inner_cwd(data: bytes) -> str | None:
    for line in data.split(b"\n", 50)[:50]:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        for holder in (record, record.get("payload") if isinstance(record, dict) else None):
            if isinstance(holder, dict) and isinstance(holder.get("cwd"), str):
                return holder["cwd"]
    return None


def _sources(
    wolts_dir: Path,
    table: dict,
    home: Path | None,
    report: Report,
    walk_errors: list[tuple[str, str, Path, OSError]] | None = None,
):
    """(origin, relative path, path) of every session file: each wolt's own, and
    with a home, the owner's (natively). Traversal OSErrors are appended to
    `walk_errors` when supplied so the caller can apply ownership-aware reporting."""
    bases = [("root", wolts_dir, [child for child in sorted(wolts_dir.iterdir())
                                  if child.is_dir() and not child.name.startswith(".")])]
    if home is not None:
        bases.append(("home", home, [home]))
    for name, entry in table.items():
        if entry.get("session_store"):
            report.not_archived.append(f"{name} ({entry['session_store']}): snapshots only")
        for origin, base, owners in bases:
            for owner in owners:
                for prefix in entry.get("session_files", ()):
                    top = owner / prefix
                    if not top.exists() and not top.is_symlink():
                        continue
                    if not _no_symlinks_under(top, base, include_leaf=True):
                        report.skipped.append(f"{origin}:{top.relative_to(base).as_posix()}: reached through a link; not followed")
                        continue
                    is_ag_conv = prefix == ".gemini/antigravity-cli/conversations"

                    def _on_error(exc: OSError, _origin=origin, _base=base, _top=top) -> None:
                        if walk_errors is None:
                            return
                        if isinstance(exc, FileNotFoundError) and exc.filename and Path(exc.filename) == _top:
                            return
                        err_path = Path(exc.filename) if exc.filename else _top
                        try:
                            rel_err = err_path.relative_to(_base).as_posix()
                        except ValueError:
                            rel_err = _top.relative_to(_base).as_posix()
                        walk_errors.append((_origin, rel_err, err_path, exc))

                    for dirpath, dirnames, filenames in os.walk(top, onerror=_on_error):
                        dirnames.sort()
                        kept_dirs = []
                        for dirname in dirnames:
                            subdir = Path(dirpath) / dirname
                            if subdir.is_symlink():
                                rel_dir = subdir.relative_to(base).as_posix()
                                yield origin, rel_dir, subdir
                                continue
                            kept_dirs.append(dirname)
                        dirnames[:] = kept_dirs
                        for filename in sorted(filenames):
                            if is_ag_conv and _is_sqlite_sidecar(filename):
                                continue
                            path = Path(dirpath) / filename
                            yield origin, path.relative_to(base).as_posix(), path


_KEYS = ("origin", "path", "sha256", "length", "offset", "continues", "total_sha256", "total_length",
         "source_mtime_ns")


def _owner_cwd(path: Path, home: Path, seen: dict) -> str | None:
    """The working folder of the session file that owns a file recording none
    (claude's <id>/tool-results/... belongs to the <id>.jsonl beside <id>/)."""
    for folder in path.parents:
        if folder == home or home not in folder.parents:
            return None
        owner = folder.parent / f"{folder.name}.jsonl"
        if owner.is_file():
            if owner not in seen:
                try:
                    seen[owner] = _inner_cwd(_read(owner)[0])
                except OSError:
                    seen[owner] = None
            return seen[owner]
    return None


def _in_lodge(cwd: str | None, wolts_dir: Path) -> bool:
    """A recorded working folder that is absolute and inside the data root."""
    if cwd is None or not os.path.isabs(cwd):
        return False
    inside = os.path.realpath(cwd)
    return inside == str(wolts_dir) or inside.startswith(str(wolts_dir) + os.sep)


def _parts(folder: Path, *, strict: bool = False) -> list[dict]:
    """The parts' metadata, oldest first. Capture skips a damaged one (it then
    stores a new version); restore (strict) refuses the source instead, as it
    does a part whose metadata is missing: never an older prefix as complete."""
    metas = []
    for meta in folder.glob("*.json"):
        try:
            record = json.loads(meta.read_text())
            if not isinstance(record, dict) or any(key not in record for key in _KEYS):
                raise ValueError("not a part's metadata")
            metas.append({**record, "name": meta.stem})
        except (OSError, ValueError):
            if strict:
                raise BrokenChain(f"{folder.name}: metadata {meta.name} is damaged") from None
    if strict and (unpaired := sorted(p.name for p in folder.iterdir() if not p.name.startswith(".")
                                       and p.suffix == ".gz" and not (folder / f"{p.stem}.json").exists())):
        raise BrokenChain(f"{folder.name}: part {unpaired[0]} has no metadata")
    return sorted(metas, key=lambda m: (m.get("captured_at", ""), m["name"]))


def _capture(folder: Path, origin: str, rel: str, data: bytes, mtime_ns: int) -> str | None:
    jsonl = rel.endswith(".jsonl")
    body = data[: data.rfind(b"\n") + 1] if jsonl else data  # a half-written line waits
    if not body:
        return None
    total, parts = _sha(body), _parts(folder)
    last = parts[-1] if parts else None
    if last and last.get("total_sha256") == total:
        return None
    start, continues = 0, None
    if jsonl and last and last["total_length"] < len(body) and _sha(body[: last["total_length"]]) == last["total_sha256"]:
        start, continues = last["total_length"], last["total_sha256"]
    part = body[start:]
    mtime = datetime.fromtimestamp(mtime_ns / 1e9, UTC).strftime("%Y%m%dT%H%M%SZ")
    name = f"{mtime}-{total}"  # the whole content so far: two equal appends never share a name
    if any(meta["name"] == name for meta in parts):
        return None  # already kept, whole; a damaged copy of it is written again below
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    _write(folder / f"{name}.gz", gzip.compress(part, mtime=0))  # kept compressed; digests are of the plain bytes
    _write(folder / f"{name}.json", json.dumps({  # written last: a part without it does not count
        "format": FORMAT, "origin": origin, "path": rel, "content": "jsonl" if jsonl else "file",
        "captured_at": datetime.now(UTC).isoformat(timespec="microseconds"),
        "source_mtime_ns": mtime_ns, "sha256": _sha(part), "length": len(part),
        "offset": start, "continues": continues,
        "total_sha256": total, "total_length": len(body),
    }, indent=1).encode())
    return name


def refresh(wolts_dir: Path, table: dict, *, home: Path | None = None) -> Report:
    """Store every session file's new part; home: the owner's, on a native lodge."""
    wolts_dir = Path(wolts_dir).resolve()
    home_resolved = Path(home).resolve() if home is not None else None
    archive, report = wolts_dir / ARCHIVE, Report()
    (archive / FORMAT).mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(archive, 0o700)
    with os.fdopen(os.open(archive / ".lock", os.O_WRONLY | os.O_CREAT, 0o600), "w") as lock:  # one refresh at a time
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        owners: dict = {}  # an owning session file's working folder, read once per run
        ag_owned: set[str] | None = None  # Antigravity UUIDs proved lodge-owned, loaded once
        walk_errors: list[tuple[str, str, Path, OSError]] = []

        def _get_ag_owned() -> set[str]:
            nonlocal ag_owned
            if ag_owned is None:
                ag_owned = _antigravity_owned_ids(wolts_dir, home_resolved) if home_resolved is not None else set()
            return ag_owned

        for origin, rel, path in _sources(wolts_dir, table, home_resolved, report, walk_errors=walk_errors):
            key = f"{origin}:{rel}"
            base = wolts_dir if origin == "root" else home_resolved
            if _is_antigravity_rel(rel):
                # Prove ownership BEFORE reading any native Antigravity payload.
                if origin == "home":
                    owned_ids = _get_ag_owned()
                    section, tail = _antigravity_section(rel)  # type: ignore[misc]
                    sid = session_id(rel)
                    if sid is None and section == "brain" and len(tail) == 1 and SESSION_ID.match(tail[0]):
                        sid = tail[0]  # symlinked brain/<uuid> folder itself
                    if sid is None or not owned_ids or sid not in owned_ids:
                        continue  # unowned or non-conversation file: pass over silently
                if path.is_symlink():
                    report.skipped.append(f"{key}: reached through a link; not followed")
                    continue
                if secret_rule(rel):
                    report.skipped.append(f"{key}: looks like a credential; not taken")
                    continue
                try:
                    if _is_antigravity_db_rel(rel):
                        data, mtime_ns = _snapshot_sqlite(path, base)  # type: ignore[arg-type]
                    else:
                        if base is None or not _no_symlinks_under(path, base, include_leaf=True):
                            raise OSError("reached through a link; not followed")
                        data, info = _read(path)
                        mtime_ns = info.st_mtime_ns
                except (OSError, sqlite3.Error, TimeoutError) as exc:
                    report.skipped.append(f"{key}: {getattr(exc, 'strerror', None) or exc}")
                    continue
                folder = archive / FORMAT / _sha(key.encode())
                if name := _capture(folder, origin, rel, data, mtime_ns):
                    report.stored.append(f"{key} -> {name}")
                continue
            if path.is_symlink() and path.is_dir():
                if origin == "root" or (home_resolved is not None and _in_lodge(_owner_cwd(path, home_resolved, owners), wolts_dir)):
                    report.skipped.append(f"{key}: reached through a link; not followed")
                continue
            if origin == "root" and secret_rule(rel):
                report.skipped.append(f"{key}: looks like a credential; not taken")
                continue
            try:
                data, info = _read(path)
            except OSError as exc:  # natively reported only once its session shows it is the lodge's
                if origin == "root" or (home_resolved is not None and _in_lodge(_owner_cwd(path, home_resolved, owners), wolts_dir)):
                    report.skipped.append(f"{key}: {exc.strerror or exc}")
                continue
            if origin == "home":  # natively only what is shown to be the lodge's, and silently otherwise
                cwd = _inner_cwd(data)
                if cwd is None and home_resolved is not None:  # a tool result, say: its session decides
                    cwd = _owner_cwd(path, home_resolved, owners)
                if not _in_lodge(cwd, wolts_dir):
                    continue  # memory notes, a relative folder, the owner's own session
                if secret_rule(rel):
                    report.skipped.append(f"{key}: looks like a credential; not taken")
                    continue
            folder = archive / FORMAT / _sha(key.encode())
            if name := _capture(folder, origin, rel, data, info.st_mtime_ns):
                report.stored.append(f"{key} -> {name}")

        # Report directory traversal errors with the same ownership rules (silent for unowned home dirs).
        for origin, rel_err, err_path, exc in walk_errors:
            key = f"{origin}:{rel_err}"
            reason = exc.strerror or str(exc)
            if origin == "root":
                report.skipped.append(f"{key}: {reason}")
                continue
            if _is_antigravity_rel(rel_err):
                owned_ids = _get_ag_owned()
                section, tail = _antigravity_section(rel_err)  # type: ignore[misc]
                if not tail:
                    # Top-level brain/conversations/annotations dir itself was unreadable.
                    if owned_ids:
                        report.skipped.append(f"{key}: {reason}")
                    continue
                sid = session_id(rel_err)
                if sid is None and section == "brain" and SESSION_ID.match(tail[0]):
                    sid = tail[0]
                if sid is not None and sid in owned_ids:
                    report.skipped.append(f"{key}: {reason}")
                continue
            if home_resolved is not None and _in_lodge(_owner_cwd(err_path, home_resolved, owners), wolts_dir):
                report.skipped.append(f"{key}: {reason}")
    return report


def _contained(origin, path, base: Path | None = None) -> PurePosixPath | None:
    """A part's recorded path when it stays inside its origin (no absolute path,
    no ..) and, given the folder it lives under, when no folder on the way is a
    link (the real parent is the real base joined with the same path), else
    None: restore and delete never act outside. A file that is itself a link is
    acted on as the link, never followed."""
    rel = PurePosixPath(path) if isinstance(path, str) else None
    if origin not in ("root", "home") or rel is None or rel.is_absolute() or ".." in rel.parts:
        return None
    if base is not None and os.path.realpath(base / rel.parent) != os.path.normpath(
            os.path.join(os.path.realpath(base), str(rel.parent))):
        return None
    return rel


class BrokenChain(ValueError):
    pass


def _join(folder: Path, parts: list[dict], head: dict) -> bytes:
    """One version of a source, from its last part (head) back to a whole one;
    a missing or damaged part stops it: never a shorter file."""
    by_total = {meta["total_sha256"]: meta for meta in parts}
    chain = [head]
    while chain[-1]["continues"]:
        if chain[-1]["continues"] not in by_total:
            raise BrokenChain(f"{chain[-1]['path']}: the part before {chain[-1]['name']} is missing")
        chain.append(by_total[chain[-1]["continues"]])
    data = b""
    for meta in reversed(chain):
        try:
            part = gzip.decompress((folder / f"{meta['name']}.gz").read_bytes())
        except (OSError, EOFError, zlib.error):  # missing, not gzip, cut short, bad deflate
            raise BrokenChain(f"{meta['path']}: part {meta['name']} is missing or damaged") from None
        if _sha(part) != meta["sha256"] or len(data) != meta["offset"] or (
                meta["continues"] and _sha(data) != meta["continues"]):
            raise BrokenChain(f"{meta['path']}: part {meta['name']} is damaged")
        data += part
    return data


def restore(archive: Path, to: Path) -> tuple[list[str], list[str]]:
    """Every source's newest version as a plain file under to/<origin>/<path>,
    with its original mtime, and each earlier version that a rewrite left
    (a chain nothing continues) in a tree of its own, to/versions/<origin>/
    <path>.v1, .v2, ... oldest first, so it never meets a real file.
    Inert: nothing is resumed. (restored, refused)."""
    to = Path(to)
    if to.exists() and any(to.iterdir()):
        raise FileExistsError(f"{to} is not empty")
    restored, refused = [], []
    for folder in sorted(p for p in (Path(archive) / FORMAT).iterdir() if p.is_dir()):
        try:
            parts = _parts(folder, strict=True)
        except BrokenChain as exc:
            refused.append(str(exc))
            continue
        if not parts:
            refused.append(f"{folder.name}: no readable part")
            continue
        meta, continued = parts[-1], {m["continues"] for m in parts if m["continues"]}
        try:
            data = _join(folder, parts, meta)
        except BrokenChain as exc:
            refused.append(str(exc))
            continue
        rel = _contained(meta["origin"], meta["path"], to / meta["origin"])
        if rel is None or _contained(meta["origin"], meta["path"], to / "versions" / meta["origin"]) is None:
            refused.append(f"{folder.name}: names a path outside the restore ({meta['path']})")
            continue
        target = to / meta["origin"] / rel
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _write(target, data)
        os.utime(target, ns=(time.time_ns(), meta["source_mtime_ns"]))
        restored.append(f"{meta['origin']}:{meta['path']}")
        older = [m for m in parts[:-1] if m["total_sha256"] not in continued]
        for number, head in enumerate(older, 1):
            try:
                earlier = _join(folder, parts, head)
            except BrokenChain as exc:
                refused.append(f"{exc} (earlier version {number})")
                continue
            version = to / "versions" / meta["origin"] / f"{rel}.v{number}"
            version.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            _write(version, earlier)
            os.utime(version, ns=(time.time_ns(), head["source_mtime_ns"]))
            restored.append(f"versions/{meta['origin']}:{meta['path']}.v{number}")
    return restored, refused


SENT = "sent.txt"  # parts already confirmed uploaded (see mark_sent)


def _sent(archive: Path) -> set[str]:
    try:
        return set((archive / SENT).read_text().split())
    except OSError:
        return set()


def write_out(wolts_dir: Path, out: Path) -> list[str]:
    """Every archived part not yet sent, age-encrypted to the snapshot key as it
    is kept (already gzipped): <format>/<source id>/<part>.gz.age plus its
    .json.age, so decrypting each file gives back the archive's own layout.
    The names hold no path (inside the encrypted metadata only) and stay under
    200 bytes. Files already in out are left alone; nothing counts as sent until
    mark_sent says the upload worked."""
    archive, written = Path(wolts_dir) / ARCHIVE, []
    for left in sorted((Path(out) / FORMAT).glob("*/*")):  # out is ours: nothing stale may be uploaded,
        if left.name.startswith(".") or not (archive / FORMAT / left.parent.name / left.name.removesuffix(".age")).is_file():
            left.unlink()  # a run killed mid-write, or a part since deleted on purpose; even if we stop below
    encryption = _encryption()
    if encryption is None:
        raise ValueError(f"{AGE_RECIPIENT_ENV} is not set: session parts are never written out in plaintext")
    sent = _sent(archive)
    for meta in sorted((archive / FORMAT).glob("*/*.json")):
        part = f"{meta.parent.name}/{meta.stem}"
        if part in sent:
            continue
        for source in (meta.with_suffix(".gz"), meta):
            target = Path(out) / FORMAT / meta.parent.name / f"{source.name}.age"
            if target.exists():
                continue
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with sealed_file(target, encryption) as sink:
                sink.write(source.read_bytes())
        written.append(part)
    return written


def mark_sent(wolts_dir: Path, out: Path) -> int:
    """Run only after the upload of out worked: its parts are not written out again."""
    archive = Path(wolts_dir) / ARCHIVE
    done = {f"{p.parent.name}/{p.name.removesuffix('.json.age')}"
            for p in (Path(out) / FORMAT).glob("*/*.json.age")}
    with os.fdopen(os.open(archive / ".lock", os.O_WRONLY | os.O_CREAT, 0o600), "w") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        _write(archive / SENT, "".join(f"{part}\n" for part in sorted(_sent(archive) | done)).encode())
    return len(done)


LOCK_PROBE = "sessions/lock-probe"  # one fixed tiny object, so checks never pile up locked files
# only an object-lock refusal proves the lock; "locked" alone may be an account or a token
_LOCKED = re.compile(r"object[ _-]?lock|retention", re.IGNORECASE)


def check_lock(remote: str) -> tuple[str, str]:
    """Try to delete the probe with the lodge's own token: ("on", ...) only for
    the storage's object-lock refusal, ("off", ...) when it went, and ("unknown",
    ...) for anything else (no rclone, no probe, a network or token error)."""
    rclone, target = shutil.which("rclone"), f"{remote.rstrip('/')}/{LOCK_PROBE}"
    if not rclone:
        return "unknown", "rclone is not on PATH"
    try:
        seen = subprocess.run([rclone, "lsf", target], capture_output=True, text=True, timeout=120, check=False)
        if seen.returncode != 0 or not seen.stdout.strip():
            return "unknown", f"cannot see {target}: {seen.stderr.strip()[-300:] or 'missing'}"
        tried = subprocess.run([rclone, "deletefile", target], capture_output=True, text=True, timeout=120, check=False)
    except subprocess.TimeoutExpired:
        return "unknown", "rclone timed out"
    if tried.returncode == 0:
        return "off", f"the lodge's own token deleted {target}: the lock is OFF (put the probe back)"
    answer = tried.stderr
    for name in sorted({part for part in re.split(r"[:/]", target) if part}, key=len, reverse=True):
        answer = answer.replace(name, "")  # no part of a name we chose is the storage's answer
    if _LOCKED.search(answer):
        return "on", "the storage refused the delete: the object is locked"
    return "unknown", tried.stderr.strip()[-300:] or f"rclone exit {tried.returncode}"


@dataclass
class DeletePlan:
    sources: list[str] = field(default_factory=list)
    engine_files: list[Path] = field(default_factory=list)
    parts: list[Path] = field(default_factory=list)
    keys: list[str] = field(default_factory=list)  # bucket keys under sessions/


_UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
SESSION_ID = re.compile(f"^{_UUID}$")  # the only shape --session accepts (lowercased first)
_ROLLOUT = re.compile(f"^rollout-.+-({_UUID})$")
_PI = re.compile(f"_({_UUID})$")


def session_id(path: str) -> str | None:
    """The session a file belongs to, read from one fixed place per engine and
    never from any other folder on its path: claude's <projects>/<proj>/<id>.jsonl
    (the stem) or <projects>/<proj>/<id>/... (the folder right below <proj>);
    codex's rollout-<time>-<id>.jsonl; pi's <time>_<id>.jsonl; and antigravity's
    .gemini/antigravity-cli/brain/<id>/..., conversations/<id>.db, or
    annotations/<id>.pbtxt. None when that place holds no UUID: such a file is
    never selected."""
    parts = PurePosixPath(path).parts
    stem = parts[-1].split(".", 1)[0] if parts else ""
    for i in range(1, len(parts) - 1):  # the prefix may hold the file itself (flat codex, native)
        if parts[i] == "projects" and parts[i - 1] in (".claude", ".claude-state"):
            if len(parts) < i + 3:  # claude always has a <proj> folder
                return None
            here = stem if len(parts) == i + 3 else parts[i + 2]
            return here if SESSION_ID.match(here) else None
        if parts[i] in ("sessions", "archived_sessions") and parts[i - 1] == ".codex":
            return found.group(1) if (found := _ROLLOUT.match(stem)) else None
        if parts[i] == "sessions" and parts[i - 2:i] == (".pi", "agent"):
            return found.group(1) if (found := _PI.search(stem)) else None
        if i >= 2 and parts[i] == "brain" and parts[i - 2:i] == (".gemini", "antigravity-cli"):
            if len(parts) < i + 3:  # must name a file under brain/<id>/...
                return None
            here = parts[i + 1]
            return here if SESSION_ID.match(here) else None
        if i >= 2 and parts[i] == "conversations" and parts[i - 2:i] == (".gemini", "antigravity-cli"):
            if len(parts) != i + 2 or not parts[-1].endswith(".db"):
                return None
            here = parts[-1][:-3]
            return here if SESSION_ID.match(here) else None
        if i >= 2 and parts[i] == "annotations" and parts[i - 2:i] == (".gemini", "antigravity-cli"):
            if len(parts) != i + 2 or not parts[-1].endswith(".pbtxt"):
                return None
            here = parts[-1][:-6]
            return here if SESSION_ID.match(here) else None
    return None


def _antigravity_owning_db(path: Path) -> Path | None:
    """For any Antigravity engine file path under `.gemini/antigravity-cli/`,
    return the owning `conversations/<uuid>.db` path beside it, or None."""
    parts = path.parts
    for i in range(2, len(parts)):
        if parts[i - 2:i] == (".gemini", "antigravity-cli") and parts[i] in _ANTIGRAVITY_SECTIONS:
            rel_from_gemini = PurePosixPath(*parts[i - 2:]).as_posix()
            sid = session_id(rel_from_gemini)
            if sid is None:
                return None
            return Path(*parts[:i]) / "conversations" / f"{sid}.db"
    return None


def active_sqlite_engine_files(
    plan: DeletePlan,
    *,
    wolts_dir: Path | None = None,
    home: Path | None = None,
) -> list[Path]:
    """Any SQLite `.db` (either selected in `plan.engine_files` or the owning
    Antigravity conversation DB for any selected Antigravity source/file) whose
    `-wal`, `-shm`, or `-journal` companion is present on disk."""
    candidates: list[Path] = []
    seen: set[Path] = set()

    def _add(db_path: Path | None) -> None:
        if db_path is not None and db_path not in seen:
            seen.add(db_path)
            candidates.append(db_path)

    for path in plan.engine_files:
        if path.name.endswith(".db"):
            _add(path)
        _add(_antigravity_owning_db(path))

    for source in plan.sources:
        origin, _, rel = source.partition(":")
        base = Path(wolts_dir) if origin == "root" and wolts_dir is not None else (
            Path(home) if origin == "home" and home is not None else None
        )
        if base is None or not _is_antigravity_rel(rel):
            continue
        contained = _contained(origin, rel, base)
        if contained is not None:
            _add(_antigravity_owning_db(base / contained))

    return [db for db in candidates if _sqlite_companions_present(db)]


def plan_delete(wolts_dir: Path, *, session: str = "", before: datetime | None = None,
                home: Path | None = None) -> DeletePlan:
    """Every archived source of one session (see session_id), or whose
    newest version is older than `before`: its engine file, its parts, and the
    bucket keys they were sent under. Each source's parts are its own, so no
    other session is touched."""
    plan, archive = DeletePlan(), Path(wolts_dir) / ARCHIVE / FORMAT
    for folder in sorted(p for p in archive.iterdir() if p.is_dir()) if archive.is_dir() else []:
        parts = _parts(folder)
        if not parts:
            continue
        last = parts[-1]
        if not ((session and session_id(last["path"]) == session)
                or (before and last["source_mtime_ns"] < before.timestamp() * 1e9)):
            continue
        plan.sources.append(f"{last['origin']}:{last['path']}")
        base = Path(wolts_dir) if last["origin"] == "root" else home
        rel = _contained(last["origin"], last["path"], base) if base is not None else None
        engine = base / rel if base is not None and rel is not None else None
        if engine is not None and (engine.is_symlink() or engine.is_file()):
            plan.engine_files.append(engine)
        for meta in parts:
            kept = [folder / f"{meta['name']}.gz", folder / f"{meta['name']}.json"]
            plan.parts += kept
            plan.keys += [f"{FORMAT}/{folder.name}/{path.name}.age" for path in kept]  # as write_out names them
    return plan


def delete(wolts_dir: Path, plan: DeletePlan, *, home: Path | None = None) -> Path:
    """Remove the engine files and archive parts now, under the archive's lock
    so a refresh cannot store them again meanwhile; write the bucket keys for
    the owner's own delete there. Returns the key list's path.

    Refuses to unlink any planned files when a selected SQLite `.db` — or the
    owning Antigravity conversation DB of any selected Antigravity source — has
    an active `-wal`/`-shm`/`-journal` companion on disk (quiescence not
    established), and never removes sidecars or recursively removes directories.
    """
    archive = Path(wolts_dir) / ARCHIVE
    with os.fdopen(os.open(archive / ".lock", os.O_WRONLY | os.O_CREAT, 0o600), "w") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        if active := active_sqlite_engine_files(plan, wolts_dir=Path(wolts_dir), home=home):
            raise RuntimeError(
                "refused: SQLite database has active WAL/SHM/journal sidecar(s): "
                + ", ".join(str(p) for p in active)
                + "; stop any process using it first"
            )
        for path in plan.engine_files + plan.parts:
            path.unlink(missing_ok=True)
        for folder in {path.parent for path in plan.parts}:
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
    listing = Path(wolts_dir) / ARCHIVE / "deletes" / f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.txt"
    listing.parent.mkdir(mode=0o700, exist_ok=True)
    _write(listing, "".join(f"{key}\n" for key in plan.keys).encode())
    return listing


def listing(wolts_dir: Path, home: Path | None = None) -> list[dict]:
    """One row per archived session, its files grouped by session id (a file with
    no id is a row of its own): the session file's real path (the lodge's own,
    or under home for the owner's), its stored label (source), how many files,
    their bytes, and when a refresh last stored new data. Reads metadata only."""
    rows: dict = {}
    archive = Path(wolts_dir) / ARCHIVE / FORMAT
    for folder in sorted(p for p in archive.iterdir() if p.is_dir()) if archive.is_dir() else []:
        parts = _parts(folder)
        if not parts:
            continue
        last = parts[-1]
        sid = session_id(last["path"])
        path = f"{last['origin']}:{last['path']}"
        row = rows.setdefault((last["origin"], sid or path), {
            "session": sid, "source": path, "files": 0, "bytes": 0, "last_copied": None})
        row["files"] += 1
        row["bytes"] += last["total_length"]
        if isinstance(copied := last.get("captured_at"), str):  # optional: an odd or older part shows none
            row["last_copied"] = max(row["last_copied"] or "", copied)
        if len(path) < len(row["source"]):  # the session file itself, not one of its tool results
            row["source"] = path
    for row in rows.values():
        origin, rel = row["source"].split(":", 1)
        base = Path(wolts_dir) if origin == "root" else (home or Path.home())
        row["path"] = str(base / rel)
    return sorted(rows.values(), key=lambda row: row["path"])
