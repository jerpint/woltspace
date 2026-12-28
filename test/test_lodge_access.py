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
    monkeypatch.setattr(access, "_fetch_down_until", {})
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
        monkeypatch.setattr(access, "_fetch_down_until", {})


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
        lambda cls, *a, **k: type("L", (), {"wolts_dir": tmp_path, "runtime_lib": ROOT / "container" / "lib",
                                            "install_root": ROOT})()))
    return cli


def test_cli_sets_shows_and_clears_with_the_lodge_stopped(tmp_path, monkeypatch, capsys):
    (tmp_path / "woltspace.json").write_text('{"teams": {"discovery": true}}')
    cli = _cli(monkeypatch, tmp_path)
    assert cli.main(["access", "set", "--now", "--team-domain", TEAM, "--lodge-aud", LODGE_AUD]) == 1  # no email yet
    assert cli.main(["access", "set", "--now", "--team-domain", TEAM, "--lodge-aud", LODGE_AUD,
                     "--owner-email", "alice@example.com"]) == 0
    assert cli.main(["access", "set", "--now", "--apps-aud", "apps-aud-0123456789"]) == 0  # merges
    capsys.readouterr()
    assert cli.main(["access", "show"]) == 0
    shown = json.loads(capsys.readouterr().out)["access"]
    assert shown == {**BLOCK, "owner_email": "alice@example.com", "apps_aud": "apps-aud-0123456789"}
    assert cli.main(["access", "clear"]) == 0
    assert json.loads((tmp_path / "woltspace.json").read_text()) == {"teams": {"discovery": True}}


def test_cli_repairs_or_clears_a_broken_block_but_never_a_corrupt_file(tmp_path, monkeypatch):
    path = tmp_path / "woltspace.json"
    cli = _cli(monkeypatch, tmp_path)
    full = ["access", "set", "--now", "--team-domain", TEAM, "--lodge-aud", LODGE_AUD, "--owner-email", "alice@example.com"]
    path.write_text('{"access": {"lodge_aud": ""}}')
    assert cli.main(["access", "set", "--now", "--apps-aud", "apps-aud-0123456789"]) == 1  # still incomplete
    assert cli.main(full) == 0
    assert access_settings.load(path).owner_email == "alice@example.com"
    path.write_text('{"access": {"lodge_aud": ""}, "teams": {}}')
    assert cli.main(["access", "clear"]) == 0
    assert json.loads(path.read_text()) == {"teams": {}}
    path.write_text("{not json")
    assert cli.main(full) == 1 and cli.main(["access", "clear"]) == 1
    assert path.read_text() == "{not json"


@pytest.mark.parametrize("guests,says", [
    ('{"apps": {"notes": ["dana@example.org", "@partner.org"], "maps": []}}', "notes: @partner.org, dana@example.org"),
    ("{not json", "not known"), ("restored", "not known")])
def test_clear_refuses_while_a_guest_could_reach_the_whole_lodge(tmp_path, monkeypatch, capsys, guests, says):
    """The lodge without the setting lets in whoever Cloudflare lets through, and guests are."""
    path, platform = tmp_path / "woltspace.json", tmp_path / ".space" / "platform"
    platform.mkdir(parents=True)
    (platform / ("restored.json" if guests == "restored" else "app-sharing.json")).write_text(guests)
    path.write_text(json.dumps({"access": BLOCK}))
    before, cli = path.read_bytes(), _cli(monkeypatch, tmp_path)
    assert cli.main(["access", "clear"]) == 1 and path.read_bytes() == before
    err = capsys.readouterr().err
    assert says in err and "whole Lodge" in err and "--anyway" in err
    assert cli.main(["access", "clear", "--anyway"]) == 0 and json.loads(path.read_text()) == {}
    assert says in capsys.readouterr().err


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


# --- A new setting is on trial until a sign-in proves it ---

NEW = {**BLOCK, "owner_email": "alice.b@example.com"}


def _trial(lodge_dir, live=BLOCK, new=NEW, left=600, **extra):
    blocks = {"access": live, "access_pending": {**new, "expires_at": int(time()) + left, **extra}}
    (lodge_dir / "woltspace.json").write_text(json.dumps({k: v for k, v in blocks.items() if v is not None}))
    return lambda: json.loads((lodge_dir / "woltspace.json").read_text())


@pytest.mark.parametrize("live", [{**BLOCK, "owner_email": "typo@example.com"}, {"lodge_aud": ""}, None])
def test_an_owner_who_is_locked_out_signs_in_and_is_back(lodge_dir, sign, monkeypatch, live):
    """The way back without a terminal: a wolt runs the command, the owner opens the Lodge."""
    token = sign(email="Alice.B@example.com")
    (lodge_dir / "woltspace.json").write_text(json.dumps({"access": live, "teams": {}}))
    assert _get("lodge.example.org", token) == (200 if live is None else 403)
    with monkeypatch.context() as patch:
        assert _cli(patch, lodge_dir).main(["access", "set", "--team-domain", TEAM, "--lodge-aud", LODGE_AUD,
                                            "--owner-email", "alice.b@example.com"]) == 0
    now = lambda: json.loads((lodge_dir / "woltspace.json").read_text())  # noqa: E731
    assert now()["access"] == live and _get("lodge.example.org") == (200 if live is None else 403)
    assert _get("lodge.example.org", token) == 200
    assert now() == {"access": NEW, "teams": {}}  # in force, trial gone, the rest kept
    assert _get("lodge.example.org", token) == 200 and _get("lodge.example.org") == 403


def test_another_email_is_written_down_and_locks_nobody_out(lodge_dir, sign):
    now = _trial(lodge_dir)
    assert _get("lodge.example.org", sign()) == 200  # the setting in force still lets alice@ in
    assert now()["access"] == BLOCK and now()["access_pending"]["last_seen_email"] == "alice@example.com"
    refused = TestClient(lodge.app, base_url="https://lodge.example.org").get(
        "/health", headers={"Cf-Access-Jwt-Assertion": sign(email="mallory@example.com")})
    assert refused.status_code == 403 and "example.com" not in refused.text


def test_only_a_token_for_the_new_setting_counts_as_a_sign_in(lodge_dir, sign):
    now = _trial(lodge_dir)
    before, email = now(), {"email": NEW["owner_email"]}
    for bad in (sign(**email, aud=["apps-aud-0123456789"]), sign(**email, trusted_key=False),
                sign(**email, exp=int(time()) - 120), None):
        assert _get("lodge.example.org", bad) == 403
    assert _get("localhost:7777", sign(**email)) == 200  # local callers prove nothing
    assert now() == before


def test_a_trial_that_ran_out_is_ignored_without_a_write(lodge_dir, sign, monkeypatch):
    now = _trial(lodge_dir)
    token = sign(email=NEW["owner_email"], exp=int(time()) + 3600)
    assert _get("lodge.example.org") == 403  # the file is in the cache from here on
    monkeypatch.setattr(access_settings.time, "time", lambda: time() + 601)
    assert _get("lodge.example.org", token) == 403 and _get("lodge.example.org", sign()) == 200
    assert now()["access"] == BLOCK


@pytest.mark.parametrize("block", ["x", {}, {**NEW, "expires_at": "9999999999"}, {**NEW, "expires_at": 9999999999},
                                   {**NEW, "expires_at": True}, {**NEW, "lodge_aud": "", "expires_at": 1}])
def test_a_trial_that_cannot_be_read_changes_nothing(lodge_dir, sign, block):
    (lodge_dir / "woltspace.json").write_text(json.dumps({"access": BLOCK, "access_pending": block}))
    assert _get("lodge.example.org", sign()) == 200
    assert _get("lodge.example.org", sign(email=NEW["owner_email"])) == 403


def test_a_sign_in_does_not_put_a_setting_in_force_that_was_replaced_meanwhile(lodge_dir):
    path = access_settings.config_path(lodge_dir)
    now = _trial(lodge_dir)
    tried = access_settings.pending(path)
    access_settings.stage(path, access_settings.AccessSettings.parse({**NEW, "owner_email": "bo@example.com"}))
    assert access_settings.signed_in(path, tried, NEW["owner_email"]) is False
    assert now()["access"] == BLOCK and now()["access_pending"]["owner_email"] == "bo@example.com"


def test_a_trial_with_a_wrong_team_does_not_stop_the_setting_in_force(lodge_dir, sign, monkeypatch, keys):
    """Its keys cannot be fetched, and that pause must not reach the live team's."""
    _trial(lodge_dir, new={**NEW, "team_domain": "exmaple-team.cloudflareaccess.com"})
    good = access._client(None)

    def client(issuer):
        if "exmaple" in issuer:
            raise jwt.PyJWKClientConnectionError("no such team")
        return good

    monkeypatch.setattr(access, "_client", client)
    assert [_get("lodge.example.org", sign()) for _ in range(2)] == [200, 200]


@pytest.mark.parametrize("left,seen", [(600, {}), (-1, {"last_seen_email": "mallory@example.com"})])
def test_now_never_puts_an_unproven_trial_in_force(lodge_dir, monkeypatch, capsys, left, seen):
    now = _trial(lodge_dir, live={**BLOCK, "owner_email": "right@example.com"},
                 new={**BLOCK, "owner_email": "wrong@example.com"}, left=left, **seen)
    assert _cli(monkeypatch, lodge_dir).main(["access", "set", "--now", "--apps-aud", "apps-aud-0123456789"]) == 0
    assert now() == {"access": {**BLOCK, "owner_email": "right@example.com", "apps_aud": "apps-aud-0123456789"}}
    assert ("wrong@example.com was dropped" in capsys.readouterr().out) == (left > 0)


def test_a_trial_that_ran_out_is_no_base_but_the_command_it_leaves_still_works(lodge_dir, monkeypatch, capsys):
    import shlex

    now = _trial(lodge_dir, live=BLOCK, new={**NEW, "lodge_aud": "new-aud-0123456789"}, left=-1,
                 last_seen_email="al.ice@example.com")
    before, cli = now(), _cli(monkeypatch, lodge_dir)
    assert cli.main(["access", "set", "--apps-aud", "apps-aud-0123456789"]) == 0
    tried = access_settings.pending(access_settings.config_path(lodge_dir)).settings
    assert tried.as_config() == {**BLOCK, "apps_aud": "apps-aud-0123456789"} and now()["access"] == BLOCK
    (lodge_dir / "woltspace.json").write_text(json.dumps({"access_pending": before["access_pending"]}))
    capsys.readouterr()
    assert cli.main(["access", "show"]) == 0
    command = shlex.split(capsys.readouterr().err.split("Only after a yes: ")[1])
    assert command[0] == "woltspace" and cli.main(command[1:]) == 0
    tried = access_settings.pending(access_settings.config_path(lodge_dir)).settings
    assert (tried.owner_email, tried.lodge_aud) == ("al.ice@example.com", "new-aud-0123456789")


@pytest.mark.parametrize("email", ["mallory", "a b@example.com", "mal\x1b[2Jlory@example.com"])
def test_a_sign_in_that_is_no_plain_email_is_not_written_down(lodge_dir, email):
    path, now = access_settings.config_path(lodge_dir), _trial(lodge_dir)
    before = now()
    assert access_settings.signed_in(path, access_settings.pending(path), email) is False
    assert now() == before and access_settings.pending(path)


def test_cli_trial_shows_both_emails_and_now_or_clear_ends_it(tmp_path, monkeypatch, capsys):
    path = tmp_path / "woltspace.json"
    cli = _cli(monkeypatch, tmp_path)
    full = ["access", "set", "--team-domain", TEAM, "--lodge-aud", LODGE_AUD, "--owner-email", "alice@example.com"]
    assert cli.main(full) == 0 and "10 minutes" in capsys.readouterr().out
    assert "access" not in json.loads(path.read_text())
    assert access_settings.signed_in(path, access_settings.pending(path), "al.ice@example.com") is False
    assert cli.main(["access", "show"]) == 0
    out, err = capsys.readouterr()
    assert json.loads(out)["access"] is None and json.loads(out)["access_pending"]["minutes_left"] == 10
    assert "al.ice@example.com signed in, the setting says alice@example.com" in err and "asks its human" in err
    assert cli.main(["access", "set", "--owner-email", "al.ice@example.com"]) == 0  # adds to the trial
    assert access_settings.pending(path).settings.lodge_aud == LODGE_AUD
    assert cli.main([*full, "--now"]) == 0
    assert list(json.loads(path.read_text())) == ["access"]
    assert cli.main(full) == 0 and cli.main(["access", "clear"]) == 0
    assert json.loads(path.read_text()) == {}
