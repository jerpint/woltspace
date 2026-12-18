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
    # It passed the request guard and reached the app proxy. The app is simply
    # not running in this isolated test.
    assert app.status_code == 503
    assert "not running" in app.text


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

    middleware = server_app.AppWebSocketRoutingMiddleware(downstream)
    scope = {
        "type": "websocket",
        "path": "/tui",
        "headers": [(b"host", b"notes.woltspace.test")],
    }
    import asyncio
    asyncio.run(middleware(scope, None, None))

    assert seen == ["/__woltspace_app_ws__/tui"]


@pytest.mark.parametrize(("host", "path"), [
    ("demo.localhost:7777", "/echo"),
    ("localhost:7777", "/tools/demo/echo"),
])
def test_proxy_keeps_access_credentials_from_upstream(monkeypatch, host, path):
    """Run both Lodge proxy entry points against a loopback HTTP receiver."""
    import apps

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
    monkeypatch.setattr(server_app.tool_registry, "get", lambda name: {"name": name, "port": port})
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


def test_a_refused_host_is_logged_with_its_tunnel_headers(caplog, monkeypatch):
    monkeypatch.setattr(server_app, "_refused_hosts", {})
    with caplog.at_level("WARNING", logger="woltspace.origin_guard"):
        response = _client().get(
            "/sessions",
            headers={"host": "stray.trycloudflare.com", "cf-ray": "8f00aa-YYZ", "cf-connecting-ip": "203.0.113.9"},
        )

    assert response.status_code == 403
    [record] = [r for r in caplog.records if r.name == "woltspace.origin_guard"]
    message = record.getMessage()
    assert "'stray.trycloudflare.com'" in message and "'/sessions'" in message
    assert "'8f00aa-YYZ'" in message and "'203.0.113.9'" in message


def test_a_refused_host_logs_once_then_a_count_per_minute(caplog, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(server_app, "_refused_hosts", {})
    monkeypatch.setattr(server_app.time, "monotonic", lambda: clock[0])
    client = _client()

    def knock(host="scan.example"):
        assert client.get("/sessions", headers={"host": host}).status_code == 403

    with caplog.at_level("WARNING", logger="woltspace.origin_guard"):
        for _ in range(5):
            knock()
        clock[0] += 61
        knock()
        knock("other.example")

    lines = [r.getMessage() for r in caplog.records if r.name == "woltspace.origin_guard"]
    assert len(lines) == 3
    assert "'scan.example'" in lines[0] and "0 more since last line" in lines[0]
    assert "'scan.example'" in lines[1] and "5 more since last line" in lines[1]
    assert "'other.example'" in lines[2]


def test_a_full_host_table_still_names_new_hosts_and_forgets_quiet_ones(caplog, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(server_app, "_refused_hosts", {})
    monkeypatch.setattr(server_app, "_REFUSED_HOSTS_MAX", 2)
    monkeypatch.setattr(server_app.time, "monotonic", lambda: clock[0])
    client = _client()

    def knock(host):
        assert client.get("/sessions", headers={"host": host}).status_code == 403

    with caplog.at_level("WARNING", logger="woltspace.origin_guard"):
        knock("a.example")
        knock("b.example")
        knock("c.example")  # table full: shared bucket, but the line names c
        clock[0] += 3601
        knock("d.example")  # a and b are quiet for an hour: dropped, d gets its own entry

    lines = [r.getMessage() for r in caplog.records if r.name == "woltspace.origin_guard"]
    assert len(lines) == 4
    assert "'c.example'" in lines[2]
    assert "'d.example'" in lines[3]
    assert "d.example" in server_app._refused_hosts and "a.example" not in server_app._refused_hosts
