"""Container boot, as the CLI runs it — no root, no docker, no tmux.

The boot that used to be three bash/python files is one module now, so the
things bash could only be checked by eye — which variables every child
inherits, which greeting the human lands on, what the first-run sweep touches —
are unit-testable. Nothing here may need privileges: every path is a tmp dir.

Usage: uv run pytest test/test_container_entrypoint.py -v
"""

import json
import re
import subprocess
import sys
import venv
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "container" / "lib"))

from woltspace import container_entrypoint as boot  # noqa: E402
from harnesses import build_command, platform_skill_invoke  # noqa: E402


def test_image_alias_preserves_venv_for_shipped_shebang(tmp_path):
    venv_dir = tmp_path / "uv-tools" / "woltspace"
    venv.EnvBuilder(symlinks=True, with_pip=False).create(venv_dir)
    image_bin = tmp_path / "image-bin"
    image_bin.mkdir()
    alias = image_bin / "woltspace-python"
    wrapper = (ROOT / "container" / "config" / "woltspace-python").read_text()
    alias.write_text(wrapper.replace("/opt/woltspace/tools", str(venv_dir.parent)))
    alias.chmod(0o755)
    bundle_bin = tmp_path / "bundle-bin"
    bundle_bin.mkdir()
    shim = bundle_bin / "woltspace-python"
    shim.write_text((ROOT / "container" / "bin" / "woltspace-python").read_text().replace("/usr/local/bin/woltspace-python", str(alias)))
    shim.chmod(0o755)
    probe = bundle_bin / "probe"
    probe.write_text("#!/usr/bin/env woltspace-python\nimport sys\nassert sys.prefix == sys.argv[1]\n"
                     "assert sys.prefix != sys.base_prefix\nassert sys.argv[2:] == ['two words']\n")
    probe.chmod(0o755)
    env = {"HOME": str(tmp_path), "PATH": f"{bundle_bin}:{image_bin}:/usr/bin:/bin"}
    for path in (alias, probe):
        args = [str(path), str(probe)] if path == alias else [str(probe)]
        result = subprocess.run([*args, str(venv_dir), "two words"], env=env,
                                capture_output=True, text=True, timeout=15, check=False)
        assert result.returncode == 0, result.stderr


# ---------------------------------------------------------------------------
# Environment assembly — what replaced the sourceable env file
# ---------------------------------------------------------------------------

class TestEnvironmentAssembly:
    def _env(self, tmp_path, **overrides):
        kwargs = dict(
            wolt_name="mywolt",
            wolt_dir=tmp_path / "wolts" / "mywolt",
            wolts_dir=tmp_path / "wolts",
            woltspace_dir=tmp_path / "bundle",
            dev_mode=False,
            env={"PATH": "/usr/bin", "PYTHONPATH": ""},
        )
        kwargs.update(overrides)
        return boot.build_environment(**kwargs)

    def test_carries_every_derived_value_bash_used_to_source(self, tmp_path):
        env = self._env(tmp_path)

        assert env["WOLT_NAME"] == "mywolt"
        assert env["WOLT_DIR"] == str(tmp_path / "wolts" / "mywolt")
        assert env["WOLTS_DIR"] == str(tmp_path / "wolts")
        assert env["DEV_MODE"] == "false"
        assert env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"
        assert env["LANG"] == "C.UTF-8"
        assert env["WOLTSPACE_PYTHON"] == sys.executable

    def test_declares_the_two_facts_only_this_process_knows(self, tmp_path):
        """A stray `woltspace serve` inherits everything else — not these.

        The control plane refuses to act as owner of the data root, the tunnel
        or the bot token unless it sees WOLTSPACE_ENTRYPOINT.
        """
        env = self._env(tmp_path)

        assert env["WOLTSPACE_ENTRYPOINT"] == "1"
        assert env["WOLTSPACE_ISOLATION"] == "external"

    def test_prepends_the_bundle_to_path_and_pythonpath(self, tmp_path):
        bundle = tmp_path / "bundle"
        env = self._env(tmp_path, env={"PATH": "/usr/bin", "PYTHONPATH": "/seed"})

        assert env["PATH"] == f"{bundle}/container/bin:/usr/bin"
        assert env["PYTHONPATH"] == f"{bundle}/container/lib:/seed"

    def test_an_absent_pythonpath_leaves_a_bare_prepend(self, tmp_path):
        env = self._env(tmp_path, env={})

        assert env["PYTHONPATH"] == f"{tmp_path / 'bundle'}/container/lib:"

    def test_dev_mode_is_declared_not_inferred(self, tmp_path):
        assert self._env(tmp_path, dev_mode=True)["DEV_MODE"] == "true"
        assert boot.is_truthy("YES") and boot.is_truthy("1") and boot.is_truthy("on")
        assert not boot.is_truthy("") and not boot.is_truthy(None)
        assert not boot.is_truthy("false")

    def test_no_adapter_module_is_chosen_here(self, tmp_path):
        """Telegram runs from its connector folder; a custom one is a local connector folder."""
        env = self._env(tmp_path)

        for name in ("TELEGRAM_BOT_DIR", "TELEGRAM_BOT_MODULE", "SLACK_BOT_MODULE", "SLACK_BOT_DIR"):
            assert name not in env

    def test_nothing_is_written_to_the_real_environment(self, tmp_path):
        import os

        self._env(tmp_path)

        assert "WOLTSPACE_ENTRYPOINT" not in os.environ or \
            os.environ.get("WOLTSPACE_ENTRYPOINT") != "1"


# ---------------------------------------------------------------------------
# The greeting the human lands on
# ---------------------------------------------------------------------------

class _TmuxCalls(list):
    """The recorded commands, with a dict of verbs that should fail."""

    def __init__(self):
        super().__init__()
        self.failures: dict[tuple, int] = {}


@pytest.fixture
def fake_tmux(tmp_path, monkeypatch):
    """Record every tmux invocation instead of running one.

    `calls.failures[("tmux", verb, ...)] = code` makes one tmux verb fail, so a
    test can prove which failures boot is supposed to survive.
    """
    calls = _TmuxCalls()
    failures = calls.failures

    import subprocess

    def run(command, **kwargs):
        calls.append(list(command))
        code = failures.get(tuple(command[:3]), 0)
        if code and kwargs.get("check"):
            raise subprocess.CalledProcessError(code, command)
        empty = "" if any(kwargs.get(k) for k in ("text", "universal_newlines", "encoding")) else b""
        return subprocess.CompletedProcess(command, code, empty, empty)

    monkeypatch.setattr(boot.subprocess, "run", run)
    monkeypatch.setattr(boot, "HOME", tmp_path / "home")
    (tmp_path / "home" / ".claude").mkdir(parents=True)
    wolts = tmp_path / "wolts"
    wolts.mkdir(exist_ok=True)
    (wolts / "woltspace.json").write_text('{"harness": {"default": "claude"}}')
    monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(wolts))
    return calls


def _sent(calls):
    return [c[4] for c in calls if c[:2] == ["tmux", "send-keys"]]


class TestGreetingBranches:
    def test_harness_cli_owns_auth_when_a_wolt_exists(self, tmp_path, fake_tmux, capsys):
        boot.open_tmux_window("mywolt", tmp_path / "wolt", tmp_path / "wolts")

        assert _sent(fake_tmux) == [build_command("claude", "spawn", prompt="hey mywolt")]
        assert "onboard mode" not in capsys.readouterr().out

    def test_no_wolt_boots_onboard_mode(self, tmp_path, fake_tmux, capsys):
        (tmp_path / "home" / ".claude" / ".credentials.json").write_text("{}")

        boot.open_tmux_window("", tmp_path / "wolt", tmp_path / "wolts")

        assert _sent(fake_tmux) == []
        assert "wolt_name=<none>" in capsys.readouterr().out

    def test_first_run_launches_creation_and_clears_the_marker(self, tmp_path, fake_tmux):
        claude = tmp_path / "home" / ".claude"
        (claude / ".credentials.json").write_text("{}")
        (claude / ".first-run").touch()
        wolt_dir = tmp_path / "wolts" / "mywolt"
        wolt_dir.mkdir(parents=True)

        boot.open_tmux_window("mywolt", wolt_dir, tmp_path / "wolts")

        # Both spellings of the session variable — `notify` and `push-view`
        # read the canonical one, an un-updated skill still reads the old one.
        assert _sent(fake_tmux) == [
            "export WOLTSPACE_WOLT_SESSION=main WOLT_SESSION=main && "
            + build_command(
                "claude", "spawn",
                prompt=platform_skill_invoke("claude", "create-wolt"),
            )
        ]
        assert not (claude / ".first-run").exists()

    def test_a_normal_boot_greets_the_wolt(self, tmp_path, fake_tmux):
        (tmp_path / "home" / ".claude" / ".credentials.json").write_text("{}")

        boot.open_tmux_window("mywolt", tmp_path / "wolt", tmp_path / "wolts")

        assert _sent(fake_tmux) == [build_command("claude", "spawn", prompt="hey mywolt")]

    def test_an_existing_main_session_is_not_an_error(self, tmp_path, fake_tmux):
        """`2>/dev/null || true` — a restart finds `main` already there."""
        (tmp_path / "home" / ".claude" / ".credentials.json").write_text("{}")
        fake_tmux.failures[("tmux", "-u", "new-session")] = 1

        boot.open_tmux_window("mywolt", tmp_path / "wolt", tmp_path / "wolts")

        assert _sent(fake_tmux) == [build_command("claude", "spawn", prompt="hey mywolt")]

    def test_lodge_default_can_boot_codex_without_claude_auth(self, tmp_path, fake_tmux):
        (tmp_path / "wolts" / "woltspace.json").write_text(
            '{"harness": {"default": "codex"}}'
        )

        boot.open_tmux_window("mywolt", tmp_path / "wolt", tmp_path / "wolts")

        assert _sent(fake_tmux) == [build_command("codex", "spawn", prompt="hey mywolt")]

    def test_an_unreachable_tmux_kills_the_boot(self, tmp_path, fake_tmux):
        """Under `set -e` everything after the create was fatal. Still is.

        A swallowed failure leaves a healthy-looking API with no window behind
        it — and on first run the marker is already spent, so the creation
        greeting would never be offered again.
        """
        (tmp_path / "home" / ".claude" / ".credentials.json").write_text("{}")
        fake_tmux.failures[("tmux", "set", "-g")] = 1

        with pytest.raises(subprocess.CalledProcessError):
            boot.open_tmux_window("mywolt", tmp_path / "wolt", tmp_path / "wolts")

    def test_a_greeting_that_never_lands_kills_the_boot(self, tmp_path, fake_tmux):
        (tmp_path / "home" / ".claude" / ".credentials.json").write_text("{}")
        fake_tmux.failures[("tmux", "send-keys", "-t")] = 1

        with pytest.raises(subprocess.CalledProcessError):
            boot.open_tmux_window("mywolt", tmp_path / "wolt", tmp_path / "wolts")

    def test_the_window_opens_in_the_wolt_dir_with_mouse_on(self, tmp_path, fake_tmux):
        (tmp_path / "home" / ".claude" / ".credentials.json").write_text("{}")
        wolt_dir = tmp_path / "wolts" / "mywolt"

        boot.open_tmux_window("mywolt", wolt_dir, tmp_path / "wolts")

        assert fake_tmux[0] == [
            "tmux", "-u", "new-session", "-d", "-s", "main", "-c", str(wolt_dir),
        ]
        assert fake_tmux[1] == ["tmux", "set", "-g", "mouse", "on"]


# ---------------------------------------------------------------------------
# First-run chores
# ---------------------------------------------------------------------------

class TestFirstRunSweep:
    def test_clears_node_modules_two_levels_deep(self, tmp_path, capsys):
        wolts = tmp_path / "wolts"
        (wolts / "apps" / "myapp" / "node_modules" / "left").mkdir(parents=True)
        (wolts / "apps" / "node_modules").mkdir()
        (wolts / "projects" / "thing" / "node_modules").mkdir(parents=True)
        keep = wolts / "apps" / "myapp" / "src"
        keep.mkdir()
        # Three levels down is out of reach, exactly as find -maxdepth 2 was
        deep = wolts / "apps" / "myapp" / "src" / "node_modules"
        deep.mkdir()

        boot.sweep_node_modules(wolts)

        assert not (wolts / "apps" / "myapp" / "node_modules").exists()
        assert not (wolts / "apps" / "node_modules").exists()
        assert not (wolts / "projects" / "thing" / "node_modules").exists()
        assert deep.exists()
        assert "fresh container: clearing node_modules" in capsys.readouterr().out

    def test_a_lodge_without_apps_is_not_an_error(self, tmp_path):
        boot.sweep_node_modules(tmp_path / "wolts")  # must not raise

    def test_preloads_the_viewport_with_the_wolt_site(self, tmp_path):
        url = boot.preload_viewport("mywolt", tmp_path / ".state")

        payload = json.loads((tmp_path / ".state" / "current-url-main.json").read_text())
        assert url == "/wolt/mywolt/site/"
        assert payload["url"] == "/wolt/mywolt/site/"
        assert payload["port"] == 7777
        assert isinstance(payload["updated"], int)


# ---------------------------------------------------------------------------
# Tunnel reporting
# ---------------------------------------------------------------------------

class TestTunnelReport:
    def test_disabled_says_so_and_starts_no_thread(self, tmp_path, capsys):
        thread = boot.start_tunnel_report(tmp_path, {"WOLTSPACE_PUBLIC_TUNNEL": "false"})

        assert thread is None
        assert "tunnel disabled — access via http://localhost:7777" in capsys.readouterr().out

    def test_an_empty_value_means_disabled_as_the_server_reads_it(self, tmp_path, capsys):
        """An exported empty value is off: the server never started a tunnel for it."""
        thread = boot.start_tunnel_report(tmp_path, {"WOLTSPACE_PUBLIC_TUNNEL": ""})

        assert thread is None
        assert "tunnel disabled" in capsys.readouterr().out

    def test_reports_the_url_once_the_state_file_lands(self, tmp_path, capsys, monkeypatch):
        monkeypatch.setattr(boot, "TUNNEL_POLL_INTERVAL", 0)
        state = tmp_path / ".space" / "platform"
        state.mkdir(parents=True)
        (state / "tunnel.json").write_text(json.dumps({"url": "https://x.trycloudflare.com"}))

        boot.report_tunnel_url(tmp_path)

        out = capsys.readouterr().out
        assert "waiting for tunnel..." in out
        assert "tunnel ready: https://x.trycloudflare.com" in out

    def test_gives_up_loudly_but_never_blocks_the_boot(self, tmp_path, capsys, monkeypatch):
        monkeypatch.setattr(boot, "TUNNEL_POLL_INTERVAL", 0)
        monkeypatch.setattr(boot, "TUNNEL_POLL_ATTEMPTS", 2)

        boot.report_tunnel_url(tmp_path)

        assert "warning: tunnel URL not available yet" in capsys.readouterr().out

    def test_the_report_thread_never_holds_the_process_open(self, tmp_path, monkeypatch):
        monkeypatch.setattr(boot, "report_tunnel_url", lambda wolts_dir: None)

        thread = boot.start_tunnel_report(tmp_path, {})

        assert thread.daemon is True
        thread.join(timeout=5)


# ---------------------------------------------------------------------------
# Phase dispatch
# ---------------------------------------------------------------------------

class TestPhaseDispatch:
    @pytest.fixture(autouse=True)
    def _keep_this_process_home(self, monkeypatch):
        """The root phase rewrites HOME; never leak /home/node into the suite."""
        monkeypatch.setenv("HOME", "/root")

    @pytest.fixture(autouse=True)
    def _root_tools(self, monkeypatch):
        """Tools resolve only through ROOT_PATH, never the image's PATH."""
        monkeypatch.setattr(boot.shutil, "which", lambda name, path=None:
                            f"/root-path/{name}" if path == boot.ROOT_PATH else None)

    def test_root_does_the_uid_fixup_then_re_execs_itself_as_node(self, monkeypatch):
        commands, envs = [], []
        monkeypatch.setattr(boot.os, "getuid", lambda: 0)

        def run(command, **kw):
            commands.append(list(command))
            envs.append(kw["env"])
        monkeypatch.setattr(boot.subprocess, "run", run)
        monkeypatch.setenv("HOST_UID", "501")
        monkeypatch.setenv("HOST_GID", "20")
        monkeypatch.setenv("PATH", "/node-owned/bin:/usr/bin")
        # .env reaches the container's environment; none of it may reach root's tools
        for key in ("LD_PRELOAD", "LD_LIBRARY_PATH", "PYTHONPATH", "SOME_DOTENV_SECRET"):
            monkeypatch.setenv(key, "/workspace/wolts/planted")
        execs = []
        monkeypatch.setattr(boot.os, "execv", lambda f, a: execs.append((f, a)))

        boot.main()

        assert commands[0] == ["/root-path/groupmod", "-o", "-g", "20", "node"]
        assert commands[1] == ["/root-path/usermod", "-o", "-u", "501", "-g", "20", "node"]
        assert commands[2] == ["/root-path/chown", "node:node", "/workspace"]
        assert commands[3] == ["/root-path/chown", "-R", "node:node", "/home/node"]
        # ...and the bundle, which boot writes the derived worktui skill into
        assert commands[4][:3] == ["/root-path/chown", "-R", "node:node"]
        assert envs == [{"PATH": boot.ROOT_PATH}] * 5
        assert execs == [("/root-path/gosu", [
            "gosu", "node", "/usr/local/bin/woltspace", "container-entrypoint",
        ])]
        # the node phase keeps the image's PATH
        assert boot.os.environ["PATH"] == "/node-owned/bin:/usr/bin"

    def test_root_refuses_a_tool_missing_from_root_path(self, monkeypatch):
        monkeypatch.setattr(boot.os, "getuid", lambda: 0)
        monkeypatch.setattr(boot.shutil, "which", lambda name, path=None: None)
        monkeypatch.setattr(boot.subprocess, "run", lambda command, **kw: None)

        with pytest.raises(FileNotFoundError, match="groupmod"):
            boot.main()

    def test_root_defaults_to_the_first_linux_user(self, monkeypatch):
        commands = []
        monkeypatch.setattr(boot.os, "getuid", lambda: 0)
        monkeypatch.setattr(boot.subprocess, "run",
                            lambda command, **kw: commands.append(list(command)))
        monkeypatch.delenv("HOST_UID", raising=False)
        monkeypatch.delenv("HOST_GID", raising=False)
        monkeypatch.setattr(boot.os, "execv", lambda f, a: None)

        boot.main()

        assert commands[1] == ["/root-path/usermod", "-o", "-u", "1000", "-g", "1000", "node"]

    @pytest.mark.parametrize("var", ["HOST_UID", "HOST_GID"])
    @pytest.mark.parametrize("value", ["-a", "1000;id", "\u00b2", "\uff11", "abc", " 1000"])
    def test_root_refuses_a_host_id_that_is_not_digits(self, monkeypatch, var, value):
        commands = []
        monkeypatch.setattr(boot.os, "getuid", lambda: 0)
        monkeypatch.setattr(boot.subprocess, "run", lambda command, **kw: commands.append(command))
        monkeypatch.setattr(boot.os, "execv", lambda f, a: None)
        monkeypatch.setenv(var, value)

        with pytest.raises(ValueError, match=var):
            boot.main()
        assert commands == []

    def test_root_names_nodes_home_before_dropping_privileges(self, monkeypatch):
        """gosu leaves the environment alone; root's HOME is /root."""
        monkeypatch.setattr(boot.os, "getuid", lambda: 0)
        monkeypatch.setattr(boot.subprocess, "run", lambda command, **kw: None)
        monkeypatch.setattr(boot.os, "execv", lambda f, a: None)

        boot.main()

        assert boot.os.environ["HOME"] == "/home/node"

    def test_non_root_runs_the_node_phase(self, monkeypatch):
        monkeypatch.setattr(boot.os, "getuid", lambda: 1000)
        monkeypatch.setattr(boot, "run_node_phase", lambda: 7)

        assert boot.main() == 7


class TestLodgeEnv:
    """The node phase loads the data root's .env; docker no longer hands it to root."""

    @pytest.mark.parametrize("text, loaded", [
        ("A=1\nB=two words \n", {"A": "1", "B": "two words "}),
        ('\ufeffQ="x"\n', {"Q": '"x"'}),  # BOM dropped, quotes kept, as docker did
        ("  C=3\r\n# D=4\n\nE\nexport F=5\nG=${A}\n=x\nH=1\nH=2", {"C": "3", "G": "${A}", "H": "2"}),
    ])
    def test_reads_the_file_the_way_docker_env_file_did(self, tmp_path, text, loaded):
        (tmp_path / ".env").write_bytes(text.encode())
        target = {}
        boot._load_lodge_env(tmp_path, target)
        assert target == loaded

    def test_a_key_already_set_wins(self, tmp_path):
        (tmp_path / ".env").write_text("A=file\nB=b\n")
        target = {"A": "host"}
        boot._load_lodge_env(tmp_path, target)
        assert target == {"A": "host", "B": "b"}

    @pytest.mark.parametrize("make, warned", [
        (lambda env: None, False),
        (lambda env: env.mkdir(), False),
        (lambda env: env.write_bytes(b"A=\xff\n"), True),
        (lambda env: (env.write_text("A=1\n"), env.chmod(0)), True),
    ])
    def test_a_missing_or_broken_file_never_stops_boot(self, tmp_path, capsys, make, warned):
        make(tmp_path / ".env")
        if warned and (tmp_path / ".env").stat().st_mode & 0o777 == 0 and boot.os.getuid() == 0:
            pytest.skip("root reads a mode-000 file")
        target = {}
        boot._load_lodge_env(tmp_path, target)
        assert target == {}
        assert ("was not loaded" in capsys.readouterr().err) is warned

    def test_a_zone_from_the_file_applies_to_this_process(self, tmp_path):
        (tmp_path / ".env").write_text("TZ=Asia/Tokyo\n")
        saved = boot.os.environ.pop("TZ", None)
        try:
            boot._load_lodge_env(tmp_path)
            assert boot.time.localtime().tm_gmtoff == 9 * 3600
        finally:
            boot.os.environ.pop("TZ", None)
            if saved is not None:
                boot.os.environ["TZ"] = saved
            boot.time.tzset()

    def test_the_node_phase_loads_it_after_scaffolding_and_before_anything_reads_it(self, tmp_path, monkeypatch):
        calls = []
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        monkeypatch.setattr(boot, "resolve_install_root", lambda _: tmp_path)
        monkeypatch.setattr(boot, "scaffold_lodge", lambda *a: calls.append("scaffold"))
        monkeypatch.setattr(boot, "_load_lodge_env", lambda wolts: calls.append(("load", wolts)))

        def stop(_):
            calls.append("resolve_wolt_name")
            raise RuntimeError("stop")
        monkeypatch.setattr(boot, "resolve_wolt_name", stop)

        with pytest.raises(RuntimeError, match="stop"):
            boot.run_node_phase()
        assert calls == ["scaffold", ("load", tmp_path), "resolve_wolt_name"]


class TestEngineHomes:
    """State folders in the mount exist before any engine is started."""

    def test_a_fresh_mount_gets_both_folders(self, tmp_path):
        wolts = tmp_path / "wolts"
        wolts.mkdir()
        boot.ensure_engine_homes(wolts, {})
        assert (wolts / ".codex").is_dir()
        assert (wolts / ".gemini").is_dir()

    def test_the_antigravity_link_resolves_after_boot(self, tmp_path):
        wolts = tmp_path / "wolts"
        wolts.mkdir()
        link = tmp_path / "home" / ".gemini"
        link.parent.mkdir()
        link.symlink_to(wolts / ".gemini")
        assert not link.exists()
        boot.ensure_engine_homes(wolts, {})
        assert link.is_dir()

    def test_codex_home_follows_the_environment(self, tmp_path):
        wolts = tmp_path / "wolts"
        wolts.mkdir()
        custom = tmp_path / "elsewhere" / "codex"
        boot.ensure_engine_homes(wolts, {"CODEX_HOME": str(custom)})
        assert custom.is_dir()
        assert not (wolts / ".codex").exists()

    def test_existing_folders_are_left_alone(self, tmp_path):
        wolts = tmp_path / "wolts"
        (wolts / ".gemini").mkdir(parents=True)
        (wolts / ".gemini" / "token").write_text("kept")
        boot.ensure_engine_homes(wolts, {})
        assert (wolts / ".gemini" / "token").read_text() == "kept"

    def test_the_image_links_antigravity_into_the_mount(self):
        dockerfile = (ROOT / "container" / "Dockerfile").read_text()
        assert "ln -s /workspace/wolts/.gemini /home/node/.gemini" in dockerfile
        assert ("ln -s /workspace/wolts/.gemini/antigravity-config"
                " /home/node/.config/antigravity") in dockerfile

    def test_the_antigravity_config_link_resolves_after_boot(self, tmp_path):
        wolts = tmp_path / "wolts"
        wolts.mkdir()
        link = tmp_path / "home" / ".config" / "antigravity"
        link.parent.mkdir(parents=True)
        link.symlink_to(wolts / ".gemini" / "antigravity-config")
        boot.ensure_engine_homes(wolts, {})
        assert link.is_dir()


def test_boot_never_picks_a_name_only_the_archive_holds(tmp_path, monkeypatch):
    """Scaffolding it would make a blank wolt that takes the archived one's grants."""
    (tmp_path / ".archive" / "pal" / "wolt").mkdir(parents=True)
    (tmp_path / "bob" / "wolt").mkdir(parents=True)
    (tmp_path / "woltspace.json").write_text(json.dumps({"claude": {"default_wolt": "pal"}}))
    monkeypatch.delenv("WOLTSPACE_WOLT_NAME", raising=False)
    monkeypatch.delenv("WOLT_NAME", raising=False)
    assert boot.resolve_wolt_name(tmp_path) == "bob"
    monkeypatch.setenv("WOLTSPACE_WOLT_NAME", "pal")
    assert boot.resolve_wolt_name(tmp_path) == "bob"


def test_the_image_boots_through_tini():
    """PID 1 must collect orphans; the entrypoint never does, so tini runs it."""
    dockerfile = (ROOT / "container" / "Dockerfile").read_text()
    final_stage = re.split(r"(?im)^\s*FROM\s", dockerfile)[-1]
    # Docker drops comment lines, even inside a continued RUN, and reads
    # keywords in any case.
    lines = [line.strip() for line in final_stage.splitlines()]
    lines = [line for line in lines if line and not line.startswith("#")]
    entrypoint = [line.split(None, 1) for line in lines if line.split()[0].upper() == "ENTRYPOINT"]
    assert [json.loads(args) for _, args in entrypoint] == [
        ["/usr/bin/tini", "--", "/usr/local/bin/woltspace", "container-entrypoint"]
    ]
    apt_list = "\n".join(lines).split("apt-get install -y \\\n", 1)[1].split("&&", 1)[0]
    assert "tini" in apt_list.split()
