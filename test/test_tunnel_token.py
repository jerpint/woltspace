"""cloudflared launches: the named-tunnel token never appears on a command line,
and a quick tunnel never makes public visitors look local to the lodge."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "container" / "lib"))

import pytest  # noqa: E402

import tunnel  # noqa: E402


class _Proc:
    pid = 4242

    def poll(self):
        return None


def test_named_tunnel_token_goes_in_the_environment_not_argv(monkeypatch):
    monkeypatch.delenv("WOLTSPACE_TEST", raising=False)
    seen = {}

    def fake_popen(cmd, **kwargs):
        seen["cmd"] = cmd
        seen["env"] = kwargs.get("env")
        return _Proc()

    monkeypatch.setattr(tunnel.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(tunnel.time, "sleep", lambda _s: None)

    result = tunnel.start_named_tunnel("tok-very-secret", host_header="lodge.example")

    assert result["pid"] == 4242
    assert seen["cmd"][:3] == ["cloudflared", "tunnel", "run"]
    assert not any("tok-very-secret" in part for part in seen["cmd"])
    assert "--token" not in seen["cmd"]
    assert seen["env"]["TUNNEL_TOKEN"] == "tok-very-secret"
    assert seen["cmd"][-2:] == ["--http-host-header", "lodge.example"]


LOOPBACK = ["localhost", "LOCALHOST", "localhost.", "localhost:7777", "foo.localhost", "127.0.0.1",
            "127.0.0.1:7777", "127.0.0.2", "::1", "[::1]", "[::1]:7777", "0:0:0:0:0:0:0:1", "::ffff:127.0.0.1"]


@pytest.mark.parametrize("lodge_port", [None, "8123"])
@pytest.mark.parametrize("host", LOOPBACK)
def test_a_loopback_host_header_on_the_lodge_port_is_refused(monkeypatch, tmp_path, lodge_port, host):
    monkeypatch.delenv("PORT", raising=False)
    if lodge_port:
        monkeypatch.setenv("WOLTSPACE_PORT", lodge_port)
    else:
        monkeypatch.delenv("WOLTSPACE_PORT", raising=False)
    monkeypatch.setattr(tunnel.subprocess, "Popen", lambda *a, **k: pytest.fail("spawned"))
    log = tmp_path / "cloudflared.log"
    with pytest.raises(ValueError, match="loopback"):
        tunnel.start_cloudflared(int(lodge_port or 7777), host_header=host, log_path=str(log))
    assert not log.exists()


@pytest.mark.parametrize("port, host, flag", [
    (7777, None, None),                    # the lodge's own quick tunnel: no header at all
    (7777, "lodge.example", "lodge.example"),
    (8000, "localhost", "localhost"),      # a per-app tunnel keeps its header
])
def test_other_quick_tunnels_still_start(monkeypatch, tmp_path, port, host, flag):
    monkeypatch.delenv("WOLTSPACE_TEST", raising=False)
    monkeypatch.delenv("WOLTSPACE_PORT", raising=False)
    monkeypatch.delenv("PORT", raising=False)
    log = tmp_path / "cloudflared.log"
    seen = {}

    def fake_popen(cmd, **kwargs):
        seen["cmd"] = cmd
        log.write_text("https://abc-def.trycloudflare.com\n")
        return _Proc()

    monkeypatch.setattr(tunnel.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(tunnel.time, "sleep", lambda _s: None)
    kwargs = {} if host is None else {"host_header": host}
    assert tunnel.start_cloudflared(port, log_path=str(log), **kwargs)["url"] == "https://abc-def.trycloudflare.com"
    assert seen["cmd"][:4] == ["cloudflared", "tunnel", "--url", f"http://localhost:{port}"]
    assert seen["cmd"][4:] == ([] if flag is None else ["--http-host-header", flag])
