"""Browser trust boundary checks for /history, /current, and /tui."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "container" / "lib"))

import apps as apps_mod
import server.app as server_app
import server.sparks as server_sparks
import server.state as server_state
from sessions import SessionRegistry


@pytest.fixture
def isolated_lodge(tmp_path, monkeypatch):
    wolts = tmp_path / "wolts"
    wolt_dir = wolts / "pal" / "wolt"
    (wolt_dir / "site").mkdir(parents=True)
    (wolt_dir / "wolt.json").write_text(json.dumps({"name": "pal", "creature": "beaver"}))
    sparks = wolt_dir / "sparks"
    sparks.mkdir(parents=True)
    state_dir = wolts / ".space" / "platform"
    state_dir.mkdir(parents=True)

    monkeypatch.setattr(server_app, "WOLTS_DIR", wolts)
    monkeypatch.setattr(server_state, "WOLTS_DIR", wolts)
    monkeypatch.setattr(server_state, "STATE_DIR", state_dir)
    monkeypatch.setattr(server_state, "VIEWS_HISTORY_FILE", state_dir / "views.jsonl")
    monkeypatch.setattr(server_sparks, "SPARKS_DIR", sparks)
    monkeypatch.setattr(apps_mod, "WOLTS_DIR", wolts)
    monkeypatch.setattr(apps_mod, "APPS_DIR", wolts / "apps")
    monkeypatch.setattr(apps_mod, "LEGACY_PROJECTS_DIR", wolts / "projects")
    monkeypatch.setattr(server_app, "_tailnet_apps_kept", None)

    reg = SessionRegistry(wolts)
    reg.create("pal-oak-111111", wolt="pal", prompt="hello")
    client = TestClient(server_app.app, base_url="http://localhost:7777")
    return client, reg, wolts, sparks


def test_history_spark_serves_sandbox_csp_and_nosniff_without_blocking_images_or_fonts(isolated_lodge):
    client, _reg, _wolts, sparks = isolated_lodge
    (sparks / "spark-1.json").write_text(json.dumps({
        "id": "spark-1",
        "title": "Demo",
        "timestamp": "2026-12-22T00:00:00Z",
        "html": "<!doctype html><img src='https://img.example/a.png'><script>1</script>",
    }))

    ok = client.get("/history/spark-1")
    assert ok.status_code == 200
    csp = ok.headers.get("content-security-policy", "")
    assert "sandbox allow-scripts" in csp
    assert "default-src 'none'" not in csp
    assert ok.headers.get("x-content-type-options") == "nosniff"

    missing = client.get("/history/no-such-spark")
    assert missing.status_code == 404
    assert "sandbox allow-scripts" in missing.headers.get("content-security-policy", "")
    assert missing.headers.get("x-content-type-options") == "nosniff"


def test_null_origin_from_sandboxed_frame_is_refused_on_writes_and_tui_ws(isolated_lodge):
    client, _reg, _wolts, _sparks = isolated_lodge
    resp = client.post(
        "/current?session=pal-oak-111111",
        headers={"Origin": "null"},
        json={"url": "/wolt/pal/site/index.html"},
    )
    assert resp.status_code == 403

    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(
            "/tui?session=main",
            headers={"host": "localhost:7777", "Origin": "null"},
        ):
            pass
    assert exc.value.code == 1008


@pytest.mark.parametrize("bad_url", [
    "",
    123,
    "javascript:alert(1)",
    "JAVASCRIPT:alert(1)",
    "data:text/html,<script>alert(1)</script>",
    "vbscript:msgbox(1)",
    "file:///etc/passwd",
    "//evil.example/path",
    "/\\evil.example/path",
    "/%5cevil.example/path",
    "/%5Cevil.example/path",
    "https://evil.example\\path",
    "https://user@evil.example/",
    "https://localhost:secret@evil.example/",
    "https://evil.example/a\nb",
    "https://evil.example/a\rb",
    "https://evil.example/a\x00b",
    "\thttps://evil.example/",
    " https://evil.example/",
    "https://evil .example/",
    "https://evil.example/ ",
    "wolt/site/relative.html",
])
def test_current_refuses_dangerous_schemes_and_tricky_forms(isolated_lodge, bad_url):
    client, _reg, _wolts, _sparks = isolated_lodge
    client.post("/current?session=pal-oak-111111", json={"url": "/wolt/pal/site/keep.html"})

    resp = client.post("/current?session=pal-oak-111111", json={"url": bad_url})
    assert resp.status_code == 400
    assert server_state.get_current_url("pal-oak-111111") == "/wolt/pal/site/keep.html"
    with pytest.raises(ValueError):
        server_state.set_current_url(bad_url, "pal-oak-111111")


def test_outside_http_links_are_marked_external_and_never_redirect(isolated_lodge):
    client, _reg, _wolts, _sparks = isolated_lodge
    outside = "https://example.com/report?x=1&y=<img onerror=alert(1)>"

    resp = client.post("/current?session=pal-oak-111111", json={"url": outside})
    assert resp.status_code == 200
    meta = client.get("/current/meta?session=pal-oak-111111").json()
    assert meta["url"] == outside
    assert meta["external"] is True

    redir = client.get("/current?session=pal-oak-111111", follow_redirects=False)
    assert redir.status_code == 204
    assert "location" not in redir.headers

    unowned_port = "http://localhost:9222/json"
    assert client.post("/current?session=pal-oak-111111", json={"url": unowned_port}).status_code == 200
    assert client.get("/current/meta?session=pal-oak-111111").json()["external"] is True
    assert client.get("/current?session=pal-oak-111111", follow_redirects=False).status_code == 204


def test_lodge_paths_and_own_apps_stay_internal(isolated_lodge, monkeypatch):
    client, _reg, wolts, _sparks = isolated_lodge
    app_dir = wolts / "apps" / "notes"
    app_dir.mkdir(parents=True)
    (app_dir / "woltspace.json").write_text(json.dumps({
        "name": "notes", "keeper": "pal", "port": 4123, "tailnet": True,
    }))
    apps_mod._write_state("notes", {
        "name": "notes",
        "pid": 12345,
        "port": 4123,
        "keeper": "pal",
        "tunnel_url": "https://notes-live.trycloudflare.com",
    })
    monkeypatch.setattr(apps_mod, "_is_own_app", lambda name, state: name == "notes")
    monkeypatch.setenv("WOLTSPACE_ALLOWED_HOSTS", "box.tail.ts.net")

    for url in (
        "/wolt/pal/site/index.html",
        "/wolt/pal/site/my page.html",
        "/history/spark-1",
        "/app/notes/",
        "http://notes.localhost:7777/",
        "http://localhost:4123/board",
        "https://notes-live.trycloudflare.com/",
        "https://box.tail.ts.net:4123/",
    ):
        resp = client.post("/current?session=pal-oak-111111", json={"url": url})
        assert resp.status_code == 200, url
        meta = client.get("/current/meta?session=pal-oak-111111").json()
        assert meta["url"] == url
        assert meta["external"] is False, url
        redir = client.get("/current?session=pal-oak-111111", follow_redirects=False)
        assert redir.status_code == 302, url
        assert redir.headers["location"] == url.replace(" ", "%20")

    # An unmapped port on the opted-in Tailscale host is not treated as internal.
    assert client.post("/current?session=pal-oak-111111", json={"url": "https://box.tail.ts.net:5555/"}).status_code == 200
    assert client.get("/current/meta?session=pal-oak-111111").json()["external"] is True
    assert client.get("/current?session=pal-oak-111111", follow_redirects=False).status_code == 204


def test_links_stored_before_this_change_are_checked_when_read(isolated_lodge):
    client, reg, _wolts, _sparks = isolated_lodge
    for legacy_bad in (
        "javascript:alert(1)",
        "//evil.example/a",
        "/\\evil.example/a",
        "https://user@evil.example/",
    ):
        reg.update("pal-oak-111111", viewport_url=legacy_bad)
        assert server_state.get_current_url("pal-oak-111111") is None
        assert client.get("/current?session=pal-oak-111111", follow_redirects=False).status_code == 204
        meta = client.get("/current/meta?session=pal-oak-111111").json()
        assert meta["url"] is None
        assert meta["external"] is False

    reg.update("pal-oak-111111", viewport_url="https://outside.example/legacy")
    assert server_state.get_current_url("pal-oak-111111") is None
    assert client.get("/current?session=pal-oak-111111", follow_redirects=False).status_code == 204
    meta = client.get("/current/meta?session=pal-oak-111111").json()
    assert meta["url"] == "https://outside.example/legacy"
    assert meta["external"] is True


def test_tui_page_renders_outside_link_card_safely_and_keeps_sites_unsandboxed(isolated_lodge):
    client, _reg, _wolts, _sparks = isolated_lodge
    html = client.get("/tui?session=pal-oak-111111").text
    assert 'id="external-card"' in html
    assert 'id="external-url"' in html
    assert 'id="external-open"' in html
    assert "Open in new tab" in html
    assert 'target="_blank"' in html
    assert "noopener" in html and "noreferrer" in html
    assert "externalUrl.textContent" in html
    assert "externalUrl.innerHTML" not in html
    assert "setAttribute('sandbox', 'allow-scripts')" in html
    assert "removeAttribute('sandbox')" in html


def test_tui_websocket_allows_main_and_registered_sessions_and_refuses_unregistered(isolated_lodge, monkeypatch):
    client, reg, _wolts, _sparks = isolated_lodge
    attached = []

    class FakeAttachment:
        async def read(self):
            return b""

        def resize(self, cols, rows):
            pass

        async def write(self, data):
            pass

        async def close(self):
            pass

    async def fake_attach(name, cwd):
        attached.append(name)
        return FakeAttachment()

    monkeypatch.setattr(server_app, "attach_tmux", fake_attach)

    ws_headers = {"host": "localhost:7777"}

    # Unregistered tmux names and malformed names are refused before attach_tmux.
    for unknown in ("secret-admin-pane", "pal-unregistered-000000", "bad;name"):
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect(f"/tui?session={unknown}", headers=ws_headers):
                pass
        assert exc.value.code == 1008
    assert attached == []

    # Bare /tui (session=main) works.
    with client.websocket_connect("/tui", headers=ws_headers):
        pass
    assert attached == ["main"]

    # Registered running, resting, and custom-runtime-tmux sessions all work.
    reg.create("pal-resting-222222", wolt="pal", prompt="rest")
    reg.update("pal-resting-222222", status="resting")
    reg.create("pal-custom-333333", wolt="pal", prompt="custom")
    reg.update("pal-custom-333333", runtime={"kind": "tmux", "tmux_session_name": "pal-custom-tmux-999"})

    for name in ("pal-oak-111111", "pal-resting-222222", "pal-custom-333333"):
        with client.websocket_connect(f"/tui?session={name}", headers=ws_headers):
            pass
    assert attached == ["main", "pal-oak-111111", "pal-resting-222222", "pal-custom-tmux-999"]


def test_viewport_classification_checks_zero_app_processes_for_outside_urls_and_one_for_match(
    isolated_lodge, monkeypatch,
):
    client, _reg, _wolts, _sparks = isolated_lodge
    for idx in range(10):
        name = f"app-{idx}"
        apps_mod._write_state(name, {
            "name": name,
            "pid": 20000 + idx,
            "port": 4200 + idx,
            "keeper": "pal",
            "tunnel_url": f"https://{name}-quick.trycloudflare.com",
        })
    checked = []

    def fake_is_own(name, state):
        checked.append(name)
        return True

    monkeypatch.setattr(apps_mod, "_is_own_app", fake_is_own)

    # Outside links need zero process checks across all 10 stored apps, both on write and poll.
    assert client.post(
        "/current?session=pal-oak-111111",
        json={"url": "https://docs.example.com/page"},
    ).status_code == 200
    checked.clear()
    meta = client.get("/current/meta?session=pal-oak-111111").json()
    assert meta["external"] is True
    assert checked == []

    # Matching app port or tunnel checks only that single app, not all 10.
    assert client.post(
        "/current?session=pal-oak-111111",
        json={"url": "http://localhost:4207/view"},
    ).status_code == 200
    checked.clear()
    assert client.get("/current/meta?session=pal-oak-111111").json()["external"] is False
    assert checked == ["app-7"]

    assert client.post(
        "/current?session=pal-oak-111111",
        json={"url": "https://app-3-quick.trycloudflare.com/"},
    ).status_code == 200
    checked.clear()
    assert client.get("/current/meta?session=pal-oak-111111").json()["external"] is False
    assert checked == ["app-3"]

