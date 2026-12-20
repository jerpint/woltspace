"""The lodge checks remote callers itself once `woltspace.json` has an `access` block."""

import asyncio
import io
import json
import sys
from pathlib import Path
from time import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "container" / "lib"))

import access_settings  # noqa: E402
import server.app as lodge  # noqa: E402
from server import access  # noqa: E402

TEAM = "example-team.cloudflareaccess.com"
LODGE_AUD = "lodge-aud-0123456789"
BLOCK = {"team_domain": TEAM, "lodge_aud": LODGE_AUD, "owner_email": "Alice@example.com"}


@pytest.fixture(scope="module")
def keys():
    return [rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2)]


@pytest.fixture
def sign(keys):
    trusted, other = keys

    def make(*, trusted_key=True, **overrides):
        now = int(time())
        claims = {"exp": now + 60, "iat": now, "iss": f"https://{TEAM}", "aud": [LODGE_AUD],
                  "sub": "alice-id", "email": "alice@example.com"}
        return jwt.encode(claims | overrides, trusted if trusted_key else other, algorithm="RS256",
                          headers={"kid": "k1"})

    return make


@pytest.fixture
def lodge_dir(tmp_path, monkeypatch, keys):
    (tmp_path / "woltspace.json").write_text(json.dumps({"access": BLOCK}))
    monkeypatch.setattr(lodge, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(lodge.tunnel_mgr, "_tunnel_hostname", "lodge.example.org")
    monkeypatch.setattr(lodge.tunnel_mgr, "_tunnel_domain", "example.org")
    key = SimpleNamespace(key=keys[0].public_key())
    monkeypatch.setattr(access, "_client", lambda issuer: SimpleNamespace(get_signing_key_from_jwt=lambda t: key))
    monkeypatch.setattr(access, "_fetch_down_until", 0.0)
    return tmp_path


def _get(host, token=None, **headers):
    if token:
        headers["Cf-Access-Jwt-Assertion"] = token
    return TestClient(lodge.app, base_url=f"https://{host}").get("/health", headers=headers).status_code


def test_remote_http_needs_the_owners_token(lodge_dir, sign):
    assert _get("lodge.example.org", sign()) == 200
    assert _get("lodge.example.org") == 403
    for bad in (sign(aud=["apps-aud-0123456789"]), sign(email="mallory@example.com"),
                sign(exp=int(time()) - 120), sign(trusted_key=False), sign(iss="https://other.cloudflareaccess.com")):
        assert _get("lodge.example.org", bad) == 403


def test_loopback_host_is_local_unless_cloudflare_stamped_it(lodge_dir):
    assert _get("localhost:7777") == 200
    assert _get("127.0.0.1:7777") == 200
    assert _get("localhost:7777", **{"cf-ray": "abc"}) == 403
    assert _get("localhost:7777", **{"cf-connecting-ip": "192.0.2.1"}) == 403


def test_an_opted_in_name_is_local_unless_cloudflare_stamped_it(lodge_dir, monkeypatch):
    monkeypatch.setenv("WOLTSPACE_ALLOWED_HOSTS", "box.tail0000.ts.net")
    assert _get("box.tail0000.ts.net") == 200
    assert _get("box.tail0000.ts.net", **{"cf-ray": "abc"}) == 403
    assert _get("box.tail0000.ts.net", **{"cf-connecting-ip": "192.0.2.1"}) == 403
    monkeypatch.delenv("WOLTSPACE_ALLOWED_HOSTS")
    assert _get("box.tail0000.ts.net") == 403


def test_unset_block_keeps_06_behaviour_and_unreadable_file_refuses(lodge_dir):
    (lodge_dir / "woltspace.json").write_text("{}")
    assert _get("lodge.example.org") == 200
    (lodge_dir / "woltspace.json").write_text("{not json")
    assert _get("lodge.example.org") == 403
    assert _get("localhost:7777") == 200
    (lodge_dir / "woltspace.json").write_text(json.dumps({"access": {**BLOCK, "lodge_aud": ""}}))
    assert _get("lodge.example.org") == 403
    (lodge_dir / "woltspace.json").unlink()  # gone: 0.6.x again, and no stale cache entry kept
    assert _get("lodge.example.org") == 200
    assert access_settings.config_path(lodge_dir) not in access_settings._cache


def _ws(token=None, host="lodge.example.org"):
    headers = [(b"host", host.encode())]
    if token:
        headers.append((b"cf-access-jwt-assertion", token.encode()))
    passed, sent = [], []

    async def inner(scope, _receive, _send):
        passed.append(scope["path"])

    async def send(message):
        sent.append(message)

    asyncio.run(lodge.LodgeBoundaryMiddleware(inner)({"type": "websocket", "path": "/tui", "headers": headers},
                                                      None, send))
    return passed, sent


def test_remote_websocket_closes_1008_without_the_owners_token(lodge_dir, sign):
    assert _ws(sign()) == (["/tui"], [])
    assert _ws() == ([], [{"type": "websocket.close", "code": 1008}])
    assert _ws(sign(email="mallory@example.com"))[0] == []
    assert _ws(host="localhost:7777") == (["/tui"], [])


class _Certs:
    """Cloudflare's certs endpoint, counted; urllib is stubbed so nothing leaves the box."""

    def __init__(self, monkeypatch, keys, fail=False):
        self.calls = 0
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(keys[0].public_key()))
        body = json.dumps({"keys": [jwk | {"kid": "k1", "use": "sig"}]}).encode()

        def open_(_request, timeout=None):
            self.calls += 1
            if fail:
                raise TimeoutError("down")
            return io.BytesIO(body)

        monkeypatch.setattr(jwt.jwks_client.urllib.request, "build_opener",
                            lambda *h: SimpleNamespace(open=open_))
        monkeypatch.setattr(access, "_clients", {})
        monkeypatch.setattr(access, "_fetch_down_until", 0.0)


def test_unknown_key_id_twice_in_the_cooldown_fetches_once(monkeypatch, keys, sign):
    certs = _Certs(monkeypatch, keys)
    assert access.verified_email(sign(), team_domain=TEAM, audience=LODGE_AUD) == "alice@example.com"
    for _ in range(2):
        token = jwt.encode(jwt.decode(sign(), options={"verify_signature": False}), keys[0],
                           algorithm="RS256", headers={"kid": "made-up"})
        assert access.verified_email(token, team_domain=TEAM, audience=LODGE_AUD) is None
    assert certs.calls == 1


def test_unreachable_certs_back_off_without_fetching(monkeypatch, keys, sign):
    certs = _Certs(monkeypatch, keys, fail=True)
    assert access.verified_email(sign(), team_domain=TEAM, audience=LODGE_AUD) is None
    assert access.verified_email(sign(), team_domain=TEAM, audience=LODGE_AUD) is None
    assert certs.calls == 1


def test_settings_refuse_bad_values_and_never_replace_a_corrupt_file(tmp_path):
    for bad in ({**BLOCK, "team_domain": "evil.example.org"}, {**BLOCK, "owner_email": "alice"},
                {**BLOCK, "extra": "x"}, {**BLOCK, "lodge_aud": 7}):
        with pytest.raises(access_settings.AccessInvalid):
            access_settings.AccessSettings.parse(bad)
    path = tmp_path / "woltspace.json"
    path.write_text("{not json")
    with pytest.raises(access_settings.AccessInvalid):
        access_settings.save(path, access_settings.AccessSettings.parse(BLOCK))
    assert path.read_text() == "{not json"


def _cli(monkeypatch, tmp_path):
    from woltspace import cli

    monkeypatch.setattr(cli.RuntimeLayout, "from_env", classmethod(
        lambda cls, *a, **k: type("L", (), {"wolts_dir": tmp_path, "runtime_lib": ROOT / "container" / "lib"})()))
    return cli


def test_cli_sets_shows_and_clears_with_the_lodge_stopped(tmp_path, monkeypatch, capsys):
    (tmp_path / "woltspace.json").write_text('{"teams": {"discovery": true}}')
    cli = _cli(monkeypatch, tmp_path)
    assert cli.main(["access", "set", "--team-domain", TEAM, "--lodge-aud", LODGE_AUD]) == 1  # no email yet
    assert cli.main(["access", "set", "--team-domain", TEAM, "--lodge-aud", LODGE_AUD,
                     "--owner-email", "alice@example.com"]) == 0
    assert cli.main(["access", "set", "--apps-aud", "apps-aud-0123456789"]) == 0  # merges
    capsys.readouterr()
    assert cli.main(["access", "show"]) == 0
    shown = json.loads(capsys.readouterr().out)["access"]
    assert shown == {**BLOCK, "owner_email": "alice@example.com", "apps_aud": "apps-aud-0123456789"}
    assert cli.main(["access", "clear"]) == 0
    assert json.loads((tmp_path / "woltspace.json").read_text()) == {"teams": {"discovery": True}}


def test_cli_repairs_or_clears_a_broken_block_but_never_a_corrupt_file(tmp_path, monkeypatch):
    path = tmp_path / "woltspace.json"
    cli = _cli(monkeypatch, tmp_path)
    full = ["access", "set", "--team-domain", TEAM, "--lodge-aud", LODGE_AUD, "--owner-email", "alice@example.com"]
    path.write_text('{"access": {"lodge_aud": ""}}')
    assert cli.main(["access", "set", "--apps-aud", "apps-aud-0123456789"]) == 1  # still incomplete
    assert cli.main(full) == 0
    assert access_settings.load(path).owner_email == "alice@example.com"
    path.write_text('{"access": {"lodge_aud": ""}, "teams": {}}')
    assert cli.main(["access", "clear"]) == 0
    assert json.loads(path.read_text()) == {"teams": {}}
    path.write_text("{not json")
    assert cli.main(full) == 1 and cli.main(["access", "clear"]) == 1
    assert path.read_text() == "{not json"


def test_doctor_warns_when_the_tunnel_is_on_and_the_lodge_checks_nothing(tmp_path, monkeypatch):
    from woltspace import doctor

    layout = SimpleNamespace(wolts_dir=tmp_path, isolation="host")
    monkeypatch.setenv("WOLTSPACE_PUBLIC_TUNNEL", "true")
    assert doctor.remote_access_check(layout).status == "warn"
    (tmp_path / "woltspace.json").write_text(json.dumps({"access": BLOCK}))
    assert doctor.remote_access_check(layout).status == "pass"
    (tmp_path / "woltspace.json").write_text("{not json")
    assert "refused" in doctor.remote_access_check(layout).detail
    (tmp_path / "woltspace.json").write_text("{}")
    monkeypatch.setenv("WOLTSPACE_PUBLIC_TUNNEL", "false")
    assert doctor.remote_access_check(layout) is None
