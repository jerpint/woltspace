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

COVERAGE = ("Covers lodge-wide woltspace.json settings, the config.json switches of the creatures "
            "and the bundled chat connectors, and the flags the server or the woltspace command "
            "reads from its environment. Per-wolt, per-app and per-schedule settings and the "
            "switches of the launcher and the image build are listed with their defaults. Not covered: "
            "local folder connectors in .space/connectors.")
SOURCES = ("woltspace.json", "default", "server environment", "shell environment", "server unavailable",
           "report error", "not recognised", "config.json", "woltspace command", "per-item setting",
           "launcher")
SCOPES = ("lodge", "wolt", "app", "cron", "build", "launcher")
STATES = ("on", "off", "error", "unknown")
LIVE, SHELL = "from the running lodge", "configured in this shell"
UNREADABLE = object()  # woltspace.json exists but could not be read or parsed

HEALTH = "setting, not tunnel health"
TUNNEL_INVALID = "invalid: not true, false or empty; the tunnel stays off"
AT_START_UNKNOWN = "the server reads this at start; unknown without it"
REPORT_ERROR = "could not be read here; the rest of the report stands"
COMMAND_ONLY = "read by the woltspace command from its own shell; run woltspace flags there"
RUNS = "setting, not whether it runs"
AMBIGUOUS_OFF = "ambiguous: not an on/off word; treated as off"
TRUTHY = "ambiguous: not true or false; taken by its truth value"
LEVELS = ("prompt", "auto", "bypass")  # execution_policy.VALID_MODES
LAUNCHER_ONLY = "read by the launcher or the image build; not visible to the lodge"
PER_ITEM = {"wolt.json": "set per wolt in wolt.json", "site.json": "set per wolt in site.json (or per page)",
            "app": "set per app in its woltspace.json", "wolf.json": "set per schedule in wolf.json"}
APP_INVALID = "invalid: not a boolean; the app's manifest does not load"
UNRECOGNISED = "sent by a lodge on another version; not shown"
OTHER_COVERAGE = "This lodge runs another version; its coverage note is not shown."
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
    HEALTH, f"server default; {HEALTH}", AT_START_UNKNOWN, REPORT_ERROR, UNRECOGNISED,
    TUNNEL_INVALID, COMMAND_ONLY, LAUNCHER_ONLY, APP_INVALID, *PER_ITEM.values(), RUNS, f"{AMBIGUOUS_OFF}; {RUNS}", TRUTHY, f"{TRUTHY}; {RUNS}",
    AMBIGUOUS_OFF, "invalid: not an allowed value; sessions never close",
    "invalid: not prompt, auto or bypass; the runtime default applies",
    *(f"set to {level}" for level in LEVELS),
})
ROW_FIELDS = frozenset({"scope", "flag", "title", "state", "source", "note", "read", "informational"})

# (state, source, note); source "env" is replaced by the environment's label
Reading = tuple[str, str, str]


@dataclass(frozen=True)
class Flag:
    key: str            # woltspace.json dotted path, or the environment variable
    title: str
    kind: str           # "config" (woltspace.json), "env", "channel" (config.json + env),
                        # "item" (one wolt's, app's or schedule's value) or "build" (the launcher's)
    read: str           # "each use", "at start", or "by the command" (the CLI's own shell)
    precedence: str     # the runtime's own order, recorded as is
    parse: Callable[..., Reading]
    scope: str = "lodge"
    security: bool = False  # informational only: never toggled from a page
    aliases: tuple = ()     # older keys the runtime still honours
    env: str = ""           # a "channel" row's environment switch, which beats config.json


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

IDLE_TIMEOUTS = (None, 3600, 14400, 86400)  # session_expiry.ALLOWED_IDLE_TIMEOUTS


def _idle_timeout(config) -> Reading:
    """sessions.idle_timeout_seconds: missing is the one-day default; null, an
    unreadable file or any value outside the allowed ones means never close."""
    part = _section(config, "sessions")
    if isinstance(part, tuple):
        return part
    if "idle_timeout_seconds" not in part:
        return ("on", "default", "")
    value = part["idle_timeout_seconds"]
    if value in IDLE_TIMEOUTS:  # the reader's own `in`: 3600.0 counts, True does not
        return ("off" if value is None else "on", "woltspace.json", "")
    return ("off", "woltspace.json", "invalid: not an allowed value; sessions never close")


def _execution_policy(config) -> Reading:
    """sessions.default_execution_policy: a level, or the runtime's own default."""
    part = _section(config, "sessions")
    if isinstance(part, tuple):  # the reader falls back to the runtime default
        return part
    if "default_execution_policy" not in part:
        return ("off", "default", "")
    level = part["default_execution_policy"]
    if isinstance(level, str) and level in LEVELS:
        return ("on", "woltspace.json", f"set to {level}")
    return ("off", "woltspace.json", "invalid: not prompt, auto or bypass; the runtime default applies")


ON_WORDS = ("1", "true", "yes", "on")


def _truthy_env(key: str, on_words=ON_WORDS, default: str = "off") -> Callable[[object], Reading]:
    """On only for an on-word after strip and lower; anything else set is off."""
    def parse(environ) -> Reading:
        if key not in environ:
            return (default, "default", "")
        word = environ[key].strip().lower()
        if word in on_words:
            return ("on", "env", "")
        return ("off", "env", "" if word in ("", "0", "false", "no", "off") else AMBIGUOUS_OFF)
    return parse


def _site_shell(environ) -> Reading:
    """WOLTSPACE_SITE_SHELL: a kill switch, off only for off/0/false/no."""
    if "WOLTSPACE_SITE_SHELL" not in environ:
        return ("on", "default", "")
    word = environ["WOLTSPACE_SITE_SHELL"].strip().lower()
    if word in ("off", "0", "false", "no"):
        return ("off", "env", "")
    return ("on", "env", "" if word in ("", "on", "1", "true", "yes")
            else "ambiguous: not an on/off word; treated as on")


def _starter_seed(environ) -> Reading:
    """WOLTSPACE_STARTER_SEED: unset is the starter lodge; empty or "none" turns it off."""
    if "WOLTSPACE_STARTER_SEED" not in environ:
        return ("on", "default", "")
    source = environ["WOLTSPACE_STARTER_SEED"].strip()
    return ("off" if not source or source.lower() == "none" else "on", "env", "")


def _non_blank(key: str) -> Callable[[object], Reading]:
    def parse(environ) -> Reading:
        if key not in environ:
            return ("off", "default", "")
        return ("on" if environ[key].strip() else "off", "env", "")
    return parse


def _creature(environ_key: str) -> Callable[..., Reading]:
    """The wolf and the vulture: a set variable decides (an on-word, else off, even
    empty); without it channels.<name>.enabled by truth value, default on."""
    def parse(settings, environ) -> Reading:
        if environ_key in environ:
            state, source, note = _truthy_env(environ_key)(environ)
            return (state, source, f"{note}; {RUNS}" if note else RUNS)
        return _by_truth(settings, True)
    return parse


def _connector(environ_key: str) -> Callable[..., Reading]:
    """A bundled chat connector: channels.<name>.enabled by truth value, or an on-word
    in its variable; a set variable that is not an on-word turns it off either way."""
    def parse(settings, environ) -> Reading:
        if environ_key in environ:
            state, source, note = _truthy_env(environ_key)(environ)
            if state == "off":
                return (state, source, f"{note}; {RUNS}" if note else RUNS)
            if not (isinstance(settings, dict) and settings.get("enabled")):
                return (state, source, RUNS)
        return _by_truth(settings, False)
    return parse


def _by_truth(settings, default: bool) -> Reading:
    """channels.<name>.enabled as the plan reads it: bool(get("enabled", default))."""
    if not isinstance(settings, dict) or "enabled" not in settings:
        return ("on" if default else "off", "default", RUNS)
    value = settings["enabled"]
    note = RUNS if isinstance(value, bool) else f"{TRUTHY}; {RUNS}"
    return ("on" if value else "off", "config.json", note)


def channel_settings(platform_config, name: str) -> dict:
    """channel_config's view: channels.<name> when both are objects, else {}."""
    channels = platform_config.get("channels") if isinstance(platform_config, dict) else None
    section = channels.get(name) if isinstance(channels, dict) else None
    return section if isinstance(section, dict) else {}


def load_platform(path) -> dict:
    """Only the enabled switches of config.json's channels (it also holds bot tokens):
    {"channels": {name: {"enabled": value}}}. Absent or unreadable is {}, as the reader."""
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError, RecursionError):
        return {}
    kept = {}
    for flag in FLAGS:
        if flag.kind == "channel":
            name = flag.key.split(".")[1]
            settings = channel_settings(data, name)
            if "enabled" in settings:  # a non-boolean kept only as 1 or 0: its truth, never its text
                value = settings["enabled"]
                kept[name] = {"enabled": value if isinstance(value, bool) else int(bool(value))}
    return {"channels": kept}


MISSING = object()  # an item without the setting: the catalog row shows this default


def _item(where: str, default: str, on: Callable[[object], bool | None]) -> Callable[[object], Reading]:
    """A per-wolt, per-app or per-schedule value: the report shows the default with a
    fixed note; the parser over one item's value is what the parity tests pin.
    `on` returns True/False, or None for a value the reader refuses."""
    def parse(value=MISSING) -> Reading:
        if value is MISSING:
            return (default, "default", PER_ITEM[where])
        state = on(value)
        if state is None:
            return ("error", "per-item setting", APP_INVALID)
        return ("on" if state else "off", "per-item setting", "")
    return parse


_LAX_BOOL = {**dict.fromkeys(("1", "on", "t", "true", "y", "yes"), True),
             **dict.fromkeys(("0", "off", "f", "false", "n", "no"), False)}


def _lax_bool(value) -> bool | None:
    """The app manifest's `public: bool` as pydantic's lax mode takes it, None when refused."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        return _LAX_BOOL.get(value.lower())
    return None


def _build(_=None) -> Reading:
    return ("unknown", "launcher", LAUNCHER_ONLY)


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
         "server environment (the launcher resolves it: environment, then .env, then native off, container on), else on", _public_tunnel, security=True),
    Flag("sessions.idle_timeout_seconds", "Idle session close", "config", "each use",
         "woltspace.json (null, 3600, 14400 or 86400), else one day; anything else never closes",
         _idle_timeout),
    Flag("sessions.default_execution_policy", "Default permission level", "config", "each use",
         "woltspace.json (prompt, auto or bypass), else the runtime default", _execution_policy,
         security=True),
    Flag("channels.wolf.enabled", "Wolf scheduler", "channel", "at start",
         "WOLTSPACE_WOLF when set (an on-word, else off), else config.json by truth value, else on",
         _creature("WOLTSPACE_WOLF"), env="WOLTSPACE_WOLF"),
    Flag("channels.vulture.enabled", "Vulture reaper", "channel", "at start",
         "WOLTSPACE_VULTURE when set (an on-word, else off), else config.json by truth value, else on",
         _creature("WOLTSPACE_VULTURE"), env="WOLTSPACE_VULTURE"),
    *(Flag(f"channels.{name}.enabled", f"{label} connector", "channel", "at start",
           f"config.json by truth value or an on-word in {env}; {env} set to anything else is off; else off",
           _connector(env), env=env)
      for name, label, env in (("telegram", "Telegram", "ENABLE_TELEGRAM_BOT"),
                               ("slack", "Slack", "ENABLE_SLACK_BOT"),
                               ("whatsapp", "WhatsApp", "ENABLE_WHATSAPP_AGENT"))),
    Flag("WOLTSPACE_SITE_SHELL", "Site shell", "env", "each use",
         "server environment (off only for off, 0, false or no), else on", _site_shell),
    Flag("WOLTSPACE_STARTER_SEED", "Starter seed", "env", "each use",
         "server environment (empty or none is off), else the starter lodge; installed once",
         _starter_seed, security=True),
    Flag("DEV_MODE", "Connector hot reload", "env", "at start",
         "server environment (1, true, yes or on), else off", _truthy_env("DEV_MODE")),
    Flag("WOLTSPACE_BACKUP_AGE_RECIPIENT", "Encrypted backups", "env", "by the command",
         "the woltspace command's environment (any non-blank recipient), else off",
         _non_blank("WOLTSPACE_BACKUP_AGE_RECIPIENT"), security=True),
    Flag("WOLTSPACE_ALLOW_SHARED_DATA_ROOT", "Shared data root", "env", "by the command",
         "the woltspace command's environment (1, true, yes or on), else off",
         _truthy_env("WOLTSPACE_ALLOW_SHARED_DATA_ROOT"), security=True),
    Flag("WOLTSPACE_CONTAINER", "Container update block", "env", "by the command",
         "the woltspace command's environment (1, true or yes), else off",
         _truthy_env("WOLTSPACE_CONTAINER", on_words=("1", "true", "yes"))),
    Flag("skills_delivery", "Skills as a plugin", "item", "each use", "wolt.json \"plugin\", else copy",
         _item("wolt.json", "off", lambda value: value == "plugin"), scope="wolt"),
    Flag("shell", "Site shell for one wolt", "item", "each use",
         "the lodge switch, then site.json (off only for false), then the page's own meta tag",
         _item("site.json", "on", lambda value: value is not False), scope="wolt"),
    Flag("public", "Share an app on start", "item", "each use",
         "the app's woltspace.json (a boolean, lax), else off; needs public app sharing",
         _item("app", "off", _lax_bool), scope="app"),
    Flag("catch_up", "Fire a missed schedule", "item", "at start",
         "the schedule's wolf.json entry (off only for false), else on",
         _item("wolf.json", "on", lambda value: value is not False), scope="cron"),
    Flag("notify", "Ping after a schedule", "item", "each use",
         "the schedule's wolf.json entry (telegram or slack; other text means telegram), else none",
         _item("wolf.json", "off", lambda value: bool(value) and isinstance(value, str)), scope="cron"),
    Flag("WOLTSPACE_NODE_SUDO", "Sudo in the image", "build", "at start",
         "build argument (empty, true or false), else on; the launcher checks the image label",
         _build, scope="build", security=True),
    Flag("WOLTSPACE_CLAUDE_MANAGED_SETTINGS", "Managed Claude settings", "build", "at start",
         "build argument (any non-empty file), else none", _build, scope="build", security=True),
    Flag("WOLTSPACE_LOCAL", "Image from the checkout", "build", "each use",
         "launcher environment or --local (true), else the published package", _build, scope="build"),
    Flag("WOLTSPACE_NONINTERACTIVE", "Init without prompts", "build", "each use",
         "launcher environment (true), else interactive", _build, scope="launcher"),
)


def sampled(at_start, now) -> dict:
    """The environment flags as their owners read them: "at start" flags from the
    snapshot taken when the server started, "each use" flags from now. Nothing
    but flag keys is kept."""
    out = {}
    for flag in FLAGS:
        key = flag.env if flag.kind == "channel" else flag.key
        if flag.kind in ("env", "channel"):
            source = at_start if flag.read == "at start" else now
            if key in source:
                out[key] = source[key]
    return out


def boot_keys() -> tuple:
    """The environment keys read once at start, which the server keeps from boot."""
    return tuple(flag.env if flag.kind == "channel" else flag.key for flag in FLAGS
                 if flag.kind in ("env", "channel") and flag.read == "at start")


def _checked(flag: Flag, config, environ, environment: str, platform=None) -> Reading:
    """One flag's reading, or the fixed report-error reading when its parser raises
    or returns anything but three strings from the fixed lists. A real check, so it
    holds under python -O; every step sits inside the one boundary."""
    error = ("unknown", "report error", REPORT_ERROR)
    try:
        if flag.kind == "channel":
            state, source, note = flag.parse(channel_settings(platform, flag.key.split(".")[1]), environ)
        elif flag.kind in ("item", "build"):
            state, source, note = flag.parse()
        else:
            state, source, note = flag.parse(config if flag.kind == "config" else environ)
        source = environment if source == "env" else source
        if all(isinstance(part, str) for part in (state, source, note)) and (
                state in STATES and source in SOURCES and note in NOTES):
            return (state, source, note)
        return error
    except Exception:  # noqa: BLE001 - one bad row must not take the report down
        return error


def build_report(config, environ, *, environment: str, observed: str, scopes=SCOPES,
                 platform=None) -> dict:
    """The rows a viewer with these scopes may see; filtered before anything is serialized.

    Away from the server (observed=SHELL), a flag the server reads once at start
    is unknown: this shell's value is not the one the server booted with. A flag
    only the woltspace command reads is unknown to the server, for the same reason
    the other way round. `platform` is load_platform's view of config.json.
    """
    rows = []
    for flag in FLAGS:
        if flag.scope not in scopes:
            continue
        if observed == SHELL and flag.kind in ("env", "channel") and flag.read == "at start":
            state, source, note = ("unknown", "server unavailable", AT_START_UNKNOWN)
        elif observed == LIVE and flag.read == "by the command":
            state, source, note = ("unknown", "woltspace command", COMMAND_ONLY)
        else:
            state, source, note = _checked(flag, config, environ, environment, platform)
        rows.append({"scope": flag.scope, "flag": flag.key, "title": flag.title, "state": state,
                     "source": source, "note": note, "read": flag.read,
                     "informational": flag.security})
    return {"observed": observed, "coverage": COVERAGE, "rows": rows}


def with_shell_rows(report: dict, environ) -> dict:
    """A live report with the rows only the woltspace command reads filled in from
    this shell, labelled "shell environment": the server cannot know them."""
    by_key = {flag.key: flag for flag in FLAGS}
    rows = []
    for row in report["rows"]:
        flag = by_key.get(row["flag"])
        if flag is not None and flag.read == "by the command":
            state, source, note = _checked(flag, None, environ, "shell environment")
            rows.append({**row, "state": state, "source": source, "note": note})
        else:
            rows.append(row)
    return {**report, "rows": rows}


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
        lines.append(f"{row['flag']:<34} {row['state']:<7} {row['source']:<18} {note}".rstrip())
    return "\n".join(lines)
