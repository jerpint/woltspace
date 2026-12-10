/* Always-on selection chat bubble for private wolt pages (#wolt-page-chat-host).
 * Renders quotes/replies via createElement + textContent only (zero HTML sinks); uses JSON POST for every API call.
 */
(function () {
  if (window.__woltPageChatMounted) return;
  var metaOff = document.querySelector('meta[name="wolt-page-chat"]');
  if (metaOff && String(metaOff.getAttribute('content') || '').trim().toLowerCase() === 'off') return;

  function canonicalPage(p) {
    if (!p || p.indexOf('/wolt/') !== 0) return '';
    var parts = p.split('/');
    if (parts.length < 4 || !/^[A-Za-z][A-Za-z0-9_-]*$/.test(parts[2])) return '';
    if (parts[3] === 'site') { if (parts.length === 4) p = '/wolt/' + parts[2] + '/site/'; }
    else if (parts[3] === '_') { if (parts.length < 5 || !parts[4]) p = '/wolt/' + parts[2] + '/_/about'; }
    else return '';
    return p.replace(/\/index\.html?$/, '/');
  }

  var pagePath = canonicalPage(location.pathname);
  if (!pagePath) return;
  window.__woltPageChatMounted = true;

  var ASSETS = '/static/wolt-shell/', me = document.currentScript && document.currentScript.src;
  var VER = me && me.indexOf('?') > 0 ? me.slice(me.indexOf('?')) : '';
  var EMOJI = { raccoon: '🦝', beaver: '🦫', otter: '🦦', wolf: '🐺', dog: '🐶', rodent: '🐿️', brain: '🐙' };
  var EXCLUDED = 'input, textarea, select, button, [contenteditable]:not([contenteditable="false"]), .wf, #wolt-shell-host, #wolt-inbox-host, #wolt-page-chat-host';
  var HEX32 = /^[0-9a-f]{32}$/, WORD_CH = /[A-Za-z0-9]/, ESC_CH = /^[!"#$%&'()*+,\-./:;<=>?@[\\\]^_`{|}~]$/, encoder = new TextEncoder();
  var MD_ATTRS = { 'class': 1, href: 1, target: 1, rel: 1 }, EM_TAG = { '**': 'strong', '__': 'strong', '*': 'em', '_': 'em', '~~': 'del' };

  function el(tag, attrs, kids) {
    var n = document.createElement(tag);
    for (var k in attrs || {}) {
      if (k === 'text') n.textContent = attrs[k];
      else if (k.slice(0, 2) === 'on') n.addEventListener(k.slice(2), attrs[k]);
      else n.setAttribute(k, attrs[k]);
    }
    (kids || []).forEach(function (c) { if (c) n.appendChild(c); });
    return n;
  }
  function mdEl(tag, attrs, text) {
    var n = document.createElement(tag);
    if (attrs) for (var k in attrs) if (MD_ATTRS[k]) n.setAttribute(k, attrs[k]);
    if (text !== undefined) n.appendChild(document.createTextNode(text));
    return n;
  }
  function isWs(ch) { return !ch || ch === ' ' || ch === '\t' || ch === '\n'; }
  function safeHref(raw) {
    var u = String(raw || '').trim();
    if (!u || /[\u0000-\u0020\u007f]/.test(u)) return null;
    if (u.charAt(0) === '/') return (u.charAt(1) === '/' || u.charAt(1) === '\\') ? null : { href: u, ext: false };
    if (!/^https?:\/\/[^\/\\\s]/i.test(u)) return null;
    try { var p = new URL(u); return (p.protocol === 'http:' || p.protocol === 'https:') && p.host ? { href: u, ext: true } : null; }
    catch (_e) { return null; }
  }
  function charRun(s, idx, ch) { var n = 0; while (s.charAt(idx + n) === ch) n++; return n; }
  function endOfCode(s, idx, bad) {
    var n = charRun(s, idx, '`');
    if (!n || bad[n]) return -1;
    for (var j = idx + n; j < s.length;) {
      if (s.charAt(j) !== '`') { j++; continue; }
      var m = charRun(s, j, '`');
      if (m === n) return j + n;
      j += m;
    }
    bad[n] = 1; return -1;
  }
  function stepOverCode(s, j, bad) { var ce = endOfCode(s, j, bad); return ce > 0 ? ce : j + charRun(s, j, '`'); }
  function parseLink(s, idx, bad, noClose) {
    if (noClose.lb) return null;
    for (var depth = 0, j = idx + 1, sawRb = false; j < s.length; j++) {
      var c = s.charAt(j);
      if (c === '\\' && j + 1 < s.length) { j++; continue; }
      if (c === '`') { j = stepOverCode(s, j, bad) - 1; continue; }
      if (c === '[') depth++;
      else if (c === ']') { sawRb = true; if (!depth) break; depth--; }
    }
    if (j >= s.length) { if (!sawRb) noClose.lb = 1; return null; }
    if (s.charAt(j + 1) !== '(') return null;
    var k = j + 2, pDepth = 0;
    while (s.charAt(k) === ' ' || s.charAt(k) === '\t') k++;
    for (var u0 = k; k < s.length; k++) {
      var u = s.charAt(k);
      if (u === '(') pDepth++;
      else if (u === ')') { if (!pDepth) break; pDepth--; }
      else if (u === ' ' || u === '\t' || u === '\n') break;
    }
    var u1 = k;
    while (s.charAt(k) === ' ' || s.charAt(k) === '\t') k++;
    return (k < s.length && s.charAt(k) === ')') ? { label: s.slice(idx + 1, j), rawUrl: s.slice(u0, u1), end: k + 1 } : null;
  }
  function findEmClose(s, start, tok, bad, noClose) {
    if (noClose[tok]) return -1;
    var ch = tok.charAt(0), len = tok.length;
    for (var j = start; j <= s.length - len;) {
      var c = s.charAt(j);
      if (c === '\\') { j += 2; continue; }
      if (c === '`') { j = stepOverCode(s, j, bad); continue; }
      if (c !== ch) { j++; continue; }
      var run = charRun(s, j, ch);
      if (len === 2 && run >= 2) {
        var k = j + run - 2;
        if (k > start && !isWs(s.charAt(k - 1)) && (ch !== '_' || !WORD_CH.test(s.charAt(k + 2)))) return k;
      } else if (len === 1 && run === 1 && !isWs(s.charAt(j - 1)) && (ch !== '_' || !WORD_CH.test(s.charAt(j + 1)))) return j;
      j += run;
    }
    noClose[tok] = 1; return -1;
  }
  function appendInline(parent, s, allowLinks, depth) {
    if (!s) return;
    if (depth > 8) { parent.appendChild(document.createTextNode(s)); return; }
    var buf = '', i = 0, bad = {}, noClose = {};
    function flush() { if (buf) { parent.appendChild(document.createTextNode(buf)); buf = ''; } }
    while (i < s.length) {
      var c = s.charAt(i);
      if (c === '\\' && i + 1 < s.length && ESC_CH.test(s.charAt(i + 1))) { buf += s.charAt(i + 1); i += 2; continue; }
      if (c === '`') {
        var ce = endOfCode(s, i, bad), tn = charRun(s, i, '`');
        if (ce > 0) {
          flush();
          var raw = s.slice(i + tn, ce - tn);
          if (raw.length >= 2 && raw.charAt(0) === ' ' && raw.charAt(raw.length - 1) === ' ' && raw.trim()) raw = raw.slice(1, -1);
          parent.appendChild(mdEl('code', null, raw)); i = ce;
        } else { buf += s.slice(i, i + tn); i += tn; }
        continue;
      }
      if (c === '[' && allowLinks) {
        var lk = parseLink(s, i, bad, noClose);
        if (lk) {
          var safe = safeHref(lk.rawUrl);
          if (safe) {
            flush();
            var a = mdEl('a', safe.ext ? { href: safe.href, rel: 'noopener noreferrer', target: '_blank' } : { href: safe.href, rel: 'noopener noreferrer' });
            appendInline(a, lk.label || safe.href, false, depth + 1);
            parent.appendChild(a);
          } else buf += s.slice(i, lk.end);
          i = lk.end; continue;
        }
      }
      if (c === '*' || c === '_' || c === '~') {
        var run = charRun(s, i, c), prev = i > 0 ? s.charAt(i - 1) : '';
        if (!isWs(s.charAt(i + run)) && (c !== '_' || !WORD_CH.test(prev)) && (c === '~' ? run === 2 : run <= 3)) {
          var tok = run >= 2 ? (c + c) : c, close = findEmClose(s, i + tok.length, tok, bad, noClose);
          if (close < 0 && tok.length === 2 && c !== '~') { buf += c; i++; continue; }
          if (close >= 0) {
            flush();
            var node = mdEl(EM_TAG[tok]);
            appendInline(node, s.slice(i + tok.length, close), allowLinks, depth + 1);
            parent.appendChild(node); i = close + tok.length; continue;
          }
        }
        buf += s.slice(i, i + run); i += run; continue;
      }
      buf += c; i++;
    }
    flush();
  }
  function isHr(line) {
    if (!/^ {0,3}\S/.test(line)) return false;
    var s = line.trim(), c = s.charAt(0), n = 0;
    if (s.length < 3 || (c !== '-' && c !== '*' && c !== '_')) return false;
    for (var i = 0; i < s.length; i++) if (s.charAt(i) === c) n++; else if (s.charAt(i) !== ' ' && s.charAt(i) !== '\t') return false;
    return n >= 3;
  }
  function openFence(line) {
    var m = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line);
    return (!m || (m[1].charAt(0) === '`' && m[2].indexOf('`') >= 0)) ? null : { ch: m[1].charAt(0), len: m[1].length };
  }
  function isCloseFence(line, f) {
    var p = Math.min(3, charRun(line, 0, ' '));
    if (line.charAt(p) === ' ') return false;
    var n = charRun(line, p, f.ch);
    return n >= f.len && /^[ \t]*$/.test(line.slice(p + n));
  }
  function matchHeading(line) { return /^ {0,3}(#{1,6})(?:[ \t]+|$)(.*)$/.exec(line); }
  function matchList(line) {
    if (isHr(line)) return null;
    var u = /^ {0,3}[-*+][ \t]+(.*)$/.exec(line);
    if (u) return { type: 'ul', text: u[1] };
    var o = /^ {0,3}\d{1,9}[.)][ \t]+(.*)$/.exec(line);
    return o ? { type: 'ol', text: o[1] } : null;
  }
  function isBlockStart(l) { return !!(openFence(l) || matchHeading(l) || isHr(l) || /^ {0,3}>/.test(l) || matchList(l)); }
  function appendLines(elNode, arr) {
    for (var k = 0; k < arr.length; k++) { if (k > 0) elNode.appendChild(mdEl('br')); appendInline(elNode, arr[k], true, 0); }
  }
  function renderBlocks(lines, box, depth) {
    for (var i = 0; i < lines.length;) {
      var line = lines[i];
      if (!line.trim()) { i++; continue; }
      var fence = openFence(line);
      if (fence) {
        var code = []; i++;
        while (i < lines.length && !isCloseFence(lines[i], fence)) code.push(lines[i++]);
        if (i < lines.length) i++;
        var pre = mdEl('pre'); pre.appendChild(mdEl('code', null, code.join('\n'))); box.appendChild(pre);
        continue;
      }
      var hm = matchHeading(line);
      if (hm) {
        var h = mdEl('h' + hm[1].length);
        appendInline(h, hm[2].replace(/[ \t]+#+[ \t]*$/, '').trim(), true, 0);
        box.appendChild(h); i++; continue;
      }
      if (isHr(line)) { box.appendChild(mdEl('hr')); i++; continue; }
      if (/^ {0,3}>/.test(line)) {
        var q = [], bq = mdEl('blockquote');
        while (i < lines.length && /^ {0,3}>/.test(lines[i])) q.push(lines[i++].replace(/^ {0,3}> ?/, ''));
        if (depth < 4) renderBlocks(q, bq, depth + 1);
        else { var qp = mdEl('p'); appendLines(qp, q); bq.appendChild(qp); }
        box.appendChild(bq); continue;
      }
      var lm = matchList(line);
      if (lm) {
        var list = mdEl(lm.type);
        while (i < lines.length) {
          var cur = matchList(lines[i]);
          if (!cur || cur.type !== lm.type) break;
          var liText = [cur.text], sub = []; i++;
          while (i < lines.length) {
            var nl = lines[i];
            if (!nl.trim()) {
              var nxt = i + 1 < lines.length ? matchList(lines[i + 1]) : null;
              if (nxt && nxt.type === lm.type) i++;
              break;
            }
            if (openFence(nl) || matchHeading(nl) || isHr(nl) || /^ {0,3}>/.test(nl)) break;
            if (/^(?: {2,}|\t)(?:[-*+]|\d{1,9}[.)])[ \t]+/.test(nl)) {
              while (i < lines.length && /^(?: {2,}|\t|\s*$)/.test(lines[i])) {
                if (!lines[i].trim()) {
                  if (i + 1 < lines.length && /^(?: {2,}|\t)\S/.test(lines[i + 1])) { sub.push(''); i++; continue; }
                  break;
                }
                sub.push(lines[i++].replace(/^(?:  |\t)/, ''));
              }
              break;
            }
            if (matchList(nl)) break;
            liText.push(nl.trim()); i++;
          }
          var li = mdEl('li'); appendLines(li, liText);
          if (sub.length && depth < 4) renderBlocks(sub, li, depth + 1);
          list.appendChild(li);
        }
        box.appendChild(list); continue;
      }
      var para = [line]; i++;
      while (i < lines.length && lines[i].trim() && !isBlockStart(lines[i])) para.push(lines[i++]);
      var p = mdEl('p'); appendLines(p, para); box.appendChild(p);
    }
  }
  function renderMarkdown(src) {
    var box = mdEl('div', { 'class': 'pc-bubble pc-md' }), raw = String(src || '');
    renderBlocks(raw.replace(/\r\n?/g, '\n').split('\n'), box, 0);
    if (!box.childNodes.length && raw) box.appendChild(document.createTextNode(raw));
    return box;
  }
  function utf8Len(s) { return encoder.encode(s).length; }
  function clampUtf8(s, cap) {
    if (utf8Len(s) <= cap) return s;
    var out = '', used = 0, limit = cap - 3;
    Array.from(s).some(function (ch) {
      var b = utf8Len(ch);
      if (used + b > limit) return true;
      out += ch; used += b; return false;
    });
    return out + '…';
  }
  function hex32() {
    var buf = new Uint8Array(16), s = '';
    crypto.getRandomValues(buf);
    for (var i = 0; i < 16; i++) s += (buf[i] < 16 ? '0' : '') + buf[i].toString(16);
    return s;
  }
  function isMobile() { return window.innerWidth <= 640 || !!(window.matchMedia && window.matchMedia('(pointer: coarse)').matches); }
  function safeTok(v, fb) { return (typeof v === 'string' && v.trim() && !/[{};<>]/.test(v)) ? v.trim() : fb; }
  function postJson(url, body) {
    return fetch(url, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      cache: 'no-store', credentials: 'same-origin', body: JSON.stringify(body)
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (!r.ok) {
          var e = new Error(d.message || d.error || ('HTTP ' + r.status));
          e.status = r.status; e.code = d.error || ''; e.retryAfter = r.headers.get('Retry-After') || '';
          throw e;
        }
        return d;
      });
    });
  }

  function boot() {
    var m = window.__WOLT_PAGE_CHAT__ || window.__WOLT_SHELL__ || {};
    var w = m.wolt || {}, site = m.site || {}, t = site.tokens || {};
    var woltName = w.name || pagePath.split('/')[2];
    var title = site.title || w.display_name || w.name || woltName;
    var emoji = t.emoji || EMOJI[w.type] || w.emoji || '💬';
    var storeKey = 'wolt_page_chat:' + woltName + ':' + pagePath;

    var themed = safeTok(t.bg, '') && safeTok(t.ink, '');
    var bg = themed ? safeTok(t.bg, '#17191f') : '#17191f', ink = themed ? safeTok(t.ink, '#f2efe9') : '#f2efe9';
    var vars = ':host{all:initial;' + (themed ? '' : 'color-scheme:dark;') + '--pc-kb:0px;--pc-accent:' + safeTok(t.accent, '#e06d3b') + ';--pc-bg:' + bg +
      ';--pc-surface:' + (themed ? 'color-mix(in srgb,' + ink + ' 7%,' + bg + ')' : '#20242d') +
      ';--pc-input:' + (themed ? 'color-mix(in srgb,' + ink + ' 4%,' + bg + ')' : '#101318') +
      ';--pc-ink:' + ink + ';--pc-muted:' + safeTok(t.muted, '#9ca3af') + ';--pc-line:' + safeTok(t.line, 'rgba(255,255,255,.14)') +
      ';--pc-body:' + safeTok(t.body_font, '"DM Sans",system-ui,-apple-system,"Segoe UI",sans-serif') + ';}:host([hidden]),[hidden]{display:none!important}';

    var host = el('div', { id: 'wolt-page-chat-host' });
    host.style.visibility = 'hidden';
    document.body.appendChild(host);
    var root = host.attachShadow({ mode: 'open' });
    var css = el('link', { rel: 'stylesheet', href: ASSETS + 'page-chat.css' + VER });
    css.addEventListener('load', function () { host.style.visibility = ''; });
    css.addEventListener('error', function () { host.style.visibility = ''; });
    root.append(el('style', { text: vars }), css);

    var thread = null, messages = [], waiting = false, isOpen = false, draftQuote = '', pendingSubId = '', errorNote = '';
    var savedThreadId = '', seenMsgId = 0, renderedSig = '', pollTimer = null, pollAnchor = 0, pollTimedOut = false, initialLoaded = false;
    var frozen = null, selTimer = null, dragging = false, sending = false;

    function loadSaved() {
      try {
        var s = JSON.parse(sessionStorage.getItem(storeKey) || 'null');
        if (!s || typeof s !== 'object') return null;
        return {
          open: s.open === true,
          threadId: (typeof s.threadId === 'string' && HEX32.test(s.threadId)) ? s.threadId : '',
          draftQuote: typeof s.draftQuote === 'string' ? clampUtf8(s.draftQuote, 2048) : '',
          draftText: typeof s.draftText === 'string' ? clampUtf8(s.draftText, 4096) : '',
          seenMsgId: (typeof s.seenMsgId === 'number' && s.seenMsgId > 0) ? Math.floor(s.seenMsgId) : 0
        };
      } catch (_e) { return null; }
    }
    function saveState() {
      try {
        sessionStorage.setItem(storeKey, JSON.stringify({
          open: isOpen, threadId: thread ? thread.id : savedThreadId,
          draftQuote: draftQuote, draftText: input.value, seenMsgId: seenMsgId
        }));
      } catch (_e) {}
    }

    var chip = el('button', {
      type: 'button', class: 'pc-chip', hidden: '', 'aria-label': 'Ask ' + title + ' about selection', text: '💬 Ask ' + title,
      onpointerdown: function (e) { e.preventDefault(); e.stopPropagation(); if (frozen && frozen.quote) openDraft(frozen.quote); },
      onclick: function (e) { e.preventDefault(); if (frozen && frozen.quote) openDraft(frozen.quote); }
    });
    var pillDot = el('span', { class: 'pc-dot', hidden: '' }), pillLabel = el('span', { text: 'Chat' });
    var pill = el('button', {
      type: 'button', class: 'pc-pill', hidden: '', 'aria-label': 'Open ' + title + ' page chat',
      onclick: function () { isOpen = true; draftQuote = ''; markSeen(); saveState(); render(); }
    }, [el('span', { text: '💬' }), pillLabel, pillDot]);
    var backBtn = el('button', {
      type: 'button', class: 'pc-icon-btn', hidden: '', text: '← Thread',
      onclick: function () { draftQuote = ''; pendingSubId = ''; errorNote = ''; saveState(); render(); }
    });
    var minBtn = el('button', { type: 'button', class: 'pc-icon-btn', 'aria-label': 'Minimize page chat', text: '—', onclick: minimize });
    var quoteBox = el('div', { class: 'pc-quote' }), msgList = el('div', { class: 'pc-msgs', role: 'log', 'aria-live': 'polite' });
    var statusText = el('span', { class: 'pc-status-text' });
    var refreshBtn = el('button', {
      type: 'button', class: 'pc-link-btn', text: 'Refresh',
      onclick: function () { errorNote = ''; pollTimedOut = false; pollAnchor = Date.now(); fetchState(true); }
    });
    var statusBar = el('div', { class: 'pc-status-bar', hidden: '' }, [statusText, refreshBtn]);
    var input = el('textarea', {
      class: 'pc-input', rows: '1', placeholder: 'Ask ' + title + '…', 'aria-label': 'Message ' + title,
      oninput: function () { pendingSubId = ''; autoGrow(); saveState(); updateSendBtn(); },
      onkeydown: function (e) { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); submitForm(); } }
    });
    var sendBtn = el('button', { type: 'button', class: 'pc-send', 'aria-label': 'Send question', text: '↑', onclick: submitForm });
    var card = el('section', { class: 'pc-card', role: 'dialog', 'aria-label': title + ' page chat', hidden: '' }, [
      el('header', { class: 'pc-head' }, [
        el('div', { class: 'pc-who' }, [el('span', { text: emoji }), el('span', { class: 'pc-title', text: title })]),
        el('div', { class: 'pc-actions' }, [backBtn, minBtn])
      ]),
      quoteBox, msgList, statusBar, el('div', { class: 'pc-form' }, [input, sendBtn])
    ]);
    root.append(chip, pill, card);

    function autoGrow() { input.style.height = 'auto'; input.style.height = Math.min(108, Math.max(38, input.scrollHeight)) + 'px'; }
    function updateSendBtn() { sendBtn.disabled = sending || !input.value.trim(); }
    function latestWoltId() { for (var i = messages.length - 1; i >= 0; i--) if (messages[i].role === 'wolt') return messages[i].id; return 0; }
    function latestOwnerMsg() { for (var i = messages.length - 1; i >= 0; i--) if (messages[i].role === 'owner') return messages[i]; return null; }
    function markSeen() { var wid = latestWoltId(); if (wid > seenMsgId) seenMsgId = wid; }
    function openDraft(q) { draftQuote = q; pendingSubId = ''; errorNote = ''; isOpen = true; chip.hidden = true; saveState(); render(); input.focus(); }
    function minimize() { isOpen = false; if (!thread) draftQuote = ''; saveState(); render(); }

    function renderStatus(inDraft) {
      if (errorNote) {
        statusBar.hidden = false; statusBar.setAttribute('data-err', '1');
        statusText.textContent = errorNote; refreshBtn.hidden = !thread;
        return;
      }
      statusBar.removeAttribute('data-err');
      if (inDraft || !thread || !waiting) { statusBar.hidden = true; return; }
      statusBar.hidden = false; refreshBtn.hidden = false;
      var own = latestOwnerMsg(), st = own ? own.inbox_state : null, elapsed = pollAnchor ? (Date.now() - pollAnchor) : 0;
      if (pollTimedOut) statusText.textContent = 'Still waiting — tap Refresh to check.';
      else if (st === 'queued') statusText.textContent = 'Queued in inbox…';
      else if (st === 'claimed') statusText.textContent = 'Reading…';
      else if (elapsed > 150000) statusText.textContent = 'Delivered to inbox — no reply here yet.';
      else statusText.textContent = 'Thinking…';
    }

    function render() {
      var inDraft = !!draftQuote, activeQuote = inDraft ? draftQuote : (thread ? thread.quote : '');
      var showCard = isOpen && (inDraft || !!thread);
      card.hidden = !showCard;
      pill.hidden = showCard || !thread || (!chip.hidden && isMobile());
      if (!pill.hidden && thread) {
        var unread = latestWoltId() > seenMsgId;
        pillDot.hidden = !unread;
        pillLabel.textContent = unread ? '1 new' : (waiting ? 'Thinking…' : title);
      }
      if (!showCard) return;
      markSeen();
      backBtn.hidden = !(inDraft && thread);
      quoteBox.hidden = !activeQuote;
      quoteBox.textContent = activeQuote ? '“' + activeQuote + '”' : '';
      input.placeholder = inDraft ? ('Ask ' + title + ' about this selection…') : ('Ask ' + title + ' a follow-up…');
      var sig = inDraft ? ('draft:' + draftQuote) : ((thread ? thread.id : '') + ':' + messages.length + ':' + (messages.length ? messages[messages.length - 1].id : 0));
      if (sig !== renderedSig) {
        renderedSig = sig;
        msgList.replaceChildren();
        if (inDraft) msgList.appendChild(el('p', { class: 'pc-empty', text: 'New thread on this passage.' }));
        else messages.forEach(function (msg) {
          var own = msg.role === 'owner';
          msgList.appendChild(el('div', { class: 'pc-msg ' + (own ? 'pc-msg-owner' : 'pc-msg-wolt') }, [
            el('div', { class: 'pc-author', text: own ? 'You' : (emoji + ' ' + title) }),
            own ? el('div', { class: 'pc-bubble', text: msg.text }) : renderMarkdown(msg.text)
          ]));
        });
        msgList.scrollTop = msgList.scrollHeight;
      }
      renderStatus(inDraft);
      updateSendBtn();
    }

    function clearPoll() { if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; } }
    function schedulePoll() {
      clearPoll();
      if (!thread || !waiting || pollTimedOut || document.visibilityState === 'hidden') return;
      if (!pollAnchor) {
        var own = latestOwnerMsg();
        pollAnchor = Math.min(Date.now(), (own && own.created_at) ? (own.created_at * 1000) : Date.now());
      }
      var elapsed = Date.now() - pollAnchor;
      if (elapsed >= 600000) { pollTimedOut = true; renderStatus(!!draftQuote); return; }
      pollTimer = setTimeout(function () { fetchState(false); }, elapsed < 30000 ? 2000 : (elapsed < 120000 ? 5000 : 15000));
    }
    function mergeMessages(incoming, full) {
      if (full) { messages = incoming.slice(); return; }
      var byId = {};
      messages.forEach(function (x, i) { byId[x.id] = i; });
      incoming.forEach(function (x) { if (byId[x.id] !== undefined) messages[byId[x.id]] = x; else { byId[x.id] = messages.length; messages.push(x); } });
    }
    function fetchState(full) {
      clearPoll();
      var payload = { page: pagePath }, tid = thread ? thread.id : savedThreadId;
      if (tid && HEX32.test(tid)) payload.thread_id = tid;
      if (!full && thread && messages.length) payload.since = latestWoltId();
      return postJson('/api/page-chat/state', payload).then(function (d) {
        initialLoaded = true; errorNote = '';
        if (!d.thread) { thread = null; messages = []; waiting = false; savedThreadId = ''; }
        else {
          var changed = !thread || thread.id !== d.thread.id;
          thread = d.thread; savedThreadId = d.thread.id;
          mergeMessages(d.messages || [], full || changed);
          var wasWaiting = waiting;
          waiting = !!d.waiting;
          if (!waiting) { pollAnchor = 0; pollTimedOut = false; }
          else if (!wasWaiting && !pollAnchor) {
            var own = latestOwnerMsg();
            pollAnchor = (own && own.created_at) ? Math.min(Date.now(), own.created_at * 1000) : Date.now();
          }
          if ((isOpen && !draftQuote) || (seenMsgId === 0 && !waiting)) markSeen();
        }
        saveState(); render(); schedulePoll();
      }).catch(function (err) {
        initialLoaded = true;
        if (err.code === 'thread_not_found' && (savedThreadId || thread)) {
          thread = null; savedThreadId = ''; messages = []; waiting = false; saveState();
          return fetchState(true);
        }
        if (err.code === 'page_chat_unavailable') { host.hidden = true; return; }
        errorNote = 'Could not sync (' + err.message + ').'; render();
      });
    }
    function submitForm() {
      var text = input.value.trim(), inDraft = !!draftQuote;
      if (!text || sending || (!inDraft && !thread)) return;
      if (utf8Len(text) > 4096) { errorNote = 'Message exceeds 4 KiB limit.'; renderStatus(inDraft); return; }
      if (!pendingSubId) pendingSubId = hex32();
      sending = true; errorNote = ''; updateSendBtn();
      var req = inDraft
        ? postJson('/api/page-chat/threads', { page: pagePath, quote: draftQuote, text: text, submission_id: pendingSubId })
        : postJson('/api/page-chat/threads/' + thread.id + '/messages', { page: pagePath, text: text, submission_id: pendingSubId });
      req.then(function (d) {
        sending = false; pendingSubId = ''; input.value = ''; autoGrow();
        thread = d.thread; savedThreadId = d.thread.id;
        if (inDraft) { messages = [d.message]; draftQuote = ''; } else mergeMessages([d.message], false);
        waiting = true; pollTimedOut = false; pollAnchor = Date.now(); isOpen = true;
        saveState(); render(); schedulePoll();
      }).catch(function (err) {
        sending = false;
        errorNote = err.code === 'rate_limited' ? ('Too many messages — retry in ' + (err.retryAfter || '60') + 's.')
          : err.code === 'thread_full' ? 'Thread reached 50 messages — highlight text to start a new thread.'
          : (err.message || 'Send failed.');
        renderStatus(inDraft); updateSendBtn();
      });
    }

    function nodeAllowed(node) {
      var n = node && (node.nodeType === 1 ? node : node.parentElement);
      return !!(n && document.body && document.body.contains(n) && !n.closest(EXCLUDED));
    }
    function readSelection() {
      var ae = document.activeElement;
      if (ae && ae !== document.body && ae !== document.documentElement && !nodeAllowed(ae)) return null;
      var sel = window.getSelection ? window.getSelection() : null;
      if (!sel || sel.isCollapsed || sel.rangeCount < 1) return null;
      var range = sel.getRangeAt(0);
      if (!nodeAllowed(sel.anchorNode) || !nodeAllowed(sel.focusNode) || !nodeAllowed(range.commonAncestorContainer)) return null;
      var text = String(sel.toString() || '').trim();
      if (text.length < 2) return null;
      var rect = range.getBoundingClientRect();
      if (!rect || (!rect.width && !rect.height)) {
        var rs = range.getClientRects();
        for (var i = 0; i < rs.length; i++) if (rs[i].width > 0 || rs[i].height > 0) { rect = rs[i]; break; }
      }
      return (!rect || (!rect.width && !rect.height)) ? null : { quote: clampUtf8(text, 2048), rect: rect };
    }
    function updateSelectionChip() {
      if (dragging) return;
      var snap = readSelection();
      if (!snap) { var was = !chip.hidden; chip.hidden = true; frozen = null; if (was) render(); return; }
      frozen = snap;
      if (isMobile()) {
        chip.setAttribute('data-mobile', '1'); chip.style.left = ''; chip.style.top = '';
        if (!card.hidden) {
          var cr = card.getBoundingClientRect();
          var lift = Math.min(window.innerHeight - 48, Math.max(60, Math.round(window.innerHeight - cr.top + 8)));
          chip.style.setProperty('--pc-chip-bottom', lift + 'px');
        } else chip.style.removeProperty('--pc-chip-bottom');
        chip.hidden = false; render(); return;
      }
      chip.style.removeProperty('--pc-chip-bottom');
      chip.removeAttribute('data-mobile'); chip.hidden = false;
      var cw = chip.offsetWidth || 136, ch = chip.offsetHeight || 32;
      var top = snap.rect.top >= 56 ? (snap.rect.top - ch - 10) : (snap.rect.bottom + 10);
      var left = snap.rect.left + (snap.rect.width / 2) - (cw / 2);
      chip.style.top = Math.max(12, Math.min(window.innerHeight - ch - 64, Math.round(top))) + 'px';
      chip.style.left = Math.max(12, Math.min(window.innerWidth - cw - 12, Math.round(left))) + 'px';
    }
    function scheduleSelectionCheck() { if (selTimer) clearTimeout(selTimer); selTimer = setTimeout(updateSelectionChip, 90); }
    function endDrag() { if (!dragging) return; dragging = false; scheduleSelectionCheck(); }

    document.addEventListener('selectionchange', scheduleSelectionCheck);
    document.addEventListener('pointerdown', function (e) {
      if (e.composedPath && e.composedPath().indexOf(host) >= 0) return;
      if (e.pointerType === 'mouse' && e.button === 0) dragging = true;
    });
    window.addEventListener('pointerup', endDrag, true);
    window.addEventListener('mouseup', endDrag, true);
    window.addEventListener('pointercancel', endDrag, true);
    window.addEventListener('blur', endDrag);
    document.addEventListener('keyup', scheduleSelectionCheck);
    window.addEventListener('scroll', function () { if (!chip.hidden && !isMobile()) updateSelectionChip(); }, { passive: true });
    window.addEventListener('resize', function () { if (!chip.hidden) updateSelectionChip(); render(); });
    document.addEventListener('keydown', function (e) {
      if (e.key !== 'Escape' || !isOpen) return;
      var sh = document.getElementById('wolt-shell-host'), ih = document.getElementById('wolt-inbox-host');
      if ((sh && sh.hasAttribute('data-open')) || (ih && ih.hasAttribute('data-open'))) return;
      minimize();
    });
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'hidden') { clearPoll(); return; }
      if (!initialLoaded) fetchState(true); else if (thread && waiting && !pollTimedOut) fetchState(false);
    });
    if (window.visualViewport) {
      var syncVv = function () {
        var vv = window.visualViewport, kb = Math.max(0, Math.round(window.innerHeight - vv.height - vv.offsetTop));
        if (kb > 48) { host.setAttribute('data-kb', '1'); host.style.setProperty('--pc-kb', kb + 'px'); }
        else { host.removeAttribute('data-kb'); host.style.setProperty('--pc-kb', '0px'); }
      };
      window.visualViewport.addEventListener('resize', syncVv);
      window.visualViewport.addEventListener('scroll', syncVv);
    }

    var saved = loadSaved();
    if (saved) {
      isOpen = saved.open; savedThreadId = saved.threadId; draftQuote = saved.draftQuote; seenMsgId = saved.seenMsgId;
      if (saved.draftText) { input.value = saved.draftText; autoGrow(); }
      if (isOpen && draftQuote) render();
    }
    if (document.visibilityState !== 'hidden') fetchState(true);
  }

  if (document.body) boot();
  else document.addEventListener('DOMContentLoaded', boot);
})();
