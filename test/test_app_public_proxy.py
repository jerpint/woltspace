"""An app on the tunnel domain answers only while it is shared, or to the owner through the Lodge.

Every test runs the lodge's real proxy against a real loopback HTTP + WebSocket app.
"""

import json
import sys
from functools import partial
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qsl, urlsplit

import httpx
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from websockets.sync.server import serve

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "container" / "lib"))

import apps  # noqa: E402
import server.app as server_app  # noqa: E402

TD = "example.test"
LODGE = f"lodge.{TD}"


@pytest.fixture
def lodge(tmp_path, monkeypatch):
    """Two running apps, `private` and `other`, behind one real loopback backend."""
    seen = []  # what reached the app: (kind, path, Cookie headers)

    def process_request(connection, request):
        if request.headers.get("Upgrade", "").lower() == "websocket":
            return None
        seen.append(("http", request.path, request.headers.get_all("Cookie")))
        return connection.respond(200, f"hello {request.path}")

    def handler(ws):
        seen.append(("ws", ws.request.path, ws.request.headers.get_all("Cookie")))
        for message in ws:
            ws.send(f"echo {message}")

    backend = serve(handler, "127.0.0.1", 0, process_request=process_request)
    Thread(target=backend.serve_forever, daemon=True).start()
    port = backend.socket.getsockname()[1]

    monkeypatch.setenv("no_proxy", "localhost,127.0.0.1")
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1")
    monkeypatch.setenv("CLOUDFLARE_TUNNEL_URL", f"https://{LODGE}")
    monkeypatch.setattr(apps, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(apps, "APPS_DIR", tmp_path / "apps")
    monkeypatch.setattr(apps, "LEGACY_PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(apps, "_RUNNING_STATE_DIR", tmp_path / ".space" / "apps")
    monkeypatch.setattr(apps, "_is_own_app", lambda name, state: True)
    monkeypatch.setattr(apps, "SHARING_ENABLED", True)
    monkeypatch.setattr(server_app.tunnel_mgr, "get_tunnel_domain", lambda: TD)
    monkeypatch.setattr(server_app.tunnel_mgr, "get_tunnel_hostname", lambda: LODGE)
    monkeypatch.setattr(server_app.tunnel_mgr, "get_tunnel_url", lambda: f"https://{LODGE}")
    monkeypatch.setattr(server_app, "_app_ports", {})
    monkeypatch.setattr(server_app, "_APP_OPEN_SPENT", {})
    monkeypatch.setattr(server_app, "_APP_PORT_TTL", 3600.0)  # only an eviction can end a kept answer
    monkeypatch.setattr(server_app.httpx, "AsyncClient", partial(httpx.AsyncClient, trust_env=False))
    for name in ("private", "other"):
        folder = tmp_path / "apps" / name
        folder.mkdir(parents=True)
        (folder / "woltspace.json").write_text(json.dumps(
            {"woltspace_version": "0.1", "name": name, "keeper": "wolt-a", "start": "true", "port": port}))
        apps._write_state(name, {"name": name, "port": port, "pid": 4321})
    try:
        yield seen
    finally:
        backend.shutdown()


def _client():
    return TestClient(server_app.app, base_url="http://localhost:7777", follow_redirects=False)


def _get(url, cookie=None, **headers):
    client = _client()
    if cookie:
        headers["cookie"] = cookie
    return client.get(url, headers=headers)


def _request(method, url, cookie=None, **headers):
    client = _client()
    if cookie:
        headers["cookie"] = cookie
    return client.request(method, url, headers=headers)


def _ws(url, cookie=None, **headers):
    """The echo of one message, or the close code the proxy refused with."""
    if cookie:
        headers["cookie"] = cookie
    try:
        with _client().websocket_connect(url, headers=headers) as ws:
            ws.send_text("ping")
            return ws.receive_text()
    except WebSocketDisconnect as exc:
        return exc.code


def _shared(name):
    detail = _client().get(f"/apps/{name}").json()
    listed = next(a for a in _client().get("/apps").json() if a["name"] == name)
    assert (detail["sharing"], detail["tunnel_url"]) == (listed["sharing"], listed["tunnel_url"])
    return detail["sharing"], detail["tunnel_url"]


def _handoff(scheme="https", path="/app/private/sub?a=1", **headers):
    """Open an app from the Lodge; return the Location it sends the owner to."""
    response = _get(f"{scheme}://{LODGE}{path}", **headers)
    assert response.status_code == 302
    assert response.headers["cache-control"] == "no-store"
    return response.headers["location"]


@pytest.mark.parametrize("case", ["unshared", "public-but-sharing-off"])
def test_a_private_app_answers_only_on_localhost(lodge, monkeypatch, case):
    if case == "public-but-sharing-off":  # a named-tunnel share that outlived the kill switch
        state = apps._read_state("private")
        apps._write_state("private", {**state, "tunnel_pid": None, "tunnel_url": f"https://private.{TD}"})
        apps._set_public("private", True)
        monkeypatch.setattr(apps, "SHARING_ENABLED", False)

    assert _get(f"https://private.{TD}/").status_code == 403
    assert _ws(f"wss://private.{TD}/hmr") == 1008
    assert lodge == []
    assert _shared("private") == (False, None)

    assert _get("http://private.localhost:7777/").text == "hello /"
    assert _ws("ws://private.localhost:7777/hmr") == "echo ping"


@pytest.mark.parametrize("unshare", ["/apps/private/unshare", "/apps/unshare-all"])
def test_share_and_unshare_take_effect_at_once(lodge, unshare):
    assert _get(f"https://private.{TD}/").status_code == 403  # kept as "not shared"

    assert _client().post("/apps/private/share").json()["tunnel_url"] == f"https://private.{TD}"
    assert _get(f"https://private.{TD}/").text == "hello /"
    assert _ws(f"wss://private.{TD}/hmr") == "echo ping"
    assert _shared("private") == (True, f"https://private.{TD}")

    assert _client().post(unshare).status_code == 200
    assert _get(f"https://private.{TD}/").status_code == 403
    assert _ws(f"wss://private.{TD}/hmr") == 1008
    assert _shared("private") == (False, None)


@pytest.mark.parametrize("scheme,forwarded,cookie_name", [
    ("https", None, "__Host-woltspace_app"),
    ("http", "https", "__Host-woltspace_app"),
    ("http", None, "_woltspace_app"),
])
def test_the_owner_opens_a_private_app_from_the_lodge(lodge, scheme, forwarded, cookie_name):
    proto = {"x-forwarded-proto": forwarded} if forwarded else {}
    location = urlsplit(_handoff(scheme, **proto))
    want_scheme = "https" if forwarded else scheme
    assert (location.scheme, location.netloc, location.path) == (want_scheme, f"private.{TD}", "/sub")
    query = parse_qsl(location.query)
    assert [k for k, _ in query] == ["a", "_woltspace_open"] and query[0] == ("a", "1")

    exchange = _get(f"{scheme}://private.{TD}/sub?{location.query}", **proto)
    assert exchange.status_code == 302
    assert exchange.headers["cache-control"] == "no-store"
    assert exchange.headers["location"] == "/sub?a=1"
    set_cookie = exchange.headers["set-cookie"]
    attrs = [part.strip().lower() for part in set_cookie.split(";")]
    assert set_cookie.startswith(f"{cookie_name}=")
    assert {"httponly", "path=/", "samesite=strict", "max-age=86400"} <= set(attrs)
    assert ("secure" in attrs) == (cookie_name.startswith("__Host-"))
    assert not any(a.startswith("domain") for a in attrs)
    assert lodge == []  # the ticket never reaches the app

    gate = set_cookie.split(";")[0]
    cookie = f"theme=dark; {gate}"
    ws_scheme = "wss" if scheme == "https" else "ws"
    origin = f"{want_scheme}://private.{TD}"
    assert _get(f"{scheme}://private.{TD}/sub?a=1", cookie, **proto).text == "hello /sub?a=1"
    assert _ws(f"{ws_scheme}://private.{TD}/hmr", cookie, origin=origin, **proto) == "echo ping"
    assert _ws(f"{ws_scheme}://private.{TD}/hmr", origin=origin, **proto) == 1008
    # The app keeps its own cookies and never sees the gate's (the WS leg forwards no cookies at all).
    assert lodge == [("http", "/sub?a=1", ["theme=dark"]), ("ws", "/hmr", [])]


def test_owner_passes_do_not_open_another_app_or_outlive_their_terms(lodge, monkeypatch):
    ticket = dict(parse_qsl(urlsplit(_handoff()).query))["_woltspace_open"]
    gate = _get(f"https://private.{TD}/?_woltspace_open={ticket}").headers["set-cookie"].split(";")[0]

    assert _get(f"https://other.{TD}/", gate).status_code == 403
    assert _ws(f"wss://other.{TD}/", gate, origin=f"https://other.{TD}") == 1008
    assert _get(f"https://other.{TD}/?_woltspace_open={ticket}").status_code == 403
    assert _get(f"https://private.{TD}/", f"__Host-woltspace_app={ticket}").status_code == 403  # a ticket is no cookie

    expired = server_app._mint_app_token("open", "private", -1)
    tampered = ticket[:-1] + ("0" if ticket[-1] != "0" else "1")
    for bad in (expired, tampered, "1.2.3", "never.sig"):
        response = _get(f"https://private.{TD}/?_woltspace_open={bad}")
        assert response.status_code == 403 and "set-cookie" not in response.headers
    assert lodge == []

    assert "_woltspace_open" not in _handoff(**{"sec-fetch-site": "cross-site"})


@pytest.mark.parametrize("path", ["//elsewhere.test/x", "/%5Cevil.test/x", "/\\evil.test/x", "//\\evil.test/x"])
def test_ticket_redemption_blocks_open_redirects(lodge, path):
    ticket = dict(parse_qsl(urlsplit(_handoff()).query))["_woltspace_open"]
    resp = _get(f"https://private.{TD}{path}?_woltspace_open={ticket}")
    assert resp.status_code == 302
    loc = resp.headers["location"]
    assert loc in {"/elsewhere.test/x", "/evil.test/x"}
    assert not loc.startswith(("//", "/\\"))


@pytest.mark.parametrize("path", ["/a%3Fb/c", "/a%23b"])
def test_ticket_redemption_preserves_percent_encoded_path(lodge, path):
    ticket = dict(parse_qsl(urlsplit(_handoff()).query))["_woltspace_open"]
    resp = _get(f"https://private.{TD}{path}?_woltspace_open={ticket}")
    assert resp.status_code == 302
    assert resp.headers["location"] == path


def test_handoff_ticket_is_single_use_and_prunes_expired(lodge, monkeypatch):
    ticket = dict(parse_qsl(urlsplit(_handoff()).query))["_woltspace_open"]

    # Wrong app, HEAD, and POST must not burn the ticket.
    assert _get(f"https://other.{TD}/?_woltspace_open={ticket}").status_code == 403
    assert _request("HEAD", f"https://private.{TD}/?_woltspace_open={ticket}").status_code == 403
    assert _request("POST", f"https://private.{TD}/?_woltspace_open={ticket}").status_code == 403

    first = _get(f"https://private.{TD}/?_woltspace_open={ticket}")
    assert first.status_code == 302 and "set-cookie" in first.headers

    second = _get(f"https://private.{TD}/?_woltspace_open={ticket}")
    assert second.status_code == 403 and "set-cookie" not in second.headers

    # Expired spent nonces are pruned on the next single-use verification.
    server_app._APP_OPEN_SPENT["stale-nonce"] = 0
    fresh = dict(parse_qsl(urlsplit(_handoff()).query))["_woltspace_open"]
    assert _get(f"https://private.{TD}/?_woltspace_open={fresh}").status_code == 302
    assert "stale-nonce" not in server_app._APP_OPEN_SPENT


def test_private_tunnel_ws_requires_same_app_origin(lodge):
    ticket = dict(parse_qsl(urlsplit(_handoff()).query))["_woltspace_open"]
    gate = _get(f"https://private.{TD}/?_woltspace_open={ticket}").headers["set-cookie"].split(";")[0]

    assert _ws(f"wss://private.{TD}/hmr", gate, origin=f"https://private.{TD}") == "echo ping"
    assert _ws(f"wss://private.{TD}/hmr", gate) == 1008
    assert _ws(f"wss://private.{TD}/hmr", gate, origin=f"https://other.{TD}") == 1008
    assert _ws(f"wss://private.{TD}/hmr", gate, origin="https://evil.test") == 1008
    assert _ws(f"wss://private.{TD}/hmr", gate, origin=f"http://private.{TD}") == 1008
    assert _ws(
        f"ws://private.{TD}/hmr", gate, origin=f"http://private.{TD}", **{"x-forwarded-proto": "https"}
    ) == 1008

    # Publicly shared app and .localhost still allow Origin-less WS upgrades.
    assert _ws("ws://private.localhost:7777/hmr") == "echo ping"
    assert _client().post("/apps/private/share").status_code == 200
    assert _ws(f"wss://private.{TD}/hmr") == "echo ping"


def test_private_tunnel_writes_reject_sibling_same_site(lodge):
    ticket = dict(parse_qsl(urlsplit(_handoff()).query))["_woltspace_open"]
    gate = _get(f"https://private.{TD}/?_woltspace_open={ticket}").headers["set-cookie"].split(";")[0]

    ok = _request(
        "POST",
        f"https://private.{TD}/save",
        gate,
        origin=f"https://private.{TD}",
        **{"sec-fetch-site": "same-origin"},
    )
    assert ok.status_code == 200

    sibling_origin = _request(
        "POST", f"https://private.{TD}/save", gate, origin=f"https://other.{TD}"
    )
    assert sibling_origin.status_code == 403

    same_site_no_origin = _request(
        "POST", f"https://private.{TD}/save", gate, **{"sec-fetch-site": "same-site"}
    )
    assert same_site_no_origin.status_code == 403


def test_a_shared_app_handoff_carries_no_ticket(lodge):
    _client().post("/apps/private/share")
    assert _handoff() == f"https://private.{TD}/sub?a=1"
