"""Lodge on/off switches: each one's state, where it came from, and a short note.

Stdlib only and flat, like the rest of container/lib: the server and both CLIs
import it, and it imports nothing of theirs. Every flag has a pure parser over
explicit inputs (the parsed woltspace.json, or an environment mapping) that
mirrors the code reading the flag at runtime, including its precedence and
default. The registry reports; it never decides. Each runtime reader keeps its
own code, and test_flag_registry pins the reader and its parser together, so
an unfamiliar value is reported as "ambiguous" or "invalid" rather than
quietly given a new meaning.

Output never carries a flag's raw value, a path, a limit or any other
environment value: only a state, an allowlisted source and a fixed note.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

COVERAGE = ("Covers lodge-wide woltspace.json settings and the flags the server reads from its "
            "environment. Not covered yet: per-wolt, per-app and per-schedule settings, chat "
            "channels, launcher forwarding and image build state.")
SOURCES = ("woltspace.json", "default", "server environment", "shell environment", "server unavailable")
STATES = ("on", "off", "error", "unknown")
LIVE, SHELL = "from the running lodge", "configured in this shell"
UNREADABLE = object()  # woltspace.json exists but could not be read or parsed

HEALTH = "setting, not tunnel health"
AT_START_UNKNOWN = "the server reads this at start; unknown without it"
# Every note a row may carry: the report builder and the CLI both hold rows to it.
NOTES = frozenset({
    "", "woltspace.json unreadable: treated as off",
    "invalid: woltspace.json is not an object; treated as off",
    *(f"invalid: {name} is not an object; treated as off"
      for name in ("inbox", "teams", "conversation_log", "sessions")),
    "ambiguous: not true or false; treated as off",
    "invalid: not true or false; launches refuse until fixed",
    "on through the older keep_days setting",
    "ambiguous: not an on/off word; treated as on",
    "invalid: not a usable owner address; every owner check refuses",
    HEALTH, f"server default; {HEALTH}", AT_START_UNKNOWN,
    *(f"ambiguous: {reading}; the server reads {state}, other readers may differ"
      for reading in ("empty", "not exactly true or false") for state in ("on", "off")),
})
ROW_FIELDS = frozenset({"scope", "flag", "title", "state", "source", "note", "read", "informational"})

# (state, source, note); source "env" is replaced by the environment's label
Reading = tuple[str, str, str]


@dataclass(frozen=True)
class Flag:
    key: str            # woltspace.json dotted path, or the environment variable
    title: str
    kind: str           # "config" (woltspace.json) or "env"
    read: str           # "each use" or "at start": when the runtime samples it
    precedence: str     # the runtime's own order, recorded as is
    parse: Callable[..., Reading]
    scope: str = "lodge"
    security: bool = False  # informational only: never toggled from a page
    aliases: tuple = ()     # older keys the runtime still honours


def load_config(wolts_dir) -> object:
    """woltspace.json parsed, None when absent, UNREADABLE when it cannot be read."""
    path = Path(wolts_dir) / "woltspace.json"
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError):  # RecursionError: nested past the decoder's depth
        return UNREADABLE


def _section(config, name: str):
    """The section the readers' config.get(name, {}) would see, or a Reading to return."""
    if config is None:
        return {}
    if config is UNREADABLE:
        return ("off", "default", "woltspace.json unreadable: treated as off")
    if not isinstance(config, dict):
        return ("off", "woltspace.json", "invalid: woltspace.json is not an object; treated as off")
    part = config.get(name, {})
    if not isinstance(part, dict):
        return ("off", "woltspace.json", f"invalid: {name} is not an object; treated as off")
    return part


def _exactly_true(name: str, leaf: str) -> Callable[[object], Reading]:
    """On only for JSON true (`is True`); off when missing, unreadable or anything else."""
    def parse(config) -> Reading:
        part = _section(config, name)
        if isinstance(part, tuple):
            return part
        if leaf not in part:
            return ("off", "default", "")
        if part[leaf] is True or part[leaf] is False:
            return ("on" if part[leaf] else "off", "woltspace.json", "")
        return ("off", "woltspace.json", "ambiguous: not true or false; treated as off")
    return parse


def _native_hints(config) -> Reading:
    """inbox.native_hints: a boolean, missing is off; any other value refuses launches."""
    part = _section(config, "inbox")
    if isinstance(part, tuple):
        return part
    if "native_hints" not in part:
        return ("off", "default", "")
    if isinstance(part["native_hints"], bool):
        return ("on" if part["native_hints"] else "off", "woltspace.json", "")
    return ("error", "woltspace.json", "invalid: not true or false; launches refuse until fixed")


def _session_archive(config) -> Reading:
    """sessions.archive `is True`; without it, an older sessions.keep_days still means on."""
    if config is UNREADABLE:
        return ("off", "default", "woltspace.json unreadable: treated as off")
    sessions = config.get("sessions") if isinstance(config, dict) else None
    if not isinstance(sessions, dict):
        note = "" if sessions is None else "invalid: sessions is not an object; treated as off"
        return ("off", "default" if not note else "woltspace.json", note)
    if "archive" in sessions:
        if sessions["archive"] is True or sessions["archive"] is False:
            return ("on" if sessions["archive"] else "off", "woltspace.json", "")
        return ("off", "woltspace.json", "ambiguous: not true or false; treated as off")
    if "keep_days" in sessions:
        return ("on", "woltspace.json", "on through the older keep_days setting")
    return ("off", "default", "")


def _sharing(environ) -> Reading:
    """WOLTSPACE_SHARING_ENABLED: on unless 0/false/no/off (any case); default 1."""
    if "WOLTSPACE_SHARING_ENABLED" not in environ:
        return ("on", "default", "")
    word = environ["WOLTSPACE_SHARING_ENABLED"].lower()
    if word in ("0", "false", "no", "off"):
        return ("off", "env", "")
    note = "" if word in ("1", "true", "yes", "on") else "ambiguous: not an on/off word; treated as on"
    return ("on", "env", note)


_OWNER_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}")


def _owner_gate(environ) -> Reading:
    """WOLTSPACE_TEAMS_OWNER_HOST: any non-blank value gates Teams to a verified owner."""
    if "WOLTSPACE_TEAMS_OWNER_HOST" not in environ:
        return ("off", "default", "")
    host = environ["WOLTSPACE_TEAMS_OWNER_HOST"].strip().lower()
    if not host:
        return ("off", "env", "")
    if _OWNER_HOST.fullmatch(host) and not host.endswith(".localhost"):
        return ("on", "env", "")
    return ("on", "env", "invalid: not a usable owner address; every owner check refuses")


def _public_tunnel(environ) -> Reading:
    """WOLTSPACE_PUBLIC_TUNNEL as server/tunnel.py decides at boot: "true" in any case.

    Other readers (container report, status) disagree on case and on an empty
    value, so anything but exactly "true" or "false" is reported as ambiguous.
    """
    if "WOLTSPACE_PUBLIC_TUNNEL" not in environ:
        return ("on", "default", f"server default; {HEALTH}")
    raw = environ["WOLTSPACE_PUBLIC_TUNNEL"]
    state = "on" if raw.lower() == "true" else "off"
    if raw in ("true", "false"):
        return (state, "env", HEALTH)
    reading = "empty" if raw == "" else "not exactly true or false"
    return (state, "env", f"ambiguous: {reading}; the server reads {state}, other readers may differ")


FLAGS = (
    Flag("inbox.enabled", "Lodge inbox", "config", "each use", "woltspace.json, else off",
         _exactly_true("inbox", "enabled")),
    Flag("inbox.native_hints", "Inbox native hints", "config", "each use",
         "woltspace.json, else off", _native_hints),
    Flag("teams.discovery", "Teams discovery", "config", "each use", "woltspace.json, else off",
         _exactly_true("teams", "discovery")),
    Flag("conversation_log.enabled", "Conversation log", "config", "each use",
         "woltspace.json, else off", _exactly_true("conversation_log", "enabled")),
    Flag("sessions.archive", "Session archive", "config", "each use",
         "sessions.archive, else legacy sessions.keep_days, else off", _session_archive,
         aliases=("sessions.keep_days",)),
    Flag("WOLTSPACE_SHARING_ENABLED", "Public app sharing", "env", "at start",
         "server environment, else on", _sharing, security=True),
    Flag("WOLTSPACE_TEAMS_OWNER_HOST", "Teams owner-only gate", "env", "each use",
         "server environment, else off", _owner_gate, security=True),
    Flag("WOLTSPACE_PUBLIC_TUNNEL", "Public tunnel", "env", "at start",
         "server environment (the launcher may set it), else on", _public_tunnel, security=True),
)


def sampled(at_start, now) -> dict:
    """The environment flags as their owners read them: "at start" flags from the
    snapshot taken when the server started, "each use" flags from now. Nothing
    but flag keys is kept."""
    out = {}
    for flag in FLAGS:
        if flag.kind == "env":
            source = at_start if flag.read == "at start" else now
            if flag.key in source:
                out[flag.key] = source[flag.key]
    return out


def build_report(config, environ, *, environment: str, observed: str, scopes=("lodge",)) -> dict:
    """The rows a viewer with these scopes may see; filtered before anything is serialized.

    Away from the server (observed=SHELL), a flag the server reads once at start
    is unknown: this shell's value is not the one the server booted with.
    """
    rows = []
    for flag in FLAGS:
        if flag.scope not in scopes:
            continue
        if observed == SHELL and flag.kind == "env" and flag.read == "at start":
            state, source, note = ("unknown", "server unavailable", AT_START_UNKNOWN)
        else:
            state, source, note = flag.parse(config if flag.kind == "config" else environ)
        source = environment if source == "env" else source
        assert state in STATES and source in SOURCES and note in NOTES
        rows.append({"scope": flag.scope, "flag": flag.key, "title": flag.title, "state": state,
                     "source": source, "note": note, "read": flag.read,
                     "informational": flag.security})
    return {"observed": observed, "coverage": COVERAGE, "rows": rows}


def is_valid(report) -> bool:
    """Whether a server's report keeps to the registry's schema: the report and row
    fields, known flags (each at most once) with their fixed title, scope, read time
    and informational mark, and states, sources and notes from the fixed lists.
    It bounds what can be printed; a subset of rows, or a state and note no parser
    would pair, still passes."""
    try:
        if set(report) != {"observed", "coverage", "rows"} or report["observed"] != LIVE:
            return False
        if report["coverage"] != COVERAGE or not isinstance(report["rows"], list):
            return False
        known, seen = {flag.key: flag for flag in FLAGS}, set()
        for row in report["rows"]:
            flag = known.get(row["flag"])
            if set(row) != ROW_FIELDS or flag is None or flag.key in seen:
                return False
            seen.add(flag.key)
            fixed = (row["scope"], row["title"], row["read"], row["informational"])
            if fixed != (flag.scope, flag.title, flag.read, flag.security):
                return False
            if type(row["informational"]) is not bool or row["state"] not in STATES:
                return False
            if row["source"] not in SOURCES or row["note"] not in NOTES:
                return False
        return True
    except (TypeError, KeyError, AttributeError):
        return False


MAX_REPLY = 1 << 20  # a real report is a few kilobytes


def parse_live(body: bytes) -> dict | None:
    """A server's reply as a report, or None for anything this registry could not
    have produced. Untrusted input: every failure, decoding included, is None."""
    try:
        report = json.loads(body.decode()) if len(body) <= MAX_REPLY else None
        return report if isinstance(report, dict) and is_valid(report) else None
    except Exception:  # noqa: BLE001 - RecursionError, UnicodeDecodeError, anything: one refusal
        return None


def render(report: dict) -> str:
    """The plain-text table both CLIs print."""
    lines = [f"lodge flags ({report['observed']})", report["coverage"], ""]
    for row in report["rows"]:
        note = " ".join(filter(None, (row["note"], "(informational)" if row["informational"] else "")))
        lines.append(f"{row['flag']:<28} {row['state']:<7} {row['source']:<18} {note}".rstrip())
    return "\n".join(lines)
