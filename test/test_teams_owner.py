from time import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.datastructures import Headers

from server import teams_owner


@pytest.fixture(scope="module")
def keys():
    return [rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2)]


@pytest.fixture
def sign(monkeypatch, keys):
    trusted, other = keys
    now = int(time())
    claims = {"exp": now + 60, "iat": now, "iss": "https://test-lodge.cloudflareaccess.com",
              "aud": ["application"], "sub": "owner-id", "email": "owner@example.test"}
    monkeypatch.setenv("WOLTSPACE_TEAMS_ACCESS_TEAM", "test-lodge")
    monkeypatch.setenv("WOLTSPACE_TEAMS_ACCESS_AUD", "application")
    monkeypatch.setenv("WOLTSPACE_TEAMS_ACCESS_OWNER_EMAIL", "Owner@example.test")

    def key_client(issuer):
        assert issuer == claims["iss"]
        return SimpleNamespace(get_signing_key_from_jwt=lambda token: SimpleNamespace(key=trusted.public_key()))

    monkeypatch.setattr(teams_owner, "_access_keys", key_client)

    def headers(*, trusted_key=True, **overrides):
        token = jwt.encode(claims | overrides, trusted if trusted_key else other, algorithm="RS256")
        return Headers({"Cf-Access-Jwt-Assertion": token})

    return headers


def test_verified_owner_access(sign):
    assert teams_owner.allowed(sign(), "named")


@pytest.mark.parametrize("mode", ["quick", "off", None])
def test_requires_named_tunnel(sign, mode):
    assert not teams_owner.allowed(sign(), mode)


@pytest.mark.parametrize("changed", [
    {"trusted_key": False},
    {"iss": "https://other.cloudflareaccess.com"},
    {"aud": ["other-application"]},
    {"email": "somebody@example.test"},
    {"exp": 1},
    {"nbf": 9999999999},
])
def test_rejects_invalid_owner_assertions(sign, changed):
    assert not teams_owner.allowed(sign(**changed), "named")


def test_rejects_forwarded_identity_and_missing_configuration(monkeypatch, sign):
    assert not teams_owner.allowed(Headers({"Cf-Access-Authenticated-User-Email": "owner@example.test"}), "named")
    monkeypatch.delenv("WOLTSPACE_TEAMS_ACCESS_OWNER_EMAIL")
    assert not teams_owner.allowed(sign(), "named")
