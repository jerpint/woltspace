"""Tests for staged launch prompts and tmux launch error reporting.

Covers:
1. New session with a ~60 KB prompt containing shell metacharacters, \\r\\n, \\r,
   newlines, quotes, leading / or -, and non-ASCII — exercised through the real
   run-session.sh, real session-reg, a stub engine, and a real private tmux.
2. Resume on all three paths (existing pane paste, new window, fresh tmux),
   plus real run-session.sh + real private tmux resume with a ~60 KB prompt.
3. Empty prompt, single-use consumption (no replay), and concurrent isolation.
4. Cleanup on definite failure (inbox on and off); slow boot and tmux timeout
   keep the staged prompt; loud failure if staged prompt is unreadable.
5. Privacy & permissions (0700 dir, 0600 file, excluded from backup, not in
   tmux command, error text, or session-boot.log).
6. Tmux refusal error leads with tmux's stderr, never the command, and reaches
   POST /sessions/new/lodge's JSON error response.
7. Pre-update session records resume cleanly.
8. Every harness (spawn and resume) keeps the prompt as data, never shell.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
requires_tmux = pytest.mark.skipif(
    not shutil.which("tmux"), reason="tmux not installed"
)


def _tricky_prompt(target_bytes: int = 60 * 1024, tag: str = "LONG") -> str:
    """Build a ~60 KB prompt with shell metacharacters, \\r\\n, \\r, leading / and -, quotes, non-ASCII."""
    header = (
        f"/{tag}-START\r\n"
        "-leading-dash --flag\rcarriage\n"
        "single 'quotes' and \"double quotes\"\n"
        "subshell $(echo INJECTED) and `echo BACKTICK` and ; echo SEMI\n"
        "non-ascii: café naïve 日本語 🦫\n"
    )
    footer = f"\r\n/{tag}-END\n"
    body_unit = "line with 'q' \"dq\" $(nope) `nope` café 0123456789\r\n"
    need = max(0, target_bytes - len(header.encode()) - len(footer.encode()))
    reps = (need // len(body_unit.encode())) + 1
    return header + (body_unit * reps) + footer


def _setup_wolt(tmp_path: Path, monkeypatch, wolt: str = "pal", harness: str = "claude"):
    import paths
    import sessions
    import sites

    monkeypatch.setattr(sessions, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(paths, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(sites, "WOLTS_DIR", tmp_path)

    wolt_dir = tmp_path / wolt / "wolt"
    wolt_dir.mkdir(parents=True, exist_ok=True)
    (wolt_dir / "wolt.json").write_text(json.dumps({
        "name": wolt,
        "type": "beaver",
        "harness": harness,
    }))
    site_dir = wolt_dir / "site"
    site_dir.mkdir(exist_ok=True)
    (site_dir / "index.html").write_text("<h1>pal</h1>")
    return tmp_path / wolt


def _extract_prompt_key(cmd: str) -> str:
    tokens = shlex.split(cmd)
    assert "--prompt-key" in tokens, f"missing --prompt-key in: {cmd}"
    return tokens[tokens.index("--prompt-key") + 1]


class TestLaunchPromptStore:
    """Private file staging, permissions, CRLF preservation, single-use, and failure behavior."""

    def test_permissions_crlf_and_backup_exclusion(self, tmp_path):
        import sessions
        from woltspace.backup import _dir_excluded

        prompt = _tricky_prompt(60 * 1024)
        assert "\r\n" in prompt and "\rcarriage\n" in prompt
        key = sessions._write_launch_prompt(tmp_path, prompt)
        d = sessions._launch_prompts_dir(tmp_path)
        p = sessions._launch_prompt_path(tmp_path, key)

        assert stat.S_IMODE(d.stat().st_mode) == 0o700
        assert stat.S_IMODE(p.stat().st_mode) == 0o600
        rel = d.relative_to(tmp_path).as_posix()
        assert ".cache" in rel.split("/")
        assert _dir_excluded(".cache", ".space/.cache", d.parent)

        # Bytes round-trip: \r\n and bare \r are preserved unchanged
        assert sessions._consume_launch_prompt(tmp_path, key) == prompt
        assert not p.exists()

    def test_missing_prompt_fails_loudly(self, tmp_path, monkeypatch):
        import sessions

        _setup_wolt(tmp_path, monkeypatch)
        reg = sessions.SessionRegistry(tmp_path)
        reg.create("pal-test-000001", wolt="pal", harness="claude", dir=str(tmp_path / "pal"))

        missing_key = "a" * 32
        with pytest.raises(ValueError, match="launch prompt could not be read"):
            sessions.prepare_session_command("pal-test-000001", "spawn", prompt_key=missing_key)

    def test_concurrent_launches_never_swap_prompts(self, tmp_path):
        import sessions

        p1 = _tricky_prompt(60 * 1024, tag="FIRST")
        p2 = _tricky_prompt(60 * 1024, tag="SECOND")
        k1 = sessions._write_launch_prompt(tmp_path, p1)
        k2 = sessions._write_launch_prompt(tmp_path, p2)
        assert k1 != k2
        assert sessions._consume_launch_prompt(tmp_path, k2) == p2
        assert sessions._consume_launch_prompt(tmp_path, k1) == p1

    def test_empty_prompt_creates_no_file_or_flag(self, tmp_path, monkeypatch):
        import sessions

        _setup_wolt(tmp_path, monkeypatch)
        with patch("sessions.subprocess.run") as mock_run:
            sessions.start_session(wolt="pal", prompt="", routing={"adapter": "lodge"})
        shell_cmd = mock_run.call_args[0][0][-1]
        assert "--prompt-key" not in shell_cmd
        d = sessions._launch_prompts_dir(tmp_path)
        assert not d.exists() or list(d.iterdir()) == []


class TestRealRunSessionAndTmux:
    """Results 1, 2, 5: real run-session.sh + real session-reg + stub engine in private tmux."""

    @requires_tmux
    @pytest.mark.parametrize("mode", ["spawn", "resume"])
    def test_60kb_prompt_through_real_run_session_in_private_tmux(self, tmp_path, monkeypatch, mode):
        import sessions
        from session_runtime import RuntimeHandle, TmuxSessionRuntime

        wolt_dir = _setup_wolt(tmp_path, monkeypatch, harness="claude")
        prompt = _tricky_prompt(60 * 1024, tag=f"REAL_{mode.upper()}")
        assert len(prompt.encode("utf-8")) > 60 * 1024

        # Stub claude binary (exec'd by the real container/bin/wclaude) that records its exact argv
        argv_out = tmp_path / f"argv-{mode}.json"
        stub_bin = tmp_path / "stub-bin"
        stub_bin.mkdir(exist_ok=True)
        claude_stub = stub_bin / "claude"
        claude_stub.write_text(
            f"#!{sys.executable}\n"
            "import json, sys, time\n"
            f"open({str(argv_out)!r}, 'w', encoding='utf-8').write(json.dumps(sys.argv[1:]))\n"
            "time.sleep(2)\n"
        )
        claude_stub.chmod(0o755)

        tmux_dir = Path(tempfile.mkdtemp(prefix="tmx-", dir="/tmp"))
        monkeypatch.setenv("TMUX_TMPDIR", str(tmux_dir))
        monkeypatch.delenv("TMUX", raising=False)
        monkeypatch.setenv("WOLTSPACE_WOLTS_DIR", str(tmp_path))
        monkeypatch.setenv("WOLTS_DIR", str(tmp_path))
        monkeypatch.delenv("WOLTSPACE_DIR", raising=False)
        monkeypatch.setenv("WOLTSPACE_PYTHON", sys.executable)
        monkeypatch.setenv("PATH", f"{stub_bin}:{ROOT / 'container' / 'bin'}:{os.environ.get('PATH', '')}")
        monkeypatch.setattr(sessions, "RUN_SESSION_SCRIPT", ROOT / "container" / "bin" / "run-session.sh")

        runtime = TmuxSessionRuntime()
        monkeypatch.setattr(sessions, "_runtime", lambda: runtime)

        try:
            if mode == "spawn":
                sessions.start_session(wolt="pal", prompt=prompt, routing={"adapter": "lodge"})
            else:
                reg = sessions.SessionRegistry(tmp_path)
                name = f"pal-resume-{os.getpid()}"
                reg.create(name, wolt="pal", harness="claude", dir=str(wolt_dir))
                reg.update(
                    name,
                    wolt="pal",
                    harness_session_id="11111111-2222-3333-4444-555555555555",
                    runtime=RuntimeHandle(name, name, "%1").to_record(),
                )
                monkeypatch.setattr(sessions, "_tmux_alive", lambda d: False)
                monkeypatch.setattr(sessions, "resolve_agent_handle", lambda *a, **kw: None)
                monkeypatch.setattr(sessions, "_await_agent", lambda *a, **kw: True)
                sessions.resume_session(name, prompt)

            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline and not argv_out.exists():
                time.sleep(0.1)
            boot_log = tmp_path / ".space" / "logs" / "session-boot.log"
            log_text = boot_log.read_text(encoding="utf-8") if boot_log.exists() else "<missing>"
            assert argv_out.exists(), f"real run-session.sh ({mode}) did not reach stub wclaude; boot_log={log_text!r}"
            argv = json.loads(argv_out.read_text(encoding="utf-8"))
            assert any(prompt in arg for arg in argv), f"60 KB prompt not delivered verbatim in {mode}"
            # Staged prompt was consumed and removed
            d = sessions._launch_prompts_dir(tmp_path)
            assert list(d.glob("*.prompt")) == []
            # Boot log must not contain the prompt
            boot_log = tmp_path / ".space" / "logs" / "session-boot.log"
            if boot_log.exists():
                assert f"REAL_{mode.upper()}-START" not in boot_log.read_text(encoding="utf-8")
        finally:
            subprocess.run(
                ["tmux", "kill-server"],
                env={**os.environ, "TMUX_TMPDIR": str(tmux_dir)},
                capture_output=True,
                check=False,
            )
            shutil.rmtree(tmux_dir, ignore_errors=True)


class TestCleanupAndSlowBoot:
    """Definite failure deletes prompt (inbox on/off); timeout & slow boot keep it."""

    @pytest.mark.parametrize("inbox_on", [True, False])
    def test_definite_failure_deletes_staged_prompt_inbox_on_and_off(self, tmp_path, monkeypatch, inbox_on):
        import sessions
        from session_runtime import TmuxLaunchError

        _setup_wolt(tmp_path, monkeypatch)
        monkeypatch.setattr(sessions, "mark_launching", lambda *a, **kw: "att123" if inbox_on else "")
        monkeypatch.setattr(
            sessions,
            "_tmux_spawn",
            MagicMock(side_effect=TmuxLaunchError(1, ["tmux"], stderr="duplicate session: x", action="tmux new-session")),
        )
        with pytest.raises(TmuxLaunchError):
            sessions.start_session(wolt="pal", prompt=_tricky_prompt(60 * 1024, tag="DEF_FAIL"), routing={"adapter": "lodge"})

        d = sessions._launch_prompts_dir(tmp_path)
        assert not d.exists() or list(d.glob("*.prompt")) == []

    def test_tmux_timeout_keeps_staged_prompt(self, tmp_path, monkeypatch):
        import sessions

        _setup_wolt(tmp_path, monkeypatch)
        monkeypatch.setattr(sessions, "_tmux_exists", lambda where: None)  # unknown
        monkeypatch.setattr(
            sessions,
            "_tmux_spawn",
            MagicMock(side_effect=subprocess.TimeoutExpired(["tmux", "new-session"], 10)),
        )
        prompt = _tricky_prompt(60 * 1024, tag="TIMEOUT")
        with pytest.raises(subprocess.TimeoutExpired):
            sessions.start_session(wolt="pal", prompt=prompt, routing={"adapter": "lodge"})

        d = sessions._launch_prompts_dir(tmp_path)
        files = list(d.glob("*.prompt"))
        assert len(files) == 1
        assert files[0].read_bytes().decode("utf-8") == prompt

    def test_slow_boot_after_await_timeout_keeps_staged_prompt(self, tmp_path, monkeypatch):
        import sessions
        from session_runtime import RuntimeHandle

        wolt_dir = _setup_wolt(tmp_path, monkeypatch)
        reg = sessions.SessionRegistry(tmp_path)
        name = "pal-slow-abc123"
        reg.create(name, wolt="pal", harness="claude", dir=str(wolt_dir))
        reg.update(
            name,
            wolt="pal",
            harness_session_id="11111111-2222-3333-4444-555555555555",
            runtime=RuntimeHandle(name, name, "%1").to_record(),
        )
        fake_rt = MagicMock()
        fake_rt.handle_is_alive.return_value = True
        monkeypatch.setattr(sessions, "_runtime", lambda: fake_rt)
        monkeypatch.setattr(sessions, "_tmux_alive", lambda d: True)
        monkeypatch.setattr(sessions, "resolve_agent_handle", lambda *a, **kw: None)
        monkeypatch.setattr(sessions, "_tmux_paste", lambda t, cmd, **kw: None)
        monkeypatch.setattr(sessions, "_await_agent", lambda *a, **kw: False)
        # Something is still booting in the session -> left alone!
        monkeypatch.setattr(sessions, "session_has_agent_process", lambda *a, **kw: True)

        prompt = _tricky_prompt(60 * 1024, tag="SLOW_BOOT")
        with pytest.raises(sessions.ResumeFailed, match="left alone"):
            sessions.resume_session(name, prompt)

        d = sessions._launch_prompts_dir(tmp_path)
        files = list(d.glob("*.prompt"))
        assert len(files) == 1, "slow boot lost its staged prompt!"
        assert files[0].read_bytes().decode("utf-8") == prompt

    def test_prompt_write_failure_on_new_session_clears_launch_marker(self, tmp_path, monkeypatch):
        import sessions

        _setup_wolt(tmp_path, monkeypatch)
        # Force inbox on so mark_launching stamps a real `launching` marker
        monkeypatch.setattr(sessions, "inbox_mode", lambda *a, **kw: "on")
        monkeypatch.setattr(sessions, "_write_launch_prompt", MagicMock(side_effect=OSError("disk full")))

        with pytest.raises(OSError, match="disk full"):
            sessions.start_session(wolt="pal", prompt="hello", routing={"adapter": "lodge"})

        reg = sessions.SessionRegistry(tmp_path)
        rows = reg.list(wolt="pal")
        assert len(rows) == 1
        row = rows[0]
        assert row["status"] == "stopped"
        assert row.get("stop_reason") == "launch_failed"
        assert "launching" not in row
        d = sessions._launch_prompts_dir(tmp_path)
        assert not d.exists() or list(d.glob("*.prompt")) == []

    @pytest.mark.parametrize("path_kind", ["paste", "new_window", "fresh_tmux"])
    def test_prompt_write_failure_on_resume_clears_marker_and_allows_retry(self, tmp_path, monkeypatch, path_kind):
        import sessions
        from session_runtime import RuntimeHandle

        wolt_dir = _setup_wolt(tmp_path, monkeypatch)
        reg = sessions.SessionRegistry(tmp_path)
        name = f"pal-wfail-{path_kind}"
        reg.create(name, wolt="pal", harness="claude", dir=str(wolt_dir))
        reg.update(
            name,
            wolt="pal",
            harness_session_id="11111111-2222-3333-4444-555555555555",
            runtime=RuntimeHandle(name, name, "%1").to_record(),
        )

        monkeypatch.setattr(sessions, "inbox_mode", lambda *a, **kw: "on")
        monkeypatch.setattr(sessions, "resolve_agent_handle", lambda *a, **kw: None)
        monkeypatch.setattr(sessions, "_await_agent", lambda *a, **kw: True)
        fake_rt = MagicMock()
        fake_rt.session_exists.return_value = path_kind != "fresh_tmux"
        fake_rt.handle_is_alive.return_value = path_kind == "paste"
        monkeypatch.setattr(sessions, "_runtime", lambda: fake_rt)
        monkeypatch.setattr(sessions, "_tmux_alive", lambda d: path_kind != "fresh_tmux")
        monkeypatch.setattr(sessions, "_tmux_paste", lambda t, cmd, **kw: None)
        monkeypatch.setattr(
            sessions,
            "_tmux_spawn_in_session",
            lambda t, cwd, cmd: RuntimeHandle(name, name, "%2"),
        )
        monkeypatch.setattr(
            sessions,
            "_tmux_spawn",
            lambda n, cwd, cmd: RuntimeHandle(n, n, "%3"),
        )

        real_write = sessions._write_launch_prompt
        with patch.object(sessions, "_write_launch_prompt", side_effect=OSError("disk full")):
            with pytest.raises(OSError, match="disk full"):
                sessions.resume_session(name, "first try")

        # Launch marker must be cleared even when tmux still exists (paste / new_window)
        row = reg.get(name, check_alive=False)
        assert "launching" not in row

        # A second resume succeeds instead of failing with "has an unresolved launch"
        with patch.object(sessions, "_write_launch_prompt", side_effect=real_write):
            res = sessions.resume_session(name, "second try")
        assert res["status"] in ("revived", "respawned")

    def test_stale_tmux_escalation_deletes_old_prompt_before_stop(self, tmp_path, monkeypatch):
        import sessions
        from session_runtime import RuntimeHandle

        wolt_dir = _setup_wolt(tmp_path, monkeypatch)
        reg = sessions.SessionRegistry(tmp_path)
        name = "pal-stale-esc"
        reg.create(name, wolt="pal", harness="claude", dir=str(wolt_dir))
        reg.update(
            name,
            wolt="pal",
            harness_session_id="11111111-2222-3333-4444-555555555555",
            runtime=RuntimeHandle(name, name, "%1").to_record(),
        )
        fake_rt = MagicMock()
        fake_rt.handle_is_alive.return_value = True
        monkeypatch.setattr(sessions, "_runtime", lambda: fake_rt)
        monkeypatch.setattr(sessions, "_tmux_alive", lambda d: True)
        monkeypatch.setattr(sessions, "resolve_agent_handle", lambda *a, **kw: None)
        pasted = []
        monkeypatch.setattr(sessions, "_tmux_paste", lambda t, cmd, **kw: pasted.append(cmd))
        # First _await_agent (in-place) fails; second (fresh tmux) succeeds
        monkeypatch.setattr(sessions, "_await_agent", MagicMock(side_effect=[False, True]))
        monkeypatch.setattr(sessions, "session_has_agent_process", lambda *a, **kw: False)

        files_at_stop = []
        def record_stop(scope):
            d = sessions._launch_prompts_dir(tmp_path)
            files_at_stop.extend(list(d.glob("*.prompt")) if d.exists() else [])

        monkeypatch.setattr(sessions, "_tmux_stop", record_stop)
        spawned = []
        monkeypatch.setattr(
            sessions,
            "_tmux_spawn",
            lambda n, cwd, cmd: spawned.append(cmd) or RuntimeHandle(n, n, "%2"),
        )

        res = sessions.resume_session(name, "escalate me")
        assert res["status"] == "respawned"
        assert files_at_stop == [], "old staged prompt was not deleted before _tmux_stop"
        k1 = _extract_prompt_key(pasted[0])
        k2 = _extract_prompt_key(spawned[0])
        assert k1 != k2
        assert sessions._consume_launch_prompt(tmp_path, k2) == "escalate me"

    @pytest.mark.parametrize("mode", ["spawn", "resume"])
    def test_run_session_cleans_prompt_when_inbox_grant_fails(self, tmp_path, mode):
        import sessions

        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        shutil.copy(ROOT / "container" / "bin" / "run-session.sh", bin_dir)
        (bin_dir / "session-reg").write_text(
            "#!/bin/bash\n"
            "case $1 in\n"
            "  get-field) echo '' ;;\n"
            "  inbox-grant) echo 'inbox-grant: store_failed' >&2; exit 1 ;;\n"
            "  *) exit 0 ;;\n"
            "esac\n"
        )
        (bin_dir / "session-reg").chmod(0o755)

        key = sessions._write_launch_prompt(tmp_path, "secret prompt")
        args = ["bash", str(bin_dir / "run-session.sh"), "pal-1"]
        if mode == "resume":
            args.append("--resume")
        args.extend(["--prompt-key", key])
        env = {"PATH": os.environ.get("PATH", ""), "WOLTSPACE_WOLTS_DIR": str(tmp_path)}
        run = subprocess.run(args, env=env, capture_output=True, text=True, timeout=15)
        assert run.returncode != 0
        assert not sessions._launch_prompt_path(tmp_path, key).exists()

    @pytest.mark.parametrize("mode", ["spawn", "resume"])
    def test_run_session_legacy_positional_prompt_still_arrives(self, tmp_path, mode):
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        out_file = tmp_path / f"legacy-{mode}.txt"
        shutil.copy(ROOT / "container" / "bin" / "run-session.sh", bin_dir)
        (bin_dir / "session-reg").write_text(
            "#!/bin/bash\n"
            "case $1 in\n"
            "  get-field|inbox-grant|discover-id|deliver-prompt|finish|update) exit 0 ;;\n"
            f"  prepare) printf '%s' \"$4\" > {shlex.quote(str(out_file))}; echo 'true' ;;\n"
            "esac\n"
        )
        (bin_dir / "session-reg").chmod(0o755)

        args = ["bash", str(bin_dir / "run-session.sh"), "pal-1"]
        if mode == "resume":
            args.append("--resume")
        args.append("legacy positional prompt")
        env = {"PATH": os.environ.get("PATH", ""), "WOLTSPACE_WOLTS_DIR": str(tmp_path)}
        run = subprocess.run(args, env=env, capture_output=True, text=True, timeout=15)
        assert run.returncode == 0, run.stderr
        assert out_file.read_text(encoding="utf-8") == "legacy positional prompt"

    def test_run_session_exits_nonzero_and_skips_engine_when_prepare_fails(self, tmp_path, monkeypatch):
        _setup_wolt(tmp_path, monkeypatch)
        import sessions

        reg = sessions.SessionRegistry(tmp_path)
        reg.create("pal-badkey", wolt="pal", harness="claude", dir=str(tmp_path / "pal"))
        ran_marker = tmp_path / "engine-ran"
        stub_bin = tmp_path / "stub-bin"
        stub_bin.mkdir()
        (stub_bin / "claude").write_text(f"#!/bin/bash\ntouch {shlex.quote(str(ran_marker))}\n")
        (stub_bin / "claude").chmod(0o755)

        env = {
            "PATH": f"{stub_bin}:{ROOT / 'container' / 'bin'}:{os.environ.get('PATH', '')}",
            "WOLTSPACE_WOLTS_DIR": str(tmp_path),
            "WOLTS_DIR": str(tmp_path),
            "WOLTSPACE_PYTHON": sys.executable,
        }
        run = subprocess.run(
            ["bash", str(ROOT / "container" / "bin" / "run-session.sh"), "pal-badkey", "--prompt-key", "f" * 32],
            env=env, capture_output=True, text=True, timeout=15,
        )
        assert run.returncode != 0
        assert "launch prompt could not be read" in run.stderr
        assert not ran_marker.exists()


class TestLongPromptResumePaths:
    """Results 2, 3, 4, 7: all three resume paths with ~60 KB prompt, no replay, cleanup on failure."""

    def _make_resumable(self, tmp_path, monkeypatch):
        import sessions
        from session_runtime import RuntimeHandle

        wolt_dir = _setup_wolt(tmp_path, monkeypatch)
        reg = sessions.SessionRegistry(tmp_path)
        name = "pal-resume-abc123"
        # Pre-update shaped record: has harness_session_id, no launch-prompt fields
        reg.create(name, wolt="pal", harness="claude", dir=str(wolt_dir))
        reg.update(
            name,
            wolt="pal",
            harness_session_id="11111111-2222-3333-4444-555555555555",
            runtime=RuntimeHandle(name, name, "%1").to_record(),
        )
        return reg, name

    def test_resume_all_three_paths_and_no_replay(self, tmp_path, monkeypatch):
        import sessions
        from session_runtime import RuntimeHandle

        reg, name = self._make_resumable(tmp_path, monkeypatch)

        # Path 1: surviving pane paste
        pasted = []
        fake_rt = MagicMock()
        fake_rt.handle_is_alive.return_value = True
        monkeypatch.setattr(sessions, "_runtime", lambda: fake_rt)
        monkeypatch.setattr(sessions, "_tmux_alive", lambda d: True)
        monkeypatch.setattr(sessions, "resolve_agent_handle", lambda *a, **kw: None)
        monkeypatch.setattr(sessions, "_tmux_paste", lambda t, cmd, **kw: pasted.append(cmd))
        monkeypatch.setattr(sessions, "_await_agent", lambda *a, **kw: True)

        p1 = _tricky_prompt(60 * 1024, tag="PATH1")
        res = sessions.resume_session(name, p1)
        assert res["status"] == "revived"
        assert p1[:30] not in pasted[0]
        key1 = _extract_prompt_key(pasted[0])
        assert sessions._consume_launch_prompt(tmp_path, key1) == p1

        # Later resume with empty prompt does NOT replay p1
        pasted.clear()
        res_empty = sessions.resume_session(name, "")
        assert res_empty["status"] == "revived"
        assert "--prompt-key" not in pasted[0]

        # Path 2: new window (pane gone, session alive)
        spawned_win = []
        fake_rt.handle_is_alive.return_value = False
        monkeypatch.setattr(
            sessions,
            "_tmux_spawn_in_session",
            lambda t, cwd, cmd: spawned_win.append(cmd) or RuntimeHandle(name, name, "%2"),
        )
        p2 = _tricky_prompt(60 * 1024, tag="PATH2")
        res2 = sessions.resume_session(name, p2)
        assert res2["status"] == "revived"
        assert p2[:30] not in spawned_win[0]
        key2 = _extract_prompt_key(spawned_win[0])
        assert sessions._consume_launch_prompt(tmp_path, key2) == p2

        # Path 3: tmux dead (fresh tmux session)
        spawned_fresh = []
        monkeypatch.setattr(sessions, "_tmux_alive", lambda d: False)
        monkeypatch.setattr(
            sessions,
            "_tmux_spawn",
            lambda n, cwd, cmd: spawned_fresh.append(cmd) or RuntimeHandle(n, n, "%3"),
        )
        p3 = _tricky_prompt(60 * 1024, tag="PATH3")
        res3 = sessions.resume_session(name, p3)
        assert res3["status"] == "respawned"
        assert p3[:30] not in spawned_fresh[0]
        key3 = _extract_prompt_key(spawned_fresh[0])
        assert sessions._consume_launch_prompt(tmp_path, key3) == p3

    def test_failed_resume_cleans_up_staged_prompt(self, tmp_path, monkeypatch):
        import sessions
        from session_runtime import TmuxLaunchError

        _, name = self._make_resumable(tmp_path, monkeypatch)
        monkeypatch.setattr(sessions, "_tmux_alive", lambda d: False)
        monkeypatch.setattr(sessions, "resolve_agent_handle", lambda *a, **kw: None)
        monkeypatch.setattr(
            sessions,
            "_tmux_spawn",
            MagicMock(side_effect=TmuxLaunchError(1, ["tmux"], stderr="can't create session", action="tmux new-session")),
        )

        with pytest.raises(TmuxLaunchError):
            sessions.resume_session(name, _tricky_prompt(60 * 1024, tag="FAIL_RESUME"))

        d = sessions._launch_prompts_dir(tmp_path)
        assert not d.exists() or list(d.glob("*.prompt")) == []


class TestTmuxErrorsAndLodgeApi:
    """Result 6: tmux refusal leads with tmux stderr, never command, and reaches POST /sessions/new/lodge."""

    def test_tmux_launch_error_leads_with_stderr_no_command(self):
        from session_runtime import TmuxSessionRuntime, TmuxLaunchError

        rt = TmuxSessionRuntime()
        cpe = subprocess.CalledProcessError(
            returncode=1,
            cmd=["tmux", "new-session", "SECRET_COMMAND_PAYLOAD"],
            output="",
            stderr="command too long\n",
        )
        with patch("session_runtime.subprocess.run", side_effect=cpe):
            with pytest.raises(TmuxLaunchError) as exc_info:
                rt.spawn("pal-1", "/tmp", "run-session.sh pal-1 SECRET_COMMAND_PAYLOAD")
        msg = str(exc_info.value)
        assert msg.startswith("command too long")
        assert "SECRET_COMMAND_PAYLOAD" not in msg
        assert isinstance(exc_info.value, subprocess.CalledProcessError)

    def test_tmux_new_window_launch_error_leads_with_stderr_no_command(self):
        from session_runtime import RuntimeHandle, TmuxSessionRuntime, TmuxLaunchError

        rt = TmuxSessionRuntime()
        cpe = subprocess.CalledProcessError(
            returncode=1,
            cmd=["tmux", "new-window", "SECRET_WINDOW_CMD"],
            output="",
            stderr="can't find session: pal-1\n",
        )
        with patch("session_runtime.subprocess.run", side_effect=cpe):
            with pytest.raises(TmuxLaunchError) as exc_info:
                rt.spawn_in_session(RuntimeHandle("pal-1", "pal-1", "%1"), "/tmp", "run-session.sh pal-1 SECRET_WINDOW_CMD")
        msg = str(exc_info.value)
        assert msg.startswith("can't find session: pal-1")
        assert "SECRET_WINDOW_CMD" not in msg
        assert isinstance(exc_info.value, subprocess.CalledProcessError)

    def test_sessions_new_lodge_returns_tmux_stderr_without_command_or_prompt(self, tmp_path, monkeypatch):
        import server.app as app_mod
        from fastapi.testclient import TestClient
        from session_runtime import TmuxLaunchError

        _setup_wolt(tmp_path, monkeypatch)
        err = TmuxLaunchError(
            1,
            ["tmux", "new-session", "SECRET_CMD_LINE"],
            stderr="command too long\n",
            action="tmux new-session",
        )
        with patch.object(app_mod, "start_session", side_effect=err):
            client = TestClient(app_mod.app, base_url="http://localhost:7777")
            resp = client.post("/sessions/new/lodge", json={"wolt": "pal", "prompt": "SECRET_PROMPT_BODY"})

        assert resp.status_code == 500
        body = resp.json()
        assert body["error"].startswith("command too long")
        assert "SECRET_CMD_LINE" not in body["error"]
        assert "SECRET_PROMPT_BODY" not in body["error"]


class TestPromptStaysDataEveryHarness:
    """Security check: prompt stays data, never shell, on every harness (spawn & resume)."""

    @pytest.mark.parametrize("harness", ["claude", "codex", "opencode", "hermes", "antigravity", "pi"])
    @pytest.mark.parametrize("mode", ["spawn", "resume"])
    def test_prompt_stays_data_never_executes_shell(self, tmp_path, monkeypatch, harness, mode):
        import harnesses
        import sessions

        wolt_dir = _setup_wolt(tmp_path, monkeypatch, harness=harness)
        reg = sessions.SessionRegistry(tmp_path)
        name = f"pal-{harness}-{mode}"
        reg.create(name, wolt="pal", harness=harness, dir=str(wolt_dir))
        if mode == "resume":
            reg.update(name, wolt="pal", harness_session_id="11111111-2222-3333-4444-555555555555")

        pwn_marker = tmp_path / f"pwned-{harness}-{mode}"
        payload = (
            f"$(touch {shlex.quote(str(pwn_marker))}) "
            f"`touch {shlex.quote(str(pwn_marker))}` "
            f"; touch {shlex.quote(str(pwn_marker))} "
            "'single' \"double\" \r\n-leading-dash /leading-slash café"
        )
        key = sessions._write_launch_prompt(tmp_path, payload)
        cmd = sessions.prepare_session_command(name, mode, prompt_key=key)

        if harnesses.get_harness(harness).get("prompt_via_paste"):
            assert "touch" not in cmd
            stored = reg.get(name, check_alive=False)
            assert payload in (stored.get("pending_boot_prompt") or "")
            return

        argv_out = tmp_path / f"argv-{harness}-{mode}.json"
        bin_dir = tmp_path / "stub-bin"
        bin_dir.mkdir(exist_ok=True)
        for exe in ("wclaude", "claude", "codex", "opencode", "hermes", "antigravity", "agy", "pi"):
            stub = bin_dir / exe
            stub.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                f"open({str(argv_out)!r}, 'w', encoding='utf-8').write(json.dumps(sys.argv[1:]))\n"
            )
            stub.chmod(0o755)

        env = {**os.environ, "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}"}
        res = subprocess.run(["bash", "-c", cmd], env=env, capture_output=True, text=True, timeout=10)
        assert res.returncode == 0, f"{harness}/{mode} stub failed: {res.stderr}"
        assert not pwn_marker.exists(), f"shell injection executed for {harness}/{mode}!"
        argv = json.loads(argv_out.read_text(encoding="utf-8"))
        assert any(payload in arg for arg in argv), f"payload missing from argv for {harness}/{mode}: {argv}"
