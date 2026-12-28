"""`woltspace app access`: who can open an app, what stands in the way, and the command that puts it right."""

import json
import socket
import time

import pytest
from starlette.testclient import TestClient
from test_app_email_sharing import _ctl
from test_cloudflare_access import APPS_AUD, BLOCK, _env, cloudflare, lodge  # noqa: F401 (fixtures)

import access_settings
import app_access
import server.app as server_app


@pytest.fixture
def ask(lodge, monkeypatch, capsys):  # noqa: F811
    """Run `woltspace app access` with `notes` running; answers its output."""
    import apps

    monkeypatch.setattr(server_app.tunnel_mgr, "get_tunnel_url", lambda: "https://lodge.example.org")
    monkeypatch.setattr(server_app.tunnel_mgr, "get_tunnel_mode", lambda: "named")
    monkeypatch.setattr(apps, "_get_subdomain_url", lambda name: f"https://{name}.example.org")
    monkeypatch.setattr(server_app, "_reserved_app_ports", lambda: frozenset({7777}))
    monkeypatch.setattr(server_app, "running_apps", lambda: [s for s in [apps._read_state("notes")] if s])
    monkeypatch.setattr(server_app, "_tailnet_apps_kept", None)
    monkeypatch.delenv("WOLTSPACE_ALLOWED_HOSTS", raising=False)
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, *a, **kw: [()])
    monkeypatch.setattr(server_app, "_app_dns_ok", lambda entry: None)  # the command looks for itself
    apps._write_state("notes", {"name": "notes", "keeper": "wolt-a", "port": 4010, "pid": 1})
    ctl = _ctl(TestClient(server_app.app, base_url="http://localhost:7777"), monkeypatch)

    def run(*argv):
        ctl(["app", "access", *argv])
        lines = capsys.readouterr().out.splitlines(keepends=True)
        return "".join(line for line in lines if not line.startswith("[apps] "))  # the lodge's log, same process here
    return run


def _manifest(lodge_dir, name="notes"):
    return json.loads((lodge_dir / "apps" / name / "woltspace.json").read_text())


def _access(lodge_dir, **blocks):
    access_settings.config_path(lodge_dir).write_text(json.dumps(blocks))


def test_each_switch_is_said_in_the_same_words_and_nothing_else_changes(ask, lodge, cloudflare, monkeypatch):  # noqa: F811
    monkeypatch.setenv("WOLTSPACE_ALLOWED_HOSTS", "my-mac.tail0000.ts.net")
    out = ask("notes")
    assert out.startswith("notes: Private\nOpens at: https://notes.example.org\n") and "!" not in out
    assert "http://notes.localhost:7777/" in out
    out = ask("notes", "--tailnet")
    assert "notes: Private + Tailscale" in out and "https://my-mac.tail0000.ts.net:4010/" in out
    out = ask("notes", "--local")
    assert "notes: Local only" in out and "Fix: woltspace app access notes --cloudflare" in out
    assert "example.org" not in out and "ts.net" not in out
    assert ask("notes", "--tailnet").startswith("notes: Tailscale\n")
    ask("notes", "--no-tailnet")
    assert ask("notes", "--cloudflare").startswith("notes: Private\n")
    assert _manifest(lodge)["tailnet"] is False and cloudflare.writes == []


def test_a_public_link_says_when_cloudflare_still_asks_for_a_sign_in(ask, lodge, cloudflare):  # noqa: F811
    out = ask("notes", "--public")
    assert out.startswith("notes: Public\n") and "asks visitors of the public link to sign in" in out
    cloudflare.policies["W"].append({"id": "b", "decision": "bypass", "include": [{"everyone": {}}]})
    assert "!" not in ask("notes")
    cloudflare.policies["W"][-1]["decision"] = "allow"  # everyone, but each after a sign-in
    assert "asks visitors" in ask("notes")
    cloudflare.apps.pop()  # no login on the apps at all
    assert "!" not in ask("notes")
    assert ask("notes", "--private").startswith("notes: Private\n") and _manifest(lodge)["public"] is False
    assert ask("notes", "--private").startswith("notes: Private\n")  # twice is fine
    assert cloudflare.writes == []


def test_private_ends_the_link_and_says_who_is_still_invited(ask, lodge):  # noqa: F811
    from server import app_sharing

    app_sharing.set_shares(lodge, "notes", ["dana@example.org", "sam@example.com"])
    ask("notes", "--public")
    for _ in range(2):  # with a link to end, and with none
        out = ask("notes", "--private")
        assert out.startswith("notes: Shared\nStill shared with: dana@example.org, sam@example.com. ")
        assert "woltspace app share notes --revoke <email>" in out and _manifest(lodge)["public"] is False
    assert "Still shared" in json.loads(ask("notes", "--private", "--json"))["note"]
    assert "Still shared" not in ask("notes") and "note" not in json.loads(ask("notes", "--json"))
    ask("notes", "--local")  # the list is kept but opens nothing
    assert "Still shared" not in ask("notes", "--private")


def test_ending_a_public_link_counts_for_an_app_that_is_stopped(ask, lodge):  # noqa: F811
    """`public` left behind would share it again at its next start."""
    path = lodge / "apps" / "maps" / "woltspace.json"
    path.write_text(json.dumps({**_manifest(lodge, "maps"), "public": True}))
    out = ask("maps", "--private")
    assert _manifest(lodge, "maps")["public"] is False and "Fix: woltspace app start maps" in out


def test_a_guest_cloudflare_stops_is_named(ask, lodge, cloudflare):  # noqa: F811
    from server import app_sharing

    app_sharing.set_shares(lodge, "notes", ["sam@example.com"])
    out = ask("notes")
    assert "notes: Shared\nInvited: sam@example.com" in out
    assert "notes: Shared (sam@example.com)\n" in ask()
    assert "not let in at Cloudflare: sam@example.com" in out and "woltspace app share notes --sync" in out
    app_sharing.sync(lodge)
    assert "!" not in ask("notes")
    cloudflare.apps.append({"id": "other", "aud": "own-aud-0123456789", "domain": "notes.example.org"})
    assert "does not check the login for notes.example.org" in ask("notes")
    cloudflare.apps.pop()
    cloudflare.refuse = {"GET /apps": (403, 10000, "Authentication error")}
    out = ask("notes")
    assert "Not checked at Cloudflare: " in out and "Access: Apps and Policies: Read" in out and "!" not in out


PENDING = {**BLOCK, "expires_at": int(access_settings.time.time()) + 500}


@pytest.mark.parametrize("blocks,says,before", [
    ({}, "does not check who signs in", "Your sign-in isn't confirmed yet"),
    ({"access_pending": PENDING}, "waits for the owner's sign-in", "Your sign-in isn't confirmed yet"),
    ({"access_pending": {**PENDING, "expires_at": 1}}, "in time", "Your sign-in isn't confirmed yet"),
    ({"access": {"lodge_aud": ""}}, "setting is broken", "Your sign-in isn't confirmed yet"),
    ({"access": {**BLOCK, "apps_aud": ""}}, "does not know the apps' login",
     "A new app: Only you will be able to open it, from your Lodge. To open it at its own address or invite people, one "
     "setup step is left. Shall we do it first?"),
    ({"access": BLOCK}, "", "A new app: Only you will be able to open it, on this computer and at its Cloudflare address"),
])
def test_where_the_access_setting_stands_is_said_with_and_without_a_name(ask, lodge, blocks, says, before):  # noqa: F811
    _access(lodge, **blocks)
    one, every = ask("notes"), ask()
    assert says in one and says in every and before in every
    assert ("!" in one) == bool(says)
    assert ("https://notes.example.org" in one) == (not says)
    assert ("https://lodge.example.org/app/notes/" in one) == (bool(says) and "broken" not in says)
    assert ("Only you will" in every) == ("access" in blocks and "broken" not in says)
    assert ("Whoever can open your Lodge will" in every) == ("Only you will" not in every)
    assert "notes: Private" in every and "Fix: woltspace app start maps" in every


def test_a_lodge_on_this_computer_only_and_one_without_apps(ask, lodge, monkeypatch):  # noqa: F811
    monkeypatch.setattr(server_app.tunnel_mgr, "get_tunnel_domain", lambda: "")
    monkeypatch.setattr(server_app.tunnel_mgr, "get_tunnel_url", lambda: "")
    out = ask("notes")
    assert out.startswith("notes: Local only\n") and "app access notes --cloudflare" not in out
    assert "no Cloudflare address" in out and out.count("Opens at") == 1 and "notes.localhost" in out
    monkeypatch.setattr(server_app, "discover_apps", lambda: [])
    out = ask()
    assert "no apps yet" in out and "It will open only on this computer. Want it on your phone too?" in out


def test_json_and_what_is_refused(ask, lodge, monkeypatch, capsys):  # noqa: F811
    import apps

    said = json.loads(ask("notes", "--json"))
    assert said["who"] == "Private" and said["links"][0] == "https://notes.example.org" and said["blockers"] == []
    assert said["cloudflare"]["checked"] is True
    every = json.loads(ask("--json"))
    assert [a["name"] for a in every["apps"]] == ["maps", "notes"] and every["blockers"] == []
    assert every["apps"][0]["blockers"] == [{"problem": "the app is not running", "fix": "woltspace app start maps"}]
    for argv, code in ((["missing"], 1), (["--public"], 2), (["maps", "--public"], 1)):
        with pytest.raises(SystemExit) as refused:
            ask(*argv)
        assert refused.value.code == code and capsys.readouterr().err
    monkeypatch.setattr(apps, "SHARING_ENABLED", False)
    path = lodge / "apps" / "notes" / "woltspace.json"
    path.write_text(json.dumps({**_manifest(lodge), "public": True}))
    assert "ask the owner first" in ask("notes") and APPS_AUD not in ask("notes")
    assert ask("notes", "--private").startswith("notes: Private") and _manifest(lodge)["public"] is False


def test_missing_dns_warns_and_omits_dead_cloudflare_link(ask, lodge, monkeypatch):  # noqa: F811
    def fake_dns(host, port, *a, **kw):
        if host == "notes.example.org":
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        return [()]

    monkeypatch.setattr(socket, "getaddrinfo", fake_dns)
    one = ask("notes")
    assert "no web address yet (notes.example.org is not in DNS)" in one
    assert "Fix: the cloudflare skill, setup, step 6" in one
    assert "Opens at: https://notes.example.org" not in one
    assert "Opens at: http://notes.localhost:7777/" in one
    every = ask()
    assert "notes.example.org is not in DNS" in every and "maps.example.org" not in every
    said = json.loads(ask("notes", "--json"))
    assert any("no web address yet" in b["problem"] for b in said["blockers"])
    assert said["links"] == ["http://notes.localhost:7777/ (this computer)"]
    _access(lodge, access={**BLOCK, "apps_aud": ""})
    assert "Opens at: https://lodge.example.org/app/notes/" not in ask("notes")


def test_cloudflare_off_skips_dns_and_never_warns(ask, monkeypatch):
    seen = []

    def fake_dns(host, port, *a, **kw):
        seen.append(host)
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    ask("notes", "--local")
    monkeypatch.setattr(socket, "getaddrinfo", fake_dns)
    one = ask("notes")
    assert "no web address yet" not in one and seen == []
    every = ask()
    assert "notes.example.org" not in every and "notes.example.org" not in seen
    assert "maps.example.org is not in DNS" in every


def test_non_nxdomain_errors_and_slow_dns_never_warn_or_stall(ask, monkeypatch):
    def transient_err(host, port, *a, **kw):
        raise socket.gaierror(socket.EAI_AGAIN, "Temporary failure in name resolution")

    monkeypatch.setattr(socket, "getaddrinfo", transient_err)
    one = ask("notes")
    assert "no web address yet" not in one and "Opens at: https://notes.example.org" in one

    monkeypatch.setattr(app_access, "DNS_TIMEOUT", 0.08)

    def mixed_slow(host, port, *a, **kw):
        if host == "maps.example.org":
            time.sleep(2.0)
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monkeypatch.setattr(socket, "getaddrinfo", mixed_slow)
    t0 = time.monotonic()
    every = ask()
    elapsed = time.monotonic() - t0
    assert elapsed < 0.6
    assert "notes.example.org is not in DNS" in every
    assert "maps.example.org" not in every
