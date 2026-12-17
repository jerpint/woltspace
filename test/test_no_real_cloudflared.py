"""The suite's own guard against tests that start a real cloudflared (conftest)."""

import subprocess
import sys

import pytest

from conftest import _is_cloudflared, _quick_tunnels


def test_a_test_that_starts_cloudflared_fails():
    # A path that does not exist: if the guard ever breaks, this raises
    # FileNotFoundError (and fails) instead of opening a tunnel.
    with pytest.raises(pytest.fail.Exception, match="real cloudflared"):
        subprocess.Popen(["/nonexistent/bin/cloudflared", "tunnel", "--url", "http://localhost:1"])


@pytest.mark.parametrize("args, hit", [
    (["cloudflared", "tunnel", "run"], True),
    ("/usr/local/bin/cloudflared tunnel --url http://x", True),
    (b"cloudflared", True),
    (["tail", "-f", "/tmp/a-cloudflared.log"], False),
    (["python3", "-c", "print('cloudflared')"], False),
])
def test_only_cloudflared_itself_is_caught(args, hit):
    assert _is_cloudflared(args) is hit


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
def test_a_leftover_quick_tunnel_is_seen():
    stand_in = subprocess.Popen(["bash", "-c", 'exec -a cloudflared "$0" -c "import time; time.sleep(30)" tunnel --url http://localhost:1',
                                 sys.executable])
    try:
        for _ in range(50):
            if stand_in.pid in _quick_tunnels():
                break
            subprocess.run(["sleep", "0.1"])
        assert stand_in.pid in _quick_tunnels()
    finally:
        stand_in.kill()
        stand_in.wait()
    assert stand_in.pid not in _quick_tunnels()
