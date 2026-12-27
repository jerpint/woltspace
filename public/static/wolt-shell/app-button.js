/* The wolt button in an app: one button, always there, that opens the Lodge's own chat with the app's wolt in a
 * drawer and tells it what is on screen. The lodge serves this at /__woltspace/button.js on the app's own address,
 * only for a private app that opted in ("wolt_button": true in its woltspace.json), and calls woltButton(settings).
 *
 * The app says what is on screen with one function (optional; the page's title and path otherwise):
 *     window.woltScreen = () => ({ title: "Lesson 11", path: "/lesson/011", note: "Question 1. Answer so far: ..." })
 * Selected text is added by itself. While the drawer is open the note is read again every half second and shown
 * above the message box, in the chat's own frame, where the owner can take it off before sending.
 *
 * The app can't read the chat: the frame is another address (the lodge's), and says only that it is ready.
 * Messages: frame -> page {shellphone: 1, type: "embed-ready"};
 *           page -> frame {shellphone: 1, type: "embed-ping"}, {shellphone: 1, type: "app-screen", screen}.
 * Place the button with the CSS variables --wolt-button-bottom and --wolt-button-right on :root.
 */
function woltButton(settings) {
  'use strict';
  if (window.__woltButton || !document.body) return;
  // Shown inside another page (the Lodge's own app view), the chat would refuse this frame: there the Lodge is at hand.
  if (window.parent !== window) return;
  window.__woltButton = true;
  var LODGE = settings.lodge, MAX = { title: 120, path: 512, note: 600, quote: 2048 };
  var EXCLUDED = 'input, textarea, select, button, [contenteditable]:not([contenteditable="false"])';
  var CSS = ':host{all:initial}[hidden]{display:none!important}*{box-sizing:border-box}' +
    '.open{position:fixed;z-index:2147483000;right:calc(var(--wolt-button-right,16px) + env(safe-area-inset-right,0px));' +
    'bottom:calc(var(--wolt-button-bottom,16px) + env(safe-area-inset-bottom,0px));width:52px;height:52px;padding:0;' +
    'border-radius:50%;border:1px solid rgba(243,239,230,.25);background:#1f2329;box-shadow:0 6px 20px rgba(0,0,0,.35);' +
    'font:26px/1 system-ui,sans-serif;cursor:pointer}' +
    '.open:focus-visible,.close:focus-visible{outline:3px solid #7ab7ff;outline-offset:2px}' +
    '.drawer{position:fixed;z-index:2147483001;right:16px;bottom:16px;width:400px;height:min(620px,calc(100dvh - 32px));' +
    'display:flex;flex-direction:column;border-radius:14px;overflow:hidden;background:#faf6ee;' +
    'border:1px solid rgba(24,16,10,.18);box-shadow:0 16px 44px rgba(0,0,0,.44)}' +
    '.bar{flex:none;height:44px;display:flex;justify-content:space-between;align-items:center;padding:0 0 0 14px;' +
    'background:#14171b;color:#f3efe6;font:600 14px/1 system-ui,sans-serif}' +
    '.close{width:44px;height:44px;padding:0;border:0;background:transparent;color:inherit;font:18px/1 system-ui,sans-serif;cursor:pointer}' +
    '.frame{flex:1 1 auto;width:100%;min-height:0;border:0;display:block;background:#faf6ee}' +
    '.say{padding:18px;color:#2a2622;font:16px/1.5 system-ui,sans-serif}.say a{color:#0b63ce}' +
    '@media (max-width:600px){.drawer{left:8px;right:8px;width:auto;bottom:max(8px,env(safe-area-inset-bottom,0px));height:56dvh}}';

  function node(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text) n.appendChild(document.createTextNode(text));
    return n;
  }
  var host = node('div'), root = host.attachShadow({ mode: 'closed' }), style = node('style');
  host.id = 'wolt-button-host';
  style.appendChild(document.createTextNode(CSS));
  var open = node('button', 'open', '\uD83D\uDCAC'), drawer = node('div', 'drawer');
  var bar = node('div', 'bar', 'Ask ' + settings.wolt), close = node('button', 'close', '\u2715'), say = node('div', 'say');
  open.type = close.type = 'button';
  open.setAttribute('aria-label', 'Ask ' + settings.wolt + ' about this screen');
  close.setAttribute('aria-label', 'Close chat');
  drawer.setAttribute('role', 'dialog');
  drawer.setAttribute('aria-label', 'Chat with ' + settings.wolt);
  drawer.hidden = say.hidden = true;
  say.setAttribute('role', 'status');
  bar.appendChild(close);
  [bar, say].forEach(function (n) { drawer.appendChild(n); });
  [style, open, drawer].forEach(function (n) { root.appendChild(n); });
  document.body.appendChild(host);

  var frame = null, ready = false, sent = '', beat = 0, wait = 0, quote = '', quotedOn = '';

  function text(value, max) { return typeof value === 'string' ? value.slice(0, max) : ''; }
  function onScreen() {
    var s = null;
    try { s = typeof window.woltScreen === 'function' ? window.woltScreen() : null; } catch (_e) { /* the app's own fault: the page's title will do */ }
    s = s && typeof s === 'object' ? s : {};
    return { title: text(s.title, MAX.title) || text(document.title, MAX.title),
             path: text(s.path, MAX.path) || text(location.pathname, MAX.path), note: text(s.note, MAX.note) };
  }
  // The last text selected on this screen: a tap on the button or in the chat drops the selection itself.
  function pick() {
    var sel = window.getSelection();
    if (!sel || sel.isCollapsed || !sel.rangeCount) return;
    var at = sel.getRangeAt(0).commonAncestorContainer, el = at.nodeType === 1 ? at : at.parentElement;
    if (!el || (el.closest && el.closest(EXCLUDED))) return;
    var picked = sel.toString().trim();
    if (picked) { quote = picked.slice(0, MAX.quote); quotedOn = onScreen().path; }
  }
  function tell() {
    if (!ready || drawer.hidden) return;
    var s = onScreen();
    if (quote && quotedOn !== s.path) quote = '';
    if (quote) s.quote = quote;
    var now = JSON.stringify(s);
    if (now === sent) return;
    sent = now;
    frame.contentWindow.postMessage({ shellphone: 1, type: 'app-screen', screen: s }, LODGE);
  }
  function trouble(words, link) {
    say.textContent = words;
    if (link) {
      var a = node('a', '', 'Open the Lodge');
      a.href = LODGE + '/'; a.target = '_blank'; a.rel = 'noopener';
      say.appendChild(document.createTextNode(' ')); say.appendChild(a);
    }
    say.hidden = false;
    if (frame) { frame.remove(); frame = null; }
    ready = false;
  }
  function start() {
    clearTimeout(wait);
    if (navigator.onLine === false) { trouble('You are offline. The chat needs a connection.'); return; }
    if (!frame) {
      say.hidden = true; ready = false; sent = '';
      frame = node('iframe', 'frame');
      frame.title = 'Chat with ' + settings.wolt;
      frame.src = LODGE + '/lodge-embed?app=' + encodeURIComponent(settings.app);
      frame.addEventListener('load', function () {
        if (frame) frame.contentWindow.postMessage({ shellphone: 1, type: 'embed-ping' }, LODGE);
      });
      drawer.appendChild(frame);
      // A login page can't be shown in a frame, and says nothing: then the way in is the Lodge itself.
      wait = setTimeout(function () {
        if (!ready) trouble('The chat did not open. Open the Lodge, sign in there if it asks, then come back and try again.', true);
      }, 10000);
    }
  }
  function show() {
    drawer.hidden = false; open.hidden = true; sent = '';
    start(); tell(); close.focus();
    clearInterval(beat); beat = setInterval(tell, 500);
  }
  function hide() { drawer.hidden = true; open.hidden = false; clearInterval(beat); clearTimeout(wait); if (!ready && frame) { frame.remove(); frame = null; } open.focus(); }
  function fit() {  // the keyboard on a phone covers the bottom of the page, not the page's own height
    var vv = window.visualViewport, zoomed = vv && Math.abs(vv.scale - 1) > 0.05;
    var kb = vv && !zoomed ? Math.round(window.innerHeight - vv.height - vv.offsetTop) : 0;
    drawer.style.bottom = kb > 48 ? kb + 6 + 'px' : '';
    drawer.style.height = kb > 48 ? Math.max(200, Math.min(Math.round(vv.height) - 12, 420)) + 'px' : '';
  }

  window.addEventListener('message', function (e) {
    if (!frame || e.source !== frame.contentWindow || e.origin !== LODGE) return;
    if (e.data && e.data.type === 'embed-ready') { ready = true; clearTimeout(wait); sent = ''; tell(); }
  });
  document.addEventListener('selectionchange', pick);
  open.addEventListener('click', show);
  close.addEventListener('click', hide);
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !drawer.hidden) hide(); });
  if (window.visualViewport) ['resize', 'scroll'].forEach(function (t) { window.visualViewport.addEventListener(t, fit); });
}
