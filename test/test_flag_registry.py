"""The flag registry: each parser against the reader it mirrors, the one report
behind Settings and `woltspace flags`, and the guard on new direct flag reads."""

from __future__ import annotations

import asyncio
import http.client
import io
import json
import os
import re
import runpy
import shlex
import subprocess
import sys
import urllib.error
import urllib.request
from email.message import Message
from pathlib import Path

import apps
import chat_mirror
import conversation_log
import flag_registry as fr
import httpx
import inbox
import pytest
import team_roster

from server import app as app_module
from server import teams_owner
from server import tunnel as server_tunnel
from woltspace import channels, cli, session_archive, tunnel_flag
from woltspace.layout import RuntimeLayout

ROOT = Path(__file__).resolve().parents[1]
ODD = [True, False, None, 0, 1, "true", "yes", [], {}]
SECRET = "sk-flag-registry-test-0123456789"


def _rows(report):
    return {row["flag"]: row for row in report["rows"]}


def _parse(key, inputs):
    return next(flag for flag in fr.FLAGS if flag.key == key).parse(inputs)


def _setenv(monkeypatch, key, value):
    """None means absent."""
    if value is None:
        monkeypatch.delenv(key, raising=False)
    else:
        monkeypatch.setenv(key, value)


def _configs():
    """Every shape a reader may meet: absent, unreadable, wrong types, each leaf value."""
    yield None, None
    yield "{not json", fr.UNREADABLE
    yield "[" * 100_000 + "]" * 100_000, fr.UNREADABLE
    yield json.dumps([1]), [1]
    for section in ("inbox", "teams", "conversation_log", "chat_mirror", "sessions", "page_lodge_chat"):
        yield json.dumps({section: "on"}), {section: "on"}
        yield json.dumps({section: {}}), {section: {}}
        for leaf in ("enabled", "native_hints", "discovery", "archive", "keep_days"):
            for value in ODD:
                config = {section: {leaf: value}}
                yield json.dumps(config), config
    for archive in ODD:
        config = {"sessions": {"archive": archive, "keep_days": 7}}
        yield json.dumps(config), config


# --- parity: the reader decides, the parser must say the same -----------------

def _native_hints(wolts_dir):
    try:
        return inbox.native_hints(wolts_dir)
    except inbox.Invalid:
        return "error"  # launches refuse


READERS = [
    ("inbox.enabled", inbox.enabled),
    ("inbox.native_hints", _native_hints),
    ("teams.discovery", team_roster.discovery_enabled),
    ("conversation_log.enabled", conversation_log.enabled),
    ("chat_mirror.enabled", chat_mirror.enabled),
    ("chat_mirror.permissions", chat_mirror.permissions),
    ("sessions.archive", session_archive.enabled),
    ("page_lodge_chat.enabled", lambda d: __import__("site_shell").lodge_chat_configured(d)),
]


@pytest.mark.parametrize("key, reader", READERS, ids=[key for key, _ in READERS])
def test_config_parsers_match_their_readers(tmp_path, key, reader):
    for text, parsed in _configs():
        path = tmp_path / "woltspace.json"
        path.unlink(missing_ok=True)
        if text is not None:
            path.write_text(text)
        assert fr.load_config(tmp_path) == parsed or parsed is fr.UNREADABLE
        try:
            expected = reader(tmp_path)
        except (OSError, ValueError, AttributeError, TypeError, RecursionError):
            expected = False  # a reader's own crash on a broken file: the lodge runs with it off
        state, _, note = _parse(key, fr.load_config(tmp_path))
        assert state == {True: "on", False: "off"}.get(expected, expected), (key, text)
        assert note in fr.NOTES


WORDS = [None, "", "1", "0", "true", "TRUE", "True", "false", "False", "no", "Off", "yes", "maybe", " 0"]


def test_sharing_parser_matches_the_apps_module(monkeypatch):
    for word in WORDS:
        _setenv(monkeypatch, "WOLTSPACE_SHARING_ENABLED", word)
        # A private copy: reloading the shared module would give it a new AppPolicyError that server.app does not catch.
        sharing = runpy.run_path(apps.__file__)["SHARING_ENABLED"]
        environ = {} if word is None else {"WOLTSPACE_SHARING_ENABLED": word}
        state, _, note = _parse("WOLTSPACE_SHARING_ENABLED", environ)
        assert (state == "on") == sharing, word
        assert (note == fr.NOT_RECOGNISED) == (word in ("", "maybe")), word


HOSTS = [None, "", "   ", "teams.owner.test", " Teams.Owner.Test ", "lodge.localhost", "not a host", "x"]


def test_owner_gate_parser_matches_the_gate_and_the_host_check(monkeypatch):
    for host in HOSTS:
        _setenv(monkeypatch, "WOLTSPACE_TEAMS_OWNER_HOST", host)
        state, _, note = _parse("WOLTSPACE_TEAMS_OWNER_HOST", {} if host is None else {"WOLTSPACE_TEAMS_OWNER_HOST": host})
        gated = bool((host or "").strip())  # server/app.py _teams_owner
        assert (state == "on") == gated, host
        assert ("invalid" in note) == (gated and teams_owner.configured_host() == ""), host


TUNNEL = [None, "", "true", "false", "TRUE", "True", "False", "0", "yes", " true"]


def _server_starts_tunnel(monkeypatch, tmp_path, value):
    _setenv(monkeypatch, "WOLTSPACE_PUBLIC_TUNNEL", value)
    monkeypatch.setattr(server_tunnel, "SPACE_PLATFORM_DIR", tmp_path)
    monkeypatch.setattr(server_tunnel, "_read_state", lambda: 1 / 0)  # first step past the boot check
    try:
        server_tunnel.start_tunnel()
    except ZeroDivisionError:
        return True
    return False


def _launcher_says_on(tmp_path, value):
    """The bash launcher's own _tunnel_enabled (and its _env_file_value helper), cut from the script and run on an env file."""
    launcher = (ROOT / "woltspace").read_text()
    helper = re.search(r"\n(_env_file_value\(\) \{\n.*?\n\})\n", launcher, re.DOTALL)
    function = re.search(r"\n(_tunnel_enabled\(\) \{\n.*?\n\})\n", launcher, re.DOTALL)
    assert helper and function, "the launcher's _env_file_value/_tunnel_enabled moved"
    env_file = tmp_path / "launcher.env"
    env_file.write_text("" if value is None else f"WOLTSPACE_PUBLIC_TUNNEL={value}\n")
    script = f'{helper.group(1)}\n{function.group(1)}\n_tunnel_enabled "{env_file}"'
    run = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True, env={"PATH": "/usr/bin:/bin"})
    return run.stdout.strip() == "true"


def test_tunnel_row_follows_the_one_tunnel_rule(monkeypatch, tmp_path):
    for value in TUNNEL:
        environ = {} if value is None else {"WOLTSPACE_PUBLIC_TUNNEL": value}
        state, _, note = _parse("WOLTSPACE_PUBLIC_TUNNEL", environ)
        server = _server_starts_tunnel(monkeypatch, tmp_path, value)
        if value is None:  # the server alone is off; a 0.6 container launcher still hands it "true"
            assert (state, server, _launcher_says_on(tmp_path, value)) == ("off", False, True)
            assert note == f"server default; {fr.HEALTH}"
            continue
        assert (state == "on") == server == _launcher_says_on(tmp_path, value), value
        enabled, recognised = tunnel_flag.parse(value)
        assert enabled == server, value
        assert note == (fr.HEALTH if recognised else fr.TUNNEL_INVALID), value  # fixed text, never the value


# --- the report: allowlisted, redacted, scoped, sampled ------------------------

def test_report_never_carries_raw_values_paths_or_other_env():
    environ = {"WOLTSPACE_TEAMS_OWNER_HOST": SECRET, "WOLTSPACE_PUBLIC_TUNNEL": SECRET,
               "WOLTSPACE_SHARING_ENABLED": SECRET, "GITHUB_APP_PRIVATE_KEY": SECRET, "HOME": "/home/x"}
    config = {"inbox": {"enabled": SECRET, "native_hints": SECRET}, "sessions": {"keep_days": 99}}
    report = fr.build_report(config, environ, environment="server environment", observed=fr.LIVE)
    text = json.dumps(report) + fr.render(report)
    assert SECRET not in text and "/home/x" not in text and "99" not in text
    assert {row["source"] for row in report["rows"]} <= set(fr.SOURCES)
    assert {row["state"] for row in report["rows"]} <= set(fr.STATES)
    assert [row["flag"] for row in report["rows"] if row["informational"]] == [
        "WOLTSPACE_SHARING_ENABLED", "WOLTSPACE_TEAMS_OWNER_HOST", "WOLTSPACE_PUBLIC_TUNNEL",
        "sessions.default_execution_policy", "WOLTSPACE_STARTER_SEED", "WOLTSPACE_BACKUP_AGE_RECIPIENT",
        "WOLTSPACE_ALLOW_SHARED_DATA_ROOT", "WOLTSPACE_NODE_SUDO", "WOLTSPACE_CLAUDE_MANAGED_SETTINGS"]


def test_scope_is_applied_before_any_flag_is_read(monkeypatch):
    def leak(_):
        raise AssertionError("an out-of-scope flag was read")

    wolt_flag = fr.Flag("wolt.secret", "Per-wolt", "config", "each use", "x", leak, scope="wolt")
    monkeypatch.setattr(fr, "FLAGS", (*fr.FLAGS, wolt_flag))
    report = fr.build_report({}, {}, environment="server environment", observed=fr.LIVE, scopes=("lodge",))
    assert "wolt.secret" not in _rows(report)
    assert fr.build_report({}, {}, environment="x", observed=fr.LIVE, scopes=())["rows"] == []


def test_the_boot_snapshot_keeps_only_the_boot_time_flags():
    at_start = {flag.env or flag.key for flag in fr.FLAGS
                if flag.kind in ("env", "channel") and flag.read == "at start"}
    assert set(app_module._BOOT_FLAG_KEYS) == at_start >= {"WOLTSPACE_WOLF", "ENABLE_TELEGRAM_BOT", "DEV_MODE"}
    environ = {"WOLTSPACE_PUBLIC_TUNNEL": "", "GITHUB_APP_PRIVATE_KEY": SECRET, "CLAUDE_CODE_OAUTH_TOKEN": SECRET,
               "TELEGRAM_BOT_TOKEN": SECRET, "WOLTSPACE_TEAMS_OWNER_HOST": "teams.owner.test"}
    assert app_module._boot_flag_env(environ) == {"WOLTSPACE_PUBLIC_TUNNEL": ""}  # empty kept, absent absent
    assert set(app_module._ENV_AT_BOOT) <= at_start


def test_a_row_that_fails_its_check_is_unknown_even_under_dash_o():
    script = """
import json, flag_registry as fr
def boom(_):
    raise RuntimeError
bad = [lambda _: ("on", "env", "unlisted"), boom, lambda _: ("on", "default", ["a list"]),
       lambda _: ("on", "default", {"a": "dict"}), lambda _: (["on"], "default", ""),
       lambda _: ("on", {"a set"}, ""), lambda _: ("on", "default")]
real = next(flag for flag in fr.FLAGS if flag.key == "WOLTSPACE_PUBLIC_TUNNEL")
fr.FLAGS = (*(fr.Flag(f"k{i}", "t", "config", "each use", "x", parse) for i, parse in enumerate(bad)), real)
print(json.dumps(fr.build_report({}, {}, environment="server environment", observed=fr.LIVE)))
"""
    result = subprocess.run([sys.executable, "-O", "-c", script], capture_output=True, text=True, check=True,
                            env={"PYTHONPATH": str(ROOT / "container" / "lib"), "PATH": "/usr/bin:/bin"})
    rows = json.loads(result.stdout)["rows"]  # unhashable or non-text parts, a raise, a short tuple
    assert len(rows) == 8
    for row in rows[:7]:
        assert (row["state"], row["source"], row["note"]) == ("unknown", "report error", fr.REPORT_ERROR)
    assert (rows[7]["flag"], rows[7]["state"]) == ("WOLTSPACE_PUBLIC_TUNNEL", "off")


def test_settings_stays_up_when_the_flag_report_fails(lodge, monkeypatch):
    monkeypatch.setattr(app_module, "_flags_report", lambda: 1 / 0)
    page = _get("/settings")
    assert page.status_code == 200
    assert "The flag report could not be built" in page.text and 'id="sessions"' in page.text


BOOT = """
import json, os, sys
from woltspace.layout import RuntimeLayout
from woltspace.supervisor import Supervisor
Supervisor(RuntimeLayout.from_env()).prepare()   # what serve does before it imports the app
from server import app, tunnel
import apps
started = []
tunnel._read_state = lambda: started.append(1) or {}
tunnel._launch = lambda: False  # never start a real cloudflared: it outlives this process as a public link
tunnel.SPACE_PLATFORM_DIR.mkdir(parents=True, exist_ok=True)
try:
    tunnel.start_tunnel()
except Exception:
    pass
rows = {r["flag"]: r["state"] for r in app._flags_report()["rows"]}
keys = ("WOLTSPACE_SHARING_ENABLED", "WOLTSPACE_PUBLIC_TUNNEL")
print(json.dumps({"snapshot": app._ENV_AT_BOOT, "env": {k: os.environ[k] for k in keys if k in os.environ},
                  "tunnel": bool(started), "sharing": apps.SHARING_ENABLED, "rows": rows}))
"""


@pytest.mark.parametrize("isolation, exported, dotenv", [
    ("host", None, None), ("host", "True", None), ("host", None, "true"), ("external", "true", None)])
def test_the_snapshot_matches_what_the_readers_saw_after_supervisor_boot(tmp_path, isolation, exported, dotenv):
    """Supervisor.prepare writes the tunnel flag; the app is imported after it, as serve does."""
    wolts, home = tmp_path / "wolts", tmp_path / "home"
    wolts.mkdir()
    home.mkdir()
    if dotenv is not None:
        (wolts / ".env").write_text(f"WOLTSPACE_PUBLIC_TUNNEL={dotenv}\nWOLTSPACE_SHARING_ENABLED=0\n")
    env = {"HOME": str(home), "PATH": "/usr/bin:/bin", "WOLTSPACE_WOLTS_DIR": str(wolts),
           "WOLTSPACE_DIR": str(ROOT), "WOLTSPACE_ISOLATION": isolation, "TMUX_TMPDIR": str(tmp_path),
           "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), str(ROOT), str(ROOT / "container" / "lib")])}
    if exported is not None:
        env["WOLTSPACE_PUBLIC_TUNNEL"] = exported
    out = subprocess.run([sys.executable, "-c", BOOT], capture_output=True, text=True, env=env, timeout=120,
                         check=False)
    assert out.returncode == 0, out.stderr[-2000:]
    seen = json.loads(out.stdout.strip().splitlines()[-1])
    assert seen["snapshot"] == seen["env"]
    assert (seen["rows"]["WOLTSPACE_PUBLIC_TUNNEL"] == "on") == seen["tunnel"]
    assert (seen["rows"]["WOLTSPACE_SHARING_ENABLED"] == "on") == seen["sharing"]


def test_boot_time_flags_use_the_start_sample_and_per_use_flags_now():
    at_start = {"WOLTSPACE_PUBLIC_TUNNEL": "false", "WOLTSPACE_TEAMS_OWNER_HOST": "old.owner.test"}
    now = {"WOLTSPACE_PUBLIC_TUNNEL": "true", "WOLTSPACE_SHARING_ENABLED": "0", "OTHER": "x"}
    assert fr.sampled(at_start, now) == {"WOLTSPACE_PUBLIC_TUNNEL": "false"}


# --- both views from the same server report -----------------------------------

def _get(path, host="localhost:7777", method="GET"):
    async def call():
        transport = httpx.ASGITransport(app=app_module.app)
        async with httpx.AsyncClient(transport=transport, base_url=f"http://{host}") as client:
            return await client.request(method, path)
    return asyncio.run(call())


@pytest.fixture
def lodge(tmp_path, monkeypatch):
    (tmp_path / "woltspace.json").write_text(json.dumps({"teams": {"discovery": True},
                                                         "sessions": {"keep_days": 3}}))
    monkeypatch.setattr(app_module, "WOLTS_DIR", tmp_path)
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    monkeypatch.setattr(app_module, "_ENV_AT_BOOT", {"WOLTSPACE_PUBLIC_TUNNEL": "false"})
    monkeypatch.setenv("WOLTSPACE_PUBLIC_TUNNEL", "true")  # changed after start: not what the server runs
    monkeypatch.delenv("WOLTSPACE_TEAMS_OWNER_HOST", raising=False)
    return tmp_path


def test_settings_and_the_route_show_one_report(lodge):
    response = _get("/api/flags")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    report = response.json()
    rows = _rows(report)
    assert report["observed"] == fr.LIVE
    assert rows["WOLTSPACE_PUBLIC_TUNNEL"]["state"] == "off"
    assert rows["teams.discovery"]["state"] == "on"
    assert rows["sessions.archive"]["note"] == "on through the older keep_days setting"
    page = _get("/settings").text
    assert report["coverage"] in page and "woltspace flags" in page
    flags_panel = page[page.index('id="flags"'):]
    for row in report["rows"]:
        item = flags_panel[flags_panel.index(f"<code>{row['flag']}</code>"):]
        assert f'<span class="ds-pill">{row["state"]}</span>' in item[:600], row["flag"]


def test_the_route_only_reads_and_stays_behind_the_settings_boundary(lodge, monkeypatch):
    assert _get("/api/flags", method="POST").status_code == 405
    monkeypatch.setenv("WOLTSPACE_TEAMS_OWNER_HOST", "teams.owner.test")
    owner_host = "teams.owner.test"
    assert _get("/settings", owner_host).status_code == _get("/api/flags", owner_host).status_code != 200


# --- the CLI: the server's report, or this shell's, labelled -------------------

class _Opener:
    def __init__(self, outcome):
        self.outcome = outcome
        self.urls = []

    def open(self, url, timeout):
        self.urls.append(url)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return io.BytesIO(self.outcome if isinstance(self.outcome, bytes) else json.dumps(self.outcome).encode())


def _cli(monkeypatch, tmp_path, outcome, *argv):
    opener = _Opener(outcome)
    proxies = []
    monkeypatch.setattr(urllib.request, "build_opener", lambda *h: proxies.extend(h) or opener)
    monkeypatch.setenv("WOLTSPACE_API", "http://127.0.0.1:7999")
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    monkeypatch.setenv("WOLTSPACE_DIR", str(ROOT))
    code = cli.main(["flags", *argv])
    assert opener.urls == ["http://127.0.0.1:7999/api/flags"]
    assert any(isinstance(h, urllib.request.ProxyHandler) and h.proxies == {} for h in proxies)
    return code


def test_cli_prints_the_running_lodges_report(lodge, monkeypatch, capsys):
    report = _get("/api/flags").json()
    for key in ("WOLTSPACE_BACKUP_AGE_RECIPIENT", "WOLTSPACE_ALLOW_SHARED_DATA_ROOT"):
        monkeypatch.delenv(key, raising=False)
    report = fr.with_shell_rows(report, {})  # the rows only the command reads come from its shell
    assert _cli(monkeypatch, lodge, report) == 0
    assert capsys.readouterr().out.strip() == fr.render(report)
    assert _cli(monkeypatch, lodge, report, "--json") == 0
    assert json.loads(capsys.readouterr().out) == report


@pytest.mark.parametrize("tunnel", [None, "false"])
def test_cli_falls_back_to_this_shell_and_says_so(tmp_path, monkeypatch, capsys, tunnel):
    (tmp_path / "woltspace.json").write_text(json.dumps({"inbox": {"enabled": True}}))
    monkeypatch.delenv("WOLTSPACE_SHARING_ENABLED", raising=False)
    monkeypatch.setenv("WOLTSPACE_TEAMS_OWNER_HOST", "teams.owner.test")
    _setenv(monkeypatch, "WOLTSPACE_PUBLIC_TUNNEL", tunnel)
    assert _cli(monkeypatch, tmp_path, urllib.error.URLError("refused"), "--json") == 0
    report = json.loads(capsys.readouterr().out)
    assert report["observed"] == "configured in this shell" and not fr.is_valid(report)
    rows = _rows(report)
    assert rows["inbox.enabled"]["state"] == "on"
    assert rows["WOLTSPACE_TEAMS_OWNER_HOST"]["source"] == "shell environment"
    for key in ("WOLTSPACE_PUBLIC_TUNNEL", "WOLTSPACE_SHARING_ENABLED"):  # the server reads these at start
        assert (rows[key]["state"], rows[key]["source"]) == ("unknown", "server unavailable")
    assert fr.render(report).splitlines()[0] == "lodge flags (configured in this shell)"


def _tampered(change):
    report = fr.build_report({}, {}, environment="server environment", observed=fr.LIVE)
    change(report)
    return report


BAD_REPLIES = {  # not a report's shape: refused whole
    "extra row field": _tampered(lambda r: r["rows"][0].update(value=SECRET)),
    "extra top field": _tampered(lambda r: r.update(env={"K": SECRET})),
    "row value not text": _tampered(lambda r: r["rows"][0].update(state=[SECRET])),
    "too many rows": _tampered(lambda r: r.update(rows=r["rows"] * 30)),
    "shell label": _tampered(lambda r: r.update(observed=fr.SHELL)),
    "not a report": [SECRET],
    "not json": SECRET.encode(),
    "nested past the decoder": b"[" * 100_000 + b"]" * 100_000,
    "oversized": json.dumps(_tampered(lambda r: None)).encode() + b" " * (1 << 20),
}
UNRECOGNISED = "the lodge sent a flag report this CLI does not recognise\n"
SKEWED = {  # a lodge on another version: that row (or the coverage) shown as fixed text
    "free note": _tampered(lambda r: r["rows"][0].update(note=SECRET)),
    "unknown flag": _tampered(lambda r: r["rows"][0].update(flag=SECRET)),
    "wrong source": _tampered(lambda r: r["rows"][5].update(source=SECRET)),
    "toggle claimed": _tampered(lambda r: r["rows"][5].update(informational=False)),
    "duplicate row": _tampered(lambda r: r["rows"].append(r["rows"][0])),
    "other coverage": _tampered(lambda r: r.update(coverage=SECRET)),
}


@pytest.mark.parametrize("reply", SKEWED.values(), ids=SKEWED.keys())
def test_cli_shows_another_versions_report_without_echoing_it(tmp_path, monkeypatch, capsys, reply):
    assert not fr.is_valid(reply)
    assert _cli(monkeypatch, tmp_path, reply, "--json") == 0
    shown = json.loads(capsys.readouterr().out)
    assert SECRET not in json.dumps(shown)
    odd = [row for row in shown["rows"] if row["flag"] == "(not recognised)"]
    assert len(odd) == (0 if reply["coverage"] == SECRET else 1) and len(shown["rows"]) == len(reply["rows"])
    assert all(row["note"] == fr.UNRECOGNISED and row["state"] == "unknown" for row in odd)
    assert shown["coverage"] in (fr.COVERAGE, fr.OTHER_COVERAGE)
    assert _cli(monkeypatch, tmp_path, reply) == 0 and SECRET not in capsys.readouterr().out


@pytest.mark.parametrize("reply", BAD_REPLIES.values(), ids=BAD_REPLIES.keys())
def test_cli_refuses_a_reply_it_does_not_recognise(tmp_path, monkeypatch, capsys, reply):
    assert fr.is_valid(_tampered(lambda r: None))
    for argv in ((), ("--json",)):
        assert _cli(monkeypatch, tmp_path, reply, *argv) == 1
        assert capsys.readouterr() == ("", UNRECOGNISED)


@pytest.mark.parametrize("failure", [http.client.BadStatusLine("x"), ValueError("unknown url type")])
def test_cli_names_an_unreadable_answer_without_a_traceback(tmp_path, monkeypatch, capsys, failure):
    assert _cli(monkeypatch, tmp_path, failure) == 1
    assert capsys.readouterr() == ("", "could not read a flag report from the lodge\n")


def test_cli_treats_a_refusal_as_an_error_not_a_fallback(tmp_path, monkeypatch, capsys):
    refusal = urllib.error.HTTPError("http://x/api/flags", 403, "Forbidden", Message(), io.BytesIO(b""))
    assert _cli(monkeypatch, tmp_path, refusal) == 1
    out = capsys.readouterr()
    assert out.out == "" and "403" in out.err


def test_cli_help_names_the_coverage(capsys):
    with pytest.raises(SystemExit):
        cli.main(["flags", "--help"])
    help_text = " ".join(capsys.readouterr().out.split())
    for part in ("Covers lodge-wide woltspace.json", "per-wolt, per-app or per-schedule", "come from this shell",
                 "configured in this shell", "at start are then unknown"):
        assert part in help_text


# --- the rows added for every remaining switch ---------------------------------

LEVEL_VALUES = ["prompt", "auto", "bypass", "Ask", "", None, 3600, 3600.0, 14400, 43200, 86400, 7200, 5400,
                8760 * 3600, 8761 * 3600, 60, 0, -3600, True, [], {}]


def _lodge_json(tmp_path, monkeypatch):
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    for text, _ in _configs():
        yield text
    for leaf in ("idle_timeout_seconds", "default_execution_policy"):
        for value in LEVEL_VALUES:
            yield json.dumps({"sessions": {leaf: value}})
        yield json.dumps({"sessions": None})


def test_idle_timeout_and_permission_level_parsers_match_their_readers(tmp_path, monkeypatch):
    import harnesses
    import session_expiry

    for text in _lodge_json(tmp_path, monkeypatch):
        path = tmp_path / "woltspace.json"
        path.unlink(missing_ok=True)
        if text is not None:
            path.write_text(text)
        config = fr.load_config(tmp_path)
        try:
            closes = session_expiry.get_idle_timeout() is not None
        except RecursionError:  # nested past the decoder: the reader's own crash, never closes
            closes = False
        assert (_parse("sessions.idle_timeout_seconds", config)[0] == "on") == closes, text
        try:
            level = harnesses.configured_default_level()
        except RecursionError:
            level = None
        state, _, note = _parse("sessions.default_execution_policy", config)
        assert (state, note if level else "") == (("on", f"set to {level}") if level else ("off", "")), text


ENV_READERS = {
    "WOLTSPACE_SITE_SHELL": lambda: not __import__("site_shell").shell_disabled_for_lodge(),
    "WOLTSPACE_PAGE_LODGE_CHAT": lambda: not __import__("site_shell").lodge_chat_switched_off(),
    "DEV_MODE": lambda: __import__("woltspace.container_entrypoint").container_entrypoint.is_truthy(
        os.environ.get("DEV_MODE")),
    "WOLTSPACE_ALLOW_SHARED_DATA_ROOT": lambda: __import__("woltspace.doctor").doctor._sharing_allowed(),
}
ENV_WORDS = [*WORDS, " on ", "ON", "none", "None", "t"]


@pytest.mark.parametrize("key", ENV_READERS)
def test_env_parsers_match_their_readers(monkeypatch, key):
    for word in ENV_WORDS:
        _setenv(monkeypatch, key, word)
        state, _, note = _parse(key, {} if word is None else {key: word})
        assert (state == "on") == ENV_READERS[key](), (key, word)
        assert note in fr.NOTES


def test_json_numbers_zero_and_one_switch_every_json_reader(tmp_path):
    """0 turns off and 1 turns on, like "0"/"1": config.json, cron catch_up, app public."""
    import wolfcore

    path = tmp_path / "config.json"
    env = {"WOLTSPACE_CONFIG": str(path), "PATH": os.environ.get("PATH", ""),
           "WOLTSPACE_WOLTS_DIR": str(tmp_path / "wolts")}
    layout = RuntimeLayout.from_env(env)
    for number, wolf_on, telegram_off in [(0, False, True), (1, True, False), (0.0, False, True), (2, True, True)]:
        path.write_text(json.dumps({"channels": {"wolf": {"enabled": number}, "telegram": {"enabled": number}}}))
        plans = {c.name: c.plan(layout, env) for c in channels.all_connectors(layout)}
        assert (plans["wolf"].detail != "disabled") is wolf_on, number
        assert (plans["telegram"].detail == "disabled") is telegram_off, number
    assert [wolfcore.catches_up({"catch_up": n}) for n in (0, 1, 0.0, 2)] == [False, True, False, True]
    assert [_app_field(tmp_path, "public", n) for n in (0, 1, 1.0, 2)] == [False, True, True, False]


def test_a_native_host_at_workspace_paths_keeps_update(tmp_path, monkeypatch):
    """No WOLTSPACE_ISOLATION and no container marker: native, whatever its paths."""
    from woltspace import update

    for name in ("woltspace", "wolts"):
        (tmp_path / "workspace" / name).mkdir(parents=True)
    monkeypatch.setattr(update, "CONTAINER_MARKERS", (str(tmp_path / ".dockerenv"),))
    monkeypatch.setenv("WOLTSPACE_DIR", str(tmp_path / "workspace" / "woltspace"))
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path / "workspace" / "wolts"))
    monkeypatch.delenv("WOLTSPACE_ISOLATION", raising=False)
    monkeypatch.delenv("WOLTSPACE_CONTAINER", raising=False)
    update._require_native()  # allowed: no UpdateError
    (tmp_path / ".dockerenv").touch()
    with pytest.raises(update.UpdateError):
        update._require_native()


def test_dev_mode_parser_matches_the_connector_plan_too():
    for word in ENV_WORDS:
        state, _, _ = _parse("DEV_MODE", {} if word is None else {"DEV_MODE": word})
        assert (state == "on") == channels._truthy(word or ""), word


def test_the_update_guard_reads_isolation_not_a_container_name(monkeypatch):
    from woltspace import update

    def guarded():
        try:
            update._require_native()
            return False
        except update.UpdateError:
            return True

    def markers(*present):
        monkeypatch.setattr(update, "Path", lambda p: type("P", (), {"exists": lambda self: p in present})())

    markers("/.dockerenv")
    for isolation, container, blocked in [("host", "true", False), ("host", "lodge-b", False),
                                          ("external", None, True), (None, None, True)]:
        _setenv(monkeypatch, "WOLTSPACE_ISOLATION", isolation)
        _setenv(monkeypatch, "WOLTSPACE_CONTAINER", container)
        assert guarded() == blocked, (isolation, container)  # unset: the runtime's marker answers
    monkeypatch.delenv("WOLTSPACE_ISOLATION", raising=False)
    markers("/run/.containerenv")
    assert guarded()
    assert "ENV WOLTSPACE_ISOLATION=external" in (ROOT / "container" / "Dockerfile").read_text()
    assert "WOLTSPACE_CONTAINER" not in {flag.key for flag in fr.FLAGS}


def test_backup_recipient_parser_matches_the_backup(monkeypatch):
    from woltspace import backup

    monkeypatch.setattr(backup.shutil, "which", lambda name: "/usr/bin/age")
    for word in [None, "", "   ", "age1example", " age1example "]:
        _setenv(monkeypatch, "WOLTSPACE_BACKUP_AGE_RECIPIENT", word)
        state, _, _ = _parse("WOLTSPACE_BACKUP_AGE_RECIPIENT",
                             {} if word is None else {"WOLTSPACE_BACKUP_AGE_RECIPIENT": word})
        assert (state == "on") == (backup._encryption() is not None), word


def test_starter_seed_parser_matches_the_install(tmp_path, monkeypatch):
    from server import state as server_state

    for word in [None, "", "  ", "none", "NONE", " None ", "https://example.test/seed.git", "/tmp/x"]:
        _setenv(monkeypatch, "WOLTSPACE_STARTER_SEED", word)
        lodge = tmp_path / f"lodge-{len(list(tmp_path.iterdir()))}"
        lodge.mkdir()
        monkeypatch.setattr(server_state, "WOLTS_DIR", lodge)
        installs: list = []
        server_state.install_starter_seed(installer=lambda _calls=installs, **kw: _calls.append(kw) or {})
        state, _, _ = _parse("WOLTSPACE_STARTER_SEED", {} if word is None else {"WOLTSPACE_STARTER_SEED": word})
        assert (state == "on") == bool(installs), word


# The chat connectors and the creatures: planned once at start, from config.json and the environment.
CHANNEL_CONFIGS = [None, "{not json", "[1]", {"channels": "x"}, {"channels": {}}, *(
    {"channels": {name: section}} for name in ("wolf", "vulture", "telegram", "slack", "whatsapp")
    for section in ("x", {}, {"enabled": True}, {"enabled": False}, {"enabled": "false"},
                    {"enabled": None}, {"enabled": 0}, {"enabled": [1]}))]
CHANNEL_ENV = [None, "", "1", "true", " Yes ", "on", "0", "false", "maybe"]


def _channel_plans(tmp_path, monkeypatch, config, word, key):
    path = tmp_path / "config.json"
    path.unlink(missing_ok=True)
    if config is not None:
        path.write_text(config if isinstance(config, str) else json.dumps(config))
    env = {"WOLTSPACE_CONFIG": str(path), "PATH": os.environ.get("PATH", ""),
           "WOLTSPACE_WOLTS_DIR": str(tmp_path / "wolts")}
    if word is not None:
        env[key] = word
    layout = RuntimeLayout.from_env(env)
    return {c.name: c.plan(layout, env) for c in channels.all_connectors(layout)}, env


CHANNEL_FLAGS = [flag for flag in fr.FLAGS if flag.kind == "channel"]


@pytest.mark.parametrize("flag", CHANNEL_FLAGS, ids=[flag.key for flag in CHANNEL_FLAGS])
def test_channel_parsers_match_the_connector_plan(tmp_path, monkeypatch, flag):
    name = flag.key.split(".")[1]
    for config in CHANNEL_CONFIGS:
        for word in CHANNEL_ENV:
            plans, env = _channel_plans(tmp_path, monkeypatch, config, word, flag.env)
            platform = fr.load_platform(env["WOLTSPACE_CONFIG"])
            state, _, note = fr._checked(flag, None, env, "server environment", platform)
            assert (state == "on") == (plans[name].detail != "disabled"), (name, config, word)
            assert note in fr.NOTES


def test_the_config_snapshot_keeps_only_the_switches(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"channels": {
        "telegram": {"enabled": True, "bot_token": SECRET}, "slack": {"enabled": SECRET},
        "wolf": {"enabled": [SECRET]}, "other": {"enabled": True}}, "token": SECRET}))
    kept = fr.load_platform(path)
    assert kept == {"channels": {"telegram": {"enabled": True}, "slack": {"enabled": None}, "wolf": {"enabled": None}}}
    assert fr.load_platform(tmp_path / "missing.json") == {} == fr.load_platform(tmp_path)


# Per-wolt, per-app and per-schedule values: the report shows the default; each value parser
# is pinned to the reader of one item.
ITEM_VALUES = [True, False, None, 0, 1, 2, 0.0, "plugin", "copy", "true", "False", " yes ", "off", "t",
               "telegram", "slack", "email", "", [], {}]


def _skills_delivery(tmp_path, value):
    import skills_sync

    wolt = tmp_path / "wolt-a"
    (wolt / "wolt").mkdir(parents=True, exist_ok=True)
    (wolt / "wolt" / "wolt.json").write_text(json.dumps({"skills_delivery": value}))
    return skills_sync.wolt_skills_delivery(wolt) == "plugin"


def _app_field(tmp_path, field, value):
    app = tmp_path / "app-a"
    app.mkdir(exist_ok=True)
    (app / "woltspace.json").write_text(json.dumps(
        {"name": "app-a", "port": 4100, "keeper": "wolt-a", field: value}))
    loaded = apps.load_app(app)
    return None if loaded is None else getattr(loaded, field)


def _site_shell_for(tmp_path, value):
    import site_shell

    return site_shell.shell_wanted({"shell": value}, "<html></html>")


def _catch_up(tmp_path, value):
    import wolfcore

    entry = {"name": "nightly", "schedule": "0 3 * * *", "prompt": "x", "catch_up": value}
    return wolfcore.describe(entry, "wolt-a", tmp_path, __import__("datetime").datetime(2026, 1, 1))["catch_up"]


ITEM_READERS = {
    "skills_delivery": _skills_delivery,
    "shell": _site_shell_for,
    "public": lambda tmp_path, value: _app_field(tmp_path, "public", value),
    "wolt_button": lambda tmp_path, value: _app_field(tmp_path, "wolt_button", value),
    "catch_up": _catch_up,
    "notify": lambda tmp_path, value: __import__("wolfcore").notify_channel(value) is not None,
}


@pytest.mark.parametrize("key", ITEM_READERS)
def test_item_parsers_match_one_items_reader(tmp_path, monkeypatch, key):
    monkeypatch.delenv("WOLTSPACE_SITE_SHELL", raising=False)
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
    for value in ITEM_VALUES:
        expected = ITEM_READERS[key](tmp_path, value)
        state, _, note = _parse(key, value)
        assert state == {True: "on", False: "off", None: "error"}[expected], (key, value)
        assert note in fr.NOTES


def test_item_and_build_rows_show_their_catalog_line_in_every_view(tmp_path):
    for observed in (fr.LIVE, fr.SHELL):
        rows = _rows(fr.build_report({}, {"WOLTSPACE_NODE_SUDO": "false"}, environment="x", observed=observed))
        for flag in fr.FLAGS:
            row = rows[flag.key]
            if flag.kind == "item":
                assert (row["state"], row["source"]) == (flag.parse()[0], "default")
                assert row["note"] == flag.parse()[2] and row["note"].startswith("set per ")
            elif flag.kind == "build":
                assert (row["state"], row["note"]) == ("unknown", fr.LAUNCHER_ONLY)
    lodge_only = fr.build_report({}, {}, environment="x", observed=fr.LIVE, scopes=("lodge",))
    assert {row["scope"] for row in lodge_only["rows"]} == {"lodge"}


def test_the_cli_fills_the_command_rows_from_its_own_shell(lodge, monkeypatch, capsys):
    report = _get("/api/flags").json()
    rows = _rows(report)
    assert rows["WOLTSPACE_BACKUP_AGE_RECIPIENT"]["note"] == fr.COMMAND_ONLY
    monkeypatch.setenv("WOLTSPACE_BACKUP_AGE_RECIPIENT", SECRET)
    monkeypatch.setenv("WOLTSPACE_ALLOW_SHARED_DATA_ROOT", "lodge-b")
    assert _cli(monkeypatch, lodge, report, "--json") == 0
    out = capsys.readouterr().out
    shown = _rows(json.loads(out))
    assert SECRET not in out and "lodge-b" not in out
    assert (shown["WOLTSPACE_BACKUP_AGE_RECIPIENT"]["state"], shown["WOLTSPACE_BACKUP_AGE_RECIPIENT"]["source"]) == (
        "on", "shell environment")
    assert (shown["WOLTSPACE_ALLOW_SHARED_DATA_ROOT"]["state"],
            shown["WOLTSPACE_ALLOW_SHARED_DATA_ROOT"]["note"]) == ("off", fr.NOT_RECOGNISED)
    assert shown["inbox.enabled"] == rows["inbox.enabled"]


# --- one on/off rule (flag_parse) and the readers that now share it ------------

import flag_parse  # noqa: E402 - container/lib, on sys.path through conftest

PARSE_TABLE = [  # raw, default -> (value, recognised)
    (True, False, (True, True)), (False, True, (False, True)),
    ("1", False, (True, True)), (" TRUE ", False, (True, True)), ("Yes", False, (True, True)),
    ("on", False, (True, True)), ("0", True, (False, True)), ("false", True, (False, True)),
    (" No", True, (False, True)), ("OFF", True, (False, True)),
    (None, True, (True, False)), ("", False, (False, False)), ("maybe", True, (True, False)),
    ("t", False, (False, False)), (1, False, (True, True)), (0, True, (False, True)),
    (1.0, False, (True, True)), (0.0, True, (False, True)), (2, True, (True, False)), (-1, False, (False, False)),
    (0.5, False, (False, False)),
    ([], True, (True, False)), ({}, False, (False, False)),
]


@pytest.mark.parametrize("raw, default, expected", PARSE_TABLE)
def test_the_one_on_off_rule(raw, default, expected):
    assert flag_parse.parse(raw, default) == expected
    assert flag_parse.enabled(raw, default) is expected[0]


def test_the_cli_bridge_is_the_same_module():
    from woltspace import flag_parse as bridge

    assert bridge.parse("Yes", False) == (True, True) and bridge.ON_WORDS == flag_parse.ON_WORDS
    assert bridge.switch("maybe", "false", True) == (False, "config")


def test_the_launcher_helper_follows_the_rule():
    function = re.search(r"\n(_flag_bool\(\) \{\n.*?\n\})\n", (ROOT / "woltspace").read_text(), re.DOTALL)
    assert function, "the launcher's _flag_bool moved"
    words = [raw for raw, _, _ in PARSE_TABLE if isinstance(raw, str)] + ["  yes\t", "1 0"]
    script = function.group(1) + "\n" + "".join(f"_flag_bool {shlex.quote(w)} keep\n" for w in words)
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True,
                         env={"PATH": "/usr/bin:/bin"}).stdout.split()
    expected = [{True: "true", False: "false"}[value] if said else "keep"
                for value, said in (flag_parse.parse(w, False) for w in words)]
    assert out == expected


@pytest.mark.parametrize("dotenv, environ, config, on", [
    ({"ENABLE_TELEGRAM_BOT": "1"}, {}, None, True),           # was off: only "true" counted
    ({"ENABLE_TELEGRAM_BOT": "TRUE"}, {}, None, True),
    ({}, {}, {"enabled": True, "token": "t"}, True),          # was off: config.json ignored
    ({"ENABLE_TELEGRAM_BOT": "false"}, {}, {"enabled": True, "token": "t"}, False),
    ({}, {"ENABLE_TELEGRAM_BOT": "no"}, {"enabled": True}, False),
    ({"ENABLE_TELEGRAM_BOT": "true"}, {}, {"enabled": "false"}, True),
    ({}, {}, {"enabled": "false", "token": "t"}, False),
])
def test_onboarding_sees_telegram_as_the_connector_does(tmp_path, monkeypatch, dotenv, environ, config, on):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"channels": {"telegram": config}} if config else {}))
    monkeypatch.setenv("WOLTSPACE_CONFIG", str(path))
    for key in ("ENABLE_TELEGRAM_BOT", "TELEGRAM_BOT_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    for key, value in environ.items():
        monkeypatch.setenv(key, value)
    token = {} if config and config.get("token") else {"TELEGRAM_BOT_TOKEN": "t"}
    assert app_module._telegram_configured({**dotenv, **token}) is on
    assert app_module._telegram_configured(dotenv) is (on and bool(config and config.get("token")))


@pytest.mark.parametrize("word, refused", [("false", True), (" Off ", True), ("0", True),
                                           ("", False), ("maybe", False), ("true", False)])
def test_whatsapp_setup_refuses_only_an_off_value(tmp_path, monkeypatch, word, refused):
    from woltspace import whatsapp_setup

    layout = RuntimeLayout(tmp_path / "w", ROOT, "127.0.0.1", 7798, "host")
    layout.platform_state.mkdir(parents=True)
    monkeypatch.setattr(whatsapp_setup.sys, "stdin", type("T", (), {"isatty": lambda self: True})())
    monkeypatch.setattr(whatsapp_setup, "inspect_instance", lambda _: {"state": "healthy", "health": {}})
    monkeypatch.setenv("ENABLE_WHATSAPP_AGENT", word)
    monkeypatch.delenv("WOLTSPACE_CONFIG", raising=False)

    def stop(_):
        raise KeyboardInterrupt  # past the switch check: the key prompt

    monkeypatch.setattr(whatsapp_setup.getpass, "getpass", stop)
    with pytest.raises(whatsapp_setup.SetupError if refused else KeyboardInterrupt):
        whatsapp_setup.configure(layout)


@pytest.mark.parametrize("public, accepted", [(False, True), ("false", True), ("off", True),
                                              (True, False), ("true", False), ("maybe", False), (None, False)])
def test_a_seed_app_must_be_explicitly_not_public(tmp_path, public, accepted):
    import test_seed  # ty: ignore[import-not-found]

    from woltspace import seed

    source = tmp_path / "source"
    test_seed.make_wolt(source)
    test_seed.make_app(source)
    package = tmp_path / "package"
    seed.create_seed(wolts_dir=source, output=package, name="starter-colony", wolt_names=["raccoon"],
                     app_names=["tiny-app"])
    manifest = package / "apps" / "tiny-app" / "woltspace.json"
    data = json.loads(manifest.read_text())
    if public is None:
        data.pop("public")
    else:
        data["public"] = public
    manifest.write_text(json.dumps(data))
    if accepted:
        seed.inspect_seed(package)
    else:
        with pytest.raises(seed.SeedError, match="live deployment state"):
            seed.inspect_seed(package)
