"""Tests for test-harness safety: non-eval .env loading, curl stdin config,
temp-dir pytest guard, opt-in live server probe, and WOLTSPACE_TEST tunnel block."""

import os
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = str(REPO_ROOT / "container" / "lib")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

import conftest  # noqa: E402
import tunnel  # noqa: E402

_IMPORT_TIME_WOLTS_DIR = os.environ.get("WOLTSPACE_WOLTS_DIR", "")


def test_run_tests_sh_reads_named_keys_without_sourcing(tmp_path):
    script = (REPO_ROOT / "test" / "run-tests.sh").read_text()
    assert 'source "$WOLTS_DIR/.env"' not in script

    marker = tmp_path / "pwned"
    env_file = tmp_path / ".env"
    env_file.write_text(
        f'TELEGRAM_BOT_TOKEN="tok-safe-123"\n'
        f'EVIL=$(touch "{marker}")\n'
        f'UNRELATED_KEY=should-not-export\n'
    )
    # Extract _env_file_value and run it on the crafted .env
    probe = (
        f'source <(sed -n "/^_env_file_value()/,/^}}/p" "{REPO_ROOT / "test" / "run-tests.sh"}")\n'
        f'val="$(_env_file_value "{env_file}" TELEGRAM_BOT_TOKEN)"\n'
        f'printf "%s" "$val"\n'
    )
    res = subprocess.run(["bash", "-c", probe], capture_output=True, text=True, check=True)
    assert res.stdout == "tok-safe-123"
    assert not marker.exists()


def test_run_tests_sh_tg_send_passes_token_via_curl_stdin(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    argv_log = tmp_path / "curl.argv"
    stdin_log = tmp_path / "curl.stdin"
    fake_curl = fake_bin / "curl"
    fake_curl.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" "$@" > "{argv_log}"\n'
        f'cat > "{stdin_log}"\n'
    )
    fake_curl.chmod(0o755)

    probe = (
        f'export PATH="{fake_bin}:$PATH"\n'
        'export TEST_CHAT_ID="12345"\n'
        'export TELEGRAM_BOT_TOKEN="999:secret-token-xyz"\n'
        f'source <(sed -n "/^_tg_send()/,/^}}/p" "{REPO_ROOT / "test" / "run-tests.sh"}")\n'
        '_tg_send "hello"\n'
    )
    subprocess.run(["bash", "-c", probe], capture_output=True, text=True, check=True)
    argv_text = argv_log.read_text()
    stdin_text = stdin_log.read_text()
    assert "999:secret-token-xyz" not in argv_text
    assert "--config" in argv_text
    assert "999:secret-token-xyz" in stdin_text


def test_conftest_refuses_non_temp_wolts_dir():
    env = {k: v for k, v in os.environ.items()
           if k not in ("WOLTSPACE_WOLTS_DIR", "WOLTS_DIR", "WOLTSPACE_TEST_ALLOW_LIVE")}
    env["WOLTSPACE_WOLTS_DIR"] = "/workspace/wolts"
    res = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", str(REPO_ROOT / "test" / "test_no_real_cloudflared.py")],
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode != 0
    assert "WOLTSPACE_WOLTS_DIR" in (res.stdout + res.stderr)


def test_conftest_unset_wolts_dir_creates_temp_before_module_imports():
    """When WOLTSPACE_WOLTS_DIR is unset, conftest sets a temp dir at import time
    before any test module imports platform code that reads WOLTS_DIR."""
    if os.environ.get("_WOLTSPACE_PROBE_AUTO_TEMP") == "1":
        assert _IMPORT_TIME_WOLTS_DIR and "woltspace-pytest-" in _IMPORT_TIME_WOLTS_DIR
        assert Path(_IMPORT_TIME_WOLTS_DIR).is_dir()
        return
    env = {k: v for k, v in os.environ.items()
           if k not in ("WOLTSPACE_WOLTS_DIR", "WOLTS_DIR", "CI", "GITHUB_ACTIONS", "WOLTSPACE_TEST_ALLOW_LIVE")}
    env["_WOLTSPACE_PROBE_AUTO_TEMP"] = "1"
    res = subprocess.run(
        [sys.executable, "-m", "pytest", "-q",
         f"{REPO_ROOT / 'test' / 'test_test_safety.py'}::test_conftest_unset_wolts_dir_creates_temp_before_module_imports"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stdout + res.stderr


def test_conftest_server_up_requires_explicit_opt_in(monkeypatch):
    monkeypatch.delenv("WOLTSPACE_TEST_SERVER", raising=False)
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *a, **k: pytest.fail("probed live server without WOLTSPACE_TEST_SERVER"),
    )
    assert conftest._server_up() is False


def test_start_cloudflared_blocked_when_woltspace_test_set(monkeypatch, tmp_path):
    monkeypatch.setenv("WOLTSPACE_TEST", "1")
    monkeypatch.setattr(tunnel.subprocess, "Popen", lambda *a, **k: pytest.fail("spawned cloudflared"))
    with pytest.raises(RuntimeError, match="WOLTSPACE_TEST"):
        tunnel.start_cloudflared(7777, log_path=str(tmp_path / "cf.log"))
    with pytest.raises(RuntimeError, match="WOLTSPACE_TEST"):
        tunnel.start_named_tunnel("dummy-token", log_path=str(tmp_path / "cf-named.log"))
