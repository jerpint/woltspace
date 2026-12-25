"""Read-only doctor and foreground supervisor preparation."""

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from woltspace.doctor import doctor_ok, run_doctor
from woltspace.layout import RuntimeLayout, installation_root
from woltspace.supervisor import Supervisor


def _layout(tmp_path, *, isolation="host"):
    return RuntimeLayout(
        wolts_dir=tmp_path / "wolts",
        install_root=installation_root(),
        host="127.0.0.1",
        port=18777,
        isolation=isolation,
    )


def test_doctor_is_read_only_and_reports_actionable_missing_tools(tmp_path):
    layout = _layout(tmp_path)
    with patch("woltspace.doctor.shutil.which", return_value=None):
        checks = run_doctor(layout, check_port=False)

    by_name = {check.name: check for check in checks}
    assert by_name["package"].status == "pass"
    assert by_name["tmux"].status == "fail"
    assert "Install tmux" in by_name["tmux"].remedy
    assert by_name["harness"].status == "fail"
    assert "Install at least one" in by_name["harness"].remedy
    assert doctor_ok(checks) is False
    assert not layout.wolts_dir.exists()


def test_doctor_discovers_existing_host_auth_without_copying_it(tmp_path, monkeypatch):
    layout = _layout(tmp_path)
    host_home = tmp_path / "home"
    auth = host_home / ".codex" / "auth.json"
    auth.parent.mkdir(parents=True)
    auth.write_text("{}")
    monkeypatch.setenv("CODEX_HOME", str(auth.parent))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: host_home))

    def which(name):
        return f"/usr/bin/{name}" if name in {"tmux", "codex"} else None

    with patch("woltspace.doctor.shutil.which", side_effect=which):
        checks = run_doctor(layout, check_port=False)

    by_name = {check.name: check for check in checks}
    assert by_name["host-auth"].status == "pass"
    assert by_name["host-auth"].detail == "codex"
    assert auth.read_text() == "{}"
    assert not layout.wolts_dir.exists()


def test_doctor_recognizes_claude_keychain_account_metadata(tmp_path, monkeypatch):
    layout = _layout(tmp_path)
    host_home = tmp_path / "home"
    host_home.mkdir()
    (host_home / ".claude.json").write_text(json.dumps({
        "oauthAccount": {"emailAddress": "owner@example.com"},
    }))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: host_home))
    monkeypatch.setattr("woltspace.doctor.sys.platform", "darwin")
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    with patch("woltspace.doctor.shutil.which", side_effect=lambda name: (
        "/usr/bin/claude" if name == "claude" else None
    )):
        checks = run_doctor(layout, check_port=False)

    auth = {check.name: check for check in checks}["host-auth"]
    assert auth.status == "pass"
    assert auth.detail == "claude (macOS Keychain)"


def test_doctor_still_warns_without_claude_login_metadata(tmp_path, monkeypatch):
    layout = _layout(tmp_path)
    host_home = tmp_path / "home"
    host_home.mkdir()
    (host_home / ".claude.json").write_text(json.dumps({"projects": {}}))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: host_home))
    monkeypatch.setattr("woltspace.doctor.sys.platform", "darwin")
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    with patch("woltspace.doctor.shutil.which", side_effect=lambda name: (
        "/usr/bin/claude" if name == "claude" else None
    )):
        checks = run_doctor(layout, check_port=False)

    auth = {check.name: check for check in checks}["host-auth"]
    assert auth.status == "warn"
    assert auth.detail == "no supported auth file detected"


def test_doctor_warns_about_old_python3_on_path(tmp_path, monkeypatch):
    layout = _layout(tmp_path)
    monkeypatch.setattr("woltspace.doctor.shutil.which", lambda name: (
        "/usr/bin/python3" if name == "python3" else None
    ))
    monkeypatch.setattr(
        "woltspace.doctor.subprocess.check_output",
        lambda *args, **kwargs: "3.9.6\n",
    )

    check = {item.name: item for item in run_doctor(layout, check_port=False)}[
        "path-python"
    ]

    assert check.status == "warn"
    assert "/usr/bin/python3 is Python 3.9.6" in check.detail
    assert str(sys.executable) in check.detail


def test_doctor_warns_about_invalid_default_harness(tmp_path, monkeypatch):
    monkeypatch.setenv("WOLTSPACE_DEFAULT_HARNESS", "winamp")

    check = {item.name: item for item in run_doctor(_layout(tmp_path), check_port=False)}[
        "default-harness"
    ]

    assert check.status == "warn"
    assert "winamp" in check.detail
    assert "first-run harness question will remain visible" in check.remedy


def _space_with(layout, *names):
    space = layout.wolts_dir / ".space"
    space.mkdir(parents=True)
    for name in names:
        (space / name).write_bytes(b"")
    return space


def test_doctor_warns_about_a_lodge_db_create_left_by_a_crash(tmp_path):
    layout = _layout(tmp_path / "a data root")
    space = _space_with(layout, "lodge.db", ".lodge.db.k3x9qz1a")

    checks = {item.name: item for item in run_doctor(layout, check_port=False)}
    check = checks["lodge-db-leftovers"]

    assert check.status == "warn"
    assert check.detail == str(space / ".lodge.db.k3x9qz1a")
    assert "Stop the lodge first (every woltspace process that writes lodge.db)" in check.remedy
    assert "safe to delete" not in check.remedy
    assert check.remedy.endswith(f"rm '{space / '.lodge.db.k3x9qz1a'}'")
    assert doctor_ok([check]) is True
    assert (space / ".lodge.db.k3x9qz1a").exists()


def test_doctor_has_no_leftover_check_for_a_clean_lodge(tmp_path):
    layout = _layout(tmp_path)
    space = _space_with(layout, "lodge.db", "lodge.db-wal", "lodge.db-shm")
    (space / ".lodge.db.dir").mkdir()

    names = {item.name for item in run_doctor(layout, check_port=False)}

    assert "lodge-db-leftovers" not in names


def test_doctor_honors_pi_agent_dir_for_auth(tmp_path, monkeypatch):
    layout = _layout(tmp_path)
    host_home = tmp_path / "home"
    pi_dir = tmp_path / "custom-pi-agent"
    auth = pi_dir / "auth.json"
    pi_dir.mkdir()
    auth.write_text("{}")
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(pi_dir))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: host_home))

    def which(name):
        return f"/usr/bin/{name}" if name in {"tmux", "pi"} else None

    with patch("woltspace.doctor.shutil.which", side_effect=which):
        checks = run_doctor(layout, check_port=False)

    by_name = {check.name: check for check in checks}
    assert by_name["host-auth"].status == "pass"
    assert by_name["host-auth"].detail == "pi"
    assert auth.read_text() == "{}"
    assert not layout.wolts_dir.exists()


def _restore_env(snapshot: dict):
    for key, value in snapshot.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def test_supervisor_prepare_freezes_environment_and_creates_only_state(
    tmp_path, monkeypatch, request
):
    layout = _layout(tmp_path)
    keys = (
        "WOLTSPACE_WOLTS_DIR", "WOLTS_DIR", "WOLTSPACE_WOLT_DIR", "WOLT_DIR",
        "WOLTSPACE_DIR", "WOLTSPACE_ISOLATION",
        "WOLTSPACE_INSTANCE_ID", "WOLTSPACE_PUBLIC_TUNNEL", "WOLTSPACE_PYTHON",
    )
    # delenv on an absent variable records nothing to undo, so the values
    # prepare() writes would outlive this test and reconfigure every test after
    # it (`WOLTSPACE_ISOLATION=host` silently disables container-mode code).
    snapshot = {key: os.environ.get(key) for key in keys}
    request.addfinalizer(lambda: _restore_env(snapshot))
    for key in keys:
        monkeypatch.delenv(key, raising=False)

    supervisor = Supervisor(layout, instance_id="instance-test")
    supervisor.prepare()

    assert layout.platform_state.is_dir()
    assert layout.logs_dir.is_dir()
    assert os.environ["WOLTSPACE_WOLTS_DIR"] == str(layout.wolts_dir)
    assert os.environ["WOLTS_DIR"] == str(layout.wolts_dir)
    assert os.environ["WOLTSPACE_ISOLATION"] == "host"
    assert os.environ["WOLTSPACE_INSTANCE_ID"] == "instance-test"
    assert os.environ["WOLTSPACE_PYTHON"] == sys.executable
    assert os.environ["WOLTSPACE_PUBLIC_TUNNEL"] == "false"
    assert list(layout.wolts_dir.glob("**/*credentials*")) == []
    assert list(layout.wolts_dir.glob("**/auth.json")) == []


def test_entrypoint_supervisor_does_not_override_tunnel_default(tmp_path, monkeypatch, request):
    # prepare() writes os.environ directly; keep the rewrite inside this test.
    # Restore by hand: setenv("") on an absent variable leaves an empty string
    # behind, which is not the same as absent for `os.environ.get(k, default)`.
    keys = ("WOLTSPACE_WOLTS_DIR", "WOLTS_DIR", "WOLTSPACE_WOLT_DIR", "WOLT_DIR",
            "WOLTSPACE_DIR", "WOLTSPACE_ISOLATION",
            "WOLTSPACE_HOST", "WOLTSPACE_INSTANCE_ID", "WOLTSPACE_PUBLIC_TUNNEL",
            "PORT")
    snapshot = {key: os.environ.get(key) for key in keys}
    request.addfinalizer(lambda: _restore_env(snapshot))
    monkeypatch.delenv("WOLTSPACE_PUBLIC_TUNNEL", raising=False)
    monkeypatch.setenv("WOLTSPACE_ENTRYPOINT", "1")
    layout = _layout(tmp_path, isolation="external")
    layout.wolts_dir.mkdir(parents=True)  # a container always has the mount
    Supervisor(layout).prepare()
    # The container default (on), handed to the server explicitly.
    assert os.environ["WOLTSPACE_PUBLIC_TUNNEL"] == "true"


def test_supervisor_adopts_registry_before_serving(tmp_path, monkeypatch):
    layout = _layout(tmp_path)
    events = []
    for key in (
        "WOLTSPACE_WOLTS_DIR", "WOLTS_DIR", "WOLTSPACE_WOLT_DIR", "WOLT_DIR",
        "WOLTSPACE_DIR", "WOLTSPACE_ISOLATION",
        "WOLTSPACE_INSTANCE_ID", "WOLTSPACE_PUBLIC_TUNNEL", "WOLTSPACE_HOST",
        "PORT",
    ):
        monkeypatch.setenv(key, os.environ.get(key, ""))
    with (
        patch(
            "woltspace.supervisor.adopt_runtime_sessions",
            side_effect=lambda prepared: events.append(("adopt", prepared)),
        ),
        patch("uvicorn.run", side_effect=lambda *a, **kw: events.append(("serve", kw))),
    ):
        Supervisor(layout, instance_id="adoption-order", reload=True).run()

    assert events[0] == ("adopt", layout)
    assert events[1][0] == "serve"


def test_the_sigterm_uvicorn_reraises_still_lets_connectors_stop(tmp_path, monkeypatch):
    """uvicorn restores the previous SIGTERM disposition and re-raises the
    signal after serve() returns. With the default disposition that kills the
    process before `channels.stop()` runs — observed live: the pty bridge and
    the Telegram poller outlived every `woltspace stop`, and connectors.json
    still said `running`. The supervisor must survive that re-raise."""
    import signal

    layout = _layout(tmp_path)
    events = []
    for key in (
        "WOLTSPACE_WOLTS_DIR", "WOLTS_DIR", "WOLTSPACE_WOLT_DIR", "WOLT_DIR",
        "WOLTSPACE_DIR", "WOLTSPACE_ISOLATION",
        "WOLTSPACE_INSTANCE_ID", "WOLTSPACE_PUBLIC_TUNNEL", "WOLTSPACE_HOST",
        "PORT",
    ):
        monkeypatch.setenv(key, os.environ.get(key, ""))

    class FakeChannels:
        def start(self):
            events.append("start")

        def stop(self):
            events.append("stop")

    def serve_then_reraise(*args, **kwargs):
        events.append("serve")
        signal.raise_signal(signal.SIGTERM)  # exactly what uvicorn does on the way out

    before = signal.getsignal(signal.SIGTERM)
    with (
        patch("woltspace.supervisor.adopt_runtime_sessions"),
        patch.object(Supervisor, "channel_supervisor", return_value=FakeChannels()),
        patch("uvicorn.run", side_effect=serve_then_reraise),
    ):
        Supervisor(layout, instance_id="survives-sigterm", reload=True).run()

    assert events == ["start", "serve", "stop"]
    assert signal.getsignal(signal.SIGTERM) is before, "the handler is scoped to run()"


def test_doctor_counts_a_provider_key_as_hermes_auth(tmp_path, monkeypatch):
    layout = _layout(tmp_path)
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    for key in ("OPENROUTER_API_KEY", "NOUS_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY",
                "GEMINI_API_KEY", "GOOGLE_API_KEY", "DEEPSEEK_API_KEY", "FIREWORKS_API_KEY",
                "XAI_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "HERMES_HOME"):
        monkeypatch.delenv(key, raising=False)

    def which(name):
        return f"/usr/bin/{name}" if name in {"tmux", "hermes"} else None

    with patch("woltspace.doctor.shutil.which", side_effect=which):
        checks = {c.name: c for c in run_doctor(layout, check_port=False)}
        assert checks["host-auth"].status == "warn"
        # Missing node for Hermes TUI is flagged clearly.
        assert checks["harness-deps"].status == "warn"
        assert "node" in checks["harness-deps"].detail
        # An unrelated key or bare GITHUB_TOKEN in ~/.hermes/.env does not count.
        monkeypatch.setenv("UNRELATED_KEY", "sk-nope")
        (home / ".hermes").mkdir(parents=True)
        (home / ".hermes" / ".env").write_text("GITHUB_TOKEN=ghp_not_hermes\n")
        checks = {c.name: c for c in run_doctor(layout, check_port=False)}
        assert checks["host-auth"].status == "warn"
        # A provider *_API_KEY in host ~/.hermes/.env counts as Hermes auth.
        (home / ".hermes" / ".env").write_text("FEATHERLESS_API_KEY=fl-test\n")
        checks = {c.name: c for c in run_doctor(layout, check_port=False)}
        assert checks["host-auth"].status == "pass"
        assert checks["host-auth"].detail == "hermes (~/.hermes/.env: FEATHERLESS_API_KEY)"
        (home / ".hermes" / ".env").unlink()
        # Non-OpenRouter env key counts and notes the openrouter/ tier default.
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
        checks = {c.name: c for c in run_doctor(layout, check_port=False)}
        assert checks["host-auth"].status == "pass"
        assert "ANTHROPIC_API_KEY" in checks["host-auth"].detail
        assert "openrouter/" in checks["host-auth"].detail
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        # OpenRouter env provider key counts cleanly.
        monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test")
        checks = {c.name: c for c in run_doctor(layout, check_port=False)}

    auth = checks["host-auth"]
    assert auth.status == "pass"
    assert auth.detail == "hermes (OPENROUTER_API_KEY)"


def test_doctor_imports_the_harness_table_without_the_test_path(tmp_path):
    """An installed CLI has only `src` on its path, never `container/lib`.

    conftest puts `container/lib` on sys.path for every test here, so this
    runs doctor in a fresh interpreter that never sees it.
    """
    root = installation_root()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("tmux", "hermes"):
        tool = bin_dir / name
        tool.write_text("#!/bin/sh\nexit 0\n")
        tool.chmod(0o755)
    script = (
        "import json, sys\n"
        "from pathlib import Path\n"
        "try:\n"
        "    import harnesses\n"
        "except ImportError:\n"
        "    pass\n"
        "else:\n"
        "    sys.exit('container/lib leaked onto the path')\n"
        "from woltspace.doctor import run_doctor\n"
        "from woltspace.layout import RuntimeLayout\n"
        f"layout = RuntimeLayout(Path({str(tmp_path / 'wolts')!r}), "
        f"Path({str(root)!r}), '127.0.0.1', 18777, 'host')\n"
        "print(json.dumps({c.name: c.detail for c in run_doctor(layout, check_port=False)}))\n"
    )
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(tmp_path / "home"),
        "PYTHONPATH": str(root / "src"),
        "WOLTSPACE_DEFAULT_HARNESS": "claude",
        "OPENROUTER_API_KEY": "sk-test",
    }
    result = subprocess.run(
        [sys.executable, "-c", script],
        env=env, cwd=tmp_path, capture_output=True, text=True, check=False,
    )

    assert result.returncode == 0, result.stderr
    details = json.loads(result.stdout.strip().splitlines()[-1])
    assert details["default-harness"] == "claude is registered"
    assert details["host-auth"] == "hermes (OPENROUTER_API_KEY)"
