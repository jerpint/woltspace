"""`woltspace access setup` reads the login from Cloudflare, and sharing an app writes one policy there.
Cloudflare is a fake here: no call leaves the test."""

import json
import re
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "container" / "lib"))
sys.path.insert(0, str(ROOT / "src"))

import access_settings  # noqa: E402
import cloudflare_access  # noqa: E402

TOKEN = "dummy-token-not-real"
TEAM = "example-team.cloudflareaccess.com"
OWNER = {"email": {"email": "Alice.B@example.com"}}
LODGE_AUD, APPS_AUD = "lodge-aud-0123456789", "apps-aud-0123456789"
MEMBERS = {"id": "cf", "type": "cloudflare", "name": "", "config": {"restrict_to_account_members": True}}


class FakeCloudflare:
    """The Access calls the lodge makes, on state a test can read and break."""

    def __init__(self):
        self.apps = [{"id": "other", "aud": "other-aud-0123456789", "domain": "lodge.example.org/admin"},
                     {"id": "L", "aud": LODGE_AUD, "domain": "lodge.example.org"},
                     {"id": "W", "aud": APPS_AUD, "domain": "old.example.net",
                      "destinations": [{"type": "public", "uri": "*.example.org"}]}]
        self.policies = {"L": [{"id": "p1", "name": "allow-owner", "decision": "allow", "include": [OWNER]}],
                         "W": [{"id": "p2", "name": "allow-owner", "decision": "allow", "include": [OWNER]}],
                         "other": []}
        self.idps = [MEMBERS, {"id": "otp", "type": "onetimepin", "name": "", "config": {}}]
        self.login_page = ""
        self.calls, self.refuse = [], {}  # refuse: "METHOD path-regex" -> (status, code, message) or an exception

    def __call__(self, request):
        if request.url.host == "lodge.example.org":  # a visitor at the login page
            assert "authorization" not in request.headers
            return httpx.Response(302, headers={"location": self.login_page})
        assert request.url.host == "api.cloudflare.com"
        path = request.url.path.removeprefix("/client/v4/accounts/acc/access")
        self.calls.append((request.method, path))
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        for rule, answer in self.refuse.items():
            if re.fullmatch(rule, f"{request.method} {path}"):
                if isinstance(answer, Exception):
                    raise answer
                status, code, message = answer
                return httpx.Response(status, json={"success": False, "errors": [{"code": code, "message": message}]})
        if path == "/organizations":
            return self.ok({"auth_domain": TEAM})
        if path == "/identity_providers":
            return self.ok(self.idps)
        if path == "/apps":  # two to a page, so the last one is only found by turning it
            page = int(request.url.params["page"])
            return self.ok(self.apps[2 * page - 2:2 * page], total_pages=-(-len(self.apps) // 2))
        policies = self.policies[path.split("/")[2]]
        if request.method == "GET":
            return self.ok(policies)
        found = next((p for p in policies if p["id"] == path.split("/")[-1]), None)
        body = json.loads(request.content or b"{}")
        if request.method == "POST":
            policies.append(body | {"id": f"new{len(self.calls)}", "precedence": 9})
        elif request.method == "PUT":
            policies[policies.index(found)] = body | {"id": found["id"]}
        else:
            policies.remove(found)
        return self.ok(body)

    def guests(self, host="lodge.example.org"):
        """What the lodge's own policy lets in; None when there is no such policy."""
        found = [p for p in self.policies["W"] if p["name"] == f"woltspace-guests {host}"]
        assert len(found) < 2 and all(p["decision"] == "allow" for p in found)
        return [cloudflare_access.rule_entry(rule) for rule in found[0]["include"]] if found else None

    @staticmethod
    def ok(result, **info):
        return httpx.Response(200, json={"success": True, "errors": [], "result": result, "result_info": info})

    @property
    def writes(self):
        return [call for call in self.calls if call[0] != "GET"]


@pytest.fixture
def cloudflare(monkeypatch):
    fake = FakeCloudflare()
    monkeypatch.setattr(cloudflare_access.CloudflareAccess, "transport", httpx.MockTransport(fake))
    for key in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_TUNNEL_URL"):
        monkeypatch.delenv(key, raising=False)
    return fake


def _env(wolts_dir, **changes):
    values = {"CLOUDFLARE_API_TOKEN": TOKEN, "CLOUDFLARE_ACCOUNT_ID": "acc",
              "CLOUDFLARE_TUNNEL_URL": "https://lodge.example.org", **changes}
    (wolts_dir / ".env").write_text("".join(f"{k}={v}\n" for k, v in values.items() if v))


@pytest.fixture
def setup(tmp_path, monkeypatch, capsys, cloudflare):
    """Run `woltspace access setup`; answers (exit code, stdout, stderr)."""
    from woltspace import cli
    from woltspace.layout import RuntimeLayout

    layout = RuntimeLayout(wolts_dir=tmp_path, install_root=ROOT)
    monkeypatch.setattr(cli.RuntimeLayout, "from_env", classmethod(lambda cls, *a, **k: layout))
    _env(tmp_path)

    def run(*argv):
        code = cli.main(["access", "setup", *argv])
        out, err = capsys.readouterr()
        assert TOKEN not in out + err
        return code, out, err
    return run


def test_setup_puts_what_cloudflare_says_on_trial(setup, tmp_path, cloudflare):
    path = access_settings.config_path(tmp_path)
    path.write_text(json.dumps({"access": {"lodge_aud": ""}}))  # broken: every remote caller is refused
    assert access_settings.status(path) == "invalid"
    code, out, _ = setup()
    assert code == 0 and "sign in as Alice.B@example.com" in out and "https://lodge.example.org" in out
    assert access_settings.status(path) == "pending" and json.loads(path.read_text())["access"] == {"lodge_aud": ""}
    assert access_settings.pending(path).settings.as_config() == {
        "team_domain": TEAM, "lodge_aud": LODGE_AUD, "owner_email": "Alice.B@example.com", "apps_aud": APPS_AUD}
    assert cloudflare.writes == []
    assert setup("--now")[0] == 0 and access_settings.status(path) == "ok"


@pytest.mark.parametrize("include", [[OWNER, {"email": {"email": "bo@example.com"}}], [{"everyone": {}}], [],
                                     [{"email_domain": {"domain": "example.com"}}], [OWNER, {"group": {"id": "g"}}]])
def test_setup_never_guesses_who_the_owner_is(setup, tmp_path, cloudflare, include):
    cloudflare.policies["L"].append({"id": "p9", "name": "more", "decision": "allow", "include": include})
    for policies in (cloudflare.policies["L"], cloudflare.policies["L"][1:]):  # beside the owner's, and alone
        cloudflare.policies["L"] = policies
        code, _, err = setup()
        assert code == 1 and "--owner-email" in err and not access_settings.config_path(tmp_path).exists()
    assert setup("--owner-email", "bo@example.com")[0] == 0
    assert access_settings.pending(access_settings.config_path(tmp_path)).settings.owner_email == "bo@example.com"


def test_a_token_that_may_not_read_the_team_still_finishes_a_trial(setup, tmp_path, cloudflare):
    """Tokens made with the older guide lack that permission. The login page and the live setting know it too."""
    path = access_settings.config_path(tmp_path)
    cloudflare.refuse = {"GET /organizations": (403, 10000, "Authentication error")}
    for page in ("", f"http://{TEAM}/x", "https://example.com/", f"https://{TEAM}.example.com/", f"https://{TEAM}:8443/"):
        cloudflare.login_page = page
        code, _, err = setup()
        assert code == 1 and "Organizations, Identity Providers, and Groups: Read" in err and not path.exists()
    cloudflare.login_page = f"https://{TEAM}/cdn-cgi/access/login/lodge.example.org?kid=x"
    assert setup("--now")[0] == 1 and not path.exists()  # nothing would prove what a page says
    assert setup()[0] == 0 and access_settings.pending(path).settings.team_domain == TEAM
    live = {**access_settings.pending(path).settings.as_config(), "team_domain": "typo.cloudflareaccess.com"}
    path.write_text(json.dumps({"access": live}))
    assert setup()[0] == 0 and access_settings.pending(path).settings.team_domain == TEAM  # not the typo again
    code, out, _ = setup("--now")
    assert code == 0 and "was dropped" in out and access_settings.load(path).team_domain == "typo.cloudflareaccess.com"


def test_a_policy_that_keeps_people_out_does_not_count(setup, tmp_path, cloudflare):
    cloudflare.policies["L"].append({"id": "p9", "decision": "deny", "include": [{"everyone": {}}]})
    assert setup()[0] == 0


def test_setup_without_an_apps_login_says_what_will_not_work(setup, tmp_path, cloudflare):
    cloudflare.apps.pop()
    code, out, _ = setup("--json")
    said = json.loads(out)
    assert code == 0 and "apps_aud" not in said["setting"] and said["status"] == "pending"
    assert any("*.example.org" in notice for notice in said["notices"])


@pytest.mark.parametrize("now", [(), ("--now",)])
def test_setup_warns_before_it_ends_sharing_and_the_way_back_works(setup, tmp_path, cloudflare, now):
    from woltspace import cli

    path = access_settings.config_path(tmp_path)
    assert setup("--now")[0] == 0 and "clears" not in setup("--now")[1]
    apps_login = cloudflare.apps.pop()
    assert any("sharing apps by email stops" in notice for notice in json.loads(setup("--json")[1])["notices"])
    code, out, _ = setup(*now)
    assert code == 0 and "*.example.org any more" in out and "clears" in out and "sharing apps by email stops" in out
    fix = re.search(r"woltspace (access set --apps-aud .*)", out)[1].split()
    assert cli.main(fix) == 0
    kept = access_settings.load(path) if now else access_settings.pending(path).settings
    assert kept.apps_aud == APPS_AUD == apps_login["aud"]


def test_setup_warns_when_no_chat_app_could_let_the_owner_back_in(setup, tmp_path):
    assert "locked out" in setup()[1]
    _env(tmp_path, ENABLE_SLACK_BOT="true", SLACK_BOT_TOKEN="x")
    assert "locked out" in setup()[1]  # on, but not connected
    _env(tmp_path, ENABLE_WHATSAPP_AGENT="true", WHATSAPP_AGENT_TOKEN="dummy")
    assert "locked out" not in setup()[1]


@pytest.mark.parametrize("broken,says", [
    ({"env": {"CLOUDFLARE_API_TOKEN": "", "CLOUDFLARE_ACCOUNT_ID": ""}}, "CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID"),
    ({"refuse": {"GET /apps/L/policies": (403, 10000, "Authentication error")}},
     '10000 Authentication error). It needs the account permission "Access: Apps and Policies: Read"'),
    ({"refuse": {"GET /organizations": (403, 10000, "Authentication error")}},
     "Access: Organizations, Identity Providers, and Groups: Read"),
    ({"refuse": {"GET /apps": (500, 1, "oops")}}, "1 oops"),
    ({"refuse": {"GET /apps": httpx.ConnectTimeout("slow")}}, "could not be reached"),
    ({"env": {"CLOUDFLARE_TUNNEL_URL": "https://elsewhere.example.org"}}, "no Access login covers elsewhere.example.org"),
    ({"restored": True}, "restored copy"),
])
def test_setup_that_cannot_finish_changes_nothing_and_says_why(setup, tmp_path, cloudflare, broken, says):
    _env(tmp_path, **broken.get("env", {}))
    cloudflare.refuse = broken.get("refuse", {})
    if broken.get("restored"):
        (tmp_path / ".space" / "platform").mkdir(parents=True)
        (tmp_path / ".space" / "platform" / "restored.json").write_text("{}")
    code, _, err = setup()
    assert code == 1 and says in err and not access_settings.config_path(tmp_path).exists()


def test_the_apps_list_and_doctor_say_where_access_stands(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import server.app as lodge
    from woltspace import doctor

    monkeypatch.setattr(lodge, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(lodge.tunnel_mgr, "get_tunnel_domain", lambda: "example.org")
    monkeypatch.setenv("WOLTSPACE_PUBLIC_TUNNEL", "true")
    path = access_settings.config_path(tmp_path)
    app = lodge.WoltspaceApp(name="notes", keeper="wolt-a", port=4010)
    block = {"team_domain": TEAM, "lodge_aud": LODGE_AUD, "owner_email": "alice@example.com"}
    pending = {**block, "expires_at": int(access_settings.time.time()) + 300}
    for data, status, ready, doctor_says in (
            ({}, "unset", False, "checks no Access token itself"),
            ({"access_pending": pending}, "pending", False, "waits for the owner's sign-in"),
            ({"access_pending": {**pending, "expires_at": 1}}, "expired", False, "ran out"),
            ({"access": block}, "ok", False, "need the owner's Access token"),
            ({"access": {**block, "apps_aud": APPS_AUD}, "access_pending": pending}, "ok", True, "Access token"),
            ({"access": {"lodge_aud": ""}}, "invalid", False, "remote requests refused")):
        path.write_text(json.dumps(data))
        entry = lodge._app_entry(app, None)
        assert (entry["access_status"], entry["access_ready"]) == (status, ready)
        assert (entry["tunnel_domain"], entry["app_url"]) == ("example.org", "https://notes.example.org")
        assert doctor_says in doctor.remote_access_check(SimpleNamespace(wolts_dir=tmp_path, isolation="host")).detail


# --- Sharing an app with named people ---

BLOCK = {"team_domain": TEAM, "lodge_aud": LODGE_AUD, "owner_email": "alice@example.com", "apps_aud": APPS_AUD}


@pytest.fixture
def lodge(tmp_path, monkeypatch, cloudflare):
    """A lodge with two apps, access in force, and its own Cloudflare domain."""
    import apps
    import server.app as server_app

    monkeypatch.setattr(server_app, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(apps, "WOLTS_DIR", tmp_path)
    monkeypatch.setattr(apps, "APPS_DIR", tmp_path / "apps")
    monkeypatch.setattr(server_app.tunnel_mgr, "get_tunnel_domain", lambda: "example.org")
    for name in ("notes", "maps"):
        (tmp_path / "apps" / name).mkdir(parents=True)
        (tmp_path / "apps" / name / "woltspace.json").write_text(json.dumps(
            {"name": name, "keeper": "wolt-a", "port": 4010}))
    _env(tmp_path)
    access_settings.config_path(tmp_path).write_text(json.dumps({"access": BLOCK}))
    return tmp_path


def _put(name="notes", **body):
    from starlette.testclient import TestClient

    import server.app as server_app

    answer = TestClient(server_app.app, base_url="http://localhost:7777").put(f"/apps/{name}/shares", json=body)
    assert TOKEN not in answer.text
    return answer.status_code, answer.json()


def _lists(wolts_dir):
    from server import app_sharing

    try:
        return json.loads(app_sharing.path(wolts_dir).read_text())["apps"]
    except FileNotFoundError:
        return {}


def test_sharing_keeps_one_policy_with_the_guests_of_every_app(lodge, cloudflare):
    by_hand = [*cloudflare.policies["W"], {"id": "p3", "name": "allow-dana", "decision": "allow",
                                           "include": [{"email": {"email": "dana@example.org"}}]}]
    cloudflare.policies["W"] = list(by_hand)
    assert _put(add=" Sam@Example.com ") == (200, {
        "ok": True, "app": "notes", "shares": ["sam@example.com"], "guests": 1,
        "url": "https://notes.example.org", "warning": "", "login_check": "ok"})
    assert _put(add="@partner.org")[0] == 200 and _put("maps", add="sam@example.com")[0] == 200
    assert _put("maps", add="dana@example.org")[0] == 200
    assert cloudflare.guests() == ["@partner.org", "dana@example.org", "sam@example.com"]
    before = len(cloudflare.writes)
    assert _put("maps", remove="sam@example.com")[1]["shares"] == ["dana@example.org"]
    assert "sam@example.com" in cloudflare.guests() and len(cloudflare.writes) == before  # notes still has them
    assert _put(shares=["@partner.org", "eve@example.com"])[1]["guests"] == 2  # a whole list: one on, one off
    assert cloudflare.guests() == ["@partner.org", "dana@example.org", "eve@example.com"]
    for name, entry in (("notes", "@partner.org"), ("notes", "eve@example.com"), ("maps", "dana@example.org")):
        assert _put(name, remove=entry)[1]["warning"] == ""
    assert cloudflare.guests() is None and _lists(lodge) == {}
    assert cloudflare.policies["W"] == by_hand and all(path.startswith("/apps/W/") for _, path in cloudflare.writes)


@pytest.mark.parametrize("config", [
    {}, {"access": {**BLOCK, "apps_aud": ""}}, {"access": {"lodge_aud": ""}},
    {"access_pending": {**BLOCK, "expires_at": 9999999999}}, "pending",
])
def test_no_guest_reaches_cloudflare_before_the_owners_sign_in_is_confirmed(lodge, cloudflare, config):
    """Without `access` in force the lodge lets in whoever Cloudflare lets through: a guest would get the Lodge."""
    if config == "pending":
        config = {"access_pending": {**BLOCK, "expires_at": int(access_settings.time.time()) + 300}}
    access_settings.config_path(lodge).write_text(json.dumps(config))
    for body in ({"add": "sam@example.com"}, {"shares": ["sam@example.com"]}, {"sync": True}):
        status, said = _put(**body)
        assert status == 409 and "woltspace access setup" in said["error"]
    assert cloudflare.calls == [] and _lists(lodge) == {}
    _put(add="sam@example.com", lodge_only=True)
    warning = _put(remove="sam@example.com")[1]["warning"]
    assert "woltspace access setup" in warning and "inviting" not in warning


def test_another_lodges_login_is_left_alone(lodge, cloudflare):
    cloudflare.apps[2]["aud"] = "another-lodge-aud-01"
    assert _put(add="sam@example.com")[0] == 409
    assert cloudflare.writes == [] and _lists(lodge) == {}


@pytest.mark.parametrize("refuse,status,says", [
    ({"POST .*": (403, 10000, "Authentication error")}, 409, 'Access: Apps and Policies: Edit"'),
    ({"GET .*/policies": (403, 10000, "Authentication error")}, 409, 'Access: Apps and Policies: Read"'),
    ({"POST .*": (500, 7, "oops")}, 502, "7 oops"),
    ({"POST .*": httpx.ReadTimeout("slow")}, 502, "could not be reached"),
    ("no token", 409, "CLOUDFLARE_API_TOKEN not set"),
])
def test_a_share_cloudflare_refuses_writes_nothing_and_a_revoke_still_closes(lodge, cloudflare, refuse, status, says):
    assert _put(add="dana@example.org", lodge_only=True)[0] == 200 and cloudflare.calls == []
    if refuse == "no token":
        _env(lodge, CLOUDFLARE_API_TOKEN="")
    else:
        cloudflare.refuse = refuse
    got, said = _put(add="sam@example.com")
    assert got == status and said["error"].startswith("Nothing was shared") and says in said["error"]
    assert _lists(lodge) == {"notes": ["dana@example.org"]}
    assert _put("maps", add="old@example.com", lodge_only=True)[0] == 200
    got, said = _put("maps", shares=["sam@example.com"])  # one off, one on
    assert got == status and said["error"].startswith("old@example.com taken off, but nobody was added: ")
    assert says in said["error"] and _lists(lodge) == {"notes": ["dana@example.org"]}
    cloudflare.refuse = refuse if isinstance(refuse, str) else {"GET .*": next(iter(refuse.values()))}
    got, said = _put(remove="Dana@example.org")
    assert got == 200 and said["shares"] == [] and "left at Cloudflare" in said["warning"]
    assert _lists(lodge) == {}


@pytest.mark.parametrize("broken", ["{not json", '{"apps": null}', '{"apps": {"maps": "x"}}', '{"apps": {"maps": [5]}}',
                                    "restored"])
def test_a_list_that_cannot_be_read_is_not_an_empty_one(lodge, cloudflare, broken):
    from server import app_sharing

    assert _put("maps", add="dana@example.org")[0] == 200
    cloudflare.calls.clear()
    if broken == "restored":
        (lodge / ".space" / "platform" / "restored.json").write_text("{}")
    else:
        app_sharing.path(lodge).write_text(broken)
    kept = app_sharing.path(lodge).read_text()
    for body in ({"add": "sam@example.com"}, {"sync": True}):
        assert _put(**body)[0] == 422
    assert app_sharing.path(lodge).read_text() == kept
    _put(remove="sam@example.com")
    assert cloudflare.writes == [] and cloudflare.guests() == ["dana@example.org"]


def test_a_changed_or_doubled_guest_policy_is_put_right_and_drift_is_named(lodge, cloudflare):
    assert _put(add="sam@example.com")[0] == 200
    ours = cloudflare.policies["W"][-1]
    ours.update(include=[{"everyone": {}}], precedence=4)
    cloudflare.policies["W"].append({**ours, "id": "twin"})
    assert _put(sync=True)[0] == 200
    assert cloudflare.guests() == ["sam@example.com"] and cloudflare.policies["W"][-1]["precedence"] == 4
    drift = cloudflare_access.not_let_in
    guests = ["sam@example.com", "alice.b@example.com", "eve@example.net", "@partner.org"]
    assert drift(cloudflare.policies["W"], guests) == ["eve@example.net", "@partner.org"]
    assert drift([{"decision": "deny", "include": [{"everyone": {}}]}], ["eve@example.net"]) == ["eve@example.net"]
    assert drift([{"decision": "allow", "include": [{"email_domain": {"domain": "example.net"}}]}], guests[2:3]) == []
    assert drift([{"decision": "allow", "include": [{"everyone": {}}]}], guests) == []


def test_requests_that_make_no_sense_are_refused_before_cloudflare(lodge, cloudflare):
    (lodge / "apps" / "maps" / "woltspace.json").write_text(json.dumps(
        {"name": "maps", "keeper": "wolt-a", "port": 4010, "cloudflare": False}))
    for body, status in (({}, 422), ({"add": "a@example.com", "remove": "b@example.com"}, 422), ({"add": ["x"]}, 422),
                         ({"sync": False}, 422), ({"add": "sam"}, 422), ({"shares": "x"}, 422)):
        assert _put(**body)[0] == status
    assert _put("missing", add="sam@example.com")[0] == 404
    status, said = _put("maps", add="sam@example.com")
    assert status == 409 and "Local only" in said["error"] and "woltspace app access maps --cloudflare" in said["error"]
    assert cloudflare.calls == [] and _lists(lodge) == {}


def test_the_command_prints_the_link_and_fails_when_half_is_left(lodge, cloudflare, monkeypatch, capsys):
    from starlette.testclient import TestClient
    from test_app_email_sharing import _ctl

    import server.app as server_app

    ctl = _ctl(TestClient(server_app.app, base_url="http://localhost:7777"), monkeypatch)
    ctl(["app", "share", "notes", "--to", "Sam@example.com"])
    assert "Send this link: https://notes.example.org" in capsys.readouterr().out
    assert cloudflare.guests() == ["sam@example.com"]
    cloudflare.policies["W"].pop()
    ctl(["app", "share", "notes", "--sync"])
    assert cloudflare.guests() == ["sam@example.com"]
    ctl(["app", "share", "maps", "--to", "dana@example.org", "--lodge-only"])
    assert "by hand" in capsys.readouterr().out and cloudflare.guests() == ["sam@example.com"]
    cloudflare.refuse = {"(PUT|DELETE) .*": (500, 7, "oops")}
    with pytest.raises(SystemExit) as failed:
        ctl(["app", "share", "notes", "--revoke", "sam@example.com"])
    assert failed.value.code == 1 and "left at Cloudflare" in capsys.readouterr().err
    assert _lists(lodge) == {"maps": ["dana@example.org"]}


@pytest.mark.parametrize("idps,allowed,says", [
    ([MEMBERS], [], "Enable One-time PIN"),
    ([MEMBERS, {"id": "otp", "type": "onetimepin"}], ["cf"], "login methods of the *.example.org application too"),
])
def test_nobody_is_invited_to_a_login_only_account_members_pass(lodge, cloudflare, idps, allowed, says):
    assert _put(add="dana@example.org")[0] == 200
    cloudflare.idps, cloudflare.apps[2]["allowed_idps"] = idps, allowed
    cloudflare.calls.clear()
    for body in ({"add": "sam@example.com"}, {"shares": ["dana@example.org", "sam@example.com"]}):
        status, said = _put(**body)
        assert status == 409 and said["error"].startswith("Nothing was shared: ") and says in said["error"]
        assert "docs/share-an-app.md" in said["error"] and (ROOT / "docs" / "share-an-app.md").is_file()
    assert cloudflare.writes == [] and _lists(lodge) == {"notes": ["dana@example.org"]}
    # What adds nobody at Cloudflare is not held up, and does not ask.
    cloudflare.calls.clear()
    for body in ({"sync": True}, {"add": "eve@example.com", "lodge_only": True}, {"remove": "dana@example.org"}):
        status, said = _put(**body)
        assert status == 200 and said["warning"] == "" and "login_check" not in said
    assert ("GET", "/identity_providers") not in cloudflare.calls
    assert cloudflare.guests() == ["eve@example.com"] and _lists(lodge) == {"notes": ["eve@example.com"]}


@pytest.mark.parametrize("idps,allowed", [
    ([MEMBERS, {"id": "otp", "type": "onetimepin"}], []),
    ([MEMBERS, {"id": "otp", "type": "onetimepin"}], ["cf", "otp"]),
    ([{**MEMBERS, "config": {"restrict_to_account_members": False}}], []),
    ([{**MEMBERS, "config": {}}], None),
    ([{"id": "cf", "type": "cloudflare"}], []),
    ([MEMBERS, {"id": "g", "type": "google", "config": {}}], ["g"]),
    ([{"id": "h", "type": "github", "config": {"restrict_to_account_members": True}}], []),
    ([], []),
    ([MEMBERS], ["gone"]),
])
def test_a_login_guests_may_pass_never_holds_up_a_share(lodge, cloudflare, idps, allowed):
    cloudflare.idps, cloudflare.apps[2]["allowed_idps"] = idps, allowed
    status, said = _put(add="sam@example.com")
    assert (status, said["login_check"]) == (200, "ok") and cloudflare.guests() == ["sam@example.com"]


@pytest.mark.parametrize("answer", [(401, 10000, "Authentication error"), (403, 10000, "Authentication error"),
                                    (500, 7, "oops")])
def test_login_methods_that_cannot_be_read_are_a_note_not_a_failure(lodge, cloudflare, monkeypatch, capsys, answer):
    from starlette.testclient import TestClient
    from test_app_email_sharing import _ctl

    import server.app as server_app

    cloudflare.idps, cloudflare.refuse = [MEMBERS], {"GET /identity_providers": answer}
    status, said = _put(add="dana@example.org")
    assert (status, said["login_check"], said["warning"]) == (200, "skipped", "")
    ctl = _ctl(TestClient(server_app.app, base_url="http://localhost:7777"), monkeypatch)
    ctl(["app", "share", "notes", "--to", "sam@example.com"])  # no SystemExit: exit code 0
    out, err = capsys.readouterr()
    assert "One-time PIN" in out and "*.example.org" in out and err == ""
    assert cloudflare.guests() == ["dana@example.org", "sam@example.com"]
    ctl(["app", "share", "notes", "--revoke", "sam@example.com"])
    ctl(["app", "share", "notes", "--to", "eve@example.com", "--lodge-only"])
    assert "One-time PIN" not in capsys.readouterr().out


def test_two_shares_at_once_both_count(lodge, cloudflare, monkeypatch):
    """Each tells Cloudflare the whole list, so the second must see what the first wrote."""
    from threading import Barrier, BrokenBarrierError, Thread

    from server import app_sharing

    both, real = Barrier(2), cloudflare_access.CloudflareAccess.sync_guests

    def slow(self, *args, **kwargs):  # without a lock both get here before either has written its list
        try:
            both.wait(timeout=0.5)
        except BrokenBarrierError:
            pass
        return real(self, *args, **kwargs)

    monkeypatch.setattr(cloudflare_access.CloudflareAccess, "sync_guests", slow)
    threads = [Thread(target=app_sharing.change, args=(lodge, app), kwargs={
        "add": {f"{app}@example.com"}, "remove": set(), "lodge_only": False}) for app in ("notes", "maps")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert cloudflare.guests() == ["maps@example.com", "notes@example.com"]


def _make_lodge_dir(root: Path, host: str) -> Path:
    d = root / host
    d.mkdir(parents=True)
    _env(d, CLOUDFLARE_TUNNEL_URL=f"https://{host}")
    access_settings.config_path(d).write_text(json.dumps({"access": BLOCK}))
    return d


def test_two_lodges_on_one_domain_keep_their_own_guest_policies(tmp_path, cloudflare):
    from server import app_sharing

    home = _make_lodge_dir(tmp_path, "home.example.org")
    box = _make_lodge_dir(tmp_path, "box.example.org")
    app_sharing.change(home, "notes", add={"alice@example.org"}, remove=set(), lodge_only=False)
    app_sharing.change(box, "notes", add={"alice@example.org", "bob@example.org"}, remove=set(), lodge_only=False)
    assert cloudflare.guests("home.example.org") == ["alice@example.org"]
    assert cloudflare.guests("box.example.org") == ["alice@example.org", "bob@example.org"]
    app_sharing.change(home, "notes", add=set(), remove={"alice@example.org"}, lodge_only=False)
    assert cloudflare.guests("home.example.org") is None
    assert cloudflare.guests("box.example.org") == ["alice@example.org", "bob@example.org"]
    app_sharing.change(box, "notes", add=set(), remove={"alice@example.org", "bob@example.org"}, lodge_only=False)
    assert cloudflare.guests("box.example.org") is None
    assert [p["name"] for p in cloudflare.policies["W"]] == ["allow-owner"]


def test_bare_woltspace_guests_policy_is_left_untouched(tmp_path, cloudflare):
    from server import app_sharing

    home = _make_lodge_dir(tmp_path, "home.example.org")
    bare = {"id": "leg1", "name": "woltspace-guests", "decision": "allow",
            "include": [{"email": {"email": "alice@example.org"}}]}
    cloudflare.policies["W"].append(dict(bare))
    app_sharing.change(home, "notes", add={"alice@example.org"}, remove=set(), lodge_only=False)
    assert cloudflare.guests("home.example.org") == ["alice@example.org"]
    assert bare in cloudflare.policies["W"]
    app_sharing.change(home, "notes", add=set(), remove={"alice@example.org"}, lodge_only=False)
    assert cloudflare.guests("home.example.org") is None
    assert bare in cloudflare.policies["W"]
