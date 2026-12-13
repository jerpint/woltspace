/* "Ask in thread" on a wolt's site page. A text selection shows a pill; it, or the quiet Chat pill, opens the
 * Lodge page's own chat (/lodge-embed) in a drawer. The quote goes to that frame by postMessage, to this origin
 * only, and nothing else: this script makes no network call and writes no HTML (text nodes in a closed shadow root).
 * Messages: frame -> page {type: "embed-ready"}, {type: "page-quote-ack", id?}, {type: "embed-close"},
 *                         {type: "embed-expand", expanded: boolean}, {type: "embed-state", thread: string};
 *           page -> frame {shellphone: 1, type: "page-quote", id, wolt, page, quote}, {shellphone: 1, type: "embed-ping"}.
 * A page shown inside the Lodge page itself first hands the quote to that parent (same origin only); with no ack
 * within 150ms it opens its own drawer.
 */
(function () {
  if (window.__woltLodgeChat) return;
  window.__woltLodgeChat = true;
  var me = document.currentScript, wolt = me ? me.getAttribute('data-wolt') : '';
  if (!wolt || !document.body) return;
  var ORIGIN = location.origin, MAX_QUOTE = 2048, coarse = window.matchMedia('(pointer: coarse)');
  var EXCLUDED = 'input, textarea, select, button, [contenteditable]:not([contenteditable="false"]), #wolt-shell-host, #wolt-inbox-host';
  var CSS = ':host{all:initial}[hidden]{display:none!important}' +
    '.ask,.pill,.close{font:600 14px/1 system-ui,-apple-system,"Segoe UI",sans-serif;color:#f3efe6;background:#1f2329;' +
    'border:1px solid rgba(243,239,230,.18);cursor:pointer}' +
    '.ask,.pill{position:fixed;z-index:2147483002;border-radius:999px;box-shadow:0 6px 20px rgba(0,0,0,.35)}' +
    '.ask{height:40px;padding:0 16px;white-space:nowrap}' +
    '.pill{z-index:2147483000;right:16px;bottom:calc(60px + env(safe-area-inset-bottom,0px));height:36px;padding:0 14px;opacity:.82}.pill:hover{opacity:1}' +
    '.drawer{position:fixed;z-index:2147483001;right:16px;bottom:16px;width:400px;' +
    'height:min(620px,calc(100vh - 32px));height:min(620px,calc(100dvh - 32px));' +
    'display:flex;flex-direction:column;border-radius:14px;overflow:hidden;background:#faf6ee;' +
    'border:1px solid rgba(24,16,10,.18);box-shadow:0 16px 44px rgba(0,0,0,.44);transition:height .18s ease,width .18s ease}' +
    '.drawer.tall{width:min(540px,calc(100vw - 32px));height:min(760px,calc(100vh - 32px));height:min(760px,calc(100dvh - 32px))}' +
    '.bar{flex:none;height:28px;display:flex;justify-content:flex-end;align-items:center;padding:0 6px;background:#14171b}' +
    '.close{width:24px;height:24px;border-radius:6px;padding:0;background:transparent;border-color:transparent;opacity:.75}' +
    '.close:hover{opacity:1;border-color:rgba(243,239,230,.25)}' +
    'iframe{flex:1 1 auto;width:100%;min-height:0;border:0;display:block;background:#faf6ee}' +
    '@media (max-width:600px){' +
    '.drawer{left:8px;right:8px;bottom:max(10px,env(safe-area-inset-bottom,0px));width:auto;' +
    'height:min(50vh,412px);height:min(50dvh,412px);max-height:calc(100vh - 64px);max-height:calc(100dvh - 64px);' +
    'border-radius:16px;border-color:rgba(243,239,230,.24);box-shadow:0 12px 38px rgba(0,0,0,.52)}' +
    '.drawer.tall{left:6px;right:6px;width:auto;' +
    'height:min(82vh,calc(100vh - 24px));height:min(82dvh,calc(100dvh - 24px));' +
    'max-height:calc(100vh - 24px);max-height:calc(100dvh - 24px)}' +
    '.drawer.kb{transition:none}}' +
    '@media (prefers-reduced-motion:reduce){.drawer{transition:none}}';

  function node(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text) n.appendChild(document.createTextNode(text));
    return n;
  }
  function pagePath() {  // the page as a person reads it: /wolt/a/site/my notes.html, not my%20notes.html
    try { return decodeURIComponent(location.pathname); } catch (_e) { return location.pathname; }
  }
  function validThread(t) { return typeof t === 'string' && /^[A-Za-z0-9_.:-]{1,128}$/.test(t) ? t : ''; }

  var STORE_KEY = 'wolt-lodge-chat:' + wolt + ':' + pagePath();
  var host = node('div'); host.id = 'wolt-lodge-chat-host';
  var root = host.attachShadow({ mode: 'closed' });
  var style = node('style'); style.appendChild(document.createTextNode(CSS));
  var ask = node('button', 'ask', '💬 Ask in thread'), pill = node('button', 'pill', '💬 Chat');
  var drawer = node('div', 'drawer'), bar = node('div', 'bar'), close = node('button', 'close', '✕');
  ask.type = pill.type = close.type = 'button';
  ask.hidden = drawer.hidden = true;
  close.setAttribute('aria-label', 'Close chat');
  drawer.setAttribute('role', 'dialog');
  drawer.setAttribute('aria-label', 'Lodge chat');
  bar.appendChild(close); drawer.appendChild(bar);
  [style, ask, pill, drawer].forEach(function (n) { root.appendChild(n); });
  document.body.appendChild(host);

  var frame = null, ready = false, expanded = false, savedThread = '';
  var pending = null, picked = '', latched = '', suppressed = '', timer = 0;

  function readSaved() {
    try {
      var raw = window.sessionStorage && window.sessionStorage.getItem(STORE_KEY);
      var o = raw ? JSON.parse(raw) : null;
      return (o && typeof o === 'object') ? o : null;
    } catch (_e) { return null; }
  }
  function saveState(isOpen) {
    try {
      if (!window.sessionStorage) return;
      window.sessionStorage.setItem(STORE_KEY, JSON.stringify({
        open: Boolean(isOpen),
        thread: savedThread,
        expanded: Boolean(expanded)
      }));
    } catch (_e) {}
  }

  function drawerRect() {
    if (drawer.hidden) return null;
    if (drawer.getBoundingClientRect) {
      var r = drawer.getBoundingClientRect();
      if (r && (r.width > 0 || r.height > 0)) return r;
    }
    var vw = window.innerWidth, vh = window.innerHeight;
    if (vw <= 600) {
      var b = parseFloat(drawer.style.bottom) || 10;
      var dh = parseFloat(drawer.style.height) || (expanded ? Math.min(vh * 0.82, vh - 24) : Math.min(vh * 0.5, 412));
      return { top: vh - b - dh, bottom: vh - b, left: 8, right: vw - 8, width: vw - 16, height: dh };
    }
    var b2 = parseFloat(drawer.style.bottom) || 16;
    var dw = expanded ? Math.min(540, vw - 32) : 400;
    var dh2 = parseFloat(drawer.style.height) || (expanded ? Math.min(760, vh - 32) : Math.min(620, vh - 32));
    return { top: vh - b2 - dh2, bottom: vh - b2, left: vw - 16 - dw, right: vw - 16, width: dw, height: dh2 };
  }

  function syncBox() {
    var vv = window.visualViewport, mobile = window.innerWidth <= 600 || coarse.matches;
    var zoomed = vv && vv.scale && Math.abs(vv.scale - 1) > 0.05;
    var kb = (vv && mobile && !zoomed) ? Math.max(0, Math.round(window.innerHeight - vv.height - (vv.offsetTop || 0))) : 0;
    var kbOpen = kb > 48;
    drawer.className = 'drawer' + (expanded ? ' tall' : '') + (kbOpen ? ' kb' : '');
    if (kbOpen && vv) {
      var avail = Math.max(180, Math.round(vv.height - 12));
      drawer.style.bottom = (kb + 6) + 'px';
      drawer.style.height = (expanded ? avail : Math.min(avail, 380)) + 'px';
      drawer.style.maxHeight = avail + 'px';
    } else {
      drawer.style.bottom = '';
      drawer.style.height = '';
      drawer.style.maxHeight = '';
    }
    if (!ask.hidden) placeAsk();
  }
  function send() {
    if (ready && pending && frame && frame.contentWindow) frame.contentWindow.postMessage(pending, ORIGIN);
  }
  function quoteMessage(quote) {
    return { shellphone: 1, type: 'page-quote', id: Date.now().toString(36) + Math.random().toString(36).slice(2, 8),
             wolt: wolt, page: pagePath(), quote: quote };
  }
  function acks(d, id) { return d && d.type === 'page-quote-ack' && (!d.id || d.id === id); }
  function onFrameReset() {
    ready = false; bar.hidden = false;
    try { if (frame && frame.contentWindow) frame.contentWindow.postMessage({ shellphone: 1, type: 'embed-ping' }, ORIGIN); }
    catch (_e) {}
  }
  function openDrawer(message) {
    if (message) pending = message;
    if (!frame) {
      frame = document.createElement('iframe');
      frame.title = 'Lodge chat';
      frame.setAttribute('allow', 'microphone; camera; clipboard-read; clipboard-write');
      var src = '/lodge-embed?wolt=' + encodeURIComponent(wolt) + '&page=' + encodeURIComponent(pagePath());
      if (!message && savedThread) src += '&thread=' + encodeURIComponent(savedThread);
      frame.src = src;
      frame.addEventListener('load', onFrameReset);
      frame.addEventListener('error', onFrameReset);
      drawer.appendChild(frame);
    }
    bar.hidden = ready;
    drawer.hidden = false; pill.hidden = true; ask.hidden = true;
    syncBox();
    saveState(true);
    send();
  }
  function closeDrawer() { drawer.hidden = true; pill.hidden = false; saveState(false); }

  window.addEventListener('message', function (e) {
    var d = e.data;
    if (!frame || e.source !== frame.contentWindow || e.origin !== ORIGIN || !d || typeof d.type !== 'string') return;
    if (d.type === 'embed-ready') { ready = true; bar.hidden = true; send(); }
    else if (pending && acks(d, pending.id)) pending = null;
    else if (d.type === 'embed-expand') { expanded = Boolean(d.expanded); syncBox(); saveState(!drawer.hidden); }
    else if (d.type === 'embed-state') { savedThread = validThread(d.thread); saveState(!drawer.hidden); }
    else if (d.type === 'embed-close') closeDrawer();
  });

  function selection() {
    var sel = window.getSelection();
    if (!sel || sel.isCollapsed || !sel.rangeCount) return null;
    var range = sel.getRangeAt(0), at = range.commonAncestorContainer;
    var el = at.nodeType === 1 ? at : at.parentElement;
    if (!el || !document.body.contains(el) || el.closest(EXCLUDED)) return null;  // not in a field, not in a shadow root
    var text = sel.toString().trim();
    return text ? { text: text.slice(0, MAX_QUOTE), rect: range.getBoundingClientRect() } : null;
  }
  function placeAsk() {
    var q = selection();
    if (!q) { suppressed = ''; picked = ''; ask.hidden = true; return; }
    if (suppressed && q.text === suppressed) { picked = ''; ask.hidden = true; return; }
    suppressed = '';
    var h = 40, w = ask.offsetWidth || 160;
    var left = Math.max(8, Math.min(window.innerWidth - w - 8, q.rect.left + q.rect.width / 2 - w / 2));
    var top = coarse.matches ? q.rect.bottom + 10 : q.rect.top - h - 8;  // below on touch (the OS menu sits above)
    var maxTop = window.innerHeight - h - 8;
    var dr = drawerRect();
    if (dr) {
      var qRight = q.rect.right !== undefined ? q.rect.right : (q.rect.left + q.rect.width);
      var selOverDrawer = qRight > dr.left && q.rect.left < dr.right && q.rect.bottom > dr.top - 4;
      if (selOverDrawer) { picked = ''; ask.hidden = true; return; }
      if (left + w > dr.left - 8 && left < dr.right + 8) {
        maxTop = Math.min(maxTop, dr.top - h - 8);
        if (maxTop < 8) { picked = ''; ask.hidden = true; return; }
      }
    }
    picked = q.text;
    ask.hidden = false;
    ask.style.top = Math.max(8, Math.min(maxTop, top)) + 'px';
    ask.style.left = left + 'px';
  }
  function later() { clearTimeout(timer); timer = setTimeout(placeAsk, 120); }

  document.addEventListener('selectionchange', later);
  window.addEventListener('scroll', later, { passive: true });
  window.addEventListener('resize', function () { syncBox(); later(); });
  if (window.visualViewport) {
    window.visualViewport.addEventListener('resize', syncBox);
    window.visualViewport.addEventListener('scroll', syncBox);
  }
  function latchAsk(e) {
    if (picked) latched = picked;
    else { var q = selection(); if (q) latched = q.text; }
    if (e && e.type === 'mousedown' && e.preventDefault) e.preventDefault();
  }
  ask.addEventListener('pointerdown', latchAsk);
  ask.addEventListener('touchstart', latchAsk, { passive: true });
  ask.addEventListener('mousedown', latchAsk);  // keep the selection & latch quote for slow iOS taps

  function askParent(message) {  // the Lodge page around this page (TrustedSite) takes the quote itself
    var done = false;
    function onAck(e) {
      if (e.source !== window.parent || e.origin !== ORIGIN || !acks(e.data, message.id)) return;
      done = true; ask.hidden = true; window.removeEventListener('message', onAck);
    }
    window.addEventListener('message', onAck);
    window.parent.postMessage(message, ORIGIN);
    setTimeout(function () { if (!done) { window.removeEventListener('message', onAck); openDrawer(message); } }, 150);
  }
  ask.addEventListener('click', function () {
    var text = picked || latched;
    latched = ''; picked = ''; ask.hidden = true;
    if (!text) return;
    suppressed = text;
    try { var sel = window.getSelection(); if (sel && sel.removeAllRanges) sel.removeAllRanges(); } catch (_e) {}
    var message = quoteMessage(text);
    if (window.parent && window.parent !== window) askParent(message); else openDrawer(message);
  });
  pill.addEventListener('click', function () { openDrawer(null); });
  close.addEventListener('click', closeDrawer);
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !drawer.hidden) closeDrawer(); });

  var boot = readSaved();
  if (boot) {
    expanded = Boolean(boot.expanded);
    savedThread = validThread(boot.thread);
    if (boot.open && !(window.parent && window.parent !== window)) openDrawer(null);
  }
})();
