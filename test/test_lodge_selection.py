"""'Ask in thread' on site pages: device/frame policy headers, the flag gate, and lodge-selection.js."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import sites
import wolts as wolts_mod
from starlette.testclient import TestClient

import server.app as server_app
from server import lodge_page

ROOT = Path(__file__).resolve().parent.parent

SCRIPT = '<script src="/static/wolt-shell/lodge-selection.js?v='
SELF, NONE = "microphone=(self), camera=(self)", "microphone=(), camera=()"


@pytest.mark.parametrize("path, policy, ancestors", [
    ("/", SELF, "'none'"),
    ("/lodge-embed", SELF, "'self'"),
    ("/lodge-embed/", SELF, "'self'"),
    ("/wolt/alpha/site", SELF, "'self'"),
    ("/wolt/alpha/site/notes/a.html", SELF, "'self'"),
    ("/wolt/alpha/sitex", NONE, "'self'"),
    ("/wolt/alpha/_/memory", NONE, "'self'"),
    ("/lodge-embedded", NONE, "'self'"),
    ("/tui", NONE, "'self'"),
    ("/w/alpha", NONE, "'self'"),
    ("/w/alpha/x", NONE, "'self'"),
    ("/connectors", NONE, "'self'"),
    ("/settings", NONE, "'self'"),
    ("/api/state", NONE, "'self'"),
])
def test_device_policy_by_path(path, policy, ancestors):
    headers = server_app.device_policy(path, None)
    assert headers["Permissions-Policy"] == policy
    assert headers["Content-Security-Policy"] == f"frame-ancestors {ancestors}"


def test_device_policy_appends_to_an_existing_csp_and_replaces_its_frame_ancestors():
    csp = "sandbox; default-src 'none'; frame-ancestors *"
    assert server_app.device_policy("/", csp)["Content-Security-Policy"] == (
        "sandbox; default-src 'none'; frame-ancestors 'none'")


@pytest.mark.parametrize("csp, sent", [
    ("sandbox allow-scripts", "sandbox allow-scripts; frame-ancestors 'self'"),
    ("default-src 'none', img-src data:", "default-src 'none', img-src data:; frame-ancestors 'self'"),
    ("default-src 'none'; Frame-Ancestors 'self' https://a.example", None),
    ("frame-ancestors 'none', default-src 'self'", None),
])
def test_another_page_keeps_its_own_framing_rule_or_gets_the_lodges(csp, sent):
    assert server_app.device_policy("/app/alpha/", csp)["Content-Security-Policy"] == (sent or csp)


@pytest.fixture
def lodge(tmp_path, monkeypatch):
    for mod in (sites, wolts_mod, server_app):
        monkeypatch.setattr(mod, "WOLTS_DIR", tmp_path)
    for key in ("WOLTSPACE_SITE_SHELL", "WOLTSPACE_PAGE_LODGE_CHAT", "WOLTSPACE_TEAMS_OWNER_HOST"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(lodge_page, "running", lambda socket=None: True)
    site = tmp_path / "alpha" / "wolt" / "site"
    site.mkdir(parents=True)
    (site.parent / "wolt.json").write_text(json.dumps({"name": "alpha", "type": "beaver"}))
    (site / "index.html").write_text("<html><body><p>hello</p></body></html>")
    (site / "quiet.html").write_text('<meta content="off" name="wolt-page-chat"><body>q</body>')
    (tmp_path / "woltspace.json").write_text(json.dumps({"page_lodge_chat": {"enabled": True}}))
    return tmp_path, TestClient(server_app.app, base_url="http://localhost:7777")


def test_site_pages_carry_the_policy_and_the_script_when_on(lodge):
    _, client = lodge
    r = client.get("/wolt/alpha/site/")
    assert r.status_code == 200
    assert r.headers["permissions-policy"] == SELF
    assert r.headers["content-security-policy"] == "frame-ancestors 'self'"
    assert r.text.count(SCRIPT) == 1 and 'data-wolt="alpha"' in r.text
    assert r.text.index(SCRIPT) < r.text.index("</body>")
    assert client.get("/classic").headers["permissions-policy"] == NONE


@pytest.mark.parametrize("page", ["/tui", "/terminal", "/w/alpha", "/connectors", "/settings"])
def test_only_the_lodge_may_frame_its_other_pages(lodge, page):
    _, client = lodge
    r = client.get(page, follow_redirects=False)
    assert r.headers.get_list("content-security-policy") == ["frame-ancestors 'self'"]
    assert r.headers["permissions-policy"] == NONE


@pytest.mark.parametrize("change", ["config_off", "config_odd", "kill_switch", "site_json", "meta", "not_running",
                                    "shell_off_keeps_it"])
def test_the_gate_and_its_opt_outs(lodge, monkeypatch, change):
    root, client = lodge
    page = "/wolt/alpha/site/"
    if change == "config_off":
        (root / "woltspace.json").write_text(json.dumps({"page_lodge_chat": {"enabled": False}}))
    elif change == "config_odd":
        (root / "woltspace.json").write_text(json.dumps({"page_lodge_chat": {"enabled": "true"}}))
    elif change == "kill_switch":
        monkeypatch.setenv("WOLTSPACE_PAGE_LODGE_CHAT", "off")
    elif change == "site_json":
        (root / "alpha" / "wolt" / "site" / "site.json").write_text(json.dumps({"page_chat": False}))
    elif change == "meta":
        page = "/wolt/alpha/site/quiet.html"
    elif change == "not_running":
        monkeypatch.setattr(lodge_page, "running", lambda socket=None: False)
    elif change == "shell_off_keeps_it":
        monkeypatch.setenv("WOLTSPACE_SITE_SHELL", "off")
    text = client.get(page).text
    assert (SCRIPT in text) == (change == "shell_off_keeps_it"), change


def test_lodge_embed_is_a_page_path_and_stays_404_on_the_owner_host(lodge, monkeypatch):
    assert lodge_page.serves("/lodge-embed") and lodge_page.serves("/lodge-embed/")
    assert not lodge_page.serves("/lodge-embedded")
    monkeypatch.setenv("WOLTSPACE_TEAMS_OWNER_HOST", "owner.example.test")
    owner = TestClient(server_app.app, base_url="https://owner.example.test")
    assert owner.get("/lodge-embed?wolt=alpha&page=/wolt/alpha/site/").status_code == 404


def test_an_app_subdomain_answers_without_the_lodge_policy(lodge):
    _, client = lodge
    r = client.get("/", headers={"host": "corework.localhost:7777"})
    assert "permissions-policy" not in r.headers


def test_the_script_writes_no_html_and_calls_no_api():
    js = (ROOT / "public/static/wolt-shell/lodge-selection.js").read_text()
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "fetch(", "XMLHttpRequest",
                 "sendBeacon", "'*'", '"*"', "/api/"):
        assert sink not in js, sink


# The script's behaviour, run in node over a small DOM stand-in (no browser in CI).
HARNESS = r"""
const assert = require('node:assert/strict'), fs = require('node:fs');
const listeners = {}, docListeners = {}, posted = [];
function on(map, t, f) { (map[t] = map[t] || []).push(f); }
function fire(map, t, e) { (map[t] || []).forEach(f => f(e)); }
class El {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.attrs = {}; this.style = {}; this.hidden = false; this.ev = {}; this.parent = null; }
  appendChild(c) { this.children.push(c); c.parent = this; return c; }
  setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  attachShadow() { this.shadow = new El('#shadow'); return this.shadow; }
  addEventListener(t, f) { on(this.ev, t, f); } click() { fire(this.ev, 'click', {}); }
  closest(sel) { let n = this; while (n) { if (n.excluded) return n; n = n.parent; } return null; }
  get offsetWidth() { return 150; }
  get text() { return this.children.map(c => c.data !== undefined ? c.data : c.text).join(''); }
}
const body = new El('body');
const frameWin = { postMessage: (msg, origin) => posted.push([msg, origin]) };
const doc = {
  body, currentScript: process.env.NO_WOLT ? null : { getAttribute: k => k === 'data-wolt' ? 'alpha' : null },
  createElement: t => { const e = new El(t); if (t === 'iframe') e.contentWindow = frameWin; return e; },
  createTextNode: d => ({ data: d }), addEventListener: (t, f) => on(docListeners, t, f),
};
doc.body.contains = () => true;
let selection = null;
const parentPosts = [], parentWin = { postMessage: (m, o) => parentPosts.push([m, o]) };
const vvListeners = {}, vv = { height: 800, offsetTop: 0, scale: 1, addEventListener: (t, f) => on(vvListeners, t, f) };
const coarseMedia = { matches: false };
const store = {};
if (process.env.BOOT_STORE) {
  for (const [k, v] of Object.entries(JSON.parse(process.env.BOOT_STORE))) store[k] = typeof v === 'string' ? v : JSON.stringify(v);
}
const sessionStorage = {
  getItem: k => (k in store ? store[k] : null),
  setItem: (k, v) => { store[k] = String(v); },
};
global.window = { addEventListener: (t, f) => on(listeners, t, f), removeEventListener: (t, f) => {
    listeners[t] = (listeners[t] || []).filter(g => g !== f); }, matchMedia: () => coarseMedia,
  innerWidth: 1280, innerHeight: 800, visualViewport: vv, sessionStorage, getSelection: () => selection };
window.parent = process.env.PARENT ? parentWin : window;
global.document = doc;
global.location = { origin: 'http://lodge.test', pathname: '/wolt/alpha/site/my%20notes.html' };
eval(fs.readFileSync(process.argv[2], 'utf8'));
if (process.env.NO_WOLT) { assert.equal(body.children.length, 0); console.log('ok'); process.exit(0); }
const root = body.children[0].shadow, [, ask, pill, drawer] = root.children;
const all = n => [n, ...(n.children || []).flatMap(all)];
const frame = () => all(drawer).find(n => n.tagName === 'IFRAME');
if (process.env.BOOT_STORE) {
  assert.equal(drawer.hidden, false);
  assert.equal(drawer.className, 'drawer tall');
  assert.equal(frame().src, '/lodge-embed?wolt=alpha&page=%2Fwolt%2Falpha%2Fsite%2Fmy%20notes.html&thread=srv_42');
  console.log('ok');
  process.exit(0);
}
// A selection inside a field gets no pill; one in the page does, placed above it on a desktop.
const para = new El('p'), field = new El('textarea'); field.excluded = true;
const pick = (el, text) => { selection = { isCollapsed: false, rangeCount: 1, toString: () => text,
  getRangeAt: () => ({ commonAncestorContainer: { nodeType: 3, parentElement: el },
                       getBoundingClientRect: () => ({ top: 300, bottom: 320, left: 100, width: 200 }) }) }; };
const settle = () => new Promise(r => setTimeout(r, 150));
(async () => {
  if (process.env.PARENT) {  // a page inside the Lodge page hands the quote to its parent first
    pick(para, 'from a framed page'); fire(docListeners, 'selectionchange'); await settle(); ask.click();
    assert.equal(parentPosts.length, 1); assert.equal(parentPosts[0][1], 'http://lodge.test');
    const q = parentPosts[0][0];
    assert.equal(q.shellphone, 1); assert.equal(q.type, 'page-quote'); assert.equal(q.quote, 'from a framed page');
    const from = { ack: [parentWin, 'http://lodge.test'], silent: [null, ''], evil: [parentWin, 'http://evil.test'],
                   stranger: [{}, 'http://lodge.test'] }[process.env.PARENT];
    if (from[0]) fire(listeners, 'message', { data: { type: 'page-quote-ack', id: q.id }, source: from[0], origin: from[1] });
    await settle(); await settle();
    assert.equal(drawer.hidden, process.env.PARENT === 'ack');  // no trusted ack in 150ms: our own drawer
    assert.equal(!!frame(), process.env.PARENT !== 'ack');
    console.log('ok'); return;
  }
  pick(field, 'secret'); fire(docListeners, 'selectionchange'); await settle();
  assert.equal(ask.hidden, true);
  pick(para, '  quoted words  '); fire(docListeners, 'selectionchange'); await settle();
  assert.equal(ask.hidden, false); assert.equal(ask.style.top, '252px');
  ask.click();
  assert.equal(drawer.hidden, false); assert.equal(pill.hidden, true);
  const bar = drawer.children[0];
  assert.equal(bar.hidden, false);  // fallback close bar stays visible until embed-ready
  const f = frame();
  assert.equal(f.src, '/lodge-embed?wolt=alpha&page=%2Fwolt%2Falpha%2Fsite%2Fmy%20notes.html');
  assert.equal(f.attrs.allow, 'microphone; camera; clipboard-read; clipboard-write');
  assert.equal(posted.length, 0);  // nothing before the frame says it is ready
  const msg = (data, extra) => fire(listeners, 'message', { data, source: frameWin, origin: 'http://lodge.test', ...extra });
  msg({ type: 'embed-ready' }, { origin: 'http://evil.test' });
  msg({ type: 'embed-ready' }, { source: {} });
  assert.equal(posted.length, 0);
  assert.equal(bar.hidden, false);
  msg({ type: 'embed-ready' });
  assert.equal(bar.hidden, true);  // double header eliminated once EmbedHeader is ready
  assert.equal(posted.length, 1);
  const [sent, target] = posted[0];
  assert.equal(target, 'http://lodge.test');
  assert.deepEqual({ ...sent, id: 'x' }, { shellphone: 1, type: 'page-quote', id: 'x', wolt: 'alpha',
    page: '/wolt/alpha/site/my notes.html', quote: 'quoted words' });
  msg({ type: 'embed-expand', expanded: true });
  assert.equal(drawer.className, 'drawer tall');
  msg({ type: 'embed-expand', expanded: false });
  assert.equal(drawer.className, 'drawer');
  // Mobile visualViewport virtual keyboard clamping lifts drawer above software keyboard
  window.innerWidth = 390; window.innerHeight = 844; vv.height = 420; vv.offsetTop = 0; vv.scale = 1;
  fire(vvListeners, 'resize', {});
  assert.equal(drawer.className, 'drawer kb');
  assert.equal(drawer.style.bottom, '430px');
  assert.equal(drawer.style.height, '380px');
  // B3-I1: Ask pill never overlaps open keyboard drawer or tall drawer
  pick(para, 'overlaps keyboard drawer'); fire(docListeners, 'selectionchange'); await settle();
  assert.equal(ask.hidden, true);
  // B3-N1: Pinch-zoom (vv.scale = 2) is NOT treated as a keyboard
  vv.scale = 2; fire(vvListeners, 'resize', {});
  assert.equal(drawer.className, 'drawer');
  assert.equal(drawer.style.bottom, '');
  // Compact mobile drawer with no keyboard: upper-page selection (y 100..120) CAN show Ask, lower selection (y 500..520) hides Ask
  vv.scale = 1; vv.height = 844; fire(vvListeners, 'resize', {});
  selection = { isCollapsed: false, rangeCount: 1, toString: () => 'upper text',
    getRangeAt: () => ({ commonAncestorContainer: { nodeType: 3, parentElement: para },
                         getBoundingClientRect: () => ({ top: 100, bottom: 120, left: 40, width: 180 }) }) };
  fire(docListeners, 'selectionchange'); await settle();
  assert.equal(ask.hidden, false);
  msg({ type: 'embed-expand', expanded: true });  // tall drawer covers y 142..834 -> hides Ask if no room or re-clamps
  selection = { isCollapsed: false, rangeCount: 1, toString: () => 'under tall drawer',
    getRangeAt: () => ({ commonAncestorContainer: { nodeType: 3, parentElement: para },
                         getBoundingClientRect: () => ({ top: 220, bottom: 240, left: 40, width: 180 }) }) };
  fire(docListeners, 'selectionchange'); await settle();
  assert.equal(ask.hidden, true);
  msg({ type: 'embed-expand', expanded: false });
  // B3-N2: Landscape coarse-pointer phone (844x390) also clamps above software keyboard
  window.innerWidth = 844; window.innerHeight = 390; coarseMedia.matches = true; vv.height = 200;
  fire(vvListeners, 'resize', {});
  assert.equal(drawer.className, 'drawer kb');
  assert.equal(drawer.style.bottom, '196px');
  coarseMedia.matches = false;
  window.innerWidth = 1280; window.innerHeight = 800; vv.height = 800; fire(listeners, 'resize', {});
  // I2: embed-state persists settled thread in sessionStorage
  msg({ type: 'embed-state', thread: 'srv_99' });
  const saved = JSON.parse(store['wolt-lodge-chat:alpha:/wolt/alpha/site/my notes.html']);
  assert.deepEqual(saved, { open: true, thread: 'srv_99', expanded: false });
  // K2: iframe reload resets bar.hidden = false (and pings) until next embed-ready
  const beforePing = posted.length;
  fire(f.ev, 'load', {});
  assert.equal(bar.hidden, false);
  assert.equal(posted.length, beforePing + 1);
  assert.equal(posted[beforePing][0].type, 'embed-ping');
  msg({ type: 'embed-ready' });
  assert.equal(bar.hidden, true);
  assert.equal(posted.length, beforePing + 2);
  msg({ type: 'page-quote-ack', id: 'other' }); msg({ type: 'embed-ready' });
  assert.equal(posted.length, beforePing + 3);  // an ack for another quote keeps this one
  msg({ type: 'page-quote-ack' }); msg({ type: 'embed-ready' });  // an ack without an id is for the pending one
  assert.equal(posted.length, beforePing + 3);
  msg({ type: 'embed-close' });
  assert.equal(drawer.hidden, true); assert.equal(pill.hidden, false);
  assert.equal(JSON.parse(store['wolt-lodge-chat:alpha:/wolt/alpha/site/my notes.html']).open, false);
  pill.click(); assert.equal(drawer.hidden, false); assert.equal(frame(), f);  // one frame, reused
  fire(docListeners, 'keydown', { key: 'Escape' }); assert.equal(drawer.hidden, true);
  // N10: slow iPhone tap where selection collapses after pointerdown on Ask still delivers latched quote
  pick(para, 'latched slow tap quote'); fire(docListeners, 'selectionchange'); await settle();
  assert.equal(ask.hidden, false);
  fire(ask.ev, 'pointerdown', { type: 'pointerdown' });
  selection = null; fire(docListeners, 'selectionchange'); await settle();
  ask.click();
  assert.equal(posted.at(-1)[0].quote, 'latched slow tap quote');
  fire(docListeners, 'keydown', { key: 'Escape' });
  pick(para, 'x'.repeat(3000)); fire(docListeners, 'selectionchange'); await settle(); ask.click();
  assert.equal(posted.at(-1)[0].quote.length, 2048);
  console.log('ok');
})().catch(e => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("env", [
    {},
    {"NO_WOLT": "1"},
    {"PARENT": "ack"},
    {"PARENT": "silent"},
    {"PARENT": "evil"},
    {"PARENT": "stranger"},
    {"BOOT_STORE": json.dumps({"wolt-lodge-chat:alpha:/wolt/alpha/site/my notes.html": {
        "open": True, "thread": "srv_42", "expanded": True}})},
], ids=["behaviour", "no-wolt-no-mount", "parent-acks", "parent-silent", "parent-wrong-origin",
        "ack-not-from-parent", "restore-from-session-storage"])
def test_lodge_selection_js_behaviour(tmp_path, env):
    harness = tmp_path / "harness.cjs"
    harness.write_text(HARNESS)
    js = ROOT / "public/static/wolt-shell/lodge-selection.js"
    run = subprocess.run(["node", str(harness), str(js)], capture_output=True, text=True, timeout=30,
                         env={"PATH": "/usr/bin:/bin:/usr/local/bin", **env}, check=False)
    assert run.returncode == 0 and run.stdout.strip() == "ok", run.stderr
