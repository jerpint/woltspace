"""The flag registry: each parser against the reader it mirrors, the one report
behind Settings and `woltspace flags`, and the guard on new direct flag reads."""

from __future__ import annotations

import asyncio
import http.client
import importlib
import io
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

import apps
import conversation_log
import flag_registry as fr
import httpx
import inbox
import pytest
import team_roster

from server import app as app_module
from server import teams_owner
from server import tunnel as server_tunnel
from woltspace import cli, container_entrypoint, lifecycle, session_archive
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
    for section in ("inbox", "teams", "conversation_log", "sessions"):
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
    ("sessions.archive", session_archive.enabled),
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
    try:
        for word in WORDS:
            _setenv(monkeypatch, "WOLTSPACE_SHARING_ENABLED", word)
            importlib.reload(apps)
            environ = {} if word is None else {"WOLTSPACE_SHARING_ENABLED": word}
            state, _, note = _parse("WOLTSPACE_SHARING_ENABLED", environ)
            assert (state == "on") == apps.SHARING_ENABLED, word
            assert ("ambiguous" in note) == (word in ("", "maybe", " 0")), word
    finally:
        monkeypatch.undo()
        importlib.reload(apps)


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
    """The bash launcher's own two lines, cut from the script and run."""
    text = (ROOT / "woltspace").read_text()
    lines = re.search(r"\n(\s*tunnel_enabled=\$\(grep '\^WOLTSPACE_PUBLIC_TUNNEL=.*\n\s*tunnel_enabled=.*)\n", text)
    env_file = tmp_path / "launcher.env"
    env_file.write_text("" if value is None else f"WOLTSPACE_PUBLIC_TUNNEL={value}\n")
    assert lines, "the launcher's tunnel lines moved"
    script = f'env_file="{env_file}"\n{lines.group(1)}\nprintf %s "$tunnel_enabled"'
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True).stdout == "true"


def test_tunnel_row_follows_the_server_and_flags_reader_disagreement(monkeypatch, tmp_path):
    for value in TUNNEL:
        environ = {} if value is None else {"WOLTSPACE_PUBLIC_TUNNEL": value}
        state, _, note = _parse("WOLTSPACE_PUBLIC_TUNNEL", environ)
        server = _server_starts_tunnel(monkeypatch, tmp_path, value)
        assert (state == "on") == server, value
        layout = RuntimeLayout(wolts_dir=tmp_path, install_root=ROOT, host="127.0.0.1", port=7777,
                               isolation="external")
        monkeypatch.setattr(container_entrypoint.threading, "Thread", lambda **_: SimpleNamespace(start=dict))
        adapters = {
            "entrypoint": container_entrypoint.start_tunnel_report(tmp_path, environ) is not None,
            "lifecycle": lifecycle.tunnel_settings(layout)["enabled"],
            "launcher": _launcher_says_on(tmp_path, value),
        }
        if any(on != server for on in adapters.values()):
            assert note.startswith("ambiguous"), (value, adapters)
        assert "setting, not tunnel health" in note or note.startswith("ambiguous")
        assert value in (None, "") or value not in note.replace("true or false", "")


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
        "WOLTSPACE_SHARING_ENABLED", "WOLTSPACE_TEAMS_OWNER_HOST", "WOLTSPACE_PUBLIC_TUNNEL"]


def test_scope_is_applied_before_any_flag_is_read(monkeypatch):
    def leak(_):
        raise AssertionError("an out-of-scope flag was read")

    wolt_flag = fr.Flag("wolt.secret", "Per-wolt", "config", "each use", "x", leak, scope="wolt")
    monkeypatch.setattr(fr, "FLAGS", (*fr.FLAGS, wolt_flag))
    report = fr.build_report({}, {}, environment="server environment", observed=fr.LIVE)
    assert "wolt.secret" not in _rows(report)
    assert fr.build_report({}, {}, environment="x", observed=fr.LIVE, scopes=())["rows"] == []


def test_the_boot_snapshot_keeps_only_the_boot_time_flags():
    at_start = {flag.key for flag in fr.FLAGS if flag.kind == "env" and flag.read == "at start"}
    assert set(app_module._BOOT_FLAG_KEYS) == at_start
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
real = fr.FLAGS[-1]
fr.FLAGS = (*(fr.Flag(f"k{i}", "t", "config", "each use", "x", parse) for i, parse in enumerate(bad)), real)
print(json.dumps(fr.build_report({}, {}, environment="server environment", observed=fr.LIVE)))
"""
    result = subprocess.run([sys.executable, "-O", "-c", script], capture_output=True, text=True, check=True,
                            env={"PYTHONPATH": str(ROOT / "container" / "lib"), "PATH": "/usr/bin:/bin"})
    rows = json.loads(result.stdout)["rows"]  # unhashable or non-text parts, a raise, a short tuple
    assert len(rows) == 8
    for row in rows[:7]:
        assert (row["state"], row["source"], row["note"]) == ("unknown", "report error", fr.REPORT_ERROR)
    assert (rows[7]["flag"], rows[7]["state"]) == ("WOLTSPACE_PUBLIC_TUNNEL", "on")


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
    for part in ("Covers lodge-wide woltspace.json", "per-wolt, per-app or per-schedule",
                 "configured in this shell", "at start are then unknown"):
        assert part in help_text
