"""A private app on the tunnel domain opens to the owner's or a shared guest's Access token."""

import asyncio
import json
import sys
from pathlib import Path
from time import time
from types import SimpleNamespace

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "container" / "lib"))
sys.path.insert(0, str(ROOT / "src"))

import server.app as lodge  # noqa: E402
from server import access, app_sharing  # noqa: E402

TEAM = "example-team.cloudflareaccess.com"
APPS_AUD = "apps-aud-0123456789"
BLOCK = {"team_domain": TEAM, "lodge_aud": "lodge-aud-0123456789", "owner_email": "alice@example.com",
         "apps_aud": APPS_AUD}


@pytest.fixture(scope="module")
def key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def sign(key):
    def make(email="alice@example.com", **overrides):
        now = int(time())
        claims = {"exp": now + 60, "iat": now, "iss": f"https://{TEAM}", "aud": [APPS_AUD],
                  "sub": "id", "email": email}
        return jwt.encode(claims | overrides, key, algorithm="RS256")
    return make


@pytest.fixture
def notes(tmp_path, monkeypatch, key):
    """A running private app `notes` behind the proxy; its upstream is a recorder."""
    (tmp_path / "woltspace.json").write_text(json.dumps({"access": BLOCK}))
    monkeypatch.setattr(lodge, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(lodge.tunnel_mgr, "_tunnel_hostname", "lodge.example.org")
    monkeypatch.setattr(lodge.tunnel_mgr, "_tunnel_domain", "example.org")
    monkeypatch.setattr(access, "_client", lambda issuer: SimpleNamespace(
        get_signing_key_from_jwt=lambda t: SimpleNamespace(key=key.public_key())))
    monkeypatch.setattr(access, "_fetch_down_until", {})
    import apps
    monkeypatch.setattr(apps, "running_app", lambda name: {"port": 45999} if name == "notes" else None)
    monkeypatch.setattr(apps, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(apps, "APPS_DIR", tmp_path / "apps")
    (tmp_path / "apps" / "notes").mkdir(parents=True)
    (tmp_path / "apps" / "notes" / "woltspace.json").write_text(json.dumps(
        {"name": "notes", "keeper": "wolt-a", "port": 45999, "cloudflare": True}))
    lodge._app_ports.clear()
    seen = []

    async def upstream(self, request, **kw):
        seen.append(request.headers)
        return httpx.Response(200, text="ok", request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", upstream)
    return tmp_path, seen


def _open(token=None, method="GET", **headers):
    if token:
        headers["Cf-Access-Jwt-Assertion"] = token
    client = TestClient(lodge.app, base_url="https://notes.example.org")
    return client.request(method, "/", headers=headers).status_code


def test_guest_entries_and_domain_match():
    assert app_sharing.normalize(" Dana@Example.ORG ") == "dana@example.org"
    assert app_sharing.normalize("@Example.org") == "@example.org"
    for bad in ("dana", "@", "example.org", "a@b"):
        with pytest.raises(ValueError):
            app_sharing.normalize(bad)
    assert app_sharing.is_shared("Carol@Partner.org", ["@partner.org"])
    assert not app_sharing.is_shared("x@notpartner.org", ["@partner.org"])
    assert not app_sharing.is_shared("x@sub.partner.org", ["@partner.org"])
    assert not app_sharing.is_shared("partner.org", ["@partner.org"])  # a claim with no @


def test_owner_or_guest_token_opens_a_private_app_and_the_app_sees_who(notes, sign):
    lodge_dir, seen = notes
    app_sharing.set_shares(lodge_dir, "notes", ["dana@example.org", "@partner.org"])
    assert oct(app_sharing.path(lodge_dir).stat().st_mode & 0o777) == "0o600"
    assert _open() == 403
    assert _open(sign()) == 200
    assert _open(sign("dana@example.org"), **{"X-Woltspace-Verified-Email": "alice@example.com"}) == 200
    assert seen[-1]["x-woltspace-verified-email"] == "dana@example.org"
    assert "cf-access-jwt-assertion" not in seen[-1]
    assert _open(sign("carol@partner.org")) == 200
    for bad in (sign("x@notpartner.org"), sign(aud=["lodge-aud-0123456789"]), sign(exp=int(time()) - 120)):
        assert _open(bad) == 403


def test_forged_identity_header_never_reaches_an_app(notes):
    lodge_dir, seen = notes
    TestClient(lodge.app, base_url="http://notes.localhost:7777").get(
        "/", headers={"X-Woltspace-Verified-Email": "alice@example.com"})
    assert "x-woltspace-verified-email" not in seen[-1]


def test_an_app_at_its_port_on_an_opted_in_name_is_told_no_identity(notes, sign, monkeypatch):
    """No Access login happens on that path, so the app must never be handed an email there."""
    lodge_dir, seen = notes
    app_sharing.set_shares(lodge_dir, "notes", ["dana@example.org"])
    monkeypatch.setenv("WOLTSPACE_ALLOWED_HOSTS", "my-mac.tail0000.ts.net")
    monkeypatch.setattr(lodge, "_tailnet_apps", lambda: {4006: "notes"})
    mac = TestClient(lodge.app, base_url="https://my-mac.tail0000.ts.net:4006")
    for extra in ({}, {"Cf-Access-Jwt-Assertion": sign("dana@example.org")}):
        seen.clear()
        assert mac.get("/", headers={"X-Woltspace-Verified-Email": "alice@example.com", **extra}).status_code == 200
        assert "x-woltspace-verified-email" not in seen[-1]
    seen.clear()
    for marker in ({"Cf-Ray": "1"}, {"Cf-Ray": ""}, {"Cf-Connecting-Ip": ""}):  # an empty marker is a marker
        stamped = mac.get("/", headers={**marker, "Cf-Access-Jwt-Assertion": sign("dana@example.org")})
        assert stamped.status_code == 403 and seen == []  # Cloudflare never serves an app at a port
        with pytest.raises(WebSocketDisconnect) as refused:
            with mac.websocket_connect("/live", headers={
                    **marker, "Origin": "https://my-mac.tail0000.ts.net:4006",
                    "Cf-Access-Jwt-Assertion": sign("dana@example.org")}):
                pass
        assert refused.value.code == 1008


def test_an_app_localhost_name_stamped_by_cloudflare_is_not_local(notes):
    local = TestClient(lodge.app, base_url="http://notes.localhost:7777")
    assert local.get("/").status_code == 200
    assert local.get("/", headers={"cf-ray": "abc"}).status_code == 403


def test_same_site_write_is_refused_on_the_token_path(notes, sign):
    lodge_dir, _ = notes
    app_sharing.set_shares(lodge_dir, "notes", ["dana@example.org"])
    assert _open(sign("dana@example.org"), method="POST", **{"Sec-Fetch-Site": "same-site"}) == 403
    assert _open(sign("dana@example.org"), method="POST", **{"Sec-Fetch-Site": "same-origin"}) == 200


def test_no_apps_aud_refuses_tokens_and_a_restored_copy_shares_nothing(notes, sign):
    lodge_dir, _ = notes
    app_sharing.set_shares(lodge_dir, "notes", ["dana@example.org"])
    (lodge_dir / ".space" / "platform" / "restored.json").write_text("{}")
    lodge._app_ports.clear()
    assert _open(sign("dana@example.org")) == 403
    assert _open(sign()) == 403  # nor does it answer its owner there
    (lodge_dir / ".space" / "platform" / "restored.json").unlink()
    lodge._app_ports.clear()
    assert _open(sign()) == 200
    (lodge_dir / "woltspace.json").write_text(json.dumps({"access": {**BLOCK, "apps_aud": ""}}))
    assert _open(sign()) == 403


def _ws(notes, origin, token=None):
    lodge_dir, _ = notes
    headers = {"host": "notes.example.org", "origin": origin, "x-forwarded-proto": "https"}
    if token:
        headers["cf-access-jwt-assertion"] = token
    conn = SimpleNamespace(headers=headers, cookies={}, url=SimpleNamespace(scheme="wss"))
    closed = []

    async def close(code):
        closed.append(code)

    async def accept(**kw):
        raise RuntimeError("accepted")  # stop before dialing the app

    conn.close, conn.accept, conn.query_params = close, accept, {}
    try:
        asyncio.run(lodge.subdomain_ws_proxy(conn, ""))
    except RuntimeError as exc:
        return "accepted" if str(exc) == "accepted" else exc
    return closed


def test_websocket_needs_a_token_and_the_apps_own_origin(notes, sign, monkeypatch):
    monkeypatch.setattr(lodge, "_websocket_request_allowed", lambda ws: True)
    app_sharing.set_shares(notes[0], "notes", ["dana@example.org"])
    assert _ws(notes, "https://notes.example.org") == [1008]
    assert _ws(notes, "https://notes.example.org", sign("dana@example.org")) == "accepted"
    assert _ws(notes, "https://other.example.org", sign("dana@example.org")) == [1008]
    assert _ws(notes, "https://notes.example.org", sign("eve@example.org")) == [1008]


def test_share_routes_and_cli(notes, monkeypatch, capsys):
    lodge_dir, _ = notes
    client = TestClient(lodge.app, base_url="http://localhost:7777")
    assert client.put("/apps/notes/shares", json={"shares": ["nope"]}).status_code == 422
    assert client.put("/apps/notes/shares", json={"shares": ["Dana@example.org"]}).json()["shares"] == [
        "dana@example.org"]
    assert client.get("/apps/notes/shares").json()["shares"] == ["dana@example.org"]

    ctl = _ctl(client, monkeypatch)
    for argv in (["app", "share", "notes", "--to", "@Partner.org"], ["app", "share", "notes", "--revoke",
                                                                     "dana@example.org"]):
        ctl(argv)
    assert app_sharing.shares(lodge_dir, "notes") == ["@partner.org"]


def test_sharing_an_app_that_does_not_exist_is_refused_but_clearing_it_works(notes):
    lodge_dir, _ = notes
    app_sharing.set_shares(lodge_dir, "gone", ["dana@example.org"])  # left from a removed app
    client = TestClient(lodge.app, base_url="http://localhost:7777")
    response = client.put("/apps/gone/shares", json={"shares": ["eve@example.org"]})
    assert response.status_code == 404 and app_sharing.shares(lodge_dir, "gone") == ["dana@example.org"]
    assert client.put("/apps/gone/shares", json={"shares": []}).json()["shares"] == []
    assert app_sharing.shares(lodge_dir, "gone") == []


def test_the_share_file_is_never_swapped_in_readable_by_others(tmp_path, monkeypatch):
    import os
    modes = []
    real_replace = os.replace

    def replace(src, dst):
        modes.append(os.stat(src).st_mode & 0o777)
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", replace)
    app_sharing.set_shares(tmp_path, "notes", ["dana@example.org"])  # new file
    app_sharing.path(tmp_path).chmod(0o644)  # e.g. widened by hand or a copy
    app_sharing.set_shares(tmp_path, "notes", ["eve@example.org"])
    assert modes == [0o600, 0o600]
    assert app_sharing.path(tmp_path).stat().st_mode & 0o777 == 0o600


def _ctl(client, monkeypatch):
    """The bundled `woltspace` client, its API calls served by this TestClient."""
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("woltspace_ctl", str(ROOT / "container" / "bin" / "woltspace"))
    ctl = importlib.util.module_from_spec(importlib.util.spec_from_loader("woltspace_ctl", loader))
    loader.exec_module(ctl)

    def req(method, path, body=None, **kw):
        response = client.request(method, path, json=body)
        return response.status_code, response.json()

    monkeypatch.setattr(ctl, "_req", req)

    def run(argv):
        monkeypatch.setattr(sys, "argv", ["woltspace", *argv])
        ctl.main()
    return run


def test_a_restored_copy_refuses_share_edits_and_keeps_the_list(notes, monkeypatch, capsys):
    lodge_dir, _ = notes
    app_sharing.set_shares(lodge_dir, "notes", ["dana@example.org", "@partner.org"])
    (lodge_dir / ".space" / "platform" / "restored.json").write_text("{}")
    before = app_sharing.path(lodge_dir).read_bytes()
    client = TestClient(lodge.app, base_url="http://localhost:7777")
    response = client.put("/apps/notes/shares", json={"shares": ["eve@example.org"]})
    assert response.status_code == 422 and "restored.json" in response.json()["error"]
    with pytest.raises(SystemExit) as exit_:
        _ctl(client, monkeypatch)(["app", "share", "notes", "--to", "eve@example.org"])
    assert exit_.value.code == 1 and "restored.json" in capsys.readouterr().err
    assert app_sharing.path(lodge_dir).read_bytes() == before


def test_shares_survive_a_backup_round_trip_and_wait_for_the_restored_mark(tmp_path):
    from woltspace.backup import RESTORED_MARKER, create_backup, restore_backup

    wolts = tmp_path / "wolts"
    (wolts / "pal" / "wolt").mkdir(parents=True)
    (wolts / "pal" / "wolt" / "wolt.json").write_text('{"name": "pal"}')
    app_sharing.set_shares(wolts, "notes", ["dana@example.org"])
    result = create_backup(wolts, out_dir=tmp_path / "out")
    restored = restore_backup(result.archive, to=tmp_path / "restored").wolts_dir
    assert json.loads(app_sharing.path(restored).read_text()) == {"apps": {"notes": ["dana@example.org"]}}
    assert app_sharing.shares(restored, "notes") == []
    (restored / RESTORED_MARKER).unlink()
    assert app_sharing.shares(restored, "notes") == ["dana@example.org"]


def test_an_apps_own_address_keeps_working_for_its_owner(notes, sign):
    """A home-screen link or a bookmark goes straight to the app's address, not through the Lodge."""
    lodge_dir, seen = notes
    (lodge_dir / "apps" / "notes" / "woltspace.json").write_text(json.dumps(
        {"name": "notes", "keeper": "wolt-a", "port": 45999}))  # as a new app is written: no switch
    app = TestClient(lodge.app, base_url="https://notes.example.org", follow_redirects=False)
    for arrival in ("none", "cross-site"):  # typed or tapped; back from Cloudflare's sign-in
        got = app.get("/day/3?view=week", headers={"Cf-Access-Jwt-Assertion": sign(), "Sec-Fetch-Site": arrival})
        assert (got.status_code, got.text) == (200, "ok")
    assert app.get("/", headers={"Cf-Access-Jwt-Assertion": sign("dana@example.org")}).status_code == 403
