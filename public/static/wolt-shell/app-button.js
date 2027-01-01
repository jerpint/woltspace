/* The wolt button in an app: one button, always there, that opens the Lodge's own chat with the app's wolt in a
 * drawer and tells it what is on screen. The lodge serves this at /__woltspace/button.js on the app's own address,
 * only for a private app that opted in ("wolt_button": true in its woltspace.json), and calls woltButton(settings).
 *
 * The app says what is on screen with one function (optional; the page's title and path otherwise):
 *     window.woltScreen = () => ({ title: "Lesson 11", path: "/lesson/011", note: "Question 1. Answer so far: ..." })
 * Selected text is added by itself. While the drawer is open the note is read again every half second and shown
 * above the message box, in the chat's own frame, where the owner can take it off before sending.
 *
 * The app can't read the chat: the frame is another address (the lodge's), and says only that it is ready and which
 * of its two window buttons was tapped. The bar here is for a chat that is not there yet, or can't be.
 * Messages: frame -> page {shellphone: 1, type: "embed-ready" | "embed-close"}, {..., type: "embed-expand", expanded};
 *           page -> frame {shellphone: 1, type: "embed-ping"}, {..., type: "embed-size", big}, {..., type: "app-screen", screen},
 *           {..., type: "embed-hidden"}: the drawer closed, so a voice note being recorded is dropped.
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
  // The button wears the app's wolt, hat and all, as the Lodge draws it (settings.face). Without a face, or when the
  // app's own rules stop the hat's picture, it is the Lodge's plain beaver (lodge/src/sprites.ts), one letter a pixel.
  var BEAVER = [
    '..AAA........AAA.....',
    '.ABBBA......ABBBA....',
    '.ABAAAAAAAAAAAABA....',
    '.ABABBBBBBBBBAABA....',
    '..ABBBBBBBBBBBAA.....',
    '..ABABBBBAEBBBAA.....',
    '..ABABBBBAEBBBAA.....',
    '.ABBAAAABAEBBBBA.....',
    '.ABACAACCCFABBBA.....',
    '.ABACCACCCFABBBA.AAA.',
    '.ABBAAAAAAEBBBAAADDDA',
    '..ABBCAFABBBBAA.AADDA',
    '...ABAAAABBBBBBAADADA',
    '..ABBBBBBBBBBBBAADDAA',
    '.ABBABCCCAEBBBBBAADDA',
    '.ABBACCCABBBBABBADADA',
    '.AGGACCCAGGGGABBADADA',
    '..AAACCCAAAAABBBADDA.',
    '..ABCCCCCCFABBBBAAAA.',
    '.AAABCCCCAAAABBBAA...',
    'ABBBACCCABBBBBBAA....',
    'AAAAAAAAAAAAAAAA.....'
  ];
  var INK = { A: '#3f190e', B: '#af6127', C: '#fce6b0', D: '#773c1f', E: '#050003', F: '#fffee7', G: '#dd7a2d' };
  var BIGGER = 'M9 3h4v4M13 3 9 7M7 13H3V9M3 13l4-4', SMALLER = 'M13 7H9V3M9 7l4-4M3 9h4v4M7 9l-4 4';
  var CSS = ':host{all:initial}[hidden]{display:none!important}*{box-sizing:border-box}' +
    '.open{position:fixed;z-index:2147483000;right:calc(var(--wolt-button-right,16px) + env(safe-area-inset-right,0px));' +
    'bottom:calc(var(--wolt-button-bottom,16px) + env(safe-area-inset-bottom,0px));width:52px;height:52px;padding:0;' +
    'border-radius:50%;border:2px solid #af6127;background:#f3efe6;box-shadow:0 6px 20px rgba(0,0,0,.35);' +
    'display:grid;place-items:center;cursor:pointer}.open svg{width:38px;height:38px}' +
    '.open:focus-visible,.bar button:focus-visible{outline:3px solid #7ab7ff;outline-offset:2px}' +
    '.drawer{position:fixed;z-index:2147483001;right:16px;bottom:16px;width:400px;height:min(620px,calc(100dvh - 32px));' +
    'display:flex;flex-direction:column;border-radius:14px;overflow:hidden;background:#faf6ee;' +
    'border:1px solid rgba(24,16,10,.18);box-shadow:0 16px 44px rgba(0,0,0,.44)}' +
    '.drawer.big{width:min(760px,calc(100vw - 32px));height:calc(100dvh - 32px)}' +
    '.bar{flex:none;height:44px;display:flex;align-items:center;padding:0 0 0 14px;' +
    'background:#14171b;color:#f3efe6;font:600 14px/1 system-ui,sans-serif}' +
    '.name{flex:1 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}' +
    '.bar button{flex:none;width:44px;height:44px;padding:0;border:0;background:transparent;color:inherit;display:grid;place-items:center;font:18px/1 system-ui,sans-serif;cursor:pointer}' +
    '.frame{flex:1 1 auto;width:100%;min-height:0;border:0;display:block;background:#faf6ee}' +
    '.say{padding:18px;color:#2a2622;font:16px/1.5 system-ui,sans-serif}.say a{color:#0b63ce}' +
    '.cover{position:fixed;inset:0;z-index:2147483002;touch-action:none}' +
    '@media (max-width:600px){.drawer{left:8px;right:8px;width:auto;bottom:max(8px,env(safe-area-inset-bottom,0px));height:56dvh}' +
    '.drawer.big{width:auto;height:calc(100dvh - 16px - env(safe-area-inset-top,0px) - env(safe-area-inset-bottom,0px))}}';

  function node(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text) n.appendChild(document.createTextNode(text));
    return n;
  }
  function svg(box, size) {
    var n = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    n.setAttribute('viewBox', box); n.setAttribute('aria-hidden', 'true');
    if (size) { n.setAttribute('width', size); n.setAttribute('height', size); }
    return n;
  }
  function path(to, d, look) {
    var n = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    n.setAttribute('d', d);
    Object.keys(look).forEach(function (k) { n.setAttribute(k, look[k]); });
    to.appendChild(n);
    return n;
  }
  function creature(map, colors, hat, at) {
    var wide = Math.max.apply(null, map.map(function (row) { return row.replace(/\.+$/, '').length; }));
    var over = hat ? Math.max(0, hat.h - at.y) : 0, tall = map.length + over, side = Math.max(wide, tall), by = {};
    var pic = svg((wide - side) / 2 + ' ' + (-over - (side - tall) / 2) + ' ' + side + ' ' + side);
    pic.setAttribute('shape-rendering', 'crispEdges');
    map.forEach(function (row, y) {
      row.split('').forEach(function (c, x) { if (colors[c]) by[c] = (by[c] || '') + 'M' + x + ' ' + y + 'h1.02v1.02h-1.02z'; });
    });
    Object.keys(by).forEach(function (c) { path(pic, by[c], { fill: colors[c] }); });
    if (hat) {
      var img = document.createElementNS('http://www.w3.org/2000/svg', 'image');
      var look = { x: at.x - hat.w / 2, y: at.y - hat.h, width: hat.w, height: hat.h, style: 'image-rendering:pixelated' };
      Object.keys(look).forEach(function (k) { img.setAttribute(k, look[k]); });
      img.addEventListener('error', function () { pic.replaceWith(creature(BEAVER, INK)); });
      img.setAttribute('href', hat.src);
      pic.appendChild(img);
    }
    return pic;
  }
  var host = node('div'), root = host.attachShadow({ mode: 'closed' }), style = node('style');
  host.id = 'wolt-button-host';
  style.appendChild(document.createTextNode(CSS));
  var open = node('button', 'open'), drawer = node('div', 'drawer'), cover = node('div', 'cover');
  var bar = node('div', 'bar'), size = node('button', 'size'), close = node('button', 'close', '\u2715'), say = node('div', 'say');
  open.type = size.type = close.type = 'button';
  var face = settings.face;
  open.appendChild(face ? creature(face.map, face.colors, face.hat, face.at) : creature(BEAVER, INK));
  var arrows = svg('0 0 16 16', 18);
  var arrow = path(arrows, BIGGER, { fill: 'none', stroke: 'currentColor', 'stroke-width': 1.5, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' });
  size.appendChild(arrows);
  open.setAttribute('aria-label', 'Ask ' + settings.wolt + ' about this screen');
  close.setAttribute('aria-label', 'Close chat');
  drawer.setAttribute('role', 'dialog');
  drawer.setAttribute('aria-label', 'Chat with ' + settings.wolt);
  cover.setAttribute('aria-hidden', 'true');
  drawer.hidden = say.hidden = cover.hidden = true;
  say.setAttribute('role', 'status');
  [node('span', 'name', 'Ask ' + settings.wolt), size, close].forEach(function (n) { bar.appendChild(n); });
  [bar, say].forEach(function (n) { drawer.appendChild(n); });
  [style, open, drawer, cover].forEach(function (n) { root.appendChild(n); });
  document.body.appendChild(host);

  var KEEP = 'wolt-button-big', big = false;
  try { big = localStorage.getItem(KEEP) === '1'; } catch (_e) { /* no storage: starts small */ }
  var frame = null, ready = false, sent = '', beat = 0, wait = 0, guard = 0, quote = '', quotedOn = '';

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
  // A tap that leaves nothing selected clears it. Not a tap on the button: that one is about to ask about the text.
  function unpick(e) {
    if (e.target === host) return;
    setTimeout(function () { var sel = window.getSelection(); if (!sel || sel.isCollapsed) { quote = ''; tell(); } }, 50);
  }
  function tell() {
    if (!ready || drawer.hidden || document.hidden) return;
    var s = onScreen();
    if (quote && quotedOn !== s.path) quote = '';
    if (quote) s.quote = quote;
    var now = JSON.stringify(s);
    if (now === sent) return;
    sent = now;
    frame.contentWindow.postMessage({ shellphone: 1, type: 'app-screen', screen: s }, LODGE);
  }
  function hint(words, link) {
    say.textContent = words;
    if (link) {
      var a = node('a', '', 'Open the Lodge');
      a.href = LODGE + '/'; a.target = '_blank'; a.rel = 'noopener';
      say.appendChild(document.createTextNode(' ')); say.appendChild(a);
    }
    say.hidden = false;
  }
  function trouble(words, link) {
    hint(words, link);
    if (frame) { frame.remove(); frame = null; }
    ready = bar.hidden = false;
  }
  function start() {
    clearTimeout(wait);
    if (navigator.onLine === false) { trouble('You are offline. The chat needs a connection.'); return; }
    if (!frame) {
      say.hidden = true; ready = bar.hidden = false; sent = '';
      frame = node('iframe', 'frame');
      frame.title = 'Chat with ' + settings.wolt;
      // voice notes, and a screen that stays on while one is recorded: for the chat's address alone
      frame.setAttribute('allow', 'microphone ' + LODGE + '; screen-wake-lock ' + LODGE);
      frame.src = LODGE + '/lodge-embed?app=' + encodeURIComponent(settings.app);
      frame.addEventListener('load', function () {
        if (frame) frame.contentWindow.postMessage({ shellphone: 1, type: 'embed-ping' }, LODGE);
      });
      drawer.appendChild(frame);
      // A login page can't be shown in a frame, and says nothing: then the way in is the Lodge itself.
      wait = setTimeout(function () {
        hint('Still opening. You may be signed out of the Lodge: sign in there, then come back.', true);
        wait = setTimeout(function () {
          trouble('The chat did not open. Open the Lodge, sign in there if it asks, then come back and try again.', true);
        }, 7000);
      }, 3000);
    }
  }
  function show() {
    clearTimeout(guard); cover.hidden = true;
    drawer.hidden = false; open.hidden = true; sent = '';
    start(); tell(); (bar.hidden ? frame : close).focus();
    clearInterval(beat); beat = setInterval(tell, 500);
  }
  function hide(byTap) {
    if (ready && frame) frame.contentWindow.postMessage({ shellphone: 1, type: 'embed-hidden' }, LODGE);
    drawer.hidden = true; open.hidden = false; clearInterval(beat); clearTimeout(wait); if (!ready && frame) { frame.remove(); frame = null; }
    clearTimeout(guard); cover.hidden = !byTap;
    if (byTap) guard = setTimeout(function () { cover.hidden = true; }, 500);
    open.focus();
  }
  function resize(to) {
    big = to;
    drawer.className = 'drawer' + (big ? ' big' : '');
    arrow.setAttribute('d', big ? SMALLER : BIGGER);
    size.setAttribute('aria-label', big ? 'Make the chat smaller' : 'Make the chat bigger');
    try { localStorage.setItem(KEEP, big ? '1' : '0'); } catch (_e) { /* not remembered */ }
    fit();
    if (ready) frame.contentWindow.postMessage({ shellphone: 1, type: 'embed-size', big: big }, LODGE);
  }
  function fit() {  // the keyboard on a phone covers the bottom of the page, not the page's own height
    var vv = window.visualViewport, zoomed = vv && Math.abs(vv.scale - 1) > 0.05;
    var kb = vv && !zoomed ? Math.round(window.innerHeight - vv.height - vv.offsetTop) : 0;
    drawer.style.bottom = kb > 48 ? kb + 6 + 'px' : '';
    drawer.style.height = kb > 48 ? Math.max(200, Math.min(Math.round(vv.height) - 12, big ? 9999 : 420)) + 'px' : '';
  }

  function swallow(e) { e.preventDefault(); e.stopPropagation(); }
  ['pointerdown', 'pointerup', 'touchstart', 'touchmove', 'touchend', 'mousedown', 'mouseup', 'click', 'dblclick'].forEach(function (t) {
    cover.addEventListener(t, swallow, { passive: false });
  });
  window.addEventListener('message', function (e) {
    if (!frame || e.source !== frame.contentWindow || e.origin !== LODGE) return;
    var type = e.data && e.data.type;
    if (type === 'embed-close' && !drawer.hidden) hide(true);
    if (type === 'embed-expand') resize(Boolean(e.data.expanded));
    if (type !== 'embed-ready') return;
    clearTimeout(wait);
    if (root.activeElement) frame.focus();  // the bar's button had it, and the bar goes: the chat has its own
    ready = say.hidden = bar.hidden = true;
    sent = ''; resize(big); tell();
  });
  document.addEventListener('selectionchange', pick);
  document.addEventListener('pointerup', unpick, true);
  open.addEventListener('click', show);
  close.addEventListener('click', function () { hide(true); });
  size.addEventListener('click', function () { resize(!big); });
  resize(big);
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !drawer.hidden) hide(false); });
  if (window.visualViewport) ['resize', 'scroll'].forEach(function (t) { window.visualViewport.addEventListener(t, fit); });
}
