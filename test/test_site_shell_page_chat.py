"""PR 2 tests: site_shell / app page-chat injection, opt-outs, and Chromium 412/1280 UX."""

from __future__ import annotations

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
        for forbidden in (
            "innerHTML",
            "outerHTML",
            "insertAdjacentHTML",
            "document.write",
            "DOMParser",
            "createContextualFragment",
        ):
            assert forbidden not in js_src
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

        # Zero visible page-chat chrome when 0 threads exist.
        layout0 = cdp.eval(_OVERLAP_HELPER_JS)
        assert layout0["navPill"] is not None and layout0["inboxPill"] is not None
        assert layout0["chip"] is None and layout0["pill"] is None and layout0["card"] is None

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
            """(() => {
              const b = document.getElementById('wolt-page-chat-host').shadowRoot.querySelector('.pc-msg-wolt .pc-bubble');
              return b.classList.contains('pc-md') && b.childElementCount === 1 && b.firstElementChild.tagName === 'P' && !b.querySelector('script');
            })()"""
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


def test_chromium_markdown_dom_rendering_and_xss_negatives(chat_lodge, tmp_path):
    reader_token = _grant_wolt_token(chat_lodge, "alpha-live-md", "alpha")
    tid = page_chat.create_thread(
        chat_lodge,
        "/wolt/alpha/site/",
        "Atomic SQLite admission",
        "Check *raw* owner_prompt_snake_case\nand <img src=x onerror=window.__mdXss=9>",
        secrets.token_hex(16),
    )["thread"]["id"]

    rich_md = (
        "### Admission & Storage\n"
        "Paragraph line one\n"
        "line two with **bold**, __strong2__, *italic*, _em2_, ~~old~~, and `inline *code*`.\n\n"
        "Preserves `page_chat_routes.py` and bare page_chat_routes.py / test_site_shell_page_chat.py identifiers plus #743.\n\n"
        "> Quoted **invariant** in `lodge.db`.\n\n"
        "- Bullet **one**\n"
        "  - Nested *child*\n"
        "* Bullet two\n\n"
        "1. First ordered step\n\n"
        "2. Second ordered step after blank line\n\n"
        "---\n\n"
        "```python\n"
        "def commit_atomic(conn, payload_with_very_long_identifier_to_verify_pre_horizontal_scroll_stays_inside_bubble_bounds_1234567890):\n"
        "    return '<script>not_parsed()</script>'\n"
        "```\n\n"
        "Links: [Guide](https://example.com/docs_(v2)) and [HTTP](http://127.0.0.1:7777/ok) and [Local](/wolt/alpha/site/).\n\n"
        'XSS: <script>window.__mdXss=1</script> <img src=x onerror="window.__mdXss=2"> <svg onload="window.__mdXss=3">\n'
        "Bad links: [j1](javascript:alert(1)) [j2](JAVASCRIPT:alert(2)) [d1](data:text/html,<script>alert(1)</script>) "
        "[v1](vbscript:msgbox(1)) [p1](//evil.example/a) [p2](/\\evil.example/b)"
    )
    page_chat.add_reply(chat_lodge, reader_token, tid, rich_md, secrets.token_hex(16))

    # Second reply exercises adversarial unmatched delimiters (ReDoS / O(N) guard).
    adversarial = ("*a " * 600) + ("[b](" * 250) + ("`" * 300) + " tail_ok"
    page_chat.add_reply(chat_lodge, reader_token, tid, adversarial, secrets.token_hex(16))

    with _live_server_and_browser(tmp_path) as (base_url, cdp):
        for width, height, mobile in ((1280, 800, False), (412, 844, True)):
            cdp.call(
                "Emulation.setDeviceMetricsOverride",
                {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": mobile},
            )
            cdp.call("Page.navigate", {"url": f"{base_url}/wolt/alpha/site/"})
            cdp.eval(
                "sessionStorage.setItem('wolt_page_chat:alpha:/wolt/alpha/site/', JSON.stringify({open: true, threadId: ''}))"
            )
            t0 = time.monotonic()
            cdp.call("Page.reload")
            summary = cdp.wait_for(
                """(() => {
                  const pc = document.getElementById('wolt-page-chat-host');
                  if (!pc || pc.style.visibility !== '' || !pc.shadowRoot) return null;
                  const sr = pc.shadowRoot;
                  const woltBubbles = sr.querySelectorAll('.pc-msg-wolt .pc-bubble.pc-md');
                  if (woltBubbles.length < 2) return null;
                  const b = woltBubbles[0];
                  const own = sr.querySelector('.pc-msg-owner .pc-bubble');
                  const card = sr.querySelector('.pc-card');
                  const pre = b.querySelector('pre');
                  if (!own || !card || !pre) return null;

                  const allowedTags = new Set(['P','BR','H1','H2','H3','H4','H5','H6','STRONG','EM','DEL','CODE','PRE','UL','OL','LI','BLOCKQUOTE','HR','A']);
                  const allowedAttrs = new Set(['class','href','target','rel']);
                  const badNodes = [];
                  for (const el of b.querySelectorAll('*')) {
                    if (!allowedTags.has(el.tagName)) badNodes.push('tag:' + el.tagName);
                    for (const attr of el.getAttributeNames()) {
                      if (!allowedAttrs.has(attr) || attr.toLowerCase().startsWith('on')) {
                        badNodes.push(el.tagName + '@' + attr);
                      }
                    }
                  }
                  const links = Array.from(b.querySelectorAll('a')).map(a => ({
                    text: a.textContent,
                    href: a.getAttribute('href'),
                    rel: a.getAttribute('rel'),
                    target: a.getAttribute('target'),
                  }));
                  const cardRect = card.getBoundingClientRect();
                  const bubbleRect = b.getBoundingClientRect();
                  const h3 = b.querySelector('h3');
                  return {
                    ownerPlainChildren: own.childElementCount,
                    ownerText: own.textContent,
                    badNodes,
                    h3Text: h3 ? h3.textContent : '',
                    h3FontPx: h3 ? parseFloat(getComputedStyle(h3).fontSize) : 0,
                    hasBr: !!b.querySelector('p br'),
                    strongs: Array.from(b.querySelectorAll('strong')).map(n => n.textContent),
                    ems: Array.from(b.querySelectorAll('em')).map(n => n.textContent),
                    dels: Array.from(b.querySelectorAll('del')).map(n => n.textContent),
                    codes: Array.from(b.querySelectorAll(':not(pre) > code')).map(n => n.textContent),
                    preCode: pre.querySelector('code') ? pre.querySelector('code').textContent : '',
                    preOverflowX: getComputedStyle(pre).overflowX,
                    quoteText: b.querySelector('blockquote') ? b.querySelector('blockquote').textContent.trim() : '',
                    ulItems: b.querySelectorAll('ul > li').length,
                    nestedUl: !!b.querySelector('ul li ul li'),
                    olCount: b.querySelectorAll('ol').length,
                    olItems: b.querySelectorAll('ol > li').length,
                    hasHr: !!b.querySelector('hr'),
                    links,
                    fullText: b.textContent,
                    advTail: woltBubbles[1].textContent.endsWith('tail_ok'),
                    fitsCard: bubbleRect.right <= cardRect.right + 0.5 && bubbleRect.left >= cardRect.left - 0.5,
                  };
                })()"""
            )
            elapsed = time.monotonic() - t0
            assert elapsed < 4.0
            assert cdp.eval("window.__mdXss === undefined") is True
            assert summary["ownerPlainChildren"] == 0
            assert "*raw* owner_prompt_snake_case" in summary["ownerText"]
            assert summary["badNodes"] == []
            assert summary["h3Text"] == "Admission & Storage"
            assert 12.0 <= summary["h3FontPx"] <= 16.0
            assert summary["hasBr"] is True
            assert {"bold", "strong2", "invariant", "one"}.issubset(set(summary["strongs"]))
            assert set(summary["ems"]) == {"italic", "em2", "child"}
            assert summary["dels"] == ["old"]
            assert "inline *code*" in summary["codes"]
            assert "page_chat_routes.py" in summary["codes"]
            assert "bare page_chat_routes.py / test_site_shell_page_chat.py identifiers plus #743." in summary["fullText"]
            assert "<script>not_parsed()</script>" in summary["preCode"]
            assert summary["preOverflowX"] == "auto"
            assert "Quoted invariant in lodge.db." in summary["quoteText"]
            assert summary["ulItems"] == 3 and summary["nestedUl"] is True
            assert summary["olCount"] == 1 and summary["olItems"] == 2
            assert summary["hasHr"] is True
            assert summary["links"] == [
                {
                    "text": "Guide",
                    "href": "https://example.com/docs_(v2)",
                    "rel": "noopener noreferrer",
                    "target": "_blank",
                },
                {
                    "text": "HTTP",
                    "href": "http://127.0.0.1:7777/ok",
                    "rel": "noopener noreferrer",
                    "target": "_blank",
                },
                {
                    "text": "Local",
                    "href": "/wolt/alpha/site/",
                    "rel": "noopener noreferrer",
                    "target": None,
                },
            ]
            for literal_xss in (
                "<script>window.__mdXss=1</script>",
                '<img src=x onerror="window.__mdXss=2">',
                '<svg onload="window.__mdXss=3">',
                "[j1](javascript:alert(1))",
                "[j2](JAVASCRIPT:alert(2))",
                "[d1](data:text/html,<script>alert(1)</script>)",
                "[v1](vbscript:msgbox(1))",
                "[p1](//evil.example/a)",
                "[p2](/\\evil.example/b)",
            ):
                assert literal_xss in summary["fullText"], literal_xss
            assert summary["advTail"] is True
            assert summary["fitsCard"] is True
