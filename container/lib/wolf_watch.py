"""Watch a cron session's first turn for a provider error, retry once, then tell the owner.

A cron session whose first model call meets a 429 (quota, rate limit) or a 5xx
(server error, overloaded) used to sit idle until it was rested an hour later,
and nobody heard of it. The wolf registers every session it spawns here; its
loop ticks the tracker, which looks at the session until its first turn either
succeeds (stop watching), fails with such an error (stop it, retry once, and if
the retry fails too, notify), or the window runs out (stop watching).

Every read is best-effort and never raises: a watch that cannot see anything
falls back to what the wolf did before, which is nothing.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from native_adapters import STILL

BOOT_WAIT_SECONDS = 120.0        # how long a pasted boot prompt may stay pending
FIRST_TURN_WINDOW_SECONDS = 90.0  # how long after delivery a first-turn error is looked for
RETRY_DELAY_SECONDS = 30.0
POLL_INTERVAL_SECONDS = 5.0
REASON_MAX_CHARS = 160
_READ_MAX = 4 << 20               # bytes read from one engine file, at most

_CODES = r"(?:429|500|502|503|504|529)"
_ANSI = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-9;?]*[ -/]*[@-~]")
_ERRORS = [re.compile(p, re.IGNORECASE) for p in (
    rf"\bHTTP(?:/\d(?:\.\d)?)?[/ ]*{_CODES}\b",
    rf"\b(?:API\s+Error|Error|status(?:\s+code)?|code)\s*[:=( ]\s*{_CODES}\b",
    r"\b429\s+(?:Too\s+Many\s+Requests|RESOURCE_EXHAUSTED|rate[ _-]?limit|quota)\b",
    (r"\b(?:500|502|503|504|529)\s+(?:Internal\s+Server\s+Error|Bad\s+Gateway|Service\s+Unavailable"
     r"|Gateway\s+Timeout|Overloaded)\b"),
    (r"Individual quota reached|RESOURCE_EXHAUSTED|Resource has been exhausted"
     r"|\b(?:rate_limit_error|overloaded_error|server_error|upstream_error)\b"
     r"|You've hit your (?:[\w-]+ )?limit|Rate limit reached|Too Many Requests"
     r"|Internal Server Error|Service Unavailable|Bad Gateway|Gateway Timeout"),
)]
_GLOG = re.compile(r"^[EWIF]\d{4}\s+[\d:.]+\s+\d+\s+\S+:\d+\]\s*")
_NOISE = re.compile(r"^(?:agent executor error:\s*)?(?:generating and executing:\s*)?", re.IGNORECASE)
_REPEAT = re.compile(r":\s*[A-Z_]+ \(code \d{3}\):\s*")
_FRAME = " \t│|>❯›•*─╭╰╮╯"
_SAFE_ID = re.compile(r"^[0-9A-Za-z][0-9A-Za-z-]{7,}$")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_CLAUDE_ERRORS = {"rate_limit", "server_error", "overloaded"}
_DEAD = ("failed", "reaped", "stopped", "archived")


def _flat(text: str) -> str:
    return " ".join(text.split())


def clean_reason(line: str) -> str:
    """One provider error line as a short reason: no log prefix, no repeat, one line, capped."""
    text = _NOISE.sub("", _GLOG.sub("", line.strip()))
    repeat = _REPEAT.search(text)
    if repeat and _flat(text[repeat.end():])[:40] in _flat(text[:repeat.start()]):
        text = text[:repeat.start()]
    text = _flat(re.sub(r"[\x00-\x1f\x7f]", " ", text))
    return text if len(text) <= REASON_MAX_CHARS else text[:REASON_MAX_CHARS - 1].rstrip() + "…"


def detect_provider_error(text: str, *, ignore_lines: frozenset[str] = frozenset(),
                          ignore_prompt: str = "") -> str | None:
    """The first 429/5xx provider error line in `text`, cleaned, or None.

    Lines of the cron's own prompt (echoed in the pane) are skipped, so a cron
    that talks about HTTP 429 never trips itself.
    """
    rows = _ANSI.sub("", text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    width = max((len(r.rstrip()) for r in rows), default=0)
    for i, raw in enumerate(rows):
        line = raw.strip().strip(_FRAME)
        if not line or line in ignore_lines:
            continue
        flat = _flat(line)
        if ignore_prompt and len(flat) >= 8 and flat in ignore_prompt:
            continue
        if any(p.search(line) for p in _ERRORS):
            return clean_reason(_unwrap(rows, i, width))
    return None


def _unwrap(rows: list[str], i: int, width: int) -> str:
    """Row i with the rows a terminal wrapped it from and into (full-width neighbours)."""
    start = end = i
    while start > 0 and width >= 40 and len(rows[start - 1].rstrip()) == width:
        start -= 1
    while end + 1 < len(rows) and width >= 40 and len(rows[end].rstrip()) == width:
        end += 1
    return "".join(rows[start:end + 1]) if end > start else rows[i]


@dataclass
class WatchedRun:
    cron: str
    owner: str
    entry: dict
    session: str
    dispatched_at: float
    attempt: int = 1
    delivered_at: float | None = None
    retry_at: float | None = None
    last_error: str = ""
    prompt_lines: frozenset[str] = field(default_factory=frozenset)
    prompt_flat: str = ""


# ── Engine files (all best-effort) ──────────────────────────────────

def _read(path: Path) -> str:
    try:
        with open(path, "rb") as fh:
            return fh.read(_READ_MAX).decode("utf-8", "replace")
    except OSError:
        return ""


def _records(path: Path):
    for line in _read(path).splitlines():
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            yield obj


def _glob(root: Path, pattern: str) -> list[Path]:
    try:
        return sorted(root.glob(pattern))
    except OSError:
        return []


def _claude_text(obj: dict) -> str:
    content = (obj.get("message") or {}).get("content")
    if isinstance(content, str):
        return content
    return " ".join(c.get("text", "") for c in content or [] if isinstance(c, dict))


def _claude(roots, sid) -> tuple[bool, str | None]:
    """(answered, error) from Claude's transcript of this session."""
    for root in roots:
        for sub in (".claude/projects", ".claude-state/projects"):
            for path in _glob(root / sub, f"*/{sid}.jsonl"):
                error = None
                for obj in _records(path):
                    if obj.get("type") != "assistant":
                        continue
                    if not obj.get("isApiErrorMessage"):
                        return True, None
                    text = _claude_text(obj)
                    found = detect_provider_error(text)
                    if found or obj.get("error") in _CLAUDE_ERRORS:
                        error = error or found or clean_reason(text) or str(obj.get("error"))
                if error:
                    return False, error
    return False, None


def _codex(roots, sid) -> tuple[bool, str | None]:
    """(answered, error) from Codex's rollout of this session."""
    error = None
    for root in roots:
        for path in _glob(root / ".codex" / "sessions", f"**/*{sid}.jsonl"):
            for obj in _records(path):
                payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
                kind = payload.get("type")
                if kind in ("agent_message", "function_call", "custom_tool_call") or (
                        obj.get("type") == "response_item" and payload.get("role") == "assistant"):
                    return True, None
                if kind in ("error", "stream_error"):
                    error = error or detect_provider_error(str(payload.get("message", "")))
    return False, error


def _agy_answered(roots, conv) -> bool:
    tail = Path(".gemini/antigravity-cli/brain") / conv / ".system_generated/logs/transcript.jsonl"
    return any(o.get("type") == "PLANNER_RESPONSE" for r in roots for o in _records(r / tail))


def _agy_log_error(roots, conv, since: float) -> str | None:
    """An error line logged after this conversation's id, in a log that names it."""
    logs = []
    for root in roots:
        for path in _glob(root / ".gemini/antigravity-cli/log", "cli-*.log"):
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            if mtime >= since - 60:
                logs.append((mtime, path))
    for _, path in sorted(logs, reverse=True)[:10]:
        text = _read(path)
        at = text.find(conv)
        if at < 0:
            continue
        for line in text[at:].splitlines():
            if any(k in line for k in ("agent executor error:", "transport error", "errorreport.go")):
                found = detect_provider_error(line)
                if found:
                    return found
    return None


def inspect_run(run: WatchedRun, wolts_dir: Path, *, registry=None, runtime=None,
                now: float | None = None, host_home: Path | None = None) -> tuple[str, str]:
    """("ok"|"error"|"waiting"|"expired", reason) for this run's first turn. Never raises."""
    now = time.time() if now is None else now
    try:
        if registry is None:
            from sessions import SessionRegistry
            registry = SessionRegistry(wolts_dir)
        record = registry.get(run.session, wolt=run.owner, check_alive=False)
    except Exception:  # noqa: BLE001 - an unreadable registry is "not seen yet"
        record = None
    if record is None:
        return ("expired", "") if now - run.dispatched_at >= FIRST_TURN_WINDOW_SECONDS else ("waiting", "")

    status = record.get("status")
    if status == "completed" or record.get("described_at"):
        return "ok", ""
    harness = record.get("harness") or ""
    sid = str(record.get("harness_session_id") or "").strip().lower()
    sid = sid if _SAFE_ID.match(sid) else ""
    roots = [Path(wolts_dir) / run.owner]
    home = Path(host_home or Path.home())
    if home not in roots:
        roots.append(home)
    native = record.get("native")
    native = native if isinstance(native, dict) else {}
    native_dir = Path(native["addr"]) if native.get("addr") else None

    error = None
    if harness == "claude":
        if native_dir and (native_dir / STILL).exists():  # PostToolUse ran: the turn is working
            return "ok", ""
        answered, error = _claude(roots, sid) if sid else (False, None)
        if answered:
            return "ok", ""
    elif harness == "antigravity" and _UUID.match(sid):
        if _agy_answered(roots, sid):
            return "ok", ""
    elif harness == "codex" and sid:
        answered, error = _codex(roots, sid)
        if answered:
            return "ok", ""

    if (record.get("pending_boot_prompt") or "").strip() and status not in _DEAD:
        return ("expired", "") if now - run.dispatched_at >= BOOT_WAIT_SECONDS else ("waiting", "")
    if run.delivered_at is None:
        run.delivered_at = now

    if not error and harness == "antigravity" and _UUID.match(sid):
        error = _agy_log_error(roots, sid, run.dispatched_at)
    if not error and harness == "codex" and native_dir:
        log = _read(native_dir / "backend.log")
        error = detect_provider_error(log[-16384:])
    if not error:
        try:
            from session_runtime import RuntimeHandle, get_runtime
            pane = (runtime or get_runtime()).capture(RuntimeHandle.from_record(record), start="-100")
            error = detect_provider_error(pane, ignore_lines=run.prompt_lines,
                                          ignore_prompt=run.prompt_flat)
        except Exception:  # noqa: BLE001, S110 - tmux may already be gone: nothing to read
            pass
    if error:
        return "error", error

    if status in _DEAD or now - run.delivered_at >= FIRST_TURN_WINDOW_SECONDS:
        return "expired", ""
    return "waiting", ""


class WatchTracker:
    """The runs being watched, and what to do when one's first turn fails."""

    def __init__(self, retry_delay: float = RETRY_DELAY_SECONDS):
        self.retry_delay = retry_delay
        self.runs: list[WatchedRun] = []

    def add(self, entry: dict, session: str, *, now: float | None = None) -> WatchedRun:
        prompt = entry.get("prompt") or ""
        run = WatchedRun(
            cron=entry.get("name", "unnamed"), owner=entry.get("_owner", ""), entry=entry,
            session=session, dispatched_at=time.time() if now is None else now,
            prompt_lines=frozenset(s.strip() for s in prompt.splitlines() if s.strip()),
            prompt_flat=_flat(prompt))
        self.runs.append(run)
        return run

    def has_active(self) -> bool:
        return bool(self.runs)

    def tick(self, now: float, *, wolts_dir: Path, inspect_fn, stop_fn, dispatch_fn,
             notify_fn, log_fn) -> list[str]:
        events = []
        for run in list(self.runs):
            if run.retry_at is not None:
                if now < run.retry_at:
                    continue
                session, link = dispatch_fn(run.entry)
                if session:
                    log_fn(run.cron, "retrying", owner=run.owner, session=session, attempt=2,
                           previous_session=run.session, reason=run.last_error, link=link)
                    run.session, run.attempt, run.dispatched_at = session, 2, now
                    run.delivered_at = run.retry_at = None
                    events.append("retrying")
                else:
                    log_fn(run.cron, "failed", owner=run.owner, session=run.session, attempt=2,
                           reason=run.last_error)
                    notify_fn(run.owner, run.cron, run.last_error, run.entry)
                    self.runs.remove(run)
                    events.append("failed")
                continue
            state, reason = inspect_fn(run, wolts_dir, now=now)
            if state == "waiting":
                continue
            if state != "error":
                if state == "ok" and run.attempt >= 2:
                    log_fn(run.cron, "retry_ok", owner=run.owner, session=run.session,
                           attempt=run.attempt)
                self.runs.remove(run)
                events.append(state)
                continue
            try:
                stop_fn(run.session)
            except Exception as e:  # noqa: BLE001 - a failed stop must not block retry or notify
                log_fn(run.cron, "stop_error", owner=run.owner, session=run.session, error=str(e))
            log_fn(run.cron, "first_turn_error", owner=run.owner, session=run.session,
                   attempt=run.attempt, reason=reason)
            if run.attempt == 1:
                run.retry_at, run.last_error = now + self.retry_delay, reason
                events.append("error")
            else:
                log_fn(run.cron, "failed", owner=run.owner, session=run.session,
                       attempt=run.attempt, reason=reason)
                notify_fn(run.owner, run.cron, reason, run.entry)
                self.runs.remove(run)
                events.append("failed")
        return events
