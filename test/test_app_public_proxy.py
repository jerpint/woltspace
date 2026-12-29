"""An app answers on the tunnel domain only while its Cloudflare switch is on, and there only while it
is shared, or to the owner through the Lodge.

Every test runs the lodge's real proxy against a real loopback HTTP + WebSocket app.
"""

import json
import socket
import sys
import time
from functools import partial
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace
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


class _Seen(list):
    """What reached the app, plus a way to rewrite a manifest."""

    manifest = None
    headers = None  # of the last HTTP request


@pytest.fixture
def lodge(tmp_path, monkeypatch):
    """Two running apps, `private` and `other`, behind one real loopback backend."""
    seen = _Seen()  # what reached the app: (kind, path, Cookie headers)

    def process_request(connection, request):
        if request.headers.get("Upgrade", "").lower() == "websocket":
            return None
        seen.append(("http", request.path, request.headers.get_all("Cookie")))
        seen.headers = {name.lower(): value for name, value in request.headers.raw_items()}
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
    monkeypatch.setattr(server_app, "WOLTS_DIR", tmp_path)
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
            {"woltspace_version": "0.1", "name": name, "keeper": "wolt-a", "start": "true", "port": port,
             "cloudflare": True}))
        apps._write_state(name, {"name": name, "port": port, "pid": 4321})
    try:
        yield seen
    finally:
        backend.shutdown()


@pytest.fixture
def manifest(tmp_path):
    """Rewrite fields of an app's woltspace.json; None drops one. Called with no fields, reads it."""
    def rewrite(name, **fields):
        path = tmp_path / "apps" / name / "woltspace.json"
        data = {k: v for k, v in {**json.loads(path.read_text()), **fields}.items() if v is not None}
        path.write_text(json.dumps(data))
        server_app._evict_app_port(name)
        return data
    return rewrite


@pytest.fixture
def restored(tmp_path):
    marker = tmp_path / ".space" / "platform" / "restored.json"

    def mark():
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("{}")
        server_app._evict_app_port()
    return mark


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


def test_access_client_credentials_stay_in_the_lodge(lodge):
    sent = {"CF-Access-Client-Id": "id", "Cf-Access-Client-Secret": "dummy", "X-App-Key": "kept"}
    assert _get("http://private.localhost:7777/", **sent).status_code == 200
    assert lodge.headers["x-app-key"] == "kept"
    assert not [name for name in lodge.headers if name.startswith("cf-access")]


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


# --- An app on an opted-in name, at its own port ---

MAC = "mac.tail0000.ts.net"


@pytest.fixture
def tailnet(lodge, monkeypatch, tmp_path):
    """`private` (port 4006) is turned on for the opted-in name; `other` (port 4010) is not."""
    monkeypatch.setenv("WOLTSPACE_ALLOWED_HOSTS", MAC)
    monkeypatch.setattr(server_app, "_tailnet_apps_kept", None)

    def manifest(name, **fields):
        path = tmp_path / "apps" / name / "woltspace.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), **fields}))
        monkeypatch.setattr(server_app, "_tailnet_apps_kept", None)

    manifest("private", port=4006, tailnet=True)
    manifest("other", port=4010)
    lodge.manifest = manifest
    return lodge


def _reached(seen):
    return [(kind, path) for kind, path, _cookies in seen]


def test_an_app_turned_on_answers_at_its_port_on_the_opted_in_name(tailnet):
    response = _get(f"https://{MAC}:4006/page?a=1")
    assert (response.status_code, response.text) == (200, "hello /page?a=1")
    assert _ws(f"wss://{MAC}:4006/live") == "echo ping"
    assert _ws(f"wss://{MAC}:4006/live", origin=f"https://{MAC}:4006") == "echo ping"


LODGE_ANSWER = "/apps/private"  # a lodge route: its JSON names the app


def _is_the_lodge(authority):
    response = _get(f"https://{authority}{LODGE_ANSWER}")
    return response.status_code == 200 and response.json()["name"] == "private"


def _lodge_socket(url):
    """Whether a lodge socket opens there: "open", or the close code it was refused with."""
    try:
        with _client().websocket_connect(url):
            return "open"
    except WebSocketDisconnect as exc:
        return exc.code


def _is_nothing(authority):
    """Neither the lodge nor an app: no page, no lodge route, no lodge socket."""
    return (
        _get(f"https://{authority}{LODGE_ANSWER}").status_code == 404
        and _get(f"https://{authority}/").status_code == 404
        and _request("POST", f"https://{authority}/apps/private/stop").status_code == 404
        and _lodge_socket(f"wss://{authority}/livereload") == 1008
    )


@pytest.mark.parametrize("port", [7777, 443, 8443, 10000, None])
def test_the_lodge_keeps_its_own_ports_on_the_opted_in_name(tailnet, port):
    assert _is_the_lodge(MAC if port is None else f"{MAC}:{port}")
    assert tailnet == []


@pytest.mark.parametrize("port", [4010, 4999])
def test_a_port_with_no_app_turned_on_is_nothing_and_never_the_lodge(tailnet, port):
    """An app's address must not become a lodge address: its pages keep their origin."""
    assert _is_nothing(f"{MAC}:{port}")
    assert tailnet == []
    assert apps.running_app("private") is not None  # the refused POST stopped nothing


def test_an_app_address_is_nothing_once_the_app_is_turned_off(tailnet):
    assert _get(f"https://{MAC}:4006/page").status_code == 200
    assert _client().post("/apps/private/tailnet", json={"on": False}).status_code == 200
    del tailnet[:]
    assert _is_nothing(f"{MAC}:4006")
    assert tailnet == []


@pytest.mark.parametrize("port", [443, 8443, 10000, 7777])
def test_an_app_never_takes_a_port_the_lodge_may_be_served_on(tailnet, port):
    tailnet.manifest("private", port=port, tailnet=True)
    _get(f"https://{MAC}:{port}/page")
    assert tailnet == []
    assert _is_the_lodge(f"{MAC}:{port}")
    tailnet.manifest("private", port=port, tailnet=False)
    refused = _client().post("/apps/private/tailnet", json={"on": True})
    assert refused.status_code == 409
    assert apps.get_app("private").tailnet is False


def test_a_port_written_next_to_an_opted_in_name_stays_the_lodge(tailnet, monkeypatch):
    monkeypatch.setenv("WOLTSPACE_ALLOWED_HOSTS", f"{MAC}:4006")
    assert _is_the_lodge(f"{MAC}:4006")
    assert tailnet == []
    # The port is the lodge's on that name only; on another opted-in name it is nobody's.
    monkeypatch.setenv("WOLTSPACE_ALLOWED_HOSTS", f"{MAC}:4006, lan-box")
    assert _is_the_lodge(f"{MAC}:4006") and _is_the_lodge("lan-box")
    assert _is_nothing("lan-box:4006")
    assert tailnet == []
    tailnet.manifest("private", tailnet=False)
    assert _client().post("/apps/private/tailnet", json={"on": True}).status_code == 409


def test_two_apps_claiming_one_port_reach_neither(tailnet):
    tailnet.manifest("other", port=4006, tailnet=True)
    assert _is_nothing(f"{MAC}:4006")
    assert tailnet == []


def test_a_restored_copy_serves_no_app_on_opted_in_names(tailnet, tmp_path):
    marker = tmp_path / ".space" / "platform" / "restored.json"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("{}")
    assert _is_nothing(f"{MAC}:4006")
    assert tailnet == []
    assert _client().post("/apps/other/tailnet", json={"on": True}).status_code == 409
    assert apps.get_app("other").tailnet is False
    assert _client().post("/apps/private/tailnet", json={"on": False}).json()["tailnet"] is False
    marker.unlink()  # the copy became the machine's lodge
    assert _client().post("/apps/other/tailnet", json={"on": True}).status_code == 200
    assert _get(f"https://{MAC}:4010/page").text == "hello /page"
    assert _is_nothing(f"{MAC}:4006")


def test_an_app_left_on_answers_again_once_the_copy_becomes_the_lodge(tailnet, tmp_path, monkeypatch):
    marker = tmp_path / ".space" / "platform" / "restored.json"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("{}")
    assert _is_nothing(f"{MAC}:4006")
    marker.unlink()
    monkeypatch.setattr(server_app, "_tailnet_apps_kept", None)  # as after a restart or a few seconds
    assert _get(f"https://{MAC}:4006/page").text == "hello /page"


def test_an_app_turned_on_but_stopped_says_so_at_its_port(tailnet):
    apps._clear_state("private")
    stopped = _get(f"https://{MAC}:4006/page")
    assert stopped.status_code == 503 and "not running" in stopped.text
    assert tailnet == []


@pytest.mark.parametrize("public", [False, True])
@pytest.mark.parametrize("on", [False, True])
def test_the_private_name_and_public_sharing_are_separate_switches(tailnet, public, on):
    if public:
        assert _client().post("/apps/other/share").status_code == 200
    assert _client().post("/apps/other/tailnet", json={"on": on}).status_code == 200
    detail = _client().get("/apps/other").json()
    assert (detail["sharing"], detail["tailnet"]) == (public, on)
    del tailnet[:]
    assert _get(f"https://{MAC}:4010/page").status_code == (200 if on else 404)
    assert _reached(tailnet) == ([("http", "/page")] if on else [])
    del tailnet[:]
    assert _get(f"https://other.{TD}/page").status_code == (200 if public else 403)
    assert _client().post("/apps/other/unshare").status_code == (200 if public else 404)
    assert _client().get("/apps/other").json()["tailnet"] is on


def test_an_app_port_takes_nothing_that_came_through_cloudflare(tailnet):
    for stamp in ({"cf-ray": "abc"}, {"cf-connecting-ip": "203.0.113.9"}):
        assert _get(f"https://{MAC}:4006/page", **stamp).status_code == 403
        assert _ws(f"wss://{MAC}:4006/live", **stamp) == 1008
    assert tailnet == []


def test_one_port_cannot_write_to_or_listen_on_another(tailnet):
    """Ports on one name are same-site and share cookies: a page on one must not drive another."""
    own = _request("POST", f"https://{MAC}:4006/save", origin=f"https://{MAC}:4006", **{"sec-fetch-site": "same-origin"})
    assert own.status_code == 200
    native = _request("POST", f"https://{MAC}:4006/save")
    assert native.status_code == 200
    for site in ("same-site", "cross-site"):
        assert _request("POST", f"https://{MAC}:4006/save", **{"sec-fetch-site": site}).status_code == 403
    for elsewhere in (f"https://{MAC}:4010", f"https://{MAC}"):  # a browser without Fetch Metadata
        assert _request("POST", f"https://{MAC}:4006/save", origin=elsewhere).status_code == 403
    assert _ws(f"wss://{MAC}:4006/live", origin=f"https://{MAC}:4010") == 1008
    assert _ws(f"wss://{MAC}:4006/live", origin=f"https://{MAC}") == 1008
    assert _reached(tailnet) == [("http", "/save"), ("http", "/save")]


def test_lodge_cookies_stay_out_of_an_app_on_a_port(tailnet):
    _get(f"https://{MAC}:4006/page", cookie="CF_Authorization=secret; theme=dark")
    assert tailnet == [("http", "/page", ["theme=dark"])]


def test_the_lodge_on_an_opted_in_name_opens_an_app_at_its_port(tailnet):
    opened = _get(f"http://{MAC}/app/private/sub?a=1", **{"x-forwarded-proto": "https"})
    assert (opened.status_code, opened.headers["location"]) == (302, f"https://{MAC}:4006/sub?a=1")
    # On for Cloudflare only: refused here, not sent out to the tunnel domain with an owner's ticket.
    off = _get(f"http://{MAC}/app/other/", **{"x-forwarded-proto": "https"})
    assert off.status_code == 403 and "Turn on Tailscale for other" in off.text
    assert off.headers["cache-control"] == "no-store" and "location" not in off.headers


def test_the_owner_turns_an_app_on_and_off(tailnet):
    assert _client().post("/apps/other/tailnet", json={"on": True}).json() == {
        "ok": True, "name": "other", "tailnet": True, "port": 4010}
    assert _get(f"https://{MAC}:4010/page").text == "hello /page"
    assert _client().get("/apps/other").json()["tailnet"] is True
    assert _client().post("/apps/other/tailnet", json={"on": False}).json()["tailnet"] is False
    del tailnet[:]
    assert _is_nothing(f"{MAC}:4010")
    assert tailnet == []
    assert _client().post("/apps/other/tailnet", json={"on": "yes"}).status_code == 400
    assert _client().post("/apps/missing/tailnet", json={"on": True}).status_code == 404
    taken = _client().post("/apps/other/tailnet", json={"on": True})
    assert taken.status_code == 200
    tailnet.manifest("private", port=4010, tailnet=False)
    assert _client().post("/apps/private/tailnet", json={"on": True}).status_code == 409


# --- The Cloudflare switch ---


def _pass(name="private"):
    """An owner's cookie for an app, minted as the ticket exchange would."""
    return f"__Host-woltspace_app={server_app._mint_app_token('cookie', name, 600)}"


def _set(on, name="private"):
    return _client().post(f"/apps/{name}/cloudflare", json={"on": on})


def _guests(*entries, name="private"):
    return _client().put(f"/apps/{name}/shares", json={"shares": list(entries), "lodge_only": True})


@pytest.mark.parametrize("running", [True, False])
def test_an_app_off_on_cloudflare_answers_nobody_there(lodge, manifest, running):
    """Not a ticket, an owner's cookie or a hand-written `public`; and running looks like stopped."""
    ticket = server_app._mint_app_token("open", "private", 30)
    manifest("private", cloudflare=False, public=True)
    apps._write_state("private", {**apps._read_state("private"), "tunnel_url": f"https://private.{TD}"})
    assert _shared("private") == (False, None)
    if not running:
        apps._clear_state("private")
    for url, cookie in ((f"https://private.{TD}/", None), (f"https://private.{TD}/", _pass()),
                        (f"https://private.{TD}/?_woltspace_open={ticket}", None)):
        refused = _get(url, cookie)
        assert refused.status_code == 403 and "Open this app from your Lodge" in refused.text
        assert refused.headers["cache-control"] == "no-store" and "set-cookie" not in refused.headers
    assert _ws(f"wss://private.{TD}/hmr", _pass(), origin=f"https://private.{TD}") == 1008
    # A tunnel that rewrites Host is still Cloudflare.
    assert _get("http://private.localhost:7777/", **{"cf-ray": "x"}).status_code == 403
    assert _ws("ws://private.localhost:7777/hmr", **{"cf-connecting-ip": "203.0.113.9"}) == 1008
    assert lodge == []
    if running:
        assert _get("http://private.localhost:7777/").text == "hello /"
        assert _ws("ws://private.localhost:7777/hmr") == "echo ping"


@pytest.mark.parametrize("fields,on", [
    ({}, True), ({"public": True}, True), ({"cloudflare": "yes"}, True),
    ({"cloudflare": False, "public": True}, False),
    ({"cloudflare": "maybe", "public": True}, False),  # a typo is off, not unset
])
def test_an_app_nobody_set_is_on_for_its_owner_only(lodge, manifest, tmp_path, fields, on):
    server_app.app_sharing.set_shares(tmp_path, "private", ["dana@example.org"])  # changes nothing here
    path = tmp_path / "apps" / "private" / "woltspace.json"
    manifest("private", **{"cloudflare": None, **fields})
    spellings = [json.loads(path.read_text())]
    if "cloudflare" not in fields:
        spellings.append({**spellings[0], "cloudflare": None})
    for data in spellings:
        path.write_text(json.dumps(data))
        server_app._evict_app_port()
        assert _client().get("/apps/private").json()["cloudflare_on"] is on
        assert _get(f"https://private.{TD}/", _pass()).status_code == (200 if on else 403)
        assert _get(f"https://private.{TD}/").status_code == 403  # nobody else, `public` alone included
    listed = next(a for a in _client().get("/apps").json() if a["name"] == "private")
    assert (listed["cloudflare_on"], listed["tailnet_on"], listed["guests"]) == (on, False, 1)


def test_a_lodge_with_no_cloudflare_address_does_not_claim_one(lodge, manifest, monkeypatch):
    monkeypatch.setattr(server_app.tunnel_mgr, "get_tunnel_domain", lambda: "")
    manifest("private", cloudflare=None)
    assert _client().get("/apps/private").json()["cloudflare_on"] is False
    assert _set(True).json()["cloudflare_on"] is False
    apps._write_state("private", {**apps._read_state("private"), "tunnel_pid": 777, "tunnel_url": "https://q.test"})
    monkeypatch.setattr(apps, "_is_pid_alive", lambda pid: True)
    assert _client().get("/apps/private").json()["cloudflare_on"] is True  # its quick tunnel is one


def test_the_owner_turns_cloudflare_on_and_off(lodge, manifest):
    _client().post("/apps/private/share")
    _guests("dana@example.org")
    assert _get(f"https://private.{TD}/").status_code == 200
    assert _set(False).json() == {"ok": True, "name": "private", "cloudflare": False, "cloudflare_on": False,
                                  "public": False}
    assert _get(f"https://private.{TD}/", _pass()).status_code == 403  # at once: nothing expires in this fixture
    assert _shared("private") == (False, None) and _client().get("/apps/private").json()["guests"] == 1
    assert _set(True).json()["cloudflare_on"] is True
    assert _get(f"https://private.{TD}/").status_code == 403  # back for its owner, not the public
    assert _get(f"https://private.{TD}/", _pass()).status_code == 200
    assert _client().post("/apps/private/cloudflare", json={"on": "yes"}).status_code == 400
    assert _set(True, "missing").status_code == 404


def test_only_the_switch_reopens_an_app_that_was_turned_off(lodge, manifest, monkeypatch):
    _guests("dana@example.org", "eve@example.org")
    apps._clear_state("private")
    manifest("private", public=True)
    assert _set(False).status_code == 200  # stopped: `public` goes too, so no later start shares it again
    assert manifest("private")["public"] is False
    manifest("private", public=True)  # by hand
    monkeypatch.setattr(apps, "share_app", lambda name: pytest.fail("shared at start"))
    monkeypatch.setattr(apps.subprocess, "Popen", lambda *a, **kw: type("P", (), {"pid": 4321})())
    apps._RUNNING_STATE_DIR.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(apps, "running_apps", lambda: [])
    apps.start_app("private")
    assert _guests("dana@example.org", "finn@example.org").status_code == 409  # a new guest
    assert _guests("Dana@example.org").json()["shares"] == ["dana@example.org"]  # one taken off
    assert _guests().json()["shares"] == []
    assert manifest("private")["cloudflare"] is False


def test_sharing_an_app_that_is_off_is_refused(lodge, manifest, monkeypatch):
    monkeypatch.delenv("CLOUDFLARE_TUNNEL_URL")  # a share would start a tunnel of its own
    manifest("private", cloudflare=False)
    monkeypatch.setattr(apps, "start_cloudflared", lambda **kw: pytest.fail("a tunnel was started"))
    refused = _client().post("/apps/private/share")
    assert refused.status_code == 409 and "turn Cloudflare on first" in refused.json()["error"]
    assert manifest("private").get("public", False) is False


@pytest.mark.parametrize("end", ["/apps/private/unshare", "/apps/unshare-all"])
def test_sharing_leaves_an_unset_switch_alone_and_ends_with_the_owner_on(lodge, manifest, end):
    manifest("private", cloudflare=None)
    assert _client().post("/apps/private/share").status_code == 200
    assert _guests("dana@example.org").status_code == 200 and _guests().status_code == 200
    assert _client().post(end).status_code == 200
    assert "cloudflare" not in manifest("private")
    assert _get(f"https://private.{TD}/").status_code == 403
    assert _get(f"https://private.{TD}/", _pass()).status_code == 200


def test_other_edits_leave_an_unset_switch_out_and_keep_the_todos(lodge, manifest):
    manifest("private", cloudflare=None)
    apps.set_app_keeper("private", "wolt-b")
    apps.set_app_tailnet("private", False)
    written = json.loads((apps.app_dir("private") / "woltspace.json").read_text())
    assert "cloudflare" not in written and written["install"] is None and written["keeper"] == "wolt-b"


def test_a_restored_copy_serves_and_shares_nothing_on_cloudflare(lodge, manifest, restored, monkeypatch):
    monkeypatch.delenv("CLOUDFLARE_TUNNEL_URL")
    monkeypatch.setattr(apps, "start_cloudflared", lambda **kw: pytest.fail("a tunnel was started"))
    manifest("private", cloudflare=None, public=True)
    before = manifest("private")
    apps._write_state("private", {**apps._read_state("private"), "tunnel_url": f"https://private.{TD}"})
    restored()
    assert _get(f"https://private.{TD}/", _pass()).status_code == 403
    assert _shared("private") == (False, None)
    assert _set(True).status_code == 409 and _client().post("/apps/private/share").status_code == 409
    apps.apps_restore()
    assert apps._read_state("private")["tunnel_url"] is None
    assert manifest("private") == before  # kept for when the copy becomes the lodge
    assert _set(False).status_code == 200


def test_a_quick_tunnel_that_will_not_stop_is_reported_not_forgotten(lodge, manifest, monkeypatch):
    tunnel = {"tunnel_pid": 777, "tunnel_url": "https://q.trycloudflare.com"}
    apps._write_state("private", {**apps._read_state("private"), **tunnel})
    runs = ["cloudflared"]
    monkeypatch.setattr(apps, "_TUNNEL_STOP_WAIT", 0.0)
    monkeypatch.setattr(apps, "stop_cloudflared", lambda pid: True)
    monkeypatch.setattr(apps, "_is_pid_alive", lambda pid: True)
    monkeypatch.setattr(apps, "process_executable", lambda pid: runs[0])
    for runs[0] in ("cloudflared", ""):  # "" is a process nobody could read
        refused = _set(False)
        assert refused.status_code == 409 and "777" in refused.json()["error"]
        assert apps._read_state("private")["tunnel_pid"] == 777
        assert manifest("private")["cloudflare"] is False
    runs[0] = "python3"  # the pid is another program's by now
    assert _set(False).status_code == 200
    assert apps._read_state("private")["tunnel_pid"] is None


def test_a_quick_tunnel_still_running_is_listed_while_the_switch_is_off(lodge, manifest, monkeypatch):
    """Its link goes past the lodge, so "local only" would be untrue. The lodge's own gates stay shut."""
    alive = {777}
    monkeypatch.setattr(apps, "_is_pid_alive", lambda pid: pid in alive)
    monkeypatch.setattr(apps, "stop_cloudflared", alive.discard)
    url = "https://q.trycloudflare.com"
    apps._write_state("private", {**apps._read_state("private"), "tunnel_pid": 777, "tunnel_url": url})
    manifest("private", cloudflare=False, public=True)  # by hand
    assert _shared("private") == (True, url)
    assert _client().get("/apps/private").json()["cloudflare_on"] is False
    assert _get(f"https://private.{TD}/", _pass()).status_code == 403
    assert _ws(f"wss://private.{TD}/hmr", _pass(), origin=f"https://private.{TD}") == 1008
    assert _get(f"https://{LODGE}/app/private/").status_code == 403
    assert _set(False).status_code == 200
    assert _shared("private") == (False, None)


def test_turning_cloudflare_off_while_a_tunnel_starts_takes_the_link_back(lodge, manifest, monkeypatch):
    monkeypatch.delenv("CLOUDFLARE_TUNNEL_URL")
    stopped = []

    def start(port, host_header):
        apps.set_app_cloudflare("private", False)
        return {"pid": 777, "url": "https://q.trycloudflare.com"}

    monkeypatch.setattr(apps, "start_cloudflared", start)
    monkeypatch.setattr(apps, "stop_cloudflared", stopped.append)
    monkeypatch.setattr(apps, "_is_pid_alive", lambda pid: False)
    assert _client().post("/apps/private/share").status_code == 409
    assert stopped == [777] and apps._read_state("private")["tunnel_url"] is None
    assert manifest("private")["public"] is False


def test_a_look_under_way_when_an_app_is_turned_off_is_not_kept(lodge, monkeypatch):
    real = apps.running_app

    def slow(name):  # the switch flips after the look read the manifest
        found = real(name)
        monkeypatch.setattr(apps, "running_app", real)
        apps.set_app_cloudflare(name, False)
        server_app._evict_app_port(name)
        return found

    monkeypatch.setattr(apps, "running_app", slow)
    _get(f"https://private.{TD}/", _pass())
    assert _get(f"https://private.{TD}/", _pass()).status_code == 403


CHANNELS = {"local": "http://localhost:7777", "tailnet": f"https://{MAC}:8443", "cloudflare": f"https://{LODGE}"}


@pytest.mark.parametrize("running", [True, False])
@pytest.mark.parametrize("ts", [False, True])
@pytest.mark.parametrize("cf", [False, True])
def test_an_app_opens_where_the_lodge_was_opened_or_not_at_all(tailnet, tmp_path, cf, ts, running):
    tailnet.manifest("private", cloudflare=cf, tailnet=ts)
    (tmp_path / "apps" / "private" / "index.html").write_text("a stopped app's page")
    if not running:
        apps._clear_state("private")
    opens = {"local": ("http://private.localhost:7777/x", True), "tailnet": (f"https://{MAC}:4006/x", ts),
             "cloudflare": (f"https://private.{TD}/x", cf)}
    for channel, (target, allowed) in opens.items():
        got = _get(f"{CHANNELS[channel]}/app/private/" + ("x" if running else ""))
        location = got.headers.get("location", "")
        if not allowed:
            assert (got.status_code, got.headers["cache-control"], location) == (403, "no-store", ""), channel
        elif running:
            assert got.status_code == 302 and location.split("?")[0] == target, channel
            assert ("_woltspace_open" in location) == (channel == "cloudflare")
        else:
            assert (got.status_code, got.text) == (200, "a stopped app's page"), channel
    if not cf:
        said = _get(f"{CHANNELS['cloudflare']}/app/private/").text
        assert ("enabled on Tailscale" in said) == ts and MAC not in said
        stamped = _get(f"{CHANNELS['tailnet']}/app/private/", **{"cf-ray": "x"})
        assert stamped.status_code == 403


def test_a_lodge_with_no_app_domain_does_not_send_a_cloudflare_visitor_to_localhost(lodge, monkeypatch):
    monkeypatch.setattr(server_app.tunnel_mgr, "get_tunnel_domain", lambda: "")
    got = _get(f"https://{LODGE}/app/private/")
    assert got.status_code == 403 and "location" not in got.headers


# --- No dead ends ---


def test_a_stranger_gets_one_answer_whatever_the_app_is(lodge, manifest):
    """Missing, stopped, off and private look the same but for the name asked for, HTTP and WebSocket."""
    ticket = server_app._mint_app_token("open", "other", 30)
    apps._clear_state("other")
    pages = {"private": _get(f"https://private.{TD}/x?y=1"), "missing": _get(f"https://missing.{TD}/x?y=1"),
             "other": _get(f"https://other.{TD}/x?y=1")}
    manifest("private", cloudflare=False)
    pages["PRIVATE"] = _get(f"https://private.{TD}/x?y=1")
    seen = {(p.status_code, p.text.replace(f"/app/{name.lower()}/", "/app/NAME/"),
             tuple(sorted((k, v) for k, v in p.headers.items() if k != "content-length")))
            for name, p in pages.items()}
    assert len(seen) == 1 and pages["private"].status_code == 403
    page = pages["missing"]
    assert page.text.count("<a ") == 1 and f'href="https://{LODGE}/app/missing/"' in page.text  # app root only
    assert page.headers["cache-control"] == "no-store"
    for name in ("private", "missing", "other"):
        assert _ws(f"wss://{name}.{TD}/hmr", origin=f"https://{name}.{TD}") == 1008
    assert lodge == []
    # The owner is told what a stranger is not.
    assert _get(f"https://other.{TD}/?_woltspace_open={ticket}").status_code == 302
    stopped = _get(f"https://other.{TD}/", _pass("other"))
    assert stopped.status_code == 503 and "not running" in stopped.text


def _framing(page):
    return page.headers.get("x-frame-options"), page.headers["content-security-policy"].partition("frame-ancestors ")[2]


def test_a_refusal_shows_in_the_lodges_preview_pane_and_nowhere_else(lodge, manifest, monkeypatch):
    """/tui frames /app/<name>/ and the app's own host. The card that hands out a pass is never framed:
    see test_only_the_owners_own_step_gets_a_pass."""
    stranger = _get(f"https://private.{TD}/")
    assert _framing(stranger) == (None, f"'self' https://{LODGE}")
    assert 'target="_top"' in stranger.text  # the Lodge refuses to open inside its own pane
    for host in ("", "evil.example; script-src *", "a.example\nX-Evil: 1", "a.example https://b.example"):
        monkeypatch.setattr(server_app.tunnel_mgr, "get_tunnel_hostname", lambda host=host: host)
        page = server_app._app_host_refused("private")
        assert _framing(page) == ("DENY", "'none'") and b"<a " not in page.body
    monkeypatch.undo()


def test_a_refusal_in_the_lodge_may_be_framed_by_the_lodge(lodge, manifest):
    manifest("private", cloudflare=False)
    page = _get(f"https://{LODGE}/app/private/")
    assert page.status_code == 403 and _framing(page) == ("SAMEORIGIN", "'self'")


def test_a_refusal_says_why_in_the_lodges_log_only(lodge, manifest, monkeypatch, caplog):
    monkeypatch.setattr(server_app, "_refused_hosts", {})
    refused = _get(f"https://private.{TD}/?secret=abc")
    assert "no pass or allowed sign-in" in caplog.text and "no pass" not in refused.text
    assert "secret" not in caplog.text


@pytest.mark.parametrize("arrival,direct", [
    ({}, True), ({"sec-fetch-site": "none"}, True),
    ({"sec-fetch-site": "same-origin", "sec-fetch-mode": "navigate"}, True),
    ({"sec-fetch-site": "cross-site"}, False),  # back from Cloudflare's sign-in, or any web page
    ({"sec-fetch-site": "same-site"}, False),  # another app on the tunnel domain
    ({"sec-fetch-site": "same-origin", "sec-fetch-mode": "cors"}, False),
])
def test_only_the_owners_own_step_gets_a_pass(lodge, arrival, direct):
    got = _get(f"https://{LODGE}/app/private/sub?a=1", **arrival)
    if direct:
        assert got.status_code == 302 and "_woltspace_open=" in got.headers["location"]
        return
    assert got.status_code == 200 and "location" not in got.headers
    assert "_woltspace_open" not in got.text and "a=1" not in got.text and "/sub" not in got.text
    assert 'href="/app/private/"' in got.text and "Open private" in got.text
    assert "<script" not in got.text and "http-equiv" not in got.text  # a click, never a redirect
    assert "frame-ancestors 'none'" in got.headers["content-security-policy"]
    assert got.headers["x-frame-options"] == "DENY" and got.headers["cache-control"] == "no-store"


@pytest.fixture
def dns(monkeypatch):
    """A resolver that answers `dns.says` once `dns.go` is set, and the hosts it was asked for."""
    fake = SimpleNamespace(says=None, go=Event(), asked=[])

    def lookup(host, port):
        fake.asked.append(host)
        fake.go.wait(5)
        if fake.says:
            raise fake.says
        return [()]

    monkeypatch.setattr(server_app, "_app_dns", {})
    monkeypatch.setattr(server_app.app_access.socket, "getaddrinfo", lookup)
    yield fake
    fake.go.set()


def _dns_ok(name="private"):
    return _client().get(f"/apps/{name}").json()["dns_ok"]


def _looked(want):
    """The background look ends in `want`, on both routes."""
    until = time.monotonic() + 5
    while _dns_ok() is not want and time.monotonic() < until:
        time.sleep(0.01)
    return next(a for a in _client().get("/apps").json() if a["name"] == "private")["dns_ok"] is _dns_ok() is want


def test_the_apps_list_never_waits_for_dns_and_asks_once_a_minute(lodge, dns, monkeypatch):
    dns.says = socket.gaierror(socket.EAI_NONAME, "not known")
    began = time.monotonic()
    assert [a["dns_ok"] for a in _client().get("/apps").json()] == [None, None]
    assert _dns_ok() is None and time.monotonic() - began < 1  # the resolver still hangs
    dns.go.set()
    assert _looked(False) and sorted(dns.asked) == [f"other.{TD}", f"private.{TD}"]
    dns.says = None
    monkeypatch.setattr(server_app, "_APP_DNS_TTL", 0.0)
    assert _looked(True)


@pytest.mark.parametrize("says", [socket.gaierror(socket.EAI_AGAIN, "try again"), OSError("no network"), "slow"])
def test_a_lookup_that_fails_for_another_reason_ends_a_warning(lodge, dns, monkeypatch, says):
    monkeypatch.setattr(server_app.app_access, "DNS_TIMEOUT", 0.05)
    host = f"private.{TD}"
    server_app._app_dns[host] = (time.monotonic() - 61, False)
    if says != "slow":
        dns.says = says
        dns.go.set()
    assert _looked(None) and host in dns.asked


def test_an_app_off_at_cloudflare_is_never_looked_up(lodge, dns, manifest, monkeypatch):
    dns.says = socket.gaierror(socket.EAI_NONAME, "not known")
    dns.go.set()
    manifest("private", cloudflare=False)
    assert _dns_ok() is None and f"private.{TD}" not in server_app._app_dns
    monkeypatch.setattr(server_app, "_app_dns", {})
    monkeypatch.setattr(server_app.tunnel_mgr, "get_tunnel_domain", lambda: "")
    assert _dns_ok("other") is None and server_app._app_dns == {}
