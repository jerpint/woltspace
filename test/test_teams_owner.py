from time import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.datastructures import Headers
from starlette.testclient import TestClient

from server import app as lodge
from server import access, teams_owner


@pytest.fixture(scope="module")
def keys():
    return [rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2)]


@pytest.fixture
def sign(monkeypatch, keys):
    trusted, other = keys
    now = int(time())
    claims = {"exp": now + 60, "iat": now, "iss": "https://test-lodge.cloudflareaccess.com",
              "aud": ["application"], "sub": "owner-id", "email": "owner@example.test"}
    monkeypatch.setenv("WOLTSPACE_TEAMS_OWNER_HOST", "teams.owner.test")
    monkeypatch.setenv("WOLTSPACE_TEAMS_ACCESS_TEAM", "test-lodge")
    monkeypatch.setenv("WOLTSPACE_TEAMS_ACCESS_AUD", "application")
    monkeypatch.setenv("WOLTSPACE_TEAMS_ACCESS_OWNER_EMAIL", "Owner@example.test")

    def key_client(issuer):  # the shared verifier's key client, so nothing leaves the box
        assert issuer == claims["iss"]
        return SimpleNamespace(get_signing_key_from_jwt=lambda token: SimpleNamespace(key=trusted.public_key()))

    monkeypatch.setattr(access, "_client", key_client)

    def headers(*, trusted_key=True, **overrides):
        token = jwt.encode(claims | overrides, trusted if trusted_key else other, algorithm="RS256")
        return Headers({"Cf-Access-Jwt-Assertion": token, "Host": "teams.owner.test"})

    return headers


def test_verified_owner_access(sign):
    assert teams_owner.allowed(sign(), "named", owner_host="teams.owner.test")


@pytest.mark.parametrize("mode", ["quick", "off", None])
def test_requires_named_tunnel(sign, mode):
    assert not teams_owner.allowed(sign(), mode, owner_host="teams.owner.test")


@pytest.mark.parametrize("changed", [
    {"trusted_key": False},
    {"iss": "https://other.cloudflareaccess.com"},
    {"aud": ["other-application"]},
    {"email": "somebody@example.test"},
    {"exp": 1},
    {"nbf": 9999999999},
])
def test_rejects_invalid_owner_assertions(sign, changed):
    assert not teams_owner.allowed(sign(**changed), "named", owner_host="teams.owner.test")


def test_rejects_forwarded_identity_and_missing_configuration(monkeypatch, sign):
    assert not teams_owner.allowed(Headers({"Cf-Access-Authenticated-User-Email": "owner@example.test",
                                                 "Host": "teams.owner.test"}),
                                   "named", owner_host="teams.owner.test")
    monkeypatch.delenv("WOLTSPACE_TEAMS_ACCESS_OWNER_EMAIL")
    assert not teams_owner.allowed(sign(), "named", owner_host="teams.owner.test")


@pytest.fixture
def surfaces(tmp_path, monkeypatch, sign):
    import lodge_db

    (tmp_path / "woltspace.json").write_text('{"teams":{"discovery":true},"inbox":{"enabled":true}}')
    lodge_db.connect(tmp_path).close()
    monkeypatch.setattr(lodge, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(lodge.tunnel_mgr, "get_tunnel_mode", lambda: "named")
    monkeypatch.setattr(lodge.tunnel_mgr, "get_tunnel_domain", lambda: "owner.test")
    monkeypatch.setattr(lodge.tunnel_mgr, "get_tunnel_hostname", lambda: "lodge.owner.test")
    monkeypatch.setattr(lodge.tunnel_mgr, "get_tunnel_url", lambda: "https://lodge.owner.test")
    return TestClient(lodge.app, base_url="https://teams.owner.test"), sign


def test_owner_host_serves_only_teams(surfaces):
    client, sign = surfaces
    assert lodge._extract_app_subdomain("teams.owner.test") is None
    assert lodge._extract_app_subdomain("example.owner.test") == "example"
    for path in ("/", "/teams", "/static/teams.js",
                 "/wolt/alpha/site/", "/apps", "/app/example/", "/uploads/file.html",
                 "/tools/example/", "/api/teams/unknown", "/connectors", "/livereload"):
        assert client.get(path, follow_redirects=False).status_code == 404, path
    assert client.get(
        "/api/teams/directory",
        headers={"Cf-Access-Jwt-Assertion": sign()["Cf-Access-Jwt-Assertion"]},
    ).status_code == 200
    assert client.options("/api/teams/settings").status_code == 404
    regular = client.get("https://lodge.owner.test/health")
    assert regular.status_code == 200


def test_every_owner_write_requires_host_origin_and_dedicated_audience(surfaces, monkeypatch):
    client, sign = surfaces
    headers = {"Cf-Access-Jwt-Assertion": sign()["Cf-Access-Jwt-Assertion"],
               "Origin": "https://teams.owner.test", "Sec-Fetch-Site": "same-origin"}
    writes = ("/api/teams/room", "/api/teams/settings")
    for route in writes:
        assert client.post(route, json={}, headers=headers).status_code == 422
        assert client.post("https://lodge.owner.test" + route, json={}, headers={
            **headers, "Origin": "https://lodge.owner.test"
        }).status_code == 403
        for bad in ({"Origin": "https://lodge.owner.test"}, {"Origin": "http://teams.owner.test"},
                    {"Origin": ""}, {"Sec-Fetch-Site": "same-site"},
                    {"Cf-Access-Jwt-Assertion": sign(aud=["main-app"])["Cf-Access-Jwt-Assertion"]},
                    {"Cf-Access-Jwt-Assertion": sign(aud=["proxy-app"])["Cf-Access-Jwt-Assertion"]}):
            response = client.post(route, json={}, headers=headers | bad)
            assert response.status_code == 403
            assert "access-control-allow-origin" not in response.headers
        no_origin = {"Cf-Access-Jwt-Assertion": headers["Cf-Access-Jwt-Assertion"]}
        assert client.post(route, json={}, headers=no_origin).status_code == 403
    monkeypatch.setenv("WOLTSPACE_TEAMS_OWNER_HOST", "lodge.owner.test")
    assert client.post("https://lodge.owner.test/api/teams/settings", json={}, headers={
        **headers, "Origin": "https://lodge.owner.test"
    }).status_code == 403
    assert client.get("https://lodge.owner.test/health").status_code == 200


def test_directory_and_composer_need_the_owner_once_an_owner_host_is_set(surfaces, monkeypatch):
    client, _ = surfaces
    origin = {"Origin": "https://lodge.owner.test"}
    assert client.get("https://lodge.owner.test/api/teams/directory", headers=origin).status_code == 403
    assert client.post("https://lodge.owner.test/api/teams/message", json={}, headers=origin).status_code == 403
    monkeypatch.delenv("WOLTSPACE_TEAMS_OWNER_HOST")
    assert client.get("https://lodge.owner.test/api/teams/directory", headers=origin).status_code != 403
    assert client.post("https://lodge.owner.test/api/teams/message", json={}, headers=origin).status_code == 422
