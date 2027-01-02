import argparse
import json
import subprocess

import pytest

from woltspace import update as updater


def completed(argv, code=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(argv, code, stdout, stderr)


def metadata(*versions, yanked=()):
    return {"releases": {v: [{"yanked": v in yanked}] for v in versions}}


@pytest.fixture
def native(monkeypatch):
    monkeypatch.delenv("WOLTSPACE_CONTAINER", raising=False)
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "host")
    monkeypatch.setattr(updater, "__version__", "0.5.11")
    monkeypatch.setattr(updater.shutil, "which", lambda name: "/tools/woltspace")


def args(**overrides):
    values = {"check": False, "version": "", "pre": False, "yes": True, "json": True}
    values.update(overrides)
    return argparse.Namespace(**values)


def receipt(argv):
    assert argv == ["uv", "tool", "list", "--show-version-specifiers"]
    return completed(argv, stdout="woltspace v0.5.11 [required: woltspace==0.5.11]\n- woltspace\n")


@pytest.mark.parametrize(
    ("published", "expected", "available"),
    [(("0.5.10", "0.5.11", "0.5.12"), "0.5.12", True), (("0.5.10", "0.5.11"), "0.5.11", False)],
)
def test_check_only_and_up_to_date(native, monkeypatch, capsys, published, expected, available):
    calls = []
    monkeypatch.setattr(updater, "_pypi", lambda: metadata(*published))
    monkeypatch.setattr(updater, "_run", lambda argv: calls.append(argv) or receipt(argv))
    assert updater.update(args(check=True)) == 0
    payload = json.loads(capsys.readouterr().out)
    assert (payload["target"], payload["update_available"]) == (expected, available)
    assert calls == [["uv", "tool", "list", "--show-version-specifiers"]]


def test_exact_version(native, monkeypatch, capsys):
    monkeypatch.setattr(updater, "_pypi", lambda: metadata("0.5.11", "0.5.13"))
    monkeypatch.setattr(updater, "_run", receipt)
    assert updater.update(args(check=True, version="0.5.13")) == 0
    assert json.loads(capsys.readouterr().out)["target"] == "0.5.13"


def test_pre_release_selected_and_installed_with_uv_flag(native, monkeypatch):
    calls = []
    statuses = iter([{"state": "stopped"}, {"state": "stopped"}])

    def run(argv):
        calls.append(argv)
        if argv[0] == "uv" and argv[1:3] == ["tool", "list"]: return receipt(argv)
        if argv[-2:] == ["status", "--json"]: return completed(argv, stdout=json.dumps(next(statuses)))
        if argv[-1] == "--version": return completed(argv, stdout="woltspace 0.5.12rc1\n")
        return completed(argv)

    monkeypatch.setattr(updater, "_pypi", lambda: metadata("0.5.11", "0.5.12rc1"))
    monkeypatch.setattr(updater, "_run", run)
    assert updater.update(args(pre=True)) == 0
    assert ["uv", "tool", "install", "--force", "woltspace==0.5.12rc1", "--prerelease", "allow"] in calls


@pytest.mark.parametrize(("arguments", "published", "error"), [({"version": "0.5.10", "check": True}, ("0.5.10",), "downgrade"), ({"version": "0.5.12", "check": True}, ("0.5.12",), "yanked")])
def test_downgrade_and_yanked_refused(native, monkeypatch, capsys, arguments, published, error):
    monkeypatch.setattr(updater, "_pypi", lambda: metadata(*published, yanked=published if error == "yanked" else ()))
    monkeypatch.setattr(updater, "_run", receipt)
    assert updater.update(args(**arguments)) == 1
    assert error in json.loads(capsys.readouterr().out)["error"]


# Implicit targets stay on the installed X.Y line; a newer line is only reported.
@pytest.mark.parametrize(
    ("installed", "published", "pre", "target", "newer_line"),
    [
        ("0.5.11", ("0.5.11", "0.5.12", "0.6.0rc1", "0.6.0"), False, "0.5.12", "0.6.0"),
        ("0.5.11", ("0.5.11", "0.5.12", "0.5.13rc1", "0.6.0rc1"), True, "0.5.13rc1", None),
        ("0.5.11", ("0.5.11", "0.6.0", "0.7.1"), False, "0.5.11", "0.7.1"),
        ("0.5.11", ("0.6.0",), True, "0.5.11", "0.6.0"),
        ("0.6.0rc1", ("0.5.12", "0.6.0rc1", "0.6.0"), False, "0.6.0", None),
        ("0.6.1rc1", ("0.6.0",), False, "0.6.1rc1", None),
    ],
)
def test_implicit_target_stays_on_the_installed_line(native, monkeypatch, capsys, installed, published, pre, target, newer_line):
    monkeypatch.setattr(updater, "__version__", installed)
    monkeypatch.setattr(updater, "_pypi", lambda: metadata(*published))
    monkeypatch.setattr(updater, "_run", lambda argv: completed(argv, stdout=f"woltspace v{installed}\n"))
    assert updater.update(args(check=True, pre=pre)) == 0
    payload = json.loads(capsys.readouterr().out)
    assert (payload["target"], payload["newer_line"]) == (target, newer_line)
    assert payload["update_available"] is (target != installed)


def test_yes_installs_the_same_line_patch_not_the_newer_line(native, monkeypatch):
    calls = []
    monkeypatch.setattr(updater, "_pypi", lambda: metadata("0.5.11", "0.5.12", "0.6.0rc1", "0.6.0"))
    monkeypatch.setattr(updater, "_run", lifecycle_run(calls))
    assert updater.update(args(yes=True)) == 0
    assert [c for c in calls if c[:3] == ["uv", "tool", "install"]] == [["uv", "tool", "install", "--force", "woltspace==0.5.12"]]


def test_up_to_date_text_names_the_newer_line(native, monkeypatch, capsys):
    monkeypatch.setattr(updater, "_pypi", lambda: metadata("0.5.11", "0.6.0"))
    monkeypatch.setattr(updater, "_run", receipt)
    assert updater.update(args(check=True, json=False)) == 0
    assert capsys.readouterr().out.strip() == (
        "installed 0.5.11; target 0.5.11; up to date; 0.6.0 is a new release line: read "
        "https://github.com/jerpint/woltspace/releases/tag/v0.6.0 and opt in with --version 0.6.0")


def test_exact_version_crosses_the_line_and_the_prompt_says_so(native, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(updater, "_pypi", lambda: metadata("0.5.11", "0.6.0"))
    monkeypatch.setattr(updater, "_run", lifecycle_run(calls))
    monkeypatch.setattr("builtins.input", lambda: "n")
    assert updater.update(args(version="0.6.0", yes=False)) == 1
    assert "crosses release line 0.5 -> 0.6" in capsys.readouterr().err
    assert not [c for c in calls if c[:3] == ["uv", "tool", "install"]]
    monkeypatch.setattr(updater, "_run", receipt)
    assert updater.update(args(check=True, version="0.6.0")) == 0
    assert json.loads(capsys.readouterr().out)["update_available"] is True


def test_non_uv_install_refused(native, monkeypatch, capsys):
    monkeypatch.setattr(updater, "_run", lambda argv: completed(argv, stdout="ruff v0.8.0\n"))
    assert updater.update(args(check=True)) == 1
    assert "not a uv-managed" in json.loads(capsys.readouterr().out)["error"]


def test_custom_uv_source_refused(native, monkeypatch, capsys):
    monkeypatch.setattr(updater, "_run", lambda argv: completed(argv, stdout="woltspace v0.5.11 [required: woltspace @ git+https://example.test/repo]\n"))
    assert updater.update(args(check=True)) == 1
    assert "custom source" in json.loads(capsys.readouterr().out)["error"]


def test_container_refused(monkeypatch, capsys):
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "external")
    assert updater.update(args(check=True)) == 1
    assert "host tooling" in json.loads(capsys.readouterr().out)["error"]


def test_false_container_flag_does_not_block_native(native, monkeypatch):
    monkeypatch.setenv("WOLTSPACE_CONTAINER", "false")
    monkeypatch.setattr(updater, "_pypi", lambda: metadata("0.5.11"))
    monkeypatch.setattr(updater, "_run", receipt)
    assert updater.update(args(check=True)) == 0


def lifecycle_run(calls, *, fail_install=False, initially_running=True):
    statuses = iter(([{"state": "healthy", "endpoint": "http://127.0.0.1:7778", "owner": {"pid": 1, "host": "127.0.0.1"}, "connectors": []}, {"state": "stopped"}, {"state": "healthy", "connectors": []}] if initially_running else [{"state": "stopped"}, {"state": "stopped"}]))
    def run(argv):
        calls.append(argv)
        if argv[0] == "uv" and argv[1:3] == ["tool", "list"]: return receipt(argv)
        if argv[-2:] == ["status", "--json"]: return completed(argv, stdout=json.dumps(next(statuses)))
        if argv[-1] == "--version": return completed(argv, stdout="woltspace 0.5.12\n")
        if argv[:4] == ["uv", "tool", "install", "--force"]: return completed(argv, 1 if fail_install else 0, stderr="install broke" if fail_install else "")
        return completed(argv)
    return run


def test_running_lodge_stop_install_start_order(native, monkeypatch):
    calls = []
    monkeypatch.setattr(updater, "_pypi", lambda: metadata("0.5.12"))
    monkeypatch.setattr(updater, "_run", lifecycle_run(calls))
    assert updater.update(args()) == 0
    actions = [c for c in calls if c[-1:] == ["stop"] or c[1:2] == ["start"] or c[:4] == ["uv", "tool", "install", "--force"]]
    assert actions == [["/tools/woltspace", "stop"], ["uv", "tool", "install", "--force", "woltspace==0.5.12"], ["/tools/woltspace", "start", "--host", "127.0.0.1", "--port", "7778"]]


def test_install_failure_still_restarts_and_fails(native, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(updater, "_pypi", lambda: metadata("0.5.12"))
    monkeypatch.setattr(updater, "_run", lifecycle_run(calls, fail_install=True))
    assert updater.update(args()) == 1
    assert ["/tools/woltspace", "start", "--host", "127.0.0.1", "--port", "7778"] in calls
    assert "install broke" in json.loads(capsys.readouterr().out)["error"]


def test_stopped_lodge_not_started(native, monkeypatch):
    calls = []
    monkeypatch.setattr(updater, "_pypi", lambda: metadata("0.5.12"))
    monkeypatch.setattr(updater, "_run", lifecycle_run(calls, initially_running=False))
    assert updater.update(args()) == 0
    assert ["/tools/woltspace", "start"] not in calls
    assert ["/tools/woltspace", "stop"] not in calls


def test_uv_tool_bin_wins_over_path(native, monkeypatch):
    calls = []
    uv_executable = "/managed/bin/woltspace"
    monkeypatch.setattr(updater.Path, "is_file", lambda path: str(path) == uv_executable)
    monkeypatch.setattr(updater.shutil, "which", lambda name: "/shadowing/woltspace")

    def run(argv):
        calls.append(argv)
        if argv == ["uv", "tool", "list", "--show-version-specifiers"]: return receipt(argv)
        if argv == ["uv", "tool", "dir", "--bin"]: return completed(argv, stdout="/managed/bin\n")
        if argv[-2:] == ["status", "--json"]: return completed(argv, stdout=json.dumps({"state": "stopped"}))
        if argv[-1] == "--version": return completed(argv, stdout="woltspace 0.5.12\n")
        return completed(argv)

    monkeypatch.setattr(updater, "_pypi", lambda: metadata("0.5.12"))
    monkeypatch.setattr(updater, "_run", run)
    assert updater.update(args()) == 0
    assert [uv_executable, "status", "--json"] in calls
    assert [uv_executable, "--version"] in calls
    assert all(call[0] != "/shadowing/woltspace" for call in calls)


def restart_run(calls, *, start_code=0, after=None):
    statuses = iter([
        {"state": "healthy", "endpoint": "http://127.0.0.1:7778", "owner": {"pid": 1, "host": "127.0.0.1"}, "connectors": [{"name": "telegram", "state": "running"}]},
        {"state": "stopped"},
        after or {"state": "healthy", "connectors": [{"name": "telegram", "state": "running"}]},
    ])

    def run(argv):
        calls.append(argv)
        if argv[-2:] == ["status", "--json"]: return completed(argv, stdout=json.dumps(next(statuses)))
        if argv[1:2] == ["start"]: return completed(argv, start_code, stderr="port busy" if start_code else "")
        return completed(argv)
    return run


def test_restart_stops_then_starts_on_same_address(native, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(updater, "_run", restart_run(calls))
    assert updater.restart(argparse.Namespace(json=True)) == 0
    actions = [c for c in calls if c[1:2] in (["stop"], ["start"])]
    assert actions == [["/tools/woltspace", "stop"], ["/tools/woltspace", "start", "--host", "127.0.0.1", "--port", "7778"]]
    assert json.loads(capsys.readouterr().out)["health"] == "healthy"


def test_restart_refuses_a_stopped_lodge(native, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(updater, "_run", lambda argv: calls.append(argv) or completed(argv, stdout=json.dumps({"state": "stopped"})))
    assert updater.restart(argparse.Namespace(json=True)) == 1
    assert "woltspace start" in json.loads(capsys.readouterr().out)["error"]
    assert all(c[1:2] != ["stop"] for c in calls)


def test_restart_start_failure_names_the_recovery_command(native, monkeypatch, capsys):
    monkeypatch.setattr(updater, "_run", restart_run([], start_code=1))
    assert updater.restart(argparse.Namespace(json=True)) == 1
    error = json.loads(capsys.readouterr().out)["error"]
    assert "port busy" in error and "woltspace start --host 127.0.0.1 --port 7778" in error


def test_restart_reports_a_connector_that_did_not_come_back(native, monkeypatch, capsys):
    after = {"state": "healthy", "connectors": [{"name": "telegram", "state": "failed"}]}
    monkeypatch.setattr(updater, "_run", restart_run([], after=after))
    assert updater.restart(argparse.Namespace(json=True)) == 1
    assert json.loads(capsys.readouterr().out)["degraded"] == ["connector telegram: failed"]


def test_restart_container_refused(monkeypatch, capsys):
    monkeypatch.setenv("WOLTSPACE_ISOLATION", "external")
    assert updater.restart(argparse.Namespace(json=True)) == 1
    assert "restarted by host tooling" in json.loads(capsys.readouterr().out)["error"]


def test_stopped_lodge_beside_another_lodge_counts_as_stopped(native, monkeypatch, capsys):
    # After stop, status probes the default port; a different lodge there shows "conflict".
    calls = []
    statuses = iter([
        {"state": "healthy", "endpoint": "http://127.0.0.1:7778", "wolts_dir": "/b", "owner": {"pid": 1, "host": "127.0.0.1"}, "connectors": []},
        {"state": "conflict", "owner": None, "wolts_dir": "/b", "endpoint": "http://127.0.0.1:7777", "health": {"wolts_dir": "/a", "pid": 9}},
        {"state": "healthy", "owner": {"pid": 2}, "connectors": []},
    ])

    def run(argv):
        calls.append(argv)
        if argv[-2:] == ["status", "--json"]: return completed(argv, stdout=json.dumps(next(statuses)))
        return completed(argv)

    monkeypatch.setattr(updater, "_run", run)
    assert updater.restart(argparse.Namespace(json=True)) == 0
    assert ["/tools/woltspace", "start", "--host", "127.0.0.1", "--port", "7778"] in calls


def test_is_stopped_tells_another_lodge_from_this_one():
    other = {"state": "conflict", "owner": None, "wolts_dir": "/b", "health": {"wolts_dir": "/a"}}
    same = {"state": "conflict", "owner": None, "wolts_dir": "/b", "health": {"wolts_dir": "/b"}}
    assert updater._is_stopped(other)
    assert not updater._is_stopped(same)  # this lodge running without an owner record
    assert not updater._is_stopped({"state": "conflict", "owner": {"pid": 1}, "wolts_dir": "/b", "health": {"wolts_dir": "/a"}})
    assert updater._is_stopped({"state": "stopped"})


def test_update_refuses_this_lodge_running_without_owner_record(native, monkeypatch, capsys):
    calls = []
    same = {"state": "conflict", "owner": None, "wolts_dir": "/b", "endpoint": "http://127.0.0.1:7777", "health": {"wolts_dir": "/b"}}

    def run(argv):
        calls.append(argv)
        if argv[0] == "uv" and argv[1:3] == ["tool", "list"]: return receipt(argv)
        if argv[-2:] == ["status", "--json"]: return completed(argv, stdout=json.dumps(same))
        return completed(argv)

    monkeypatch.setattr(updater, "_pypi", lambda: metadata("0.5.11", "0.5.12"))
    monkeypatch.setattr(updater, "_run", run)
    assert updater.update(args()) == 1
    assert "resolve it" in json.loads(capsys.readouterr().out)["error"]
    assert not any(c[:3] == ["uv", "tool", "install"] for c in calls)


def test_update_flags_another_lodge_on_the_shared_install(native, monkeypatch, capsys):
    statuses = iter([
        {"state": "healthy", "endpoint": "http://127.0.0.1:7778", "wolts_dir": "/b", "owner": {"pid": 1, "host": "127.0.0.1"}, "connectors": []},
        {"state": "conflict", "owner": None, "wolts_dir": "/b", "endpoint": "http://127.0.0.1:7777", "health": {"wolts_dir": "/a", "pid": 9, "isolation": "host"}},
        {"state": "healthy", "owner": {"pid": 2}, "connectors": []},
    ])

    def run(argv):
        if argv[0] == "uv" and argv[1:3] == ["tool", "list"]: return receipt(argv)
        if argv[-2:] == ["status", "--json"]: return completed(argv, stdout=json.dumps(next(statuses)))
        if argv[-1] == "--version": return completed(argv, stdout="woltspace 0.5.12\n")
        return completed(argv)

    monkeypatch.setattr(updater, "_pypi", lambda: metadata("0.5.11", "0.5.12"))
    monkeypatch.setattr(updater, "_run", run)
    assert updater.update(args()) == 1
    degraded = json.loads(capsys.readouterr().out)["degraded"]
    assert len(degraded) == 1 and "pid 9" in degraded[0] and "/a" in degraded[0]


def test_a_lodge_listening_on_every_interface_is_started_again_on_the_same_address(native, monkeypatch, capsys):
    # the endpoint is the loopback form of 0.0.0.0; the owner record keeps what the lodge was started on
    statuses = iter([
        {"state": "healthy", "endpoint": "http://127.0.0.1:7778", "owner": {"pid": 1, "host": "0.0.0.0"}, "connectors": []},
        {"state": "stopped"},
        {"state": "healthy", "connectors": []},
    ])
    calls = []

    def run(argv):
        calls.append(argv)
        if argv[-2:] == ["status", "--json"]: return completed(argv, stdout=json.dumps(next(statuses)))
        return completed(argv)

    monkeypatch.setattr(updater, "_run", run)
    assert updater.restart(argparse.Namespace(json=True)) == 0
    assert ["/tools/woltspace", "start", "--host", "0.0.0.0", "--port", "7778"] in calls
    assert json.loads(capsys.readouterr().out)["endpoint"] == "http://127.0.0.1:7778"


SERVE = "/tools/python -m woltspace serve --host {} --port 7778 --isolation host --instance-id abc --no-doctor\n"


def older_lodge(calls, command_line):
    """A running lodge whose owner record has no host, as written before the lodge recorded it."""
    statuses = iter([
        {"state": "healthy", "endpoint": "http://127.0.0.1:7778", "owner": {"pid": 41}, "connectors": []},
        {"state": "stopped"},
        {"state": "healthy", "connectors": []},
    ])

    def run(argv):
        calls.append(argv)
        if argv[0] == "ps": return completed(argv, 0 if command_line else 1, stdout=command_line)
        if argv[-2:] == ["status", "--json"]: return completed(argv, stdout=json.dumps(next(statuses)))
        return completed(argv)
    return run


def test_the_first_restart_of_an_older_lodge_keeps_the_address_it_was_started_on(native, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(updater, "_run", older_lodge(calls, SERVE.format("0.0.0.0")))
    assert updater.restart(argparse.Namespace(json=True)) == 0
    assert ["ps", "-ww", "-o", "args=", "-p", "41"] in calls
    assert ["/tools/woltspace", "start", "--host", "0.0.0.0", "--port", "7778"] in calls


@pytest.mark.parametrize("command_line", ["", "/bin/sleep 100\n", "/tools/python -m woltspace serve --port 7778\n", "/tools/python -m woltspace serve --host --port 7778\n"])
def test_an_older_lodge_is_left_running_when_its_address_cannot_be_told(native, monkeypatch, capsys, command_line):
    calls = []
    monkeypatch.setattr(updater, "_run", older_lodge(calls, command_line))
    assert updater.restart(argparse.Namespace(json=True)) == 1
    assert not [c for c in calls if c[1:2] in (["stop"], ["start"])]
    error = json.loads(capsys.readouterr().out)["error"]
    assert "left running" in error and "woltspace start --host <address> --port 7778" in error


def test_start_address_prefers_what_was_recorded_then_the_endpoint_then_the_command_line(monkeypatch):
    asked = []

    def run(argv):
        asked.append(argv)
        return completed(argv, stdout=SERVE.format("127.0.0.1").replace("--host ", "--host="))

    monkeypatch.setattr(updater, "_run", run)
    loopback = {"endpoint": "http://127.0.0.1:7778"}
    assert updater._start_address({**loopback, "owner": {"pid": 1, "host": "192.168.1.20"}}) == ("192.168.1.20", 7778)
    # an endpoint that is not loopback is the address itself: only 0.0.0.0 and :: are rewritten for dialling
    assert updater._start_address({"endpoint": "http://192.168.1.20:7778", "owner": {"pid": 1}}) == ("192.168.1.20", 7778)
    assert asked == []
    assert updater._start_address({**loopback, "owner": {"pid": 1, "host": ""}}) == ("127.0.0.1", 7778)
    assert asked == [["ps", "-ww", "-o", "args=", "-p", "1"]]
    for owner in (None, {}, {"pid": 0}, {"pid": "1"}):
        with pytest.raises(updater.UpdateError):
            updater._start_address({**loopback, "owner": owner})
    assert len(asked) == 1


def test_restart_endpoint_brackets_ipv6(native, monkeypatch, capsys):
    statuses = iter([
        {"state": "healthy", "endpoint": "http://[::1]:7778", "owner": {"pid": 1, "host": "::1"}, "connectors": []},
        {"state": "stopped"},
        {"state": "healthy", "connectors": []},
    ])
    calls = []

    def run(argv):
        calls.append(argv)
        if argv[-2:] == ["status", "--json"]: return completed(argv, stdout=json.dumps(next(statuses)))
        return completed(argv)

    monkeypatch.setattr(updater, "_run", run)
    assert updater.restart(argparse.Namespace(json=True)) == 0
    assert json.loads(capsys.readouterr().out)["endpoint"] == "http://[::1]:7778"
    assert ["/tools/woltspace", "start", "--host", "::1", "--port", "7778"] in calls


def test_container_on_the_default_port_is_not_flagged():
    status = {"state": "conflict", "owner": None, "wolts_dir": "/b", "endpoint": "http://127.0.0.1:7777",
              "health": {"wolts_dir": "/workspace/wolts", "pid": 9, "isolation": "external"}}
    assert updater._is_stopped(status)
    assert updater._other_lodge_note(status) == []
