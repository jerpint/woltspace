/* "Ask in thread" on a wolt's site page. A text selection shows a pill; it, or the quiet Chat pill, opens the
 * Lodge page's own chat (/lodge-embed) in a drawer. The quote goes to that frame by postMessage, to this origin
 * only, and nothing else: this script calls no /api route and writes no HTML (text nodes in a closed shadow root).
 * Messages: frame -> page {type: "embed-ready"}, {type: "page-quote-ack", id?}, {type: "embed-close"};
 *           page -> frame {shellphone: 1, type: "page-quote", id, wolt, page, quote}.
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
    '.ask,.pill{position:fixed;z-index:2147483000;border-radius:999px;box-shadow:0 6px 20px rgba(0,0,0,.35)}' +
    '.ask{height:40px;padding:0 16px;white-space:nowrap}' +
    '.pill{right:16px;bottom:60px;height:36px;padding:0 14px;opacity:.82}.pill:hover{opacity:1}' +
    '.drawer{position:fixed;z-index:2147483001;right:16px;bottom:16px;width:400px;height:min(620px,calc(100dvh - 32px));' +
    'display:flex;flex-direction:column;border-radius:14px;overflow:hidden;background:#14171b;' +
    'border:1px solid rgba(243,239,230,.16);box-shadow:0 18px 50px rgba(0,0,0,.5)}' +
    '.bar{flex:none;height:28px;display:flex;justify-content:flex-end;align-items:center;padding:0 6px}' +
    '.close{width:24px;height:24px;border-radius:6px;padding:0;background:transparent;border-color:transparent;opacity:.75}' +
    '.close:hover{opacity:1;border-color:rgba(243,239,230,.25)}' +
    'iframe{flex:1 1 auto;width:100%;border:0;display:block;background:#14171b}' +
    '@media (max-width:600px){.drawer{left:0;right:0;bottom:0;width:auto;height:min(85dvh,calc(100dvh - 16px));' +
    'border-radius:16px 16px 0 0}}';

  function node(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text) n.appendChild(document.createTextNode(text));
    return n;
  }
  function pagePath() {  // the page as a person reads it: /wolt/a/site/my notes.html, not my%20notes.html
    try { return decodeURIComponent(location.pathname); } catch (_e) { return location.pathname; }
  }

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

  var frame = null, ready = false, pending = null, picked = '', timer = 0;
  function send() {
    if (ready && pending && frame && frame.contentWindow) frame.contentWindow.postMessage(pending, ORIGIN);
  }
  function quoteMessage(quote) {
    return { shellphone: 1, type: 'page-quote', id: Date.now().toString(36) + Math.random().toString(36).slice(2, 8),
             wolt: wolt, page: pagePath(), quote: quote };
  }
  function acks(d, id) { return d && d.type === 'page-quote-ack' && (!d.id || d.id === id); }
  function openDrawer(message) {
    if (message) pending = message;
    if (!frame) {
      frame = document.createElement('iframe');
      frame.title = 'Lodge chat';
      frame.setAttribute('allow', 'microphone; camera; clipboard-read; clipboard-write');
      frame.src = '/lodge-embed?wolt=' + encodeURIComponent(wolt) + '&page=' + encodeURIComponent(pagePath());
      drawer.appendChild(frame);
    }
    drawer.hidden = false; pill.hidden = true; ask.hidden = true;
    send();
  }
  function closeDrawer() { drawer.hidden = true; pill.hidden = false; }

  window.addEventListener('message', function (e) {
    var d = e.data;
    if (!frame || e.source !== frame.contentWindow || e.origin !== ORIGIN || !d || typeof d.type !== 'string') return;
    if (d.type === 'embed-ready') { ready = true; send(); }
    else if (pending && acks(d, pending.id)) pending = null;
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
    var q = drawer.hidden ? selection() : null;
    picked = q ? q.text : '';
    ask.hidden = !q;
    if (!q) return;
    var h = 40, w = ask.offsetWidth || 160;
    var top = coarse.matches ? q.rect.bottom + 10 : q.rect.top - h - 8;  // below on touch (the OS menu sits above)
    ask.style.top = Math.max(8, Math.min(window.innerHeight - h - 8, top)) + 'px';
    ask.style.left = Math.max(8, Math.min(window.innerWidth - w - 8, q.rect.left + q.rect.width / 2 - w / 2)) + 'px';
  }
  function later() { clearTimeout(timer); timer = setTimeout(placeAsk, 120); }

  document.addEventListener('selectionchange', later);
  window.addEventListener('scroll', later, { passive: true });
  window.addEventListener('resize', later);
  ask.addEventListener('mousedown', function (e) { e.preventDefault(); });  // keep the selection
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
    if (!picked) return;
    var message = quoteMessage(picked);
    if (window.parent && window.parent !== window) askParent(message); else openDrawer(message);
  });
  pill.addEventListener('click', function () { openDrawer(null); });
  close.addEventListener('click', closeDrawer);
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !drawer.hidden) closeDrawer(); });
})();
