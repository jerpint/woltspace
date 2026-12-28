"""`woltspace access setup` reads the login from Cloudflare. Cloudflare is a fake here: no call leaves the test."""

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


class FakeCloudflare:
    """The four Access calls the lodge makes, on state a test can read and break."""

    def __init__(self):
        self.apps = [{"id": "other", "aud": "other-aud-0123456789", "domain": "lodge.example.org/admin"},
                     {"id": "L", "aud": LODGE_AUD, "domain": "lodge.example.org"},
                     {"id": "W", "aud": APPS_AUD, "domain": "old.example.net",
                      "destinations": [{"type": "public", "uri": "*.example.org"}]}]
        self.policies = {"L": [{"id": "p1", "name": "allow-owner", "decision": "allow", "include": [OWNER]}],
                         "W": [{"id": "p2", "name": "allow-owner", "decision": "allow", "include": [OWNER]}],
                         "other": []}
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
        if path == "/apps":  # two to a page, so the last one is only found by turning it
            page = int(request.url.params["page"])
            return self.ok(self.apps[2 * page - 2:2 * page], total_pages=-(-len(self.apps) // 2))
        return self.ok(self.policies[path.split("/")[2]])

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
