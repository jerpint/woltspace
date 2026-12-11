"""PR 2 tests: site_shell / app page-chat injection, opt-outs, and Chromium 412/1280 UX."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import inbox
import lodge_db
import page_chat
import pytest
import sites
import uvicorn
import wolts as wolts_mod
from starlette.requests import Request
from starlette.testclient import TestClient
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect as ws_connect

from server import app as server_app
from server import page_chat_routes
from server import tunnel as server_tunnel

PAGE_CHAT_TAG_RE = re.compile(r'<script src="/static/wolt-shell/page-chat\.js\?v=[\d-]+"></script>')
SHELL_TAG = '<script src="/static/wolt-shell/shell.js?v='


def _enable_lodge_flags(root: Path, *, page_chat_on: bool = True, inbox_on: bool = True) -> None:
    (root / "woltspace.json").write_text(
        json.dumps({"page_chat": {"enabled": page_chat_on}, "inbox": {"enabled": inbox_on}})
    )


def _page_chat_manifest_of(html: str) -> dict:
    m = re.search(r"window\.__WOLT_PAGE_CHAT__=(\{.*?\});</script>", html, re.DOTALL)
    assert m is not None, "missing inline __WOLT_PAGE_CHAT__ manifest"
    return json.loads(m.group(1))


@pytest.fixture
def chat_lodge(tmp_path, monkeypatch):
    root = tmp_path / "wolts"
    root.mkdir()
    _enable_lodge_flags(root, page_chat_on=True, inbox_on=True)

    monkeypatch.setattr(sites, "WOLTS_DIR", root)
    monkeypatch.setattr(wolts_mod, "WOLTS_DIR", root)
    monkeypatch.setattr(server_app, "WOLTS_DIR", root)
    monkeypatch.setattr(server_app.inbox_routes, "WOLTS_DIR", root)
    monkeypatch.setattr(page_chat_routes, "WOLTS_DIR", root)
    monkeypatch.setattr(server_tunnel, "get_tunnel_mode", lambda: "off")
    monkeypatch.setattr(server_tunnel, "get_tunnel_hostname", lambda: "")
    monkeypatch.setattr(server_tunnel, "get_tunnel_url", lambda: "")
    monkeypatch.setattr(server_tunnel, "get_tunnel_domain", lambda: "")
    monkeypatch.setattr(page_chat.inbox_wake, "notify_admitted", lambda *a, **kw: None)
    monkeypatch.delenv("WOLTSPACE_SITE_SHELL", raising=False)
    monkeypatch.delenv("WOLTSPACE_PAGE_CHAT", raising=False)
    with page_chat_routes._rate_lock:
        page_chat_routes._rate_buckets.clear()

    wolt_dir = root / "alpha" / "wolt"
    sdir = wolt_dir / "site"
    sdir.mkdir(parents=True)
    (sdir / "index.html").write_text(
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'><title>Alpha Home</title>"
        "<style>body{margin:0;background:#10141a;color:#e6edf3;font:16px/1.6 sans-serif}"
        "main{padding:28px 18px 180px;max-width:720px}</style></head>"
        "<body><main>"
        "<p id='prose'>Atomic SQLite admission keeps page chat threads and inbox wakes consistent.</p>"
        "<input id='inp' value='input text should be ignored'>"
        "<textarea id='ta'>textarea text should be ignored</textarea>"
        "<div class='wf'><p id='wf-text'>structured feedback block ignored</p></div>"
        "<div id='ce' contenteditable='true'>editable text ignored</div>"
        "</main></body></html>"
    )
    (sdir / "style.css").write_text("body { color: #eee; }")
    (wolt_dir / "wolt.json").write_text(
        json.dumps(
            {
                "name": "alpha",
                "display_name": "Alpha Long Display Name Architect",
                "type": "beaver",
                "role": "system design",
                "secret_token": "NEVER-LEAK-THIS",
            }
        )
    )
    mem = wolt_dir / "memory"
    mem.mkdir(parents=True)
    (mem / "identity.md").write_text("# Alpha\nSystem architect.")
    (mem / "context.md").write_text("Active design notes.")
    (mem / "learnings.md").write_text("Keep modules narrow.")
    return root


@pytest.fixture
def client(chat_lodge):
    return TestClient(server_app.app, base_url="http://localhost:7777")


class TestPageChatInjection:
    def test_injected_on_site_and_builtin_when_enabled(self, client):
        for path in ("/wolt/alpha/site/", "/wolt/alpha/_/", "/wolt/alpha/_/memory", "/wolt/alpha/_/settings"):
            resp = client.get(path)
            assert resp.status_code == 200
            assert PAGE_CHAT_TAG_RE.search(resp.text), path
            meta = _page_chat_manifest_of(resp.text)
            assert meta["wolt"]["name"] == "alpha"
            assert meta["wolt"]["display_name"] == "Alpha Long Display Name Architect"
            assert "NEVER-LEAK-THIS" not in resp.text
            assert "secret_token" not in resp.text
        assert client.get("/wolt/alpha/site/").text.index("page-chat.js") < client.get("/wolt/alpha/site/").text.rindex("</body>")
        assert "page-chat" not in client.get("/wolt/alpha/site/style.css").text

    def test_static_assets_and_safe_dom_post_only_invariants(self, client):
        js_resp = client.get("/static/wolt-shell/page-chat.js")
        css_resp = client.get("/static/wolt-shell/page-chat.css")
        assert js_resp.status_code == 200 and css_resp.status_code == 200
        js_src = js_resp.text
        for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            assert forbidden not in js_src
        assert re.search(r"\beval\s*\(", js_src) is None
        assert "new Function" not in js_src
        assert "method: 'POST'" in js_src
        assert "method: 'GET'" not in js_src

    def test_decoupled_from_wolt_shell_off(self, client, chat_lodge, monkeypatch):
        sdir = chat_lodge / "alpha" / "wolt" / "site"

        # 1. site.json {"shell": false} disables shell drawer, keeps page-chat on site and builtin.
        (sdir / "site.json").write_text(json.dumps({"shell": False, "title": "Alpha Deck"}))
        site_html = client.get("/wolt/alpha/site/").text
        assert "__WOLT_SHELL__" not in site_html and SHELL_TAG not in site_html
        assert PAGE_CHAT_TAG_RE.search(site_html)
        assert _page_chat_manifest_of(site_html)["site"]["title"] == "Alpha Deck"

        builtin_html = client.get("/wolt/alpha/_/").text
        assert SHELL_TAG not in builtin_html
        assert PAGE_CHAT_TAG_RE.search(builtin_html)
        assert _page_chat_manifest_of(builtin_html)["site"]["title"] == "Alpha Deck"

        # 2. <meta name="wolt-shell" content="off"> keeps page-chat.
        (sdir / "site.json").unlink()
        (sdir / "deck.html").write_text(
            '<html><head><meta name="wolt-shell" content="off"></head><body>deck</body></html>'
        )
        deck_html = client.get("/wolt/alpha/site/deck.html").text
        assert SHELL_TAG not in deck_html and PAGE_CHAT_TAG_RE.search(deck_html)

        # 3. WOLTSPACE_SITE_SHELL=off keeps page-chat.
        monkeypatch.setenv("WOLTSPACE_SITE_SHELL", "off")
        env_html = client.get("/wolt/alpha/site/").text
        assert SHELL_TAG not in env_html and PAGE_CHAT_TAG_RE.search(env_html)

    def test_opt_outs_flags_and_tunnel_guards(self, client, chat_lodge, monkeypatch):
        sdir = chat_lodge / "alpha" / "wolt" / "site"

        # 1. page_chat.enabled = false -> omitted.
        _enable_lodge_flags(chat_lodge, page_chat_on=False, inbox_on=True)
        assert "page-chat.js" not in client.get("/wolt/alpha/site/").text
        assert "page-chat.js" not in client.get("/wolt/alpha/_/").text

        # 2. inbox.enabled = false -> omitted.
        _enable_lodge_flags(chat_lodge, page_chat_on=True, inbox_on=False)
        assert "page-chat.js" not in client.get("/wolt/alpha/site/").text
        _enable_lodge_flags(chat_lodge, page_chat_on=True, inbox_on=True)

        # 3. Quick tunnel -> omitted everywhere (no Access protection).
        monkeypatch.setattr(server_tunnel, "get_tunnel_mode", lambda: "quick")
        monkeypatch.setattr(server_tunnel, "get_tunnel_url", lambda: "https://demo.trycloudflare.com")
        assert "page-chat.js" not in client.get("/wolt/alpha/site/").text
        assert "page-chat.js" not in client.get("/wolt/alpha/_/").text
        quick_client = TestClient(server_app.app, base_url="https://demo.trycloudflare.com")
        assert "page-chat.js" not in quick_client.get("/wolt/alpha/site/").text

        # 4. Named tunnel -> injected on named lodge origin and loopback.
        monkeypatch.setattr(server_tunnel, "get_tunnel_mode", lambda: "named")
        monkeypatch.setattr(server_tunnel, "get_tunnel_hostname", lambda: "lodge.example.test")
        monkeypatch.setattr(server_tunnel, "get_tunnel_domain", lambda: "example.test")
        named_client = TestClient(server_app.app, base_url="https://lodge.example.test")
        assert PAGE_CHAT_TAG_RE.search(named_client.get("/wolt/alpha/site/").text)
        monkeypatch.setattr(server_tunnel, "get_tunnel_mode", lambda: "off")

        # 5. WOLTSPACE_PAGE_CHAT=off -> omitted while shell stays.
        monkeypatch.setenv("WOLTSPACE_PAGE_CHAT", "off")
        html = client.get("/wolt/alpha/site/").text
        assert "page-chat.js" not in html and SHELL_TAG in html
        monkeypatch.delenv("WOLTSPACE_PAGE_CHAT")

        # 6. site.json {"page_chat": false} -> omitted while shell stays.
        (sdir / "site.json").write_text('{"page_chat": false}')
        assert "page-chat.js" not in client.get("/wolt/alpha/site/").text
        assert "page-chat.js" not in client.get("/wolt/alpha/_/").text
        (sdir / "site.json").unlink()

        # 7. <meta name="wolt-page-chat" content="off"> -> omitted on that page only.
        (sdir / "quiet.html").write_text(
            '<html><head><meta content="off" name="wolt-page-chat"></head><body>quiet</body></html>'
        )
        assert "page-chat.js" not in client.get("/wolt/alpha/site/quiet.html").text
        assert PAGE_CHAT_TAG_RE.search(client.get("/wolt/alpha/site/").text)

    def test_inline_page_chat_manifest_escapes_script_breakout(self, client, chat_lodge):
        sdir = chat_lodge / "alpha" / "wolt" / "site"
        (sdir / "site.json").write_text(json.dumps({"title": "</script><script>alert(1)</script>"}))
        html = client.get("/wolt/alpha/site/").text
        match = re.search(r"<script>window\.__WOLT_PAGE_CHAT__=.*?</script>", html, re.DOTALL)
        assert match is not None
        assert match.group(0).endswith("};</script>")
        assert _page_chat_manifest_of(html)["site"]["title"] == "</script><script>alert(1)</script>"

    def test_page_chat_available_on_teams_owner_hostname(self, chat_lodge, monkeypatch):
        def _req(host: str, path: str = "/wolt/alpha/site/") -> Request:
            return Request(
                {
                    "type": "http",
                    "method": "GET",
                    "scheme": "https",
                    "path": path,
                    "headers": [(b"host", host.encode("ascii"))],
                }
            )

        monkeypatch.setenv("WOLTSPACE_TEAMS_OWNER_HOST", "teams.example.test")
        monkeypatch.setattr(server_tunnel, "get_tunnel_mode", lambda: "named")
        monkeypatch.setattr(server_tunnel, "get_tunnel_hostname", lambda: "lodge.example.test")
        monkeypatch.setattr(server_tunnel, "get_tunnel_domain", lambda: "example.test")
        monkeypatch.setattr(server_tunnel, "get_tunnel_url", lambda: "https://lodge.example.test")

        owner_req = _req("teams.example.test")
        assert server_app._page_chat_available(owner_req) is True
        site_resp = asyncio.run(server_app.serve_wolt_site("alpha", owner_req, ""))
        assert PAGE_CHAT_TAG_RE.search(site_resp.body.decode("utf-8"))
        builtin_resp = asyncio.run(
            server_app.wolt_builtin_page("alpha", _req("teams.example.test", "/wolt/alpha/_/"), "about")
        )
        assert PAGE_CHAT_TAG_RE.search(builtin_resp.body.decode("utf-8"))

        # App subdomains and unknown hosts remain excluded; quick/off tunnels reject external owner host.
        assert server_app._page_chat_available(_req("app1.example.test")) is False
        assert server_app._page_chat_available(_req("stranger.example.test")) is False
        monkeypatch.setattr(server_tunnel, "get_tunnel_mode", lambda: "quick")
        assert server_app._page_chat_available(owner_req) is False
        monkeypatch.setattr(server_tunnel, "get_tunnel_mode", lambda: "off")
        assert server_app._page_chat_available(owner_req) is False


# --- Headless Chromium CDP helpers & E2E verification (412px and 1280px) -----


def _find_chromium() -> str | None:
    for name in ("chromium", "chromium-browser", "google-chrome"):
        found = shutil.which(name)
        if found:
            return found
    wolts_root = Path("/workspace/wolts")
    if wolts_root.is_dir():
        for candidate in sorted(wolts_root.glob("*/.local/browser/chromium")):
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    return None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_get_json(url: str):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


class _CDPSession:
    def __init__(self, ws_url: str):
        self._cm = ws_connect(ws_url, proxy=None, max_size=8 * 1024 * 1024)
        self.ws = self._cm.__enter__()
        self._next_id = 0

    def call(self, method: str, params: dict | None = None) -> dict:
        self._next_id += 1
        req_id = self._next_id
        self.ws.send(json.dumps({"id": req_id, "method": method, "params": params or {}}))
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            msg = json.loads(self.ws.recv(timeout=5.0))
            if msg.get("id") == req_id:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method} failed: {msg['error']}")
                return msg.get("result", {})
        raise TimeoutError(f"CDP {method} timed out")

    def eval(self, expression: str):
        res = self.call(
            "Runtime.evaluate",
            {"expression": expression, "awaitPromise": True, "returnByValue": True},
        )
        if "exceptionDetails" in res:
            raise RuntimeError(f"JS exception: {res['exceptionDetails']}")
        return res.get("result", {}).get("value")

    def wait_for(self, js_predicate: str, *, timeout: float = 10.0):
        deadline = time.monotonic() + timeout
        last = None
        while time.monotonic() < deadline:
            last = self.eval(js_predicate)
            if last:
                return last
            time.sleep(0.1)
        raise AssertionError(f"Timed out waiting for {js_predicate!r}; last={last!r}")

    def close(self) -> None:
        with contextlib.suppress(OSError, RuntimeError, WebSocketException):
            self._cm.__exit__(None, None, None)


@contextlib.contextmanager
def _live_server_and_browser(tmp_path: Path):
    chromium_bin = _find_chromium()
    if not chromium_bin:
        pytest.skip("headless Chromium binary not installed on this runner")

    srv_port = _free_port()
    cfg = uvicorn.Config(
        server_app.app, host="127.0.0.1", port=srv_port, log_level="error", lifespan="off"
    )
    srv = uvicorn.Server(cfg)
    srv_thread = threading.Thread(target=srv.run, daemon=True)
    srv_thread.start()

    base_url = f"http://127.0.0.1:{srv_port}"
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(f"{base_url}/static/wolt-shell/page-chat.js", timeout=1) as r:
                if r.status == 200:
                    break
        except (OSError, urllib.error.URLError):
            time.sleep(0.05)
    else:
        srv.should_exit = True
        raise RuntimeError("uvicorn test server did not start")

    cdp_port = _free_port()
    profile_dir = Path(tempfile.mkdtemp(prefix="pc-chr-"))
    clean_env = {
        k: v
        for k, v in os.environ.items()
        if k.lower() not in {"http_proxy", "https_proxy", "all_proxy", "no_proxy"}
    }
    proc = subprocess.Popen(
        [
            chromium_bin,
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            "--disable-dev-shm-usage",
            "--no-first-run",
            "--no-default-browser-check",
            f"--user-data-dir={profile_dir}",
            f"--remote-debugging-port={cdp_port}",
            "--remote-allow-origins=*",
            "--no-proxy-server",
            "--window-size=1280,800",
            "about:blank",
        ],
        env=clean_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    cdp = None
    try:
        targets = None
        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                err_out = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", "replace")
                raise RuntimeError(f"Chromium exited early ({proc.returncode}): {err_out}")
            try:
                targets = _http_get_json(f"http://127.0.0.1:{cdp_port}/json/list")
                page_targets = [t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
                if page_targets:
                    cdp = _CDPSession(page_targets[0]["webSocketDebuggerUrl"])
                    break
            except (OSError, ValueError, urllib.error.URLError, WebSocketException):
                time.sleep(0.1)
        if cdp is None:
            err_out = ""
            if proc.poll() is not None and proc.stderr:
                err_out = proc.stderr.read().decode("utf-8", "replace")
            raise RuntimeError(f"Chromium CDP endpoint did not become ready. {err_out}")
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        yield base_url, cdp
    finally:
        if cdp is not None:
            cdp.close()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        if proc.stderr:
            proc.stderr.close()
        shutil.rmtree(profile_dir, ignore_errors=True)
        srv.should_exit = True
        srv_thread.join(timeout=5)


def _grant_wolt_token(root: Path, session: str, wolt: str) -> str:
    with lodge_db.write(root, durable=True) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO sessions (name, wolt, status, created_at, record, updated_at)"
            " VALUES (?, ?, 'running', 1, '{}', 1)",
            (session, wolt),
        )
    tok = inbox.Store(root, inbox.LIMITS).grant(session, wolt)
    assert tok is not None
    return tok


_OVERLAP_HELPER_JS = """
(() => {
  function rectOf(hostId, sel) {
    const h = document.getElementById(hostId);
    if (!h || h.hidden || !h.shadowRoot) return null;
    const n = h.shadowRoot.querySelector(sel);
    if (!n || n.hidden) return null;
    const cs = getComputedStyle(n);
    if (cs.display === 'none' || cs.visibility === 'hidden') return null;
    const r = n.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return null;
    return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height };
  }
  function overlaps(a, b) {
    if (!a || !b) return false;
    return !(a.right <= b.left || a.left >= b.right || a.bottom <= b.top || a.top >= b.bottom);
  }
  const navPill = rectOf('wolt-shell-host', '.pill');
  const inboxPill = rectOf('wolt-inbox-host', '.pill');
  const chip = rectOf('wolt-page-chat-host', '.pc-chip');
  const pill = rectOf('wolt-page-chat-host', '.pc-pill');
  const card = rectOf('wolt-page-chat-host', '.pc-card');
  return {
    navPill, inboxPill, chip, pill, card,
    anyOverlap:
      overlaps(chip, navPill) || overlaps(chip, inboxPill) ||
      overlaps(pill, navPill) || overlaps(pill, inboxPill) ||
      overlaps(card, navPill) || overlaps(card, inboxPill) ||
      overlaps(chip, pill) || overlaps(chip, card)
  };
})()
"""


def test_chromium_desktop_1280_and_mobile_412_end_to_end(chat_lodge, tmp_path):
    reader_token = _grant_wolt_token(chat_lodge, "alpha-live-1", "alpha")

    with _live_server_and_browser(tmp_path) as (base_url, cdp):
        # --- 1. Desktop 1280x800: zero chrome on 0 threads, selection exclusions, chip, bubble, livereload, reply ---
        cdp.call(
            "Emulation.setDeviceMetricsOverride",
            {"width": 1280, "height": 800, "deviceScaleFactor": 1, "mobile": False},
        )
        cdp.call("Page.navigate", {"url": f"{base_url}/wolt/alpha/site/"})
        cdp.wait_for(
            """(() => {
              const sh = document.getElementById('wolt-shell-host');
              const ih = document.getElementById('wolt-inbox-host');
              const pc = document.getElementById('wolt-page-chat-host');
              return !!(sh && ih && !ih.hidden && pc && pc.style.visibility === '');
            })()"""
        )

        # Install fetch spy to verify POST-only calls and zero idle polling.
        cdp.eval(
            """(() => {
              window.__pcCalls = [];
              const orig = window.fetch;
              window.fetch = function(url, opts) {
                if (String(url).includes('/api/page-chat/')) {
                  window.__pcCalls.push({ url: String(url), method: (opts && opts.method) || 'GET' });
                }
                return orig.apply(this, arguments);
              };
            })()"""
        )

        # Subtle muted '💬 Chat' pill on 0-thread page (Option U1), with zero overlap.
        layout0 = cdp.eval(_OVERLAP_HELPER_JS)
        assert layout0["navPill"] is not None and layout0["inboxPill"] is not None
        assert layout0["chip"] is None and layout0["card"] is None and layout0["pill"] is not None
        assert layout0["anyOverlap"] is False
        assert (
            cdp.eval(
                "document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-pill').getAttribute('data-state')"
            )
            == "muted"
        )

        # Selection inside excluded elements (input, textarea, .wf, contenteditable) must be ignored.
        for form_id in ("inp", "ta"):
            cdp.eval(
                f"""(() => {{
                  const n = document.getElementById({form_id!r});
                  n.focus();
                  n.select();
                  document.dispatchEvent(new Event('selectionchange'));
                }})()"""
            )
            time.sleep(0.14)
            assert cdp.eval(_OVERLAP_HELPER_JS)["chip"] is None, form_id
        cdp.eval("document.activeElement && document.activeElement.blur && document.activeElement.blur()")
        for bad_sel in ("#wf-text", "#ce"):
            cdp.eval(
                f"""(() => {{
                  const n = document.querySelector({bad_sel!r});
                  const r = document.createRange();
                  r.selectNodeContents(n);
                  const s = window.getSelection();
                  s.removeAllRanges();
                  s.addRange(r);
                  document.dispatchEvent(new Event('selectionchange'));
                }})()"""
            )
            time.sleep(0.16)
            assert cdp.eval(_OVERLAP_HELPER_JS)["chip"] is None, bad_sel

        # Select prose -> desktop floating chip appears with zero overlap and zero light-DOM mutation.
        prose_html_before = cdp.eval("document.getElementById('prose').outerHTML")
        cdp.eval(
            """(() => {
              const p = document.getElementById('prose');
              const r = document.createRange();
              r.selectNodeContents(p);
              const s = window.getSelection();
              s.removeAllRanges();
              s.addRange(r);
              document.dispatchEvent(new Event('selectionchange'));
            })()"""
        )
        chip_layout = cdp.wait_for(
            f"(() => {{ const L = {_OVERLAP_HELPER_JS}; return L.chip ? L : null; }})()"
        )
        assert chip_layout["anyOverlap"] is False
        assert cdp.eval("document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-chip').hasAttribute('data-mobile')") is False
        assert cdp.eval("document.getElementById('prose').outerHTML") == prose_html_before

        # Activate chip via pointerdown (verifies selection freeze before click collapses selection).
        cdp.eval(
            """(() => {
              const chip = document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-chip');
              chip.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, cancelable: true }));
              window.getSelection().removeAllRanges();
            })()"""
        )
        card_layout = cdp.wait_for(
            f"(() => {{ const L = {_OVERLAP_HELPER_JS}; return L.card ? L : null; }})()"
        )
        assert card_layout["anyOverlap"] is False
        assert round(card_layout["card"]["width"]) == 380
        assert round(800 - card_layout["card"]["bottom"]) == 60
        # Dark-elevated default surface (#17191f -> rgb(23, 25, 31)).
        assert cdp.eval(
            "getComputedStyle(document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-card')).backgroundColor"
        ) == "rgb(23, 25, 31)"

        # Submit question containing HTML tags -> rendered strictly as textContent, creates thread via POST.
        cdp.eval(
            """(() => {
              const sr = document.getElementById('wolt-page-chat-host').shadowRoot;
              const ta = sr.querySelector('.pc-input');
              ta.value = 'Why atomic? <img src=x onerror="window.__pcXss=1">';
              ta.dispatchEvent(new Event('input', { bubbles: true }));
              sr.querySelector('.pc-send').click();
            })()"""
        )
        cdp.wait_for(
            """(() => {
              const sr = document.getElementById('wolt-page-chat-host').shadowRoot;
              const b = sr.querySelector('.pc-msg-owner .pc-bubble');
              return b ? b.textContent : '';
            })()"""
        )
        assert cdp.eval("window.__pcXss === undefined") is True
        assert cdp.eval(
            "document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-msg-owner .pc-bubble').childElementCount"
        ) == 0
        calls = cdp.eval("window.__pcCalls")
        assert all(c["method"] == "POST" for c in calls)

        # Read created thread id from DB.
        st = page_chat.read_state(chat_lodge, "/wolt/alpha/site/")
        assert st["thread"] is not None and st["waiting"] is True
        tid = st["thread"]["id"]

        # Simulate unsent follow-up draft + livereload page reload while waiting for reply!
        cdp.eval(
            """(() => {
              const sr = document.getElementById('wolt-page-chat-host').shadowRoot;
              const ta = sr.querySelector('.pc-input');
              ta.value = 'draft preserved across livereload';
              ta.dispatchEvent(new Event('input', { bubbles: true }));
            })()"""
        )
        cdp.call("Page.reload")
        cdp.wait_for(
            """(() => {
              const pc = document.getElementById('wolt-page-chat-host');
              if (!pc || pc.style.visibility !== '' || !pc.shadowRoot) return false;
              const card = pc.shadowRoot.querySelector('.pc-card');
              const msg = pc.shadowRoot.querySelector('.pc-msg-owner .pc-bubble');
              return !!(card && !card.hidden && msg);
            })()"""
        )
        assert cdp.eval(
            "document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-input').value"
        ) == "draft preserved across livereload"

        # Wolt posts authenticated reply (with untrusted HTML string) -> pops into open bubble automatically via adaptive poll!
        page_chat.add_reply(
            chat_lodge,
            reader_token,
            tid,
            "Because lodge.db commits thread + inbox row together <script>window.__pcXss=2</script>.",
            secrets.token_hex(16),
        )
        reply_text = cdp.wait_for(
            """(() => {
              const sr = document.getElementById('wolt-page-chat-host').shadowRoot;
              const r = sr.querySelector('.pc-msg-wolt .pc-bubble');
              return r ? r.textContent : '';
            })()""",
            timeout=6.0,
        )
        assert "<script>window.__pcXss=2</script>" in reply_text
        assert cdp.eval("window.__pcXss === undefined") is True
        assert cdp.eval(
            "document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-msg-wolt .pc-bubble p') !== null"
        ) is True
        assert cdp.eval(
            "document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-msg-wolt .pc-bubble script') === null"
        ) is True

        # Once answered (waiting=False), polling stops completely (0 idle polls).
        cdp.eval(
            """(() => {
              window.__idleCalls = 0;
              const orig = window.fetch;
              window.fetch = function(url, opts) {
                if (String(url).includes('/api/page-chat/')) window.__idleCalls++;
                return orig.apply(this, arguments);
              };
            })()"""
        )
        time.sleep(2.4)
        assert cdp.eval("window.__idleCalls") == 0

        # --- 2. Mobile 412x844: bottom:60px reopen pill, bottom:60px selection chip, 60dvh sheet, 16px textarea, 0 overlap ---
        cdp.call(
            "Emulation.setDeviceMetricsOverride",
            {"width": 412, "height": 844, "deviceScaleFactor": 2, "mobile": True},
        )
        # Minimize first to verify minimized reopen pill at 412px with long wolt name + inbox pill.
        cdp.eval("document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('[aria-label=\"Minimize page chat\"]').click()")
        mob_pill_layout = cdp.wait_for(
            f"(() => {{ const L = {_OVERLAP_HELPER_JS}; return L.pill ? L : null; }})()"
        )
        assert mob_pill_layout["anyOverlap"] is False
        assert round(844 - mob_pill_layout["pill"]["bottom"]) == 60

        # Select prose at 412px -> mobile chip docks centered at bottom: 60px, hides passive pill, 0 overlap with Nav/Inbox pills.
        cdp.eval(
            """(() => {
              const p = document.getElementById('prose');
              const r = document.createRange();
              r.selectNodeContents(p);
              const s = window.getSelection();
              s.removeAllRanges();
              s.addRange(r);
              document.dispatchEvent(new Event('selectionchange'));
            })()"""
        )
        mob_chip_layout = cdp.wait_for(
            f"(() => {{ const L = {_OVERLAP_HELPER_JS}; return L.chip ? L : null; }})()"
        )
        assert mob_chip_layout["anyOverlap"] is False
        assert mob_chip_layout["pill"] is None
        assert round(844 - mob_chip_layout["chip"]["bottom"]) == 60
        chip_center_x = (mob_chip_layout["chip"]["left"] + mob_chip_layout["chip"]["right"]) / 2
        assert abs(chip_center_x - 206) <= 2

        # Tap mobile chip -> opens 60dvh sheet with 16px textarea and 0 overlap with bottom:14px pills.
        cdp.eval(
            """(() => {
              const chip = document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-chip');
              chip.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, cancelable: true }));
            })()"""
        )
        mob_sheet_layout = cdp.wait_for(
            f"(() => {{ const L = {_OVERLAP_HELPER_JS}; return L.card ? L : null; }})()"
        )
        assert mob_sheet_layout["anyOverlap"] is False
        assert round(mob_sheet_layout["card"]["left"]) == 8
        assert round(412 - mob_sheet_layout["card"]["right"]) == 8
        assert round(844 - mob_sheet_layout["card"]["bottom"]) == 60
        assert mob_sheet_layout["card"]["height"] <= round(844 * 0.60) + 1
        assert cdp.eval(
            "getComputedStyle(document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-input')).fontSize"
        ) == "16px"

        # --- 3. Built-in /wolt/alpha/_/ with site.json {"shell": false}: page-chat still mounts & canonicalizes /_/ -> /_/about ---
        (chat_lodge / "alpha" / "wolt" / "site" / "site.json").write_text('{"shell": false}')
        cdp.call("Page.navigate", {"url": f"{base_url}/wolt/alpha/_/"})
        cdp.wait_for(
            """(() => {
              const pc = document.getElementById('wolt-page-chat-host');
              return !!(pc && pc.style.visibility === '' && !document.getElementById('wolt-shell-host'));
            })()"""
        )

        # --- 4. 10-minute poll timeout stops polling and exposes manual Refresh ---
        old_thread = page_chat.create_thread(
            chat_lodge, "/wolt/alpha/_/about", "architect", "still there?", secrets.token_hex(16)
        )["thread"]["id"]
        with lodge_db.write(chat_lodge, durable=True) as conn:
            conn.execute(
                "UPDATE page_chat_messages SET created_at = ? WHERE thread_id = ?",
                (time.time() - 605.0, old_thread),
            )
        cdp.eval("sessionStorage.setItem('wolt_page_chat:alpha:/wolt/alpha/_/about', JSON.stringify({open: true, threadId: ''}))")
        cdp.call("Page.reload")
        status_msg = cdp.wait_for(
            """(() => {
              const pc = document.getElementById('wolt-page-chat-host');
              if (!pc || !pc.shadowRoot) return '';
              const st = pc.shadowRoot.querySelector('.pc-status-text');
              return st ? st.textContent : '';
            })()"""
        )
        assert "Still waiting" in status_msg


def test_chromium_markdown_rendering_and_xss_412_and_1280(chat_lodge, tmp_path):
    reader_token = _grant_wolt_token(chat_lodge, "alpha-md-1", "alpha")
    created = page_chat.create_thread(
        chat_lodge,
        "/wolt/alpha/site/",
        'Atomic SQLite admission <img src=x onerror="window.__pcXss=10">',
        'How is this structured? <script>window.__pcXss=11</script>',
        secrets.token_hex(16),
    )
    tid = created["thread"]["id"]
    md_reply = (
        "# Architecture Summary\n"
        "### Core Guarantees\n"
        "Commits **thread state**, *wake hints*, _reader claims_, `lodge_db.write()`, and ~~legacy polling~~ "
        "cleanly while keeping `page_chat_threads` and snake_case_identifiers intact.\n\n"
        "Links: [Docs](https://example.com/docs) and [Home](/wolt/alpha/site/).\n\n"
        "> Atomic transaction boundary with **zero** partial writes.\n\n"
        "- Shadow DOM style isolation\n"
        "- Linear DOM node builder\n\n"
        "1. Validate origin header\n\n"
        "2. Persist message row\n\n"
        "```python\n"
        "def verify_origin(origin: str, expected: str) -> bool:\n"
        '    return origin == expected and "<script>window.__pcXss=12</script>" != origin\n'
        "```\n\n"
        "---\n\n"
        "| Surface | Mode |\n"
        "| --- | :---: |\n"
        "| Bubble | **Dark** |\n\n"
        'XSS probes: <script>window.__pcXss=1</script> <img src=x onerror="window.__pcXss=2"> '
        '<a href="javascript:window.__pcXss=3">raw-anchor</a> '
        "[bad-js](javascript:alert(1)) [bad-ctrl](jav\tascript:alert(1)) "
        "[bad-data](data:text/html,<script>alert(1)</script>) [bad-vb](vbscript:msgbox(1)) "
        "[bad-file](file:///etc/passwd) [bad-net](//evil.example/pwn) [bad-bs](/\\evil.example/pwn)"
    )
    page_chat.add_reply(chat_lodge, reader_token, tid, md_reply, secrets.token_hex(16))

    with _live_server_and_browser(tmp_path) as (base_url, cdp):
        for width, height, mobile in ((1280, 800, False), (412, 844, True)):
            cdp.call(
                "Emulation.setDeviceMetricsOverride",
                {"width": width, "height": height, "deviceScaleFactor": 2 if mobile else 1, "mobile": mobile},
            )
            cdp.call("Page.navigate", {"url": f"{base_url}/wolt/alpha/site/"})
            cdp.wait_for(
                """(() => {
                  const pc = document.getElementById('wolt-page-chat-host');
                  if (!pc || pc.style.visibility !== '' || !pc.shadowRoot) return false;
                  return !pc.shadowRoot.querySelector('.pc-pill').hidden || !pc.shadowRoot.querySelector('.pc-card').hidden;
                })()"""
            )
            cdp.eval(
                """(() => {
                  const sr = document.getElementById('wolt-page-chat-host').shadowRoot;
                  if (sr.querySelector('.pc-card').hidden) sr.querySelector('.pc-pill').click();
                })()"""
            )
            info = cdp.wait_for(
                """(() => {
                  const sr = document.getElementById('wolt-page-chat-host').shadowRoot;
                  const b = sr.querySelector('.pc-msg-wolt .pc-bubble.pc-md');
                  if (!b || sr.querySelector('.pc-card').hidden) return null;
                  const cardRect = sr.querySelector('.pc-card').getBoundingClientRect();
                  const bRect = b.getBoundingClientRect();
                  const pre = b.querySelector('pre');
                  const preRect = pre ? pre.getBoundingClientRect() : null;
                  const links = Array.from(b.querySelectorAll('a')).map(a => ({
                    text: a.textContent,
                    href: a.getAttribute('href'),
                    target: a.getAttribute('target'),
                    rel: a.getAttribute('rel')
                  }));
                  return {
                    h3: b.querySelector('h3') && b.querySelector('h3').textContent,
                    h4: b.querySelector('h4') && b.querySelector('h4').textContent,
                    strongs: Array.from(b.querySelectorAll('strong')).map(n => n.textContent),
                    ems: Array.from(b.querySelectorAll('em')).map(n => n.textContent),
                    delText: b.querySelector('del') && b.querySelector('del').textContent,
                    inlineCodes: Array.from(b.querySelectorAll('p code')).map(n => n.textContent),
                    preLang: pre && pre.getAttribute('data-lang'),
                    preCode: b.querySelector('pre code') && b.querySelector('pre code').textContent,
                    preOverflowX: pre && getComputedStyle(pre).overflowX,
                    bqText: b.querySelector('blockquote') && b.querySelector('blockquote').textContent.trim(),
                    ulItems: Array.from(b.querySelectorAll('ul > li')).map(n => n.textContent),
                    olItems: Array.from(b.querySelectorAll('ol > li')).map(n => n.textContent),
                    hasHr: !!b.querySelector('hr'),
                    tableCells: Array.from(b.querySelectorAll('table th, table td')).map(n => n.textContent),
                    links,
                    unsafeNodes: sr.querySelectorAll('script, img, svg, iframe, object, embed').length,
                    ownerChildren: sr.querySelector('.pc-msg-owner .pc-bubble').childElementCount,
                    quoteChildren: sr.querySelector('.pc-quote').childElementCount,
                    fullText: b.textContent,
                    fitsCard: bRect.right <= cardRect.right + 0.5 && (!preRect || preRect.right <= bRect.right + 0.5)
                  };
                })()"""
            )
            assert cdp.eval("window.__pcXss === undefined") is True
            assert info["unsafeNodes"] == 0
            assert info["ownerChildren"] == 0
            assert info["quoteChildren"] == 0
            assert info["h3"] == "Architecture Summary"
            assert info["h4"] == "Core Guarantees"
            assert "thread state" in info["strongs"] and "zero" in info["strongs"] and "Dark" in info["strongs"]
            assert info["ems"] == ["wake hints", "reader claims"]
            assert "snake_case_identifiers" in info["fullText"]
            assert info["delText"] == "legacy polling"
            assert "lodge_db.write()" in info["inlineCodes"] and "page_chat_threads" in info["inlineCodes"]
            assert info["preLang"] == "python"
            assert "<script>window.__pcXss=12</script>" in info["preCode"]
            assert info["preOverflowX"] == "auto"
            assert info["bqText"] == "Atomic transaction boundary with zero partial writes."
            assert info["ulItems"] == ["Shadow DOM style isolation", "Linear DOM node builder"]
            assert info["olItems"] == ["Validate origin header", "Persist message row"]
            assert info["hasHr"] is True
            assert info["tableCells"] == ["Surface", "Mode", "Bubble", "Dark"]
            assert info["links"] == [
                {"text": "Docs", "href": "https://example.com/docs", "target": "_blank", "rel": "noopener noreferrer"},
                {"text": "Home", "href": "/wolt/alpha/site/", "target": "_blank", "rel": "noopener noreferrer"},
            ]
            for literal in (
                "<script>window.__pcXss=1</script>",
                '<img src=x onerror="window.__pcXss=2">',
                '<a href="javascript:window.__pcXss=3">raw-anchor</a>',
                "[bad-js](javascript:alert(1))",
                "[bad-data](data:text/html,<script>alert(1)</script>)",
                "[bad-vb](vbscript:msgbox(1))",
                "[bad-file](file:///etc/passwd)",
                "[bad-net](//evil.example/pwn)",
            ):
                assert literal in info["fullText"], literal
            assert info["fitsCard"] is True
            layout = cdp.eval(_OVERLAP_HELPER_JS)
            assert layout["anyOverlap"] is False

        # Verify linear O(n) bound on adversarial ~16 KiB inputs (unclosed delimiters + blank-line list run).
        followup = page_chat.add_followup(
            chat_lodge, tid, "/wolt/alpha/site/", "perf check 1", secrets.token_hex(16)
        )
        assert followup["message"]["role"] == "owner"
        adversarial = ("[" * 3500) + ("**" * 1800) + ("`" * 1800) + ("_a" * 1200) + " linear-done"
        page_chat.add_reply(chat_lodge, reader_token, tid, adversarial, secrets.token_hex(16))

        page_chat.add_followup(
            chat_lodge, tid, "/wolt/alpha/site/", "perf check 2", secrets.token_hex(16)
        )
        cdp.call("Page.reload")
        cdp.wait_for(
            """(() => {
              const pc = document.getElementById('wolt-page-chat-host');
              if (!pc || pc.style.visibility !== '' || !pc.shadowRoot) return false;
              const sr = pc.shadowRoot;
              const nodes = sr.querySelectorAll('.pc-msg-wolt .pc-bubble.pc-md');
              const btn = sr.querySelector('.pc-link-btn');
              return nodes.length >= 2 && nodes[1].textContent.includes('linear-done') && btn && !btn.hidden;
            })()""",
            timeout=3.0,
        )

        blank_run_16k = "- a\n" + ("\n" * 16350) + "  b list-blank-done"
        assert len(blank_run_16k.encode("utf-8")) <= 16384
        page_chat.add_reply(chat_lodge, reader_token, tid, blank_run_16k, secrets.token_hex(16))
        sync_and_render_ms = cdp.eval(
            """new Promise((resolve, reject) => {
              const sr = document.getElementById('wolt-page-chat-host').shadowRoot;
              const msgs = sr.querySelector('.pc-msgs');
              const t0 = performance.now();
              const timer = setTimeout(() => reject(new Error('16 KiB list blank-run render timed out')), 2000);
              const obs = new MutationObserver(() => {
                const nodes = sr.querySelectorAll('.pc-msg-wolt .pc-bubble.pc-md');
                if (nodes.length >= 3 && nodes[2].textContent.includes('list-blank-done')) {
                  clearTimeout(timer);
                  obs.disconnect();
                  resolve(performance.now() - t0);
                }
              });
              obs.observe(msgs, { childList: true, subtree: true });
              sr.querySelector('.pc-link-btn').click();
            })"""
        )
        assert sync_and_render_ms < 180.0


def test_chromium_phase2_threads_general_linked_archive_and_races(chat_lodge, tmp_path):
    reader_token = _grant_wolt_token(chat_lodge, "alpha-p2-1", "alpha")
    plans_dir = chat_lodge / "alpha" / "wolt" / "site" / "plans"
    plans_dir.mkdir(parents=True)
    long_passage = "\n".join(
        f"Line {i}: Persistent page chat keeps schema 13 threads reachable and bounded."
        for i in range(1, 6)
    )
    (plans_dir / "overview.html").write_text(
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'><title>Overview</title>"
        "<style>body{margin:0;background:#0f1419;color:#eef2f6;font:16px/1.6 sans-serif}"
        "main{padding:24px 16px 180px;max-width:720px}pre{white-space:pre-wrap}</style></head>"
        f"<body><main><h1>Phase 2 Overview</h1><pre id='long-q'>{long_passage}</pre></main></body></html>"
    )
    page_rel = "/wolt/alpha/site/plans/overview.html"

    with _live_server_and_browser(tmp_path) as (base_url, cdp):
        cdp.call("Emulation.setDeviceMetricsOverride", {"width": 1280, "height": 800, "deviceScaleFactor": 1, "mobile": False})
        cdp.call("Page.navigate", {"url": f"{base_url}{page_rel}"})
        cdp.wait_for("(() => { const pc = document.getElementById('wolt-page-chat-host'); return !!(pc && pc.style.visibility === '' && pc.shadowRoot && !pc.shadowRoot.querySelector('.pc-pill').hidden); })()")
        cdp.eval(
            """(() => {
              window.__pcBodies = [];
              const orig = window.fetch;
              window.fetch = function(url, opts) {
                if (String(url).includes('/api/page-chat/')) window.__pcBodies.push({ url: String(url), body: JSON.parse((opts && opts.body) || '{}') });
                return orig.apply(this, arguments);
              };
            })()"""
        )

        # 1. 0-thread muted pill -> tap opens general draft linked to page, quote: "" on create.
        s0 = cdp.eval(
            """(() => {
              const sr = document.getElementById('wolt-page-chat-host').shadowRoot, pill = sr.querySelector('.pc-pill');
              const pillState = pill.getAttribute('data-state'), pillText = pill.textContent;
              pill.click();
              const link = sr.querySelector('.pc-page-link');
              return {
                pillState, pillText, linkHidden: link.hidden, linkText: link.textContent,
                linkTitle: link.getAttribute('title'), linkKids: link.childElementCount,
                quoteHidden: sr.querySelector('.pc-quote-wrap').hidden,
                threadsHidden: sr.querySelector('[aria-label="Switch page threads"]').hidden,
                newHidden: sr.querySelector('[aria-label="Start new page thread"]').hidden,
                placeholder: sr.querySelector('.pc-input').placeholder
              };
            })()"""
        )
        assert s0["pillState"] == "muted" and "Chat" in s0["pillText"]
        assert not s0["linkHidden"] and s0["linkKids"] == 0 and s0["linkText"] == "📄 Linked to /plans/overview.html"
        assert s0["linkTitle"] == page_rel and s0["quoteHidden"] and s0["threadsHidden"] and s0["newHidden"]
        assert "about this page" in s0["placeholder"]

        cdp.eval("(() => { const sr = document.getElementById('wolt-page-chat-host').shadowRoot, ta = sr.querySelector('.pc-input'); ta.value = 'Summarize this plan page'; ta.dispatchEvent(new Event('input', { bubbles: true })); sr.querySelector('.pc-send').click(); })()")
        t1_id = cdp.wait_for(
            f"(() => {{ const sr = document.getElementById('wolt-page-chat-host').shadowRoot, b = sr.querySelector('.pc-msg-owner .pc-bubble'); return b && b.textContent === 'Summarize this plan page' ? JSON.parse(sessionStorage.getItem('wolt_page_chat:alpha:{page_rel}')).threadId : ''; }})()"
        )
        create_calls = [c for c in cdp.eval("window.__pcBodies") if c["url"].endswith("/api/page-chat/threads")]
        assert len(create_calls) == 1 and create_calls[0]["body"]["quote"] == ""
        assert cdp.eval("(() => { const sr = document.getElementById('wolt-page-chat-host').shadowRoot; return !sr.querySelector('.pc-page-link').hidden && !sr.querySelector('[aria-label=\"Switch page threads\"]').hidden && !sr.querySelector('[aria-label=\"Start new page thread\"]').hidden; })()") is True

        # 2. Quoted draft [x] clear-quote preserves input + [<- Back] returns to saved thread + saved quote expand.
        cdp.eval("(() => { const r = document.createRange(); r.selectNodeContents(document.getElementById('long-q')); const s = window.getSelection(); s.removeAllRanges(); s.addRange(r); document.dispatchEvent(new Event('selectionchange')); })()")
        cdp.wait_for("(() => !document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-chip').hidden)()")
        q_flow = cdp.eval(
            """(() => {
              const sr = document.getElementById('wolt-page-chat-host').shadowRoot, ta = sr.querySelector('.pc-input');
              sr.querySelector('.pc-chip').dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, cancelable: true }));
              window.getSelection().removeAllRanges();
              ta.value = 'Keep this draft text'; ta.dispatchEvent(new Event('input', { bubbles: true }));
              const hadQuote = !sr.querySelector('.pc-quote-wrap').hidden && !sr.querySelector('.pc-quote-clear').hidden;
              const quoteKids = sr.querySelector('.pc-quote').childElementCount;
              sr.querySelector('.pc-quote-clear').click();
              const cleared = sr.querySelector('.pc-quote-wrap').hidden && !sr.querySelector('.pc-page-link').hidden && ta.value === 'Keep this draft text';
              const backBtn = Array.from(sr.querySelectorAll('.pc-icon-btn')).find(b => b.textContent === '← Back');
              const hadBack = !!(backBtn && !backBtn.hidden);
              ta.value = ''; ta.dispatchEvent(new Event('input', { bubbles: true })); backBtn.click();
              return { hadQuote, quoteKids, cleared, hadBack, backToSaved: !!sr.querySelector('.pc-msg-owner .pc-bubble') };
            })()"""
        )
        assert q_flow == {"hadQuote": True, "quoteKids": 0, "cleared": True, "hadBack": True, "backToSaved": True}

        t2_id = page_chat.create_thread(chat_lodge, page_rel, long_passage, "Explain activity eviction", secrets.token_hex(16))["thread"]["id"]
        cdp.eval("document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('[aria-label=\"Switch page threads\"]').click()")
        cdp.wait_for("(() => document.getElementById('wolt-page-chat-host').shadowRoot.querySelectorAll('.pc-thread-item').length === 2)()")
        cdp.eval("document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-thread-main').click()")
        cdp.wait_for("(() => { const sr = document.getElementById('wolt-page-chat-host').shadowRoot; return !sr.querySelector('.pc-quote-wrap').hidden && sr.querySelector('.pc-quote').getAttribute('data-saved') === '1'; })()")
        assert cdp.eval("(() => { const q = document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-quote'); q.click(); const e1 = q.getAttribute('data-expanded') === '1' && q.childElementCount === 0; q.click(); return e1 && !q.hasAttribute('data-expanded'); })()") is True

        # 3. Waiting ring pill -> background single-timer poll (threads: true) -> '1 new' -> '2 new' -> sibling-button list.
        cdp.eval("document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('[aria-label=\"Minimize page chat\"]').click()")
        assert cdp.eval("(() => { const p = document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-pill'); return { state: p.getAttribute('data-state'), text: p.textContent, ring: p.querySelector('.pc-dot').classList.contains('pc-dot-wait') }; })()") == {"state": "waiting", "text": "💬Thinking…", "ring": True}

        page_chat.add_reply(chat_lodge, reader_token, t1_id, "# Plan Summary\nCovers **threads** and `quote: \"\"` — see [Spec](https://example.com).", secrets.token_hex(16))
        cdp.wait_for("(() => { const p = document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-pill'); return p.getAttribute('data-state') === 'unread' && p.textContent.includes('1 new'); })()", timeout=6.0)
        assert any(c["url"].endswith("/api/page-chat/state") and c["body"].get("threads") is True for c in cdp.eval("window.__pcBodies"))

        page_chat.add_reply(chat_lodge, reader_token, t2_id, "Evicts by **MAX(msg.id)** instead of `created_at`.", secrets.token_hex(16))
        cdp.wait_for("(() => document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-pill').textContent.includes('2 new'))()", timeout=6.0)

        list_info = cdp.eval(
            """(() => {
              const sr = document.getElementById('wolt-page-chat-host').shadowRoot;
              sr.querySelector('.pc-pill').click();
              const rows = Array.from(sr.querySelectorAll('.pc-thread-item'));
              return {
                inList: !sr.querySelector('.pc-thread-list').hidden, nestedButtons: sr.querySelectorAll('button button').length,
                rowCount: rows.length, unreadRows: rows.filter(r => r.getAttribute('data-unread') === '1').length,
                subs: rows.map(r => r.querySelector('.pc-thread-sub').textContent),
                siblingBtns: rows.every(r => r.children.length === 2 && r.children[0].tagName === 'BUTTON' && r.children[1].tagName === 'BUTTON')
              };
            })()"""
        )
        assert list_info["inList"] and list_info["nestedButtons"] == 0 and list_info["rowCount"] == 2
        assert list_info["unreadRows"] == 2 and list_info["siblingBtns"]
        for sub in list_info["subs"]:
            assert "**" not in sub and "`" not in sub and "# " not in sub and "](https://" not in sub

        # Read top thread -> 1 unread left -> tapping '1 new' pill opens remaining unread thread directly!
        cdp.eval("document.getElementById('wolt-page-chat-host').shadowRoot.querySelectorAll('.pc-thread-main')[0].click()")
        cdp.wait_for("(() => !document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-msgs').hidden)()")
        cdp.eval("document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('[aria-label=\"Minimize page chat\"]').click()")
        assert "1 new" in cdp.eval("document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-pill').textContent")
        cdp.eval("document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-pill').click()")
        cdp.wait_for(f"(() => JSON.parse(sessionStorage.getItem('wolt_page_chat:alpha:{page_rel}') || '{{}}').threadId === {t1_id!r} && !!document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-msg-wolt .pc-bubble'))()")
        cdp.eval("document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('[aria-label=\"Minimize page chat\"]').click()")
        assert cdp.eval("(() => { const p = document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-pill'); return { state: p.getAttribute('data-state'), text: p.textContent }; })()") == {"state": "active", "text": "💬Chat · 2"}

        # 4. Archive -> Show archived (1) -> Unarchive -> re-archive -> auto-unarchive on new wolt reply!
        arch_check = cdp.eval(
            """(() => {
              const sr = document.getElementById('wolt-page-chat-host').shadowRoot;
              sr.querySelector('.pc-pill').click();
              sr.querySelector('[aria-label="Switch page threads"]').click();
              sr.querySelectorAll('.pc-thread-arch')[1].click();
              const toggle = sr.querySelector('.pc-arch-toggle'), toggleLabel = toggle ? toggle.textContent : '';
              toggle.click();
              const unarchBtn = sr.querySelector('.pc-thread-arch[data-unarch="1"]');
              const hadUnarch = !!(unarchBtn && unarchBtn.textContent === 'Unarchive');
              unarchBtn.click();
              const restoredCount = sr.querySelectorAll('.pc-thread-item').length;
              sr.querySelectorAll('.pc-thread-arch')[1].click();
              return { toggleLabel, hadUnarch, restoredCount, archivedLeft: sr.querySelectorAll('.pc-thread-item').length };
            })()"""
        )
        assert arch_check == {"toggleLabel": "Show archived (1)", "hadUnarch": True, "restoredCount": 2, "archivedLeft": 1}

        page_chat.add_followup(chat_lodge, t1_id, page_rel, "One more question", secrets.token_hex(16))
        page_chat.add_reply(chat_lodge, reader_token, t1_id, "Auto-unarchived reply!", secrets.token_hex(16))
        cdp.call("Page.reload")
        cdp.wait_for("(() => { const pc = document.getElementById('wolt-page-chat-host'); return !!(pc && pc.style.visibility === '' && pc.shadowRoot && pc.shadowRoot.querySelectorAll('.pc-thread-item').length === 2); })()")
        assert cdp.eval("document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-arch-toggle') === null") is True

        # 5. Stale /state response race (fetchSeq): slow fetch for t1 must NOT overwrite newer switch to t2.
        race_ok = cdp.eval(
            f"""new Promise((resolve) => {{
              const sr = document.getElementById('wolt-page-chat-host').shadowRoot, orig = window.fetch;
              let releaseSlow = null;
              window.fetch = function(url, opts) {{
                const body = JSON.parse((opts && opts.body) || '{{}}');
                if (String(url).endsWith('/api/page-chat/state') && body.thread_id === {t1_id!r} && !releaseSlow) {{
                  return new Promise((res) => {{ releaseSlow = () => res(orig.apply(this, [url, opts])); }});
                }}
                return orig.apply(this, arguments);
              }};
              sr.querySelectorAll('.pc-thread-main')[0].click();
              sr.querySelector('[aria-label="Switch page threads"]').click();
              sr.querySelectorAll('.pc-thread-main')[1].click();
              setTimeout(async () => {{
                window.fetch = orig;
                if (releaseSlow) releaseSlow();
                await new Promise(r => setTimeout(r, 120));
                const s = JSON.parse(sessionStorage.getItem('wolt_page_chat:alpha:{page_rel}') || '{{}}');
                resolve(s.threadId === {t2_id!r} && sr.querySelector('.pc-msgs').textContent.includes('Explain activity eviction'));
              }}, 80);
            }})"""
        )
        assert race_ok is True

        # 6. First-visit localStorage seeding (no false unread badge), no seen in sessionStorage, and 404 eviction pruning.
        cdp.eval("localStorage.clear(); sessionStorage.clear();")
        cdp.call("Page.reload")
        cdp.wait_for("(() => { const pc = document.getElementById('wolt-page-chat-host'); return !!(pc && pc.style.visibility === '' && pc.shadowRoot && !pc.shadowRoot.querySelector('.pc-pill').hidden); })()")
        storage_audit = cdp.eval(
            f"""(() => {{
              const p = document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-pill');
              const meta = JSON.parse(localStorage.getItem('wolt_page_chat_meta:alpha:{page_rel}') || '{{}}');
              const tab = JSON.parse(sessionStorage.getItem('wolt_page_chat:alpha:{page_rel}') || '{{}}');
              return {{ pillState: p.getAttribute('data-state'), pillText: p.textContent, seenKeys: Object.keys(meta.seen || {{}}).length, tabHasSeen: 'seen' in tab || 'seenMsgId' in tab }};
            }})()"""
        )
        assert storage_audit == {"pillState": "active", "pillText": "💬Chat · 2", "seenKeys": 2, "tabHasSeen": False}

        cdp.eval("document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-pill').click()")
        cdp.wait_for("(() => !document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-card').hidden)()")
        with lodge_db.write(chat_lodge, durable=True) as conn:
            conn.execute("DELETE FROM page_chat_messages WHERE thread_id = ?", (t1_id,))
            conn.execute("DELETE FROM page_chat_threads WHERE id = ?", (t1_id,))
        cdp.eval("document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('[aria-label=\"Switch page threads\"]').click()")
        cdp.wait_for(f"(() => {{ const m = JSON.parse(localStorage.getItem('wolt_page_chat_meta:alpha:{page_rel}') || '{{}}'); return !(m.seen && {t1_id!r} in m.seen) && Object.keys(m.seen || {{}}).length === 1; }})()")

        # 7. Mobile 412px: suppress .pc-input auto-focus on reading existing thread, focus on + New, and 409 thread_full message.
        cdp.call("Emulation.setDeviceMetricsOverride", {"width": 412, "height": 844, "deviceScaleFactor": 2, "mobile": True})
        mob_check = cdp.eval(
            """(() => {
              const sr = document.getElementById('wolt-page-chat-host').shadowRoot;
              sr.querySelector('.pc-thread-main').click();
              const focusedOnRead = sr.activeElement === sr.querySelector('.pc-input');
              sr.querySelector('[aria-label="Start new page thread"]').click();
              const focusedOnNew = sr.activeElement === sr.querySelector('.pc-input');
              Array.from(sr.querySelectorAll('.pc-icon-btn')).find(b => b.textContent === '← Back').click();
              return { focusedOnRead, focusedOnNew };
            })()"""
        )
        assert mob_check == {"focusedOnRead": False, "focusedOnNew": True}
        assert cdp.eval(_OVERLAP_HELPER_JS)["anyOverlap"] is False

        cur_count = len(page_chat.read_state(chat_lodge, page_rel, thread_id=t2_id)["messages"])
        for idx in range(cur_count, 50):
            page_chat.add_reply(chat_lodge, reader_token, t2_id, f"turn {idx}", secrets.token_hex(16))
        cdp.eval("(() => { const sr = document.getElementById('wolt-page-chat-host').shadowRoot, ta = sr.querySelector('.pc-input'); ta.value = 'Message 51'; ta.dispatchEvent(new Event('input', { bubbles: true })); sr.querySelector('.pc-send').click(); })()")
        full_err = cdp.wait_for("(() => { const st = document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-status-text'); return st ? st.textContent : ''; })()")
        assert full_err == "Thread reached 50 messages — tap + New to start a new thread."
