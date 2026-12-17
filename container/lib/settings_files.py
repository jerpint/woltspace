"""
Read-modify-write for the lodge's shared settings files.

woltspace.json, each wolt's wolt.json and each app's woltspace.json have
several writers: the lodge routes, the bots, the CLI scripts. Writing through
a temporary file and a rename keeps a reader from ever seeing half a file, but
it does not stop two writers from losing each other's change: both read, both
modify, the second rename wins. Every writer therefore edits through
``edit_json``, which holds the file's lock from the read to the rename:

    with edit_json(path) as cfg:
        settings_section(cfg, "sessions")["x"] = 1

A missing file starts as ``{}`` (unless ``allow_missing=False``). A file that
exists but cannot be read, does not parse, or is not a JSON object raises
``SettingsCorruptError`` and is never replaced: writing from an empty dict
would throw away every other setting in it. If the body raises, nothing is
written either.

The lock is an flock on a file in ``<data root>/.space/run/settings-locks/``,
keyed on the settings file's path relative to ``<data root>``, so host CLI and
container processes pointing at the same lodge root hit the same lock file
whatever their mount path or TMPDIR, and no lock file lands in a wolt's or an
app's folder. When a path has no lodge data root, the lock falls back to a
per-UID temporary directory (``$TMPDIR/woltspace-settings-locks-<uid>/``) keyed
on the resolved path, never creating ``.space/`` under ``target.parent``.
Cross-host/container ``flock`` coordination is Linux / same-kernel only: on
macOS Docker Desktop (Linux VM over bind mounts), ``flock`` does not carry
across the host/VM boundary. It is re-entrant within a thread, so a locked
writer can call another one that locks the same file. Take the lodge
(woltspace.json) lock before a wolt.json lock, never the other way round.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

_held = threading.local()


class SettingsCorruptError(ValueError):
    """An existing settings file that cannot be safely rewritten."""


def _data_root(target: Path) -> Path | None:
    """The lodge data root a resolved settings path belongs to, or None."""
    for ancestor in target.parents:
        if ancestor.name == ".space":
            return ancestor.parent
    if target.name == "wolt.json" and target.parent.name == "wolt" and len(target.parents) >= 3:
        return target.parents[2]
    if target.name == "woltspace.json":
        if len(target.parents) >= 3 and target.parent.parent.name in ("apps", "projects"):
            return target.parents[2]
        return target.parent
    for ancestor in target.parents[:4]:
        if (ancestor / ".space").is_dir():
            return ancestor
    return None


def _lock_path(path: Path) -> Path:
    target = Path(path).resolve()
    root = _data_root(target)
    if root is not None:
        lock_dir = root / ".space" / "run" / "settings-locks"
        lock_key = target.relative_to(root).as_posix()
    else:
        lock_dir = Path(tempfile.gettempdir()) / f"woltspace-settings-locks-{os.getuid()}"
        lock_key = str(target)
    lock_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
    name = hashlib.sha1(lock_key.encode()).hexdigest()[:16] + ".lock"
    return lock_dir / name


@contextmanager
def settings_lock(path: Path):
    """Hold the lock for one settings file, by its resolved path."""
    key = str(Path(path).resolve())
    depth = getattr(_held, "depth", None)
    if depth is None:
        depth = _held.depth = {}
    if depth.get(key):
        depth[key] += 1
        try:
            yield
        finally:
            depth[key] -= 1
        return
    fd = os.open(_lock_path(path), os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        depth[key] = 1
        try:
            yield
        finally:
            depth[key] = 0
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def write_text_atomic(path: Path, text: str) -> None:
    """Replace a file in one rename, through a temporary file of its own.

    The new file keeps the old one's permissions and is on disk before the rename.
    """
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(tmp, path.stat().st_mode & 0o7777)
        except FileNotFoundError:
            pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_json_atomic(path: Path, data: object, **dumps) -> None:
    dumps.setdefault("indent", 2)
    write_text_atomic(path, json.dumps(data, **dumps) + "\n")


def load_json_for_write(path: Path, *, allow_missing: bool = True) -> dict:
    """A settings file as a dict, for a writer that will replace it.

    Only a missing file starts empty (and only with ``allow_missing``); any
    other read error, bad JSON or a non-object raises SettingsCorruptError.
    """
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if allow_missing:
            return {}
        raise
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
        raise SettingsCorruptError(
            f"the settings file ({path.name}) could not be read; nothing was saved"
        ) from exc
    if not isinstance(data, dict):
        raise SettingsCorruptError(
            f"the settings file ({path.name}) is not a JSON object; nothing was saved"
        )
    return data


def settings_section(parent: dict, key: str, *, filename: str = "woltspace.json") -> dict:
    """A nested settings object, created when absent, refused when it is not one."""
    if key not in parent:
        parent[key] = {}
    if not isinstance(parent[key], dict):
        raise SettingsCorruptError(
            f"the settings file ({filename}) has an unexpected {key!r} entry; nothing was saved"
        )
    return parent[key]


@contextmanager
def edit_json(path: Path, *, allow_missing: bool = True) -> Iterator[dict]:
    """Locked read-modify-write of one JSON object file.

    Written only when the body returns normally; a read error or an exception
    in the body leaves the file as it was.
    """
    path = Path(path)
    with settings_lock(path):
        data = load_json_for_write(path, allow_missing=allow_missing)
        yield data
        if allow_missing:
            path.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(path, data)
