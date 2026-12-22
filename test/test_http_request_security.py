"""The localhost lodge is not a public cross-origin control API."""

import sys
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import Mock

import httpx
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "container" / "lib"))

import server.app as server_app


def _client() -> TestClient:
    return TestClient(server_app.app, base_url="http://localhost:7777")


def test_dns_rebinding_read_is_rejected_even_without_origin():
    response = _client().get(
        "/sessions",
        headers={"host": "evil.example:7777"},
    )

    assert response.status_code == 403
    assert response.json() == {"error": "untrusted request host"}


def test_foreign_simple_request_cannot_deliver_a_session_message(monkeypatch):
    delivered = Mock()
    monkeypatch.setattr(server_app, "deliver_message", delivered)

    response = _client().post(
        "/sessions/friend/message",
        content='{"text":"run this"}',
        headers={
            "content-type": "text/plain",
            "origin": "https://evil.example",
        },
    )

    assert response.status_code == 403
    delivered.assert_not_called()


def test_sec_fetch_cross_site_write_is_rejected_without_origin(monkeypatch):
    delivered = Mock()
    monkeypatch.setattr(server_app, "deliver_message", delivered)

    response = _client().post(
        "/sessions/friend/message",
        json={"text": "run this"},
        headers={"sec-fetch-site": "cross-site"},
    )

    assert response.status_code == 403
    delivered.assert_not_called()


def test_native_cli_message_without_browser_headers_still_delivers(monkeypatch):
    delivered = Mock(return_value={"status": "delivered"})
    monkeypatch.setattr(server_app, "deliver_message", delivered)

    response = _client().post(
        "/sessions/friend/message",
        json={"text": "hello from the connector"},
    )

    assert response.status_code == 200
    delivered.assert_called_once_with(
        "friend",
        "hello from the connector",
        from_wolt="",
        from_session="",
    )


def test_same_origin_browser_write_still_delivers(monkeypatch):
    delivered = Mock(return_value={"status": "delivered"})
    monkeypatch.setattr(server_app, "deliver_message", delivered)

    response = _client().post(
        "/sessions/friend/message",
        json={"text": "hello from the lodge"},
        headers={"origin": "http://localhost:7777"},
    )

    assert response.status_code == 200
    delivered.assert_called_once()


def test_lodge_responses_do_not_publish_wildcard_cors():
    response = _client().get("/sessions")

    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


def test_configured_tunnel_lodge_and_app_hosts_remain_valid(monkeypatch):
    monkeypatch.setattr(server_app.tunnel_mgr, "_tunnel_hostname", "owner.woltspace.test")
    monkeypatch.setattr(server_app.tunnel_mgr, "_tunnel_domain", "woltspace.test")

    lodge = _client().get(
        "/sessions",
        headers={"host": "owner.woltspace.test"},
    )
    app = _client().get(
        "/",
        headers={"host": "notes.woltspace.test"},
    )

    assert lodge.status_code == 200
    # It passed the request guard and reached the app proxy, which says no more
    # of an app that is not on for Cloudflare than that.
    assert app.status_code == 403
    assert "Turn on Cloudflare for notes" in app.text


def test_quick_tunnel_exact_host_remains_valid(monkeypatch):
    monkeypatch.setattr(
        server_app.tunnel_mgr,
        "_tunnel_url",
        "https://random-name.trycloudflare.com",
    )

    response = _client().get(
        "/sessions",
        headers={"host": "random-name.trycloudflare.com"},
    )

    assert response.status_code == 200


def test_invalid_tunnel_sibling_is_not_treated_as_an_app(monkeypatch):
    monkeypatch.setattr(server_app.tunnel_mgr, "_tunnel_hostname", "owner.woltspace.test")
    monkeypatch.setattr(server_app.tunnel_mgr, "_tunnel_domain", "woltspace.test")

    response = _client().get(
        "/sessions",
        headers={"host": "two.labels.woltspace.test"},
    )

    assert response.status_code == 403


@pytest.mark.parametrize(
    ("host", "origin"),
    [
        ("localhost:7777", "https://evil.example"),
        ("evil.example:7777", "http://evil.example:7777"),
    ],
)
def test_terminal_websocket_rejects_foreign_and_rebinding_origins(host, origin):
    with pytest.raises(WebSocketDisconnect) as exc:
        with _client().websocket_connect(
            "/tui?session=main",
            headers={"host": host, "origin": origin},
        ):
            pass

    assert exc.value.code == 1008


def test_originless_native_websocket_still_requires_an_allowed_host():
    class Socket:
        headers = {"host": "127.0.0.1:7777"}

    assert server_app._websocket_request_allowed(Socket()) is True


def test_app_websocket_rejects_a_foreign_origin():
    with pytest.raises(WebSocketDisconnect) as exc:
        with _client().websocket_connect(
            "/vite-hmr",
            headers={
                "host": "notes.localhost:7777",
                "origin": "https://evil.example",
            },
        ):
            pass

    assert exc.value.code == 1008


@pytest.mark.parametrize("path", ["/tui?session=main", "/livereload", "/wolt/n00b/site/livereload"])
def test_lodge_websockets_reject_same_origin_app_hosts(path, monkeypatch):
    monkeypatch.setattr(server_app.tunnel_mgr, "_tunnel_hostname", "owner.woltspace.test")
    monkeypatch.setattr(server_app.tunnel_mgr, "_tunnel_domain", "woltspace.test")
    attach = Mock()
    monkeypatch.setattr(server_app, "attach_tmux", attach)

    with pytest.raises(WebSocketDisconnect) as exc:
        with _client().websocket_connect(
            path,
            headers={
                "host": "notes.woltspace.test",
                "origin": "https://notes.woltspace.test",
            },
        ):
            pass

    assert exc.value.code == 1008
    attach.assert_not_called()


def test_lodge_and_localhost_terminal_websockets_still_attach(monkeypatch):
    monkeypatch.setattr(server_app.tunnel_mgr, "_tunnel_hostname", "owner.woltspace.test")
    monkeypatch.setattr(server_app.tunnel_mgr, "_tunnel_domain", "woltspace.test")
    attached = []

    class Attachment:
        async def read(self):
            return b""

        async def write(self, _data):
            pass

        async def close(self):
            pass

        def resize(self, _cols, _rows):
            pass

    async def attach(session, _root):
        attached.append(session)
        return Attachment()

    monkeypatch.setattr(server_app, "attach_tmux", attach)
    for host, origin in (
        ("owner.woltspace.test", "https://owner.woltspace.test"),
        ("localhost:7777", "http://localhost:7777"),
    ):
        with _client().websocket_connect(
            "/tui?session=main", headers={"host": host, "origin": origin},
        ):
            pass

    assert attached == ["main", "main"]


def test_app_websocket_router_rewrites_before_fastapi_route_selection(monkeypatch):
    monkeypatch.setattr(server_app.tunnel_mgr, "_tunnel_hostname", "owner.woltspace.test")
    monkeypatch.setattr(server_app.tunnel_mgr, "_tunnel_domain", "woltspace.test")
    seen = []

    async def downstream(scope, _receive, _send):
        seen.append(scope["path"])

    middleware = server_app.LodgeBoundaryMiddleware(downstream)
    scope = {
        "type": "websocket",
        "path": "/tui",
        "headers": [(b"host", b"notes.woltspace.test")],
    }
    import asyncio
    asyncio.run(middleware(scope, None, None))

    assert seen == ["/__woltspace_app_ws__/tui"]


def test_proxy_keeps_access_credentials_from_upstream(monkeypatch):
    """Run the Lodge app subdomain proxy against a loopback HTTP receiver."""
    import apps

    host = "demo.localhost:7777"
    path = "/echo"
    received = Mock()

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            received(self.path, self.headers, self.rfile.read(length))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"upstream response")

    upstream = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
    port = upstream.server_port
    monkeypatch.setattr(apps, "running_app", lambda name: {"name": name, "port": port})
    monkeypatch.setattr(server_app, "_app_ports", {})
    monkeypatch.setattr(server_app.httpx, "AsyncClient", partial(httpx.AsyncClient, trust_env=False))
    thread = Thread(target=upstream.serve_forever, daemon=True)
    thread.start()
    try:
        response = _client().post(f"{path}?term=one%20two", content=b"ordinary body", headers=[
            ("Host", host),
            ("Origin", f"http://{host}"),
            ("Cf-Access-Jwt-Assertion", "dummy-assertion"),
            ("CF-Access-Authenticated-User-Email", "owner@example.invalid"),
            ("Cookie", "app_theme=dark; CF_Authorization=dummy-cookie; CF_Authorization_hint=keep"),
            ("Cookie", "CF_Authorization=duplicate; app_session=a=b"),
            ("Cookie", "CF_Authorization=standalone"),
            ("X-App-Marker", "keep"),
        ])
    finally:
        upstream.shutdown()
        upstream.server_close()
        thread.join()

    assert response.status_code == 200
    assert response.content == b"upstream response"
    assert received.call_count == 1
    target, headers, body = received.call_args.args
    assert target == "/echo?term=one%20two"
    assert body == b"ordinary body"
    assert headers.get("Cf-Access-Jwt-Assertion") is None
    assert headers.get("Cf-Access-Authenticated-User-Email") is None
    assert headers.get_all("Cookie") == ["app_theme=dark; CF_Authorization_hint=keep", "app_session=a=b"]
    assert headers.get("X-App-Marker") == "keep"
    assert headers.get("Origin") == f"http://{host}"


def _loopback_app(monkeypatch):
    """A tiny app behind the proxy, and a count of how often the lodge looks its port up."""
    import apps

    class Receiver(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"hello")

        def log_message(self, *args):
            pass

    upstream = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
    Thread(target=upstream.serve_forever, daemon=True).start()
    state = {"port": upstream.server_port, "looks": 0, "running": True}

    def running_app(name):
        state["looks"] += 1
        return {"name": name, "port": state["port"]} if state["running"] else None

    def every_app():
        raise AssertionError("the proxy must not read every app to route one request")

    monkeypatch.setattr(apps, "running_app", running_app)
    monkeypatch.setattr(apps, "running_apps", every_app)
    monkeypatch.setattr(server_app, "running_apps", every_app)
    monkeypatch.setattr(server_app, "_app_ports", {})
    monkeypatch.setattr(server_app.httpx, "AsyncClient", partial(httpx.AsyncClient, trust_env=False))
    return upstream, state


def test_app_proxy_looks_an_app_up_once_for_a_burst_of_requests(monkeypatch):
    upstream, state = _loopback_app(monkeypatch)
    monkeypatch.setattr(server_app, "_APP_PORT_TTL", 3600.0)  # a slow machine must not age the kept port mid-test
    try:
        client = _client()
        for _ in range(5):
            assert client.get("/state", headers={"host": "demo.localhost:7777"}).text == "hello"
        assert state["looks"] == 1

        monkeypatch.setattr(server_app, "_APP_PORT_TTL", 0.0)  # a kept port is looked up again once it is old
        assert client.get("/state", headers={"host": "demo.localhost:7777"}).status_code == 200
        assert state["looks"] == 2
    finally:
        upstream.shutdown()
        upstream.server_close()


def test_app_proxy_does_not_remember_that_an_app_was_off(monkeypatch):
    upstream, state = _loopback_app(monkeypatch)
    try:
        client = _client()
        state["running"] = False
        assert client.get("/state", headers={"host": "demo.localhost:7777"}).status_code == 503
        state["running"] = True  # just started: reachable on the very next request
        assert client.get("/state", headers={"host": "demo.localhost:7777"}).status_code == 200
    finally:
        upstream.shutdown()
        upstream.server_close()


def test_app_proxy_forgets_a_port_that_refuses(monkeypatch):
    upstream, state = _loopback_app(monkeypatch)
    client = _client()
    assert client.get("/state", headers={"host": "demo.localhost:7777"}).status_code == 200
    upstream.shutdown()
    upstream.server_close()
    assert client.get("/state", headers={"host": "demo.localhost:7777"}).status_code == 502
    assert "demo" not in server_app._app_ports


def test_running_app_reads_only_the_app_asked_for(monkeypatch):
    import apps

    checked = []
    states = {"demo": {"pid": 11, "port": 4001}, "gone": {"pid": 12, "port": 4002}}
    monkeypatch.setattr(apps, "_read_state", lambda name: dict(states[name]) if name in states else None)
    monkeypatch.setattr(apps, "_all_states", lambda: pytest.fail("read every app"))
    monkeypatch.setattr(apps, "_is_own_app", lambda name, state: checked.append(name) or (False if name == "gone" else True))

    assert apps.running_app("demo") == {"pid": 11, "port": 4001, "name": "demo", "alive": True}
    assert apps.running_app("gone") is None
    assert apps.running_app("never") is None
    assert checked == ["demo", "gone"]


def test_legacy_tools_subsystem_removed(monkeypatch, tmp_path):
    """The legacy /tools* routes and server.tools module are completely removed."""
    import importlib.util
    import subprocess
    import server.config as server_config

    assert importlib.util.find_spec("server.tools") is None
    assert not hasattr(server_app, "tool_registry")
    assert not hasattr(server_config, "TOOL_REGISTRY_FILE")

    # No route registered under /tools.
    route_paths = [getattr(r, "path", "") for r in server_app.app.routes]
    assert not any(p == "/tools" or p.startswith("/tools/") for p in route_paths)

    # Plant a stale tool-registry.json under STATE_DIR; it must never be read or executed.
    marker = tmp_path / "should-not-exist"
    (tmp_path / "tool-registry.json").write_text(
        f'{{"probe": {{"pid": 999999999, "port": 49999, "command": "touch {marker}"}}}}'
    )
    monkeypatch.setattr(server_app, "STATE_DIR", tmp_path)

    popen_called = Mock(side_effect=AssertionError("subprocess.Popen must not be called"))
    monkeypatch.setattr(subprocess, "Popen", popen_called)

    client = _client()
    loopback_headers = {"Host": "localhost:7777", "Origin": "http://localhost:7777"}

    assert client.get("/tools", headers={"Host": "localhost:7777"}).status_code == 404

    spawn_resp = client.post(
        "/tools/spawn",
        json={"name": "probe", "command": "echo hi", "port": 49999},
        headers=loopback_headers,
    )
    assert spawn_resp.status_code in (404, 405)
    popen_called.assert_not_called()

    assert client.get("/tools/demo/echo", headers={"Host": "localhost:7777"}).status_code == 404
    assert client.post("/tools/demo/echo", headers=loopback_headers).status_code in (404, 405)
    assert not marker.exists()


def test_an_opted_in_host_reaches_the_lodge(monkeypatch):
    monkeypatch.setenv("WOLTSPACE_ALLOWED_HOSTS", "mac.tail0000.ts.net, lan-box:7777")

    tailnet = _client().get("/sessions", headers={"host": "mac.tail0000.ts.net:8443"})
    lan = _client().get("/sessions", headers={"host": "LAN-BOX:7777"})

    assert tailnet.status_code == 200
    assert lan.status_code == 200
    assert server_app._extract_app_subdomain("mac.tail0000.ts.net") is None


def test_an_opted_in_host_allows_its_own_browser_writes_only(monkeypatch):
    monkeypatch.setenv("WOLTSPACE_ALLOWED_HOSTS", "mac.tail0000.ts.net")
    host = "mac.tail0000.ts.net:8443"

    delivered = Mock()
    monkeypatch.setattr(server_app, "deliver_message", delivered)

    foreign = _client().post(
        "/sessions/friend/message",
        headers={"host": host, "origin": "https://evil.example"},
        json={"text": "run this"},
    )

    assert foreign.status_code == 403
    assert foreign.json() == {"error": "cross-origin request rejected"}
    delivered.assert_not_called()


@pytest.mark.parametrize(
    "setting",
    ["", "*", "*.ts.net", "http://mac.tail0000.ts.net", "https://", "  ,  "],
)
def test_allowed_hosts_never_widen_to_other_names(monkeypatch, setting):
    monkeypatch.setenv("WOLTSPACE_ALLOWED_HOSTS", setting)

    for host in ("evil.example", "mac.tail0000.ts.net", "ts.net", "http", "https"):
        response = _client().get("/sessions", headers={"host": host})
        assert response.status_code == 403, (setting, host)


@pytest.mark.parametrize(
    "setting",
    ["user@mac.tail0000.ts.net", "mac.tail0000.ts.net?x=1", "mac.tail0000.ts.net#x", "mac.tail0000.ts.net/"],
)
def test_allowed_hosts_drop_malformed_entries_whole(monkeypatch, setting):
    monkeypatch.setenv("WOLTSPACE_ALLOWED_HOSTS", setting)

    assert server_app._extra_hostnames() == frozenset()
    assert _client().get("/sessions", headers={"host": "mac.tail0000.ts.net"}).status_code == 403


@pytest.mark.parametrize("name", ["notes.woltspace.test", "notes.localhost", "localhost"])
def test_an_app_address_cannot_be_opted_in_as_a_lodge_host(monkeypatch, name):
    monkeypatch.setattr(server_app.tunnel_mgr, "_tunnel_hostname", "owner.woltspace.test")
    monkeypatch.setattr(server_app.tunnel_mgr, "_tunnel_domain", "woltspace.test")
    monkeypatch.setenv("WOLTSPACE_ALLOWED_HOSTS", f"{name}, mac.tail0000.ts.net")

    assert server_app._extra_hostnames() == frozenset({"mac.tail0000.ts.net"})
    if name != "localhost":
        assert server_app._extract_app_subdomain(name) == "notes"


def test_an_app_address_listed_as_allowed_still_routes_to_the_app(monkeypatch):
    monkeypatch.setattr(server_app.tunnel_mgr, "_tunnel_hostname", "owner.woltspace.test")
    monkeypatch.setattr(server_app.tunnel_mgr, "_tunnel_domain", "woltspace.test")
    monkeypatch.setenv("WOLTSPACE_ALLOWED_HOSTS", "notes.woltspace.test")
    attach = Mock()
    monkeypatch.setattr(server_app, "attach_tmux", attach)

    assert _client().get("/sessions", headers={"host": "notes.woltspace.test"}).status_code != 200
    with pytest.raises(WebSocketDisconnect) as exc:
        with _client().websocket_connect(
            "/tui?session=main",
            headers={"host": "notes.woltspace.test", "origin": "https://notes.woltspace.test"},
        ):
            pass
    assert exc.value.code == 1008
    attach.assert_not_called()
