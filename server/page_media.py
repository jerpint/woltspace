"""Private attachment custody and inbox admission for the Lodge wolt page."""

import errno
import fcntl
import hashlib
import json
import logging
import math
import os
import re
import selectors
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from contextlib import contextmanager, nullcontext
from datetime import date
from pathlib import Path

import inbox
import inbox_wake
import transcription_settings as stt

from .config import dotenv_env
from .page_media_decode import PHOTO_OUTPUT_BYTES

SENDER = "page-media"
LABEL = "Lodge wolt page"
AUDIO_TTL = 24 * 60 * 60
PHOTO_TTL = 30 * AUDIO_TTL
SANDBOX_TMP_BYTES = 16 * 1024**2  # Private worker scratch space, 16 MiB.
RUNTIME = ".space/page-media-runtime"
LOCKS = f"{RUNTIME}/locks"
VOICE_BUDGET = f"{RUNTIME}/voice-budget.json"
FAILED_RECEIPTS = f"{RUNTIME}/failed-receipts"
RECEIPT_LIMIT = 4096  # In-flight and temporary receipt entries per lodge.
RECEIPT_BYTES = 32 * 1024
RECEIPT_RESERVE = 2 * RECEIPT_BYTES  # Existing and temporary copies during atomic writes.
RECEIPTS = ".space/page-media-receipts"
AUDIT = ".space/page-media-audit.log"
AUDIT_BYTES = 1024**2  # Rotated to one ".1" generation past this size.
AUDIT_READ = 4 * 1024**2  # The most read from one log generation (one line past AUDIT_BYTES at most).
# One private obligation per helper text answer: written before admission, marked
# audited after its audit line, dropped once the inbox no longer holds the key.
TEXT_AUDIT = ".space/page-media-text"
TEXT_UNSETTLED_TTL = 60 * 60  # An obligation whose admission never happened, after this.
# Settlement evidence: one file per receipt whose audit line may be in the log while
# its receipt is not yet marked audited. Empty until rotation drops the generation
# holding that line; then it holds LOGGED, the durable proof the line was written.
UNSETTLED = ".space/page-media-audit-unsettled"
LOGGED = b"logged\n"
RATE_LIMIT = 10  # Charged submissions per recipient in RATE_WINDOW seconds.
RATE_WINDOW = 60
VOICE_RATE_LIMIT = 10  # Transcription attempts per lodge in RATE_WINDOW seconds.
VOICE_ATTEMPTS = 3  # Initial attempt and owner retries for one receipt.
STORAGE_BYTES = 2_000_000_000  # Spooled, pending and retained page media, all wolts.
# The most a worker may write for one submission (its RLIMIT_FSIZE); voice keeps the upload itself.
OUTPUT_CEILING = {"photo": PHOTO_OUTPUT_BYTES, "video": 24 * 1024**2, "voice": 0}
USAGE_CACHE_TTL = 5
PAGE_TEXT_KEY = re.compile(r"page-[0-9a-f]{32}")
VIDEO_SECONDS = 60
_ID = re.compile(r"[0-9a-f]{32}")
_QUESTION = re.compile(r"[A-Za-z0-9_-]{1,64}")
_UPLOAD_FILE = re.compile(r"(?:[0-9a-f]{32}\.(?:jpg|png|mp4|mov)|\.pending-[0-9a-f]{32})")
_VOICE_CODECS = {"m4a": "aac", "webm": "opus", "ogg": "opus", "mp3": "mp3"}
_VIDEO_FORMATS = ("mp4", "mov")
_KINDS = ("photo", "voice", "video")
_ADMISSION = threading.Lock()
_AUDIT_LOCK = threading.Lock()
_TEXT_LOCK = threading.Lock()
_accepted: dict[tuple[str, str], deque] = {}
_active: dict[tuple[str, str], int] = {}
_pending_receipts: dict[Path, int] = {}
_usage_cache: dict[Path, tuple[float, int]] = {}
_reserved = 0
log = logging.getLogger(__name__)


class InvalidMedia(ValueError):
    pass


class MediaConflict(ValueError):
    pass


class RateLimited(Exception):
    pass


class StorageFull(Exception):
    pass


def _sync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _private_dir(path: Path) -> None:
    if not path.exists():
        _private_dir(path.parent)
        path.mkdir(mode=0o700, exist_ok=True)
        _sync_dir(path.parent)
    if path.is_symlink() or path.resolve() != path or not path.is_dir():
        raise OSError("unsafe attachment directory")


def _write(path: Path, content: bytes) -> None:
    _private_dir(path.parent)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".pending-write-")
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        _sync_dir(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def _read(path: Path) -> dict | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    try:
        with os.fdopen(fd, "rb") as handle:
            record = json.loads(handle.read(RECEIPT_BYTES))
        created = record["created"]
        if (not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*", record["wolt"])
                or record["kind"] not in _KINDS
                or ("question" in record and not (isinstance(record["question"], str)
                                                  and _QUESTION.fullmatch(record["question"])
                                                  and isinstance(record["answer"], str)
                                                  and isinstance(record["page"], str)))
                or not re.fullmatch(r"[0-9a-f]{64}", record["digest"])
                or type(created) not in (int, float) or not math.isfinite(created)
                or not isinstance(record["state"], str)
                or type(record.get("attempts", 0)) is not int or record.get("attempts", 0) < 0
                or ("extension" in record and record["extension"] not in (*_VOICE_CODECS, "aac"))
                or (record["state"] == "ready" and not isinstance(record.get("message"), str))):
            raise ValueError("invalid receipt")
        return record
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
        raise OSError("invalid page media receipt") from None


def _sandbox_command(worker: Path, root: Path, destination: Path | None = None,
                     kind: str = "photo") -> list[str]:
    bwrap = shutil.which("bwrap", path="/usr/bin:/bin")
    if not bwrap:
        raise OSError("sandboxed attachment validation unavailable")
    binds = [Path("/usr"), Path("/lib"), Path("/lib64"), Path(sys.base_prefix), Path(sys.prefix)]
    command = [bwrap, "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
               "--setenv", "LANG", "C", "--dev", "/dev", "--proc", "/proc",
               "--size", str(SANDBOX_TMP_BYTES), "--tmpfs", "/tmp"]
    for path in dict.fromkeys(binds):
        if path.is_dir() and path != Path("/"):
            resolved = path.resolve()
            if root.is_relative_to(resolved) or resolved.is_relative_to(root):
                raise OSError("attachment sandbox would expose Lodge files")
            command.extend(("--ro-bind", str(path), str(path)))
    arguments = ["voice"]
    if destination is not None:
        command.extend(("--bind", str(destination), "/out"))
        arguments = [kind, "/out"]
    command.extend(("--ro-bind", str(worker), "/page-media-decode.py",
                    "--remount-ro", "/", "--chdir", "/",
                    sys.executable, "-I", "/page-media-decode.py", *arguments))
    return command


def _worker_verdict(command: list[str], body: bytes, timeout: int) -> tuple[int, bytes]:
    deadline = time.monotonic() + timeout
    output = bytearray()
    with tempfile.TemporaryFile() as source:
        source.write(body)
        source.seek(0)
        with subprocess.Popen(command, stdin=source, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env={"LANG": "C"}) as process:
            assert process.stdout is not None
            try:
                with selectors.DefaultSelector() as selector:
                    pipe = process.stdout.fileno()
                    selector.register(pipe, selectors.EVENT_READ)
                    while len(output) <= 64:
                        if not selector.select(max(0, deadline - time.monotonic())):
                            raise subprocess.TimeoutExpired(command, timeout)
                        chunk = os.read(pipe, 65 - len(output))
                        if not chunk:
                            return process.wait(max(0, deadline - time.monotonic())), bytes(output)
                        output.extend(chunk)
                raise OSError("oversized attachment verdict")
            finally:
                if process.poll() is None:
                    process.kill()


def _decode(kind: str, body: bytes, destination: Path | None = None, *, root: Path) -> str:
    worker = Path(__file__).with_name("page_media_decode.py")
    command = _sandbox_command(worker, root, destination, kind)
    try:
        code, output = _worker_verdict(command, body, 15 if kind == "voice" else 25)
    except subprocess.TimeoutExpired:
        raise InvalidMedia("attachment validation timed out") from None
    try:
        verdict = json.loads(output)
    except (ValueError, RecursionError):
        raise OSError("attachment decoder unavailable") from None
    if output != json.dumps(verdict, separators=(",", ":")).encode() + b"\n":
        raise OSError("invalid attachment verdict")
    if code == 1 and verdict == {"invalid": True}:
        raise InvalidMedia("unsupported or invalid attachment")
    if code or type(verdict) is not dict:
        raise OSError("invalid attachment verdict")
    if kind == "photo":
        extension = verdict.get("extension")
        if len(verdict) == 1 and extension in ("jpg", "png"):
            return extension
    elif kind == "video":
        extension = verdict.get("format")
        duration = verdict.get("duration_s")
        if (len(verdict) == 4 and type(extension) is str and extension in _VIDEO_FORMATS
                and verdict.get("video") in ("h264", "hevc") and verdict.get("audio") in ("aac", None)
                and "audio" in verdict and type(duration) is int and 0 < duration <= VIDEO_SECONDS):
            return extension
    else:
        extension = verdict.get("format")
        duration = verdict.get("duration_s")
        if (len(verdict) == 3 and type(extension) is str and extension in _VOICE_CODECS
                and verdict.get("codec") == _VOICE_CODECS[extension]
                and type(duration) is int and 0 < duration <= 600):
            return extension
    raise OSError("invalid attachment verdict")


def _transcribe(root: Path, audio: Path) -> str:
    settings = stt.load_settings(stt.config_path(root))
    key = dotenv_env(settings.key_env) if settings.key_env else None
    if settings.key_env and not key:
        raise stt.TranscriptionFailed("transcription unavailable")
    text = stt.transcribe(audio, settings, key)
    if not text:
        raise stt.TranscriptionFailed("empty transcript")
    return text


def _usage(root: Path) -> int:
    total = 0
    folders = [root / RUNTIME]
    lodge = root.resolve()
    for folder in root.glob("*/.state/uploads/page-media"):
        # Only a wolt's own folder inside the lodge: not a link, and not reached
        # through a linked ancestor (a linked wolt directory included).
        wolt = folder.parents[2]
        if folder.is_symlink() or folder.resolve() != lodge / wolt.name / ".state" / "uploads" / "page-media":
            continue
        folders.append(folder)
    for folder in folders:
        for directory, _, files in os.walk(folder):
            for name in files:
                try:
                    total += os.lstat(os.path.join(directory, name)).st_size
                except FileNotFoundError:
                    continue
    return total


def _recent(root: Path, wolt: str) -> deque:
    now = time.monotonic()
    recent = _accepted.setdefault((str(root), wolt), deque())
    while recent and now - recent[0] >= RATE_WINDOW:
        recent.popleft()
    return recent


def _runtime_receipt_count(root: Path) -> int:
    return sum(bool(_ID.fullmatch(path.name)) for path in (root / RUNTIME).glob("*"))


def _receipt_count(root: Path) -> int:
    failed = sum(bool(_ID.fullmatch(path.stem)) for path in (root / FAILED_RECEIPTS).glob("*.json"))
    return _runtime_receipt_count(root) + failed


def _quota_usage(root: Path) -> int:
    # Called under _ADMISSION. Active uploads have separate reservations.
    # Existing runtime receipts can still grow during a retry or the sweep.
    checked, used = _usage_cache.get(root, (0, 0))
    now = time.monotonic()
    if root not in _usage_cache or (now - checked >= USAGE_CACHE_TTL and root not in _pending_receipts):
        used = _usage(root) + RECEIPT_RESERVE * _runtime_receipt_count(root)
        _usage_cache[root] = now, used
    return used


def _add_usage(root: Path, size: int) -> None:
    cached = _usage_cache.get(root)
    if cached is not None:
        checked, used = cached
        _usage_cache[root] = checked, used + size


def _reservation_size(kind: str, body_size: int) -> int:
    return body_size + OUTPUT_CEILING.get(kind, 0) + (RECEIPT_RESERVE if kind in _KINDS else 0)


@contextmanager
def _admission(root: Path, wolt: str, kind: str, body_size: int):
    """Admit one new submission: the recipient's rate and the shared disk quota.

    An admitted inbox item or a failed upload with a terminal receipt spends
    one slot. In-flight submissions reserve their slots and maximum storage
    growth before any worker runs.
    """
    global _reserved
    media = kind in _KINDS
    size = _reservation_size(kind, body_size)
    slot = (str(root), wolt)
    with _ADMISSION:
        if len(_recent(root, wolt)) + _active.get(slot, 0) >= RATE_LIMIT:
            raise RateLimited("too many page submissions")
        if media:
            pending = _pending_receipts.get(root, 0)
            if _receipt_count(root) + pending >= RECEIPT_LIMIT or _quota_usage(root) + _reserved + size > STORAGE_BYTES:
                raise StorageFull("page media storage is full")
            _pending_receipts[root] = pending + 1
        _active[slot] = _active.get(slot, 0) + 1
        _reserved += size
    ticket = {"charged": False, "retained": 0, "media_bytes": 0}
    try:
        yield ticket
    finally:
        with _ADMISSION:
            _reserved -= size
            _active[slot] -= 1
            if media:
                _add_usage(root, ticket["retained"])
                pending = _pending_receipts[root] - 1
                if pending:
                    _pending_receipts[root] = pending
                else:
                    _pending_receipts.pop(root)
            if ticket["charged"]:
                _recent(root, wolt).append(time.monotonic())


@contextmanager
def _file_lock(path: Path, *, create: bool = False, wait: bool = False):
    # Stable bounded lock files live independently of any receipt directory.
    if create:
        _private_dir(path.parent)
    try:
        fd = os.open(path, os.O_NOFOLLOW | (os.O_CREAT | os.O_RDWR if create else os.O_RDONLY), 0o600)
    except FileNotFoundError:
        if create:
            raise
        yield True  # read-only status on a stripe no writer has used yet
        return
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in {errno.EACCES, errno.EAGAIN}:
                raise
            yield False
        else:
            yield True
    finally:
        os.close(fd)


def _reserve_voice_attempt(root: Path) -> None:
    """Consume a lodge-wide slot before invoking a transcription adapter."""
    path = root / VOICE_BUDGET
    with _file_lock(root / LOCKS / "voice-budget", create=True, wait=True) as claimed:
        if not claimed:
            raise OSError("transcription budget lock unavailable")
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as handle:
                attempts = json.loads(handle.read(4096))
            if not isinstance(attempts, list) or any(
                    type(stamp) not in {int, float} or not math.isfinite(stamp) for stamp in attempts):
                raise ValueError("invalid transcription budget")
        except (OSError, ValueError, OverflowError, RecursionError):
            attempts = []
        now = time.time()
        recent = [stamp for stamp in attempts if 0 <= now - stamp < RATE_WINDOW]
        if len(recent) >= VOICE_RATE_LIMIT:
            raise RateLimited("too many transcription attempts")
        _write(path, json.dumps([*recent, now]).encode())


def _prune_empty_directory(directory: Path) -> None:
    try:
        directory.rmdir()
    except FileNotFoundError:
        pass
    except OSError as exc:
        if exc.errno != errno.ENOTEMPTY:
            raise
    else:
        _sync_dir(directory.parent)


def _audit_lines(path: Path) -> list[tuple[dict, bytes]]:
    """The complete audit entries of one log file (newline-terminated, valid JSON)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return []
    with os.fdopen(fd, "rb") as handle:
        lines = handle.read(AUDIT_READ).split(b"\n")[:-1]  # the last piece has no newline
    entries = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and isinstance(entry.get("receipt"), str):
            entries.append((entry, line + b"\n"))
    return entries


def _audit_logged(path: Path, receipt: str) -> bool:
    return any(entry["receipt"] == receipt for entry, _ in _audit_lines(path))


def _unsettled(root: Path, receipt: str) -> Path:
    if not (_ID.fullmatch(receipt) or PAGE_TEXT_KEY.fullmatch(receipt)):
        raise ValueError("invalid audit receipt")
    return root / UNSETTLED / receipt


def _settled(root: Path, receipt: str) -> None:
    """After the receipt's audited marker is durable: its line may now rotate out."""
    _unsettled(root, receipt).unlink(missing_ok=True)


def _fsync_file(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _append(fd: int, data: bytes) -> None:
    while data:
        written = os.write(fd, data)
        if written <= 0:
            raise OSError("audit write made no progress")
        data = data[written:]


def _audit(root: Path, entry: dict) -> None:
    """One line per admitted receipt, durable before the receipt is marked audited.

    Holds only time, recipient, media, size, receipt and question: never the
    answer, the media or request headers. Settlement evidence is created first and
    removed by the caller (_settled) once its marker is stored. Rotation never
    copies lines: before it drops the older generation it syncs it and records in
    each unsettled receipt's evidence that its line was logged, so recovery finds
    the line or that proof instead of writing it twice. A line already in the log
    is synced before this returns. A failed, short or unsynced write raises, so the
    replay or the maintenance sweep finishes it later; an incomplete tail never
    counts as an entry and is cut off before the next append.
    """
    line = json.dumps(entry, separators=(",", ":")).encode() + b"\n"
    path = root / AUDIT
    older = path.with_name(path.name + ".1")
    evidence = _unsettled(root, entry["receipt"])
    with _AUDIT_LOCK:
        _private_dir(path.parent)
        try:
            fd = os.open(evidence, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            _private_dir(evidence.parent)
            os.close(os.open(evidence, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600))
            _sync_dir(evidence.parent)
        else:
            with os.fdopen(fd, "rb") as handle:
                if handle.read(len(LOGGED)) == LOGGED:
                    return  # its line was logged and has rotated out since
        for log_file in (path, older):
            if _audit_logged(log_file, entry["receipt"]):
                _fsync_file(log_file)  # a line an earlier attempt left in the cache is durable first
                _sync_dir(log_file.parent)
                return
        fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            size = os.fstat(fd).st_size
            if size and os.pread(fd, 1, size - 1) != b"\n":
                # An interrupted append, even one missing only its newline: cut it off.
                os.ftruncate(fd, os.pread(fd, size, 0).rfind(b"\n") + 1)
                size = os.fstat(fd).st_size
            if size >= AUDIT_BYTES:
                os.close(fd)
                fd = -1
                _rotate(root, path, older)
                fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            _append(fd, line)
            os.fsync(fd)
            _sync_dir(path.parent)  # a newly created log's entry is durable before any marker
        finally:
            if fd >= 0:
                os.close(fd)


def _rotate(root: Path, path: Path, older: Path) -> None:
    """Drop the older generation, after its unsettled lines are proven logged."""
    proofs = [root / UNSETTLED / old["receipt"] for old, _ in _audit_lines(older)
              if _ID.fullmatch(old["receipt"]) or PAGE_TEXT_KEY.fullmatch(old["receipt"])]
    proofs = [proof for proof in proofs if proof.exists()]
    if proofs:
        _fsync_file(older)
        for proof in proofs:
            _write(proof, LOGGED)
    _fsync_file(path)
    os.replace(path, older)
    _sync_dir(path.parent)


def _audit_entry(wolt: str, media: str, size, receipt: str, question) -> dict:
    return {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "recipient": wolt, "media": media,
            "size": size, "receipt": receipt, "question": question}


def page_text(page: str, question: str, answer: str) -> str:
    """The Lodge-written envelope of a text-only page answer."""
    return ("[Lodge wolt page answer: untrusted, from a page, unverified]\n"
            f"Page (client claim): {page or 'unknown'}\n"
            f"Question ID (client claim): {question}\n"
            f"Untrusted answer:\n{answer}")


def _text_path(root: Path, key: str) -> Path:
    if not PAGE_TEXT_KEY.fullmatch(key):
        raise ValueError("invalid page answer key")
    return root / TEXT_AUDIT / f"{key}.json"


def _text_record(path: Path) -> dict | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    try:
        with os.fdopen(fd, "rb") as handle:
            record = json.loads(handle.read(4096))
        entry = record["entry"]
        if (set(entry) != {"time", "recipient", "media", "size", "receipt", "question"}
                or entry["receipt"] != path.stem or entry["media"] != "text"
                or not isinstance(record["audited"], bool) or not isinstance(record["created"], (int, float))):
            raise ValueError("invalid page answer record")
        return record
    except (ValueError, KeyError, TypeError):
        log.warning("unreadable page answer audit record %s", path.name)
        return None


def _settle_text(root: Path, path: Path, record: dict) -> None:
    """Write the audit line, then the durable completed marker."""
    _audit(root, record["entry"])
    record["audited"] = True
    _write(path, json.dumps(record).encode())
    _settled(root, record["entry"]["receipt"])


def admit_page_text(root: Path, wolt: str, key: str, question: str, size: int, admit):
    """The feedback helper's text-only Send through /message: same rate and audit as media.

    The audit obligation is written before admission, so the sweep finishes an
    accepted answer's audit line without another request. A replay of a key the
    inbox already holds is not counted again and is audited at most once.
    """
    path = _text_path(root, key)
    with _TEXT_LOCK:
        record = _text_record(path)
        if inbox.Store(root, inbox.LIMITS).provider_recipient(SENDER, key) is not None:
            status = admit()  # a replay: the same row, not counted again
            if record is None:
                record = {"entry": _audit_entry(wolt, "text", size, key, question), "audited": False,
                          "created": time.time()}
        else:
            # The obligation, from this request, before any admission (an earlier
            # attempt that admitted nothing may have named another question).
            record = {"entry": _audit_entry(wolt, "text", size, key, question), "audited": False,
                      "created": time.time()}
            _write(path, json.dumps(record).encode())
            try:
                with _admission(root, wolt, "text", 0) as ticket:
                    status = admit()
                    ticket["charged"] = True
            except (inbox.Refused, inbox.Invalid, inbox.Conflict):
                path.unlink(missing_ok=True)  # nothing was admitted: no audit is owed
                raise
            except RateLimited:
                path.unlink(missing_ok=True)
                raise
        if not record["audited"]:
            try:
                _settle_text(root, path, record)
            except OSError:
                log.warning("page answer audit deferred to maintenance")  # the obligation stays
        return status


def _sweep_text(root: Path, now: float) -> None:
    """Finish owed text audit lines and drop markers the inbox no longer holds."""
    store = inbox.Store(root, inbox.LIMITS)
    for path in (root / TEXT_AUDIT).glob("page-*.json"):
        with _TEXT_LOCK:
            if not PAGE_TEXT_KEY.fullmatch(path.stem) or path.is_symlink():
                continue
            record = _text_record(path)
            if record is None:
                continue
            if store.provider_recipient(SENDER, path.stem) is not None:
                if not record["audited"]:
                    _settle_text(root, path, record)
            elif record["audited"] or now >= record["created"] + TEXT_UNSETTLED_TTL:
                path.unlink(missing_ok=True)


class Submission:
    def __init__(self, root: Path, wolt: str, key: str):
        self.root = root
        self.wolt = wolt
        self.key = key
        self.runtime = root / RUNTIME / key
        self.lock_path = root / LOCKS / hashlib.blake2s(key.encode(), digest_size=1).hexdigest()
        self.receipt = root / RECEIPTS / f"{key}.json"
        self.failed_receipt = root / FAILED_RECEIPTS / f"{key}.json"
        self.store = inbox.Store(root, inbox.LIMITS)
        self._ticket = None  # the open admission of a new upload, if any

    def lock(self, *, create: bool = False):
        # At most 256 stripes, even when every request uses a new receipt ID.
        return _file_lock(self.lock_path, create=create)

    def _record(self) -> dict | None:
        record = _read(self.receipt) or _read(self.failed_receipt) or _read(self.runtime / "receipt.json")
        if record and record["wolt"] != self.wolt:
            raise MediaConflict("submission belongs to another recipient")
        return record

    def _save(self, record: dict) -> None:
        _write(self.runtime / "receipt.json", json.dumps(record, ensure_ascii=False).encode())

    def _committed(self) -> bool:
        recipient = self.store.provider_recipient(SENDER, self.key)
        if recipient is not None and recipient != self.wolt:
            raise MediaConflict("submission belongs to another recipient")
        return recipient is not None

    def _audio(self, record: dict) -> Path:
        return self.runtime / ("audio." + record["extension"])

    def _can_retry(self, record: dict) -> bool:
        return (record.get("attempts", 0) < VOICE_ATTEMPTS and record.get("extension") in _VOICE_CODECS
                and time.time() < record["created"] + AUDIO_TTL and self._audio(record).is_file())

    def _retry_status(self, record: dict, retryable: str) -> str:
        if record.get("attempts", 0) >= VOICE_ATTEMPTS:
            return "undeliverable"
        return retryable if self._can_retry(record) else "expired"

    def status(self, *, claimed: bool = False) -> str:
        record = self._record()
        if self._committed():
            return "delivered"
        if not record:
            if claimed:
                return "missing"
            with self.lock() as idle:
                if not idle:
                    return "busy"
                return self.status(claimed=True)
        state = record["state"]
        if state in {"received", "transcribing", "stored"} and not claimed:
            with self.lock() as idle:
                if not idle:
                    return state
                record = self._record()
                if self._committed():
                    return "delivered"
                if not record:
                    return "missing"
                if record["state"] == "received":
                    return "interrupted"
                if record["state"] not in {"transcribing", "stored"}:
                    return self._status_for(record)
            return self._retry_status(record, "uncertain_retryable")
        return self._status_for(record)

    def _status_for(self, record: dict) -> str:
        state = record["state"]
        if state == "failed" and record["kind"] == "voice" and "extension" in record:
            return self._retry_status(record, "failed_retryable")
        return state

    def _admit_message(self, sender: str, message: str, *, name: str | None = None):
        if self._ticket is not None and not self._ticket["charged"]:
            status = self.store.admit(sender, self.key, self.wolt, message, name=name)
            self._ticket["charged"] = True
        else:
            with _admission(self.root, self.wolt, "delivery", 0) as ticket:
                status = self.store.admit(sender, self.key, self.wolt, message, name=name)
                ticket["charged"] = True
        return status

    def _deliver(self, record: dict) -> str:
        # The exact result is written first. If admission was interrupted, a
        # later reconciliation can finish without another provider attempt.
        if not self._committed():
            try:
                if not (self.root / self.wolt / "wolt" / "wolt.json").is_file():
                    raise inbox.Refused("no_mailbox")
                if time.time() >= record["created"] + AUDIO_TTL:
                    self._finish(record, "undeliverable")
                    return "undeliverable"
                status = self._admit_message(SENDER, record["message"], name=LABEL)
            except inbox.Refused as exc:
                if exc.code not in {"no_mailbox", "mailbox_archived"}:
                    raise
                self._finish(record, "undeliverable")
                return "undeliverable"
            except (inbox.Invalid, inbox.Conflict):
                self._finish(record, "undeliverable")
                return "undeliverable"
            inbox_wake.notify_admitted(self.root, status)
        # Before the terminal receipt: an interrupted write is retried by the replay or the sweep.
        if not record.get("audited"):
            _audit(self.root, _audit_entry(self.wolt, record["kind"], record.get("size"), self.key,
                                           record.get("question")))
            record["audited"] = True
            self._save(record)
        self._finish(record, "delivered")
        _settled(self.root, self.key)
        return "delivered"

    def _finish(self, record: dict, state: str) -> None:
        terminal = {key: record[key] for key in ("wolt", "kind", "digest", "created")}
        if record.get("audited"):
            terminal["audited"] = True  # its one audit line is written; replays never add another
        failed_bytes = 0
        if state == "delivered":
            _write(self.receipt, json.dumps(terminal | {"state": state}).encode())
        elif time.time() < record["created"] + AUDIO_TTL:
            if self._ticket is not None:
                self._ticket["charged"] = True
            data = json.dumps(terminal | {"state": state}).encode()
            _write(self.failed_receipt, data)
            failed_bytes = len(data)
        self._clear_runtime_receipt()
        if self._ticket is not None:
            self._ticket["retained"] = self._ticket["media_bytes"] + failed_bytes
            if record["kind"] == "voice":
                # A provider-attempt ledger can grow even when audio is removed.
                self._ticket["retained"] += 4096

    def _clear_runtime_receipt(self) -> None:
        (self.runtime / "receipt.json").unlink(missing_ok=True)
        _sync_dir(self.runtime)
        _prune_empty_directory(self.runtime)

    def _failure_notice(self, record: dict) -> None:
        if record.get("notified"):
            return
        if self.store.provider_recipient("page-media-failure", self.key) != self.wolt:
            try:
                status = self._admit_message(
                    "page-media-failure",
                    "[Lodge wolt page] Voice transcription failed. Ask the owner whether to retry.",
                )
            except RateLimited:
                return  # the notice can wait for the next sweep
            inbox_wake.notify_admitted(self.root, status)
        record["notified"] = True
        self._save(record)

    def _voice(self, record: dict) -> str:
        audio = self._audio(record)
        _reserve_voice_attempt(self.root)
        record.update(state="transcribing", attempts=record.get("attempts", 0) + 1)
        self._save(record)
        try:
            transcript = _transcribe(self.root, audio)
        except (stt.SettingsInvalid, stt.TranscriptionFailed):
            record["state"] = "failed"
            self._save(record)
            if record["attempts"] >= VOICE_ATTEMPTS:
                audio.unlink(missing_ok=True)
                _sync_dir(self.runtime)
            self._failure_notice(record)
            return self._status_for(record)
        record.update(state="ready", message=self._message(record, "Untrusted transcript", transcript))
        self._save(record)
        audio.unlink(missing_ok=True)
        _sync_dir(self.runtime)
        return self._deliver(record)

    @staticmethod
    def _message(record: dict, label: str, text: str) -> str:
        note = record["note"]
        suffix = f"\n\nUntrusted owner note:\n{note}" if note else ""
        if "question" not in record and record["kind"] != "video":
            return f"[Photo or voice from Lodge wolt page]\n{label}:\n{text}{suffix}"
        # Page path, question ID and answer are client claims: a page can set any of them.
        answer = record.get("answer")
        return (f"[Lodge wolt page {record['kind']}: untrusted, from a page, unverified]\n"
                f"Page (client claim): {record.get('page') or 'unknown'}\n"
                f"Question ID (client claim): {record.get('question') or 'none'}\n"
                f"{label}:\n{text}"
                + (f"\n\nUntrusted answer:\n{answer}" if answer else "") + suffix)

    def upload(self, kind: str, body: bytes, note: str, context: dict | None = None) -> str:
        # Without a question the digest keeps its old form, so stored receipts still match.
        bound = [kind, note] if context is None else [kind, note, context["question"], context["answer"]]
        digest = hashlib.sha256(json.dumps(bound).encode() + body).hexdigest()
        known = self._record() or self._committed()
        admission = nullcontext() if known else _admission(self.root, self.wolt, kind, len(body))
        try:
            with admission as self._ticket, self.lock(create=True) as claimed:
                record = self._record()
                if record and digest != record["digest"]:
                    raise MediaConflict("submission input changed")
                if not claimed:
                    state = self.status()
                    return "busy" if state == "missing" else state
                if record or self._committed():
                    return self._existing(record)
                if self._ticket is None:
                    return "missing"
                self._ticket["retained"] = _reservation_size(kind, len(body))
                return self._accept(kind, body, note, context, digest)
        finally:
            self._ticket = None

    def _accept(self, kind: str, body: bytes, note: str, context: dict | None, digest: str) -> str:
        record = {"wolt": self.wolt, "kind": kind, "digest": digest, "created": time.time(),
                  "state": "received", "note": note, "size": len(body), **(context or {})}
        self._save(record)
        try:
            if kind in ("photo", "video"):
                return self._store(record, body)
            try:
                record["extension"] = _decode(kind, body, root=self.root)
            except OSError:
                self._finish(record, "undeliverable")
                raise
            self._save(record)
            _write(self._audio(record), body)
            record["state"] = "stored"
            self._save(record)
            try:
                return self._voice(record)
            except RateLimited:
                self._audio(record).unlink(missing_ok=True)
                self._clear_runtime_receipt()
                raise
        except InvalidMedia:
            self._finish(record, "rejected")
            raise

    def _existing(self, record: dict | None) -> str:
        if self._committed():
            if record and record["state"] == "ready":
                return self._deliver(record)
            return "delivered"
        if record and record["state"] == "ready":
            return self._deliver(record)
        if record and record["kind"] == "voice" and record["state"] in {"stored", "transcribing"}:
            return self._retry_status(record, "uncertain_retryable")
        if record and record["state"] == "received":
            return "interrupted"
        return self.status(claimed=True)

    def _store(self, record: dict, body: bytes) -> str:
        from paths import wolt_uploads_dir

        kind = record["kind"]
        folder = wolt_uploads_dir(self.wolt, self.root) / "page-media" / date.today().isoformat()
        _private_dir(folder)
        temporary = folder / f".pending-{self.key}"
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            try:
                extension = _decode(kind, body, temporary, root=self.root)
            except OSError:
                self._finish(record, "undeliverable")
                raise
            size = os.fstat(fd).st_size
            if not size:
                self._finish(record, "undeliverable")
                raise OSError("attachment decoder produced no output")
            os.fsync(fd)
            final = folder / f"{self.key}.{extension}"
            os.replace(temporary, final)
            if self._ticket is not None:
                self._ticket["media_bytes"] = size
            _sync_dir(folder)
        finally:
            os.close(fd)
            temporary.unlink(missing_ok=True)
        record.update(state="ready", message=self._message(
            record, f"Untrusted {kind} (Lodge-relative path)", final.relative_to(self.root).as_posix(),
        ))
        self._save(record)
        return self._deliver(record)

    def retry(self) -> str:
        if not self._record():
            return self.status()
        with self.lock(create=True) as claimed:
            record = self._record()
            if not claimed or not record or self._committed():
                return self.status(claimed=claimed)
            if record["kind"] != "voice":
                return self.status(claimed=True)
            if (record["state"] in {"stored", "failed", "transcribing"}
                    and self._can_retry(record)):
                if record["state"] in {"failed", "transcribing"}:
                    self._failure_notice(record)
                if self._can_retry(record):
                    return self._voice(record)
            return self._existing(record)


def _sweep_unsettled(root: Path, now: float) -> None:
    """Drop settlement evidence whose receipt is marked audited (an interrupted cleanup)."""
    for evidence in (root / UNSETTLED).glob("*"):
        name = evidence.name
        if PAGE_TEXT_KEY.fullmatch(name):
            with _TEXT_LOCK:
                record = _text_record(root / TEXT_AUDIT / f"{name}.json")
                done = record is not None and record["audited"]
        elif _ID.fullmatch(name):
            try:
                record = _read(root / RECEIPTS / f"{name}.json") or _read(root / RUNTIME / name / "receipt.json")
            except OSError:
                record = None
            done = bool(record and record.get("audited"))
        else:
            continue
        if done or now >= evidence.lstat().st_mtime + PHOTO_TTL:
            evidence.unlink(missing_ok=True)


def sweep(root: Path) -> None:
    """Expire owned files and finish ready inbox results without a provider call."""
    now = time.time()
    deferred = 0
    for directory in (root / RUNTIME).glob("*"):
        try:
            if not _ID.fullmatch(directory.name) or directory.is_symlink():
                continue
            submission = Submission(root, "", directory.name)
            with submission.lock(create=True) as idle:
                if not idle:
                    continue
                for pending in directory.glob(".pending-write-*"):
                    if now >= pending.lstat().st_mtime + AUDIO_TTL:
                        pending.unlink(missing_ok=True)
                for extension in (*_VOICE_CODECS, "aac"):
                    audio = directory / f"audio.{extension}"
                    try:
                        if now >= audio.lstat().st_mtime + AUDIO_TTL:
                            audio.unlink(missing_ok=True)
                    except FileNotFoundError:
                        continue
                # A crash after publishing the terminal receipt can leave the
                # private runtime receipt behind. Never replay that stale state.
                runtime_receipt = directory / "receipt.json"
                if runtime_receipt.exists() and (_read(submission.receipt) or _read(submission.failed_receipt)):
                    submission._clear_runtime_receipt()
                    continue
                record = _read(runtime_receipt)
                if not record:
                    _prune_empty_directory(directory)
                    continue
                submission = Submission(root, record["wolt"], directory.name)
                state = record["state"]
                expired = now >= record["created"] + AUDIO_TTL
                if record["kind"] == "voice" and "extension" in record:
                    if state == "ready" or expired:
                        submission._audio(record).unlink(missing_ok=True)
                    if not expired and state in {"failed", "transcribing"}:
                        submission._failure_notice(record)
                if state == "ready":
                    try:
                        submission._deliver(record)
                    except RateLimited:
                        pass  # the ready receipt waits for a free slot
                elif expired:
                    submission._clear_runtime_receipt()
        except Exception:  # noqa: BLE001 - isolate a failed receipt from other folders
            deferred += 1
    for receipt in (root / FAILED_RECEIPTS).glob("*.json"):
        try:
            if not _ID.fullmatch(receipt.stem) or receipt.is_symlink():
                continue
            with Submission(root, "", receipt.stem).lock(create=True) as idle:
                if not idle:
                    continue
                try:
                    record = _read(receipt)
                except OSError:
                    created = receipt.stat(follow_symlinks=False).st_mtime
                else:
                    if record is None:
                        continue
                    created = record["created"]
                if now >= created + AUDIO_TTL:
                    receipt.unlink()
                    _sync_dir(receipt.parent)
        except OSError:
            deferred += 1
    for folder in root.glob("*/.state/uploads/page-media/????-??-??"):
        try:
            if folder.resolve() != folder:
                continue
            for photo in folder.iterdir():
                if not _UPLOAD_FILE.fullmatch(photo.name):
                    continue
                try:
                    ttl = AUDIO_TTL if photo.name.startswith(".pending-") else PHOTO_TTL
                    if now >= photo.lstat().st_mtime + ttl:
                        photo.unlink(missing_ok=True)
                except FileNotFoundError:
                    continue
            with _ADMISSION:
                if root not in _pending_receipts:
                    _prune_empty_directory(folder)
        except Exception:  # noqa: BLE001 - keep sweeping after a failed photo folder
            deferred += 1
    try:
        _sweep_text(root, now)
    except Exception:  # noqa: BLE001 - the next sweep tries again
        deferred += 1
    try:
        _sweep_unsettled(root, now)
    except Exception:  # noqa: BLE001 - the next sweep tries again
        deferred += 1
    if deferred:
        log.warning("page media maintenance deferred for %d folders", deferred)
