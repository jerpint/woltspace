"""WOLTSPACE_PUBLIC_TUNNEL: every reader reports the decision the server makes.

The server (server/tunnel.py start_tunnel) is the oracle: it starts a tunnel
when the variable it is handed is "true", case aside. The launcher resolves the
value once (exported variable, even empty > the lodge's .env > the runtime
default) and hands the server an explicit "true" or "false". The native status
(lifecycle.tunnel_settings), the container entrypoint's report and the bash
launcher's status line must all agree with it.

No real cloudflared: the tunnel launch is a recording test double.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

import pytest

from server import tunnel as st
from woltspace import container_entrypoint as boot
from woltspace import tunnel_flag
from woltspace.layout import RuntimeLayout
from woltspace.lifecycle import tunnel_settings
from woltspace.supervisor import Supervisor

ROOT = Path(__file__).resolve().parent.parent
KEY = "WOLTSPACE_PUBLIC_TUNNEL"
RUNTIME_ENV_KEYS = (
    "WOLTSPACE_WOLTS_DIR", "WOLTS_DIR", "WOLTSPACE_WOLT_DIR", "WOLT_DIR",
    "WOLTSPACE_DIR", "WOLTSPACE_ISOLATION", "WOLTSPACE_HOST", "WOLTSPACE_INSTANCE_ID",
    KEY, "WOLTSPACE_ENTRYPOINT", "PORT", "CLOUDFLARE_TUNNEL_TOKEN", "CLOUDFLARE_TUNNEL_URL",
)
ABSENT = None
# Values as they reach a process environment or a .env line.
VALUES = (ABSENT, "", "true", "True", "TRUE", "false", "False", "yes", "1", "on", " true")


@pytest.fixture(autouse=True)
def isolated_runtime_env():
    """prepare() writes os.environ directly: snapshot and restore by hand."""
    snapshot = {key: os.environ.get(key) for key in RUNTIME_ENV_KEYS}
    for key in RUNTIME_ENV_KEYS:
        os.environ.pop(key, None)
    try:
        yield
    finally:
        for key, value in snapshot.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _lodge(tmp_path: Path, file_value: str | None) -> Path:
    wolts = tmp_path / "wolts"
    wolts.mkdir()
    if file_value is not None:
        (wolts / ".env").write_text(f"{KEY}={file_value}\n")
    return wolts


def _server_starts_tunnel(monkeypatch, tmp_path: Path) -> bool:
    """The oracle: run the server's own boot decision with a launch double."""
    launched = []
    monkeypatch.setattr(st, "SPACE_PLATFORM_DIR", tmp_path / "platform")
    monkeypatch.setattr(st, "TUNNEL_STATE_FILE", tmp_path / "platform" / "tunnel.json")
    monkeypatch.setattr(st, "_stop", threading.Event())
    monkeypatch.setattr(st, "_watcher", None)
    monkeypatch.setattr(st, "_launch", lambda: launched.append(True) or True)
    monkeypatch.setattr(st, "_supervise", lambda up: None)
    st.start_tunnel()
    if st._watcher is not None:
        st._watcher.join(timeout=5)
    return bool(launched)


def _bash_launcher(env_file: Path, host: str | None = None) -> tuple[str, str]:
    """Run the launcher's own _tunnel_enabled function, cut from the script.

    `host` is the key's value in the launcher's own environment (None: unset),
    which docker consults for a bare key in the env file.
    """
    script = (ROOT / "woltspace").read_text()
    helper = re.search(r"^_env_file_value\(\) \{\n.*?^\}\n", script, re.MULTILINE | re.DOTALL)
    match = re.search(r"^_tunnel_enabled\(\) \{\n.*?^\}\n", script, re.MULTILINE | re.DOTALL)
    assert helper is not None and match is not None, "the launcher lost _env_file_value/_tunnel_enabled"
    result = subprocess.run(
        ["bash", "-c", helper.group(0) + match.group(0) + '_tunnel_enabled "$1"', "_", str(env_file)],
        capture_output=True, text=True, timeout=10, check=False,
        env={"PATH": os.defpath} | ({KEY: host} if host is not None else {}),
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip(), result.stderr


def _docker_env_file(text: str, host: str | None) -> dict[str, str]:
    """What `docker run --env-file` exports, after docker/cli pkg/kvfile:
    a BOM on the first line and leading whitespace are dropped, blank and `#`
    lines are skipped, KEY=value is taken as written (trailing text kept), a
    bare KEY is looked up in the caller's environment and left unset when it
    has none, and a later line wins."""
    env = {}
    for number, raw in enumerate(text.splitlines()):
        entry = (raw.removeprefix("\ufeff") if number == 0 else raw).lstrip()
        if not entry or entry.startswith("#"):
            continue
        key, assigned, value = entry.partition("=")
        if assigned:
            env[key] = value
        elif key == KEY and host is not None:
            env[key] = host
    return env


def _quiet_report(monkeypatch):
    monkeypatch.setattr(boot, "report_tunnel_url", lambda wolts_dir: None)


# ---------------------------------------------------------------------------
# The rule
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("value, decision", [
    ("true", (True, True)), ("True", (True, True)), ("TRUE", (True, True)),
    ("false", (False, True)), ("FALSE", (False, True)), ("", (False, True)),
    ("yes", (False, False)), ("1", (False, False)), (" true", (False, False)),
])
def test_one_rule(value, decision):
    assert tunnel_flag.parse(value) == decision


# ---------------------------------------------------------------------------
# Native: server, supervisor and status agree
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("exported", VALUES)
@pytest.mark.parametrize("in_file", VALUES)
def test_native_status_reports_the_servers_decision(tmp_path, monkeypatch, exported, in_file):
    wolts = _lodge(tmp_path, in_file)
    if exported is not ABSENT:
        os.environ[KEY] = exported
    layout = RuntimeLayout(wolts, ROOT, isolation="host")
    status = tunnel_settings(layout)["enabled"]

    Supervisor(layout).prepare()

    assert os.environ[KEY] in ("true", "false")  # explicit: the server's fallback never runs
    assert status is _server_starts_tunnel(monkeypatch, tmp_path)
    # the file value as the lodge's .env parser reads it (it trims spaces)
    chosen = exported if exported is not ABSENT else tunnel_flag.file_value(wolts / ".env")
    assert status is ((chosen or "").lower() == "true")


def test_native_default_with_the_key_in_neither_source_is_off(tmp_path, monkeypatch):
    layout = RuntimeLayout(_lodge(tmp_path, ABSENT), ROOT, isolation="host")
    assert tunnel_settings(layout)["enabled"] is False
    Supervisor(layout).prepare()
    assert os.environ[KEY] == "false"
    assert _server_starts_tunnel(monkeypatch, tmp_path) is False


@pytest.mark.parametrize("exported", ["false", "", "FALSE"])
def test_an_explicit_false_or_empty_export_beats_a_true_file(tmp_path, monkeypatch, exported):
    os.environ[KEY] = exported
    layout = RuntimeLayout(_lodge(tmp_path, "true"), ROOT, isolation="host")
    assert tunnel_settings(layout)["enabled"] is False
    Supervisor(layout).prepare()
    assert os.environ[KEY] == "false"
    assert _server_starts_tunnel(monkeypatch, tmp_path) is False


def test_an_unrecognised_value_is_off_with_a_warning_that_hides_it(tmp_path, monkeypatch, capsys):
    os.environ[KEY] = "maybe-private-text"
    layout = RuntimeLayout(_lodge(tmp_path, "true"), ROOT, isolation="host")
    Supervisor(layout).prepare()
    out = capsys.readouterr().out
    assert tunnel_flag.WARNING in out and "maybe-private-text" not in out
    assert os.environ[KEY] == "false"
    assert _server_starts_tunnel(monkeypatch, tmp_path) is False


def test_native_end_to_end_with_true_only_in_the_lodge_env(tmp_path):
    """The normal native serve path in a fresh process: the parent exports no
    tunnel key, the lodge's .env says true. The server must be handed an
    explicit "true", take its enabled branch and call the tunnel launcher (a
    local double here), and `woltspace status` must say enabled too."""
    wolts = _lodge(tmp_path, "true")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WOLTS_", "WOLTSPACE_", "WOLT_"))}
    env.pop("CLOUDFLARE_TUNNEL_TOKEN", None)
    env.pop("CLOUDFLARE_TUNNEL_URL", None)
    env.update({"PYTHONPATH": str(ROOT / "src"), "WOLTSPACE_WOLTS_DIR": str(wolts),
                "WOLTSPACE_DIR": str(ROOT), "WOLTSPACE_ISOLATION": "host"})
    assert KEY not in env
    probe = textwrap.dedent("""
        import json, os
        from woltspace.layout import RuntimeLayout
        from woltspace.lifecycle import tunnel_settings
        from woltspace.supervisor import Supervisor
        layout = RuntimeLayout.from_env()
        status = tunnel_settings(layout)["enabled"]
        Supervisor(layout).prepare()
        handed = os.environ.get("WOLTSPACE_PUBLIC_TUNNEL")
        from server import tunnel
        tunnel._import_lib()
        import tunnel as lib
        calls = []
        def double(port, host_header, log_path):
            calls.append(port)
            return {"pid": None, "url": "https://double.invalid"}
        lib.start_cloudflared = double
        tunnel._supervise = lambda up: None
        tunnel.start_tunnel()
        tunnel._watcher.join(timeout=5)
        print(json.dumps({"status": status, "handed": handed, "calls": calls,
                          "url": tunnel.get_tunnel_url()}))
    """)
    result = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True,
                            env=env, cwd=str(tmp_path), timeout=120, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload == {"status": True, "handed": "true", "calls": [7777],
                       "url": "https://double.invalid"}


# ---------------------------------------------------------------------------
# Container: bash launcher, entrypoint report, supervisor and server agree
# ---------------------------------------------------------------------------

# Container values come from docker --env-file: raw, no quote stripping.
CONTAINER_VALUES = VALUES + ('"true"',)


@pytest.mark.parametrize("in_file", CONTAINER_VALUES)
def test_container_readers_report_the_servers_decision(tmp_path, monkeypatch, in_file):
    wolts = _lodge(tmp_path, in_file)
    launcher, warned = _bash_launcher(wolts / ".env")
    unrecognised = in_file is not ABSENT and not tunnel_flag.parse(in_file)[1]
    assert ("not true, false or empty" in warned) is unrecognised
    # docker --env-file hands each line to the container's process environment
    if in_file is not ABSENT:
        os.environ[KEY] = in_file
    os.environ["WOLTSPACE_ENTRYPOINT"] = "1"
    _quiet_report(monkeypatch)
    reported = boot.start_tunnel_report(wolts, dict(os.environ)) is not None

    Supervisor(RuntimeLayout(wolts, ROOT, isolation="external")).prepare()

    assert os.environ[KEY] in ("true", "false")
    server = _server_starts_tunnel(monkeypatch, tmp_path)
    assert reported is server
    assert (launcher == "true") is server
    assert server is (in_file is ABSENT or in_file.lower() == "true")


@pytest.mark.parametrize("text, host", [
    (f"  {KEY}=false\n", None),
    (f"\t{KEY}=false\n", None),
    (f"   {KEY}=True\n", None),
    (f"  {KEY}=maybe\n", None),
    (f"# {KEY}=false\n", None),
    (f"#{KEY}=false\n  # {KEY}=false\n", None),
    (f"{KEY}\n", "false"),
    (f"  {KEY}\n", "false"),
    (f"{KEY}\n", "TRUE"),
    (f"{KEY}\n", ""),
    (f"{KEY}\n", "yes"),
    (f"{KEY}\n", None),
    (f"{KEY}=false\r\n", None),
    (f"\ufeff{KEY}=false\n", None),
    (f"{KEY}=false ", None),
    (f"{KEY}=true\n\n  {KEY}=false\n", None),
    (f"{KEY}=false\n{KEY}\n", "true"),
    (f"{KEY}=false\n{KEY}\n", None),
    (f'{KEY}="true"\n', None),  # quotes are kept: unrecognised, off
])
@pytest.mark.parametrize("route", ["external env file", "data root"])
def test_container_readers_follow_dockers_env_file_parsing(tmp_path, monkeypatch, text, host, route):
    """The launcher reads the env file the way docker does, so its status
    matches the value the container (and so the server) actually gets. Only an
    external file goes through docker; the entrypoint reads the data root's
    .env the same way, but without the launching shell for a bare key."""
    wolts = tmp_path / "wolts"
    wolts.mkdir()
    (wolts / ".env").write_bytes(text.encode())
    if route == "data root":
        host = None  # _show_url judges it with the key unset, as the container sees it
        boot._load_lodge_env(wolts)
        exported = {KEY: os.environ[KEY]} if KEY in os.environ else {}
        assert exported == _docker_env_file(text, None)
    else:
        exported = _docker_env_file(text, host)
        os.environ.update(exported)
    launcher, warned = _bash_launcher(wolts / ".env", host)
    os.environ["WOLTSPACE_ENTRYPOINT"] = "1"
    _quiet_report(monkeypatch)
    reported = boot.start_tunnel_report(wolts, dict(os.environ)) is not None

    Supervisor(RuntimeLayout(wolts, ROOT, isolation="external")).prepare()

    server = _server_starts_tunnel(monkeypatch, tmp_path)
    assert reported is server
    assert (launcher == "true") is server
    if KEY in exported:
        assert server is (exported[KEY].lower() == "true")
        unrecognised = not tunnel_flag.parse(exported[KEY])[1]
        assert ("not true, false or empty" in warned) is unrecognised
    else:
        assert server is True and warned == ""


def test_container_default_with_the_key_in_neither_source_is_on(tmp_path, monkeypatch):
    wolts = _lodge(tmp_path, ABSENT)
    assert _bash_launcher(wolts / ".env")[0] == "true"
    _quiet_report(monkeypatch)
    assert boot.start_tunnel_report(wolts, {}) is not None
    os.environ["WOLTSPACE_ENTRYPOINT"] = "1"
    Supervisor(RuntimeLayout(wolts, ROOT, isolation="external")).prepare()
    assert os.environ[KEY] == "true"
    assert _server_starts_tunnel(monkeypatch, tmp_path) is True


def test_a_server_started_without_the_key_stays_off(tmp_path, monkeypatch):
    assert KEY not in os.environ  # no launcher in front: nothing hands it "true"
    assert _server_starts_tunnel(monkeypatch, tmp_path) is False


def test_the_entrypoint_hears_True_the_way_the_server_does(tmp_path, monkeypatch, capsys):
    """Before: "True" started the server's tunnel while the container said disabled."""
    _quiet_report(monkeypatch)
    assert boot.start_tunnel_report(tmp_path, {KEY: "True"}) is not None
    assert "tunnel disabled" not in capsys.readouterr().out


@pytest.mark.parametrize("exported", ["false", ""])
def test_the_entrypoint_lets_an_explicit_off_beat_a_true_file(tmp_path, monkeypatch, capsys, exported):
    wolts = _lodge(tmp_path, "true")
    _quiet_report(monkeypatch)
    assert boot.start_tunnel_report(wolts, {KEY: exported}) is None
    assert "tunnel disabled" in capsys.readouterr().out


def test_the_entrypoint_reads_the_lodge_env_when_nothing_is_exported(tmp_path, monkeypatch, capsys):
    wolts = _lodge(tmp_path, "false")
    _quiet_report(monkeypatch)
    assert boot.start_tunnel_report(wolts, {}) is None
    assert "tunnel disabled" in capsys.readouterr().out


def test_the_container_guest_override_stays_off(tmp_path, monkeypatch):
    wolts = _lodge(tmp_path, "true")
    os.environ[KEY] = "true"
    Supervisor(RuntimeLayout(wolts, ROOT, isolation="external")).prepare()  # no WOLTSPACE_ENTRYPOINT
    assert os.environ[KEY] == "false"
    assert _server_starts_tunnel(monkeypatch, tmp_path) is False


def test_launcher_warning_hides_the_value_and_the_last_line_wins(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(f"{KEY}=private-word\n")
    decision, err = _bash_launcher(env_file)
    assert decision == "false" and "not true, false or empty" in err and "private-word" not in err
    env_file.write_text(f"{KEY}=false\n{KEY}=TRUE\n")  # docker keeps the last
    assert _bash_launcher(env_file)[0] == "true"
