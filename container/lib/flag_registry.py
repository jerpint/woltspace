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
SOURCES = ("woltspace.json", "default", "server environment", "shell environment", "server unavailable",
           "report error", "not recognised")
STATES = ("on", "off", "error", "unknown")
LIVE, SHELL = "from the running lodge", "configured in this shell"
UNREADABLE = object()  # woltspace.json exists but could not be read or parsed

HEALTH = "setting, not tunnel health"
TUNNEL_INVALID = "invalid: not true, false or empty; the tunnel stays off"
AT_START_UNKNOWN = "the server reads this at start; unknown without it"
REPORT_ERROR = "could not be read here; the rest of the report stands"
UNRECOGNISED = "sent by a lodge on another version; not shown"
OTHER_COVERAGE = "This lodge runs another version; its coverage note is not shown."
# Every note a row may carry: the report builder and the CLI both hold rows to it.
NOTES = frozenset({
    "", "woltspace.json unreadable: treated as off",
    "invalid: woltspace.json is not an object; treated as off",
    *(f"invalid: {name} is not an object; treated as off"
      for name in ("inbox", "teams", "conversation_log", "sessions", "page_chat")),
    "ambiguous: not true or false; treated as off",
    "invalid: not true or false; launches refuse until fixed",
    "on through the older keep_days setting",
    "ambiguous: not an on/off word; treated as on",
    "invalid: not a usable owner address; every owner check refuses",
    HEALTH, f"server default; {HEALTH}", AT_START_UNKNOWN, REPORT_ERROR, UNRECOGNISED,
    TUNNEL_INVALID,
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
    """WOLTSPACE_PUBLIC_TUNNEL as the server sees it: on only for "true" in any case.

    The launcher resolves the value with tunnel_flag's one rule and hands the
    server an explicit "true" or "false"; every reader agrees. A value outside
    true, false or empty is off and reported invalid, never echoed.
    """
    if "WOLTSPACE_PUBLIC_TUNNEL" not in environ:
        return ("on", "default", f"server default; {HEALTH}")
    word = environ["WOLTSPACE_PUBLIC_TUNNEL"].lower()
    if word not in ("true", "false", ""):
        return ("off", "env", TUNNEL_INVALID)
    return ("on" if word == "true" else "off", "env", HEALTH)


FLAGS = (
    Flag("inbox.enabled", "Lodge inbox", "config", "each use", "woltspace.json, else off",
         _exactly_true("inbox", "enabled")),
    Flag("inbox.native_hints", "Inbox native hints", "config", "each use",
         "woltspace.json, else off", _native_hints),
    Flag("teams.discovery", "Teams discovery", "config", "each use", "woltspace.json, else off",
         _exactly_true("teams", "discovery")),
    Flag("conversation_log.enabled", "Conversation log", "config", "each use",
         "woltspace.json, else off", _exactly_true("conversation_log", "enabled")),
    Flag("page_chat.enabled", "Page selection chat", "config", "each use",
         "woltspace.json -> default off", _exactly_true("page_chat", "enabled")),
    Flag("sessions.archive", "Session archive", "config", "each use",
         "sessions.archive, else legacy sessions.keep_days, else off", _session_archive,
         aliases=("sessions.keep_days",)),
    Flag("WOLTSPACE_SHARING_ENABLED", "Public app sharing", "env", "at start",
         "server environment, else on", _sharing, security=True),
    Flag("WOLTSPACE_TEAMS_OWNER_HOST", "Teams owner-only gate", "env", "each use",
         "server environment, else off", _owner_gate, security=True),
    Flag("WOLTSPACE_PUBLIC_TUNNEL", "Public tunnel", "env", "at start",
         "server environment (the launcher resolves it: environment, then .env, then native off, container on), else on", _public_tunnel, security=True),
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


def _checked(flag: Flag, config, environ, environment: str) -> Reading:
    """One flag's reading, or the fixed report-error reading when its parser raises
    or returns anything but three strings from the fixed lists. A real check, so it
    holds under python -O; every step sits inside the one boundary."""
    error = ("unknown", "report error", REPORT_ERROR)
    try:
        state, source, note = flag.parse(config if flag.kind == "config" else environ)
        source = environment if source == "env" else source
        if all(isinstance(part, str) for part in (state, source, note)) and (
                state in STATES and source in SOURCES and note in NOTES):
            return (state, source, note)
        return error
    except Exception:  # noqa: BLE001 - one bad row must not take the report down
        return error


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
            state, source, note = _checked(flag, config, environ, environment)
        rows.append({"scope": flag.scope, "flag": flag.key, "title": flag.title, "state": state,
                     "source": source, "note": note, "read": flag.read,
                     "informational": flag.security})
    return {"observed": observed, "coverage": COVERAGE, "rows": rows}


def _shape_ok(report) -> bool:
    """The closed part of a server's reply: the report's fields, its label, and rows
    that each have exactly the row fields, as strings (informational a bool)."""
    if not isinstance(report, dict) or set(report) != {"observed", "coverage", "rows"}:
        return False
    if report["observed"] != LIVE or not isinstance(report["coverage"], str):
        return False
    rows = report["rows"]
    return isinstance(rows, list) and len(rows) <= 200 and all(
        isinstance(row, dict) and set(row) == ROW_FIELDS and type(row["informational"]) is bool
        and all(isinstance(row[k], str) for k in ROW_FIELDS - {"informational"}) for row in rows)


def _recognised(row, seen) -> bool:
    """A row this registry could have written: a known flag (once), its fixed title,
    scope, read time and informational mark, and a state, source and note from the
    fixed lists. It bounds what is printed; it does not prove the row true."""
    flag = {f.key: f for f in FLAGS}.get(row["flag"])
    if flag is None or flag.key in seen:
        return False
    seen.add(flag.key)
    return ((row["scope"], row["title"], row["read"], row["informational"])
            == (flag.scope, flag.title, flag.read, flag.security)
            and row["state"] in STATES and row["source"] in SOURCES and row["note"] in NOTES)


def _unrecognised_row() -> dict:
    """Fixed text in place of a row from another version: nothing received is echoed."""
    return {"scope": "lodge", "flag": "(not recognised)", "title": "Not recognised", "state": "unknown",
            "source": "not recognised", "note": UNRECOGNISED, "read": "unknown", "informational": False}


def is_valid(report) -> bool:
    """Whether a reply has the closed shape and every row is recognised."""
    seen: set = set()
    return _shape_ok(report) and report["coverage"] == COVERAGE and all(
        _recognised(row, seen) for row in report["rows"])


MAX_REPLY = 1 << 20  # a real report is a few kilobytes


def parse_live(body: bytes) -> dict | None:
    """A server's reply as a report to print, or None when its shape is not a report's.

    Untrusted input: any failure, decoding included, is None. A lodge on another
    version may know other flags or notes: such a row becomes a fixed "not
    recognised" row and other coverage text a fixed line, so the rest still shows
    and nothing received outside the fixed lists is printed.
    """
    try:
        report = json.loads(body.decode()) if len(body) <= MAX_REPLY else None
        if not isinstance(report, dict) or not _shape_ok(report):
            return None
        seen: set = set()
        rows = [row if _recognised(row, seen) else _unrecognised_row() for row in report["rows"]]
        coverage = COVERAGE if report["coverage"] == COVERAGE else OTHER_COVERAGE
        return {"observed": LIVE, "coverage": coverage, "rows": rows}
    except Exception:  # noqa: BLE001 - RecursionError, UnicodeDecodeError, anything: one refusal
        return None


def render(report: dict) -> str:
    """The plain-text table both CLIs print."""
    lines = [f"lodge flags ({report['observed']})", report["coverage"], ""]
    for row in report["rows"]:
        note = " ".join(filter(None, (row["note"], "(informational)" if row["informational"] else "")))
        lines.append(f"{row['flag']:<28} {row['state']:<7} {row['source']:<18} {note}".rstrip())
    return "\n".join(lines)
