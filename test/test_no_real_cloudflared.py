"""The suite's own guard against tests that start a real cloudflared (conftest)."""

import subprocess
import sys

import pytest

from conftest import _is_cloudflared, _is_quick_tunnel, _quick_tunnels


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


@pytest.mark.parametrize("argv, hit", [
    ([b"cloudflared", b"tunnel", b"--url", b"http://localhost:7777"], True),
    ([b"/usr/bin/cloudflared", b"tunnel", b"--url=http://localhost:7777"], True),
    ([b"cloudflared", b"tunnel", b"run"], False),
    ([b"cloudflared", b"tunnel", b"--urlx"], False),
    ([b"python3", b"--url=http://localhost:7777"], False),
])
def test_a_quick_tunnel_argv_is_caught_in_either_url_form(argv, hit):
    assert _is_quick_tunnel(argv) is hit


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
@pytest.mark.parametrize("url_args", ["--url http://localhost:1", "--url=http://localhost:1"])
def test_a_leftover_quick_tunnel_is_seen(url_args):
    stand_in = subprocess.Popen(["bash", "-c", f'exec -a cloudflared "$0" -c "import time; time.sleep(30)" tunnel {url_args}',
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
