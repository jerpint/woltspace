/* Always-on selection chat bubble for private wolt pages (#wolt-page-chat-host).
 * Renders quotes via textContent and replies via safe DOM nodes; uses JSON POST for every API call.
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
  var HEX32 = /^[0-9a-f]{32}$/, encoder = new TextEncoder();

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
  function isWordCh(ch) { return !!ch && /[A-Za-z0-9]/.test(ch); }
  function isSpaceCh(ch) { return ch === ' ' || ch === '\t' || ch === '\n'; }

  function safeLinkHref(raw) {
    if (typeof raw !== 'string') return '';
    var u = raw.trim();
    if (!u || /[\u0000-\u0020\u007f]/.test(u)) return '';
    if (u.charAt(0) === '/') {
      if (u.length > 1 && (u.charAt(1) === '/' || u.charAt(1) === '\\')) return '';
      try {
        var rel = new URL(u, 'https://lodge.invalid');
        if (rel.origin === 'https://lodge.invalid' && rel.pathname.charAt(0) === '/') return u;
      } catch (_e) {}
      return '';
    }
    if (/^https?:\/\//i.test(u)) {
      try {
        var abs = new URL(u);
        if ((abs.protocol === 'http:' || abs.protocol === 'https:') && abs.hostname) return abs.href;
      } catch (_e) {}
    }
    return '';
  }

  function parseLinkDest(raw) {
    var s = raw.trim(), urlPart = s, linkTitle = '';
    if (!s) return null;
    if (s.charAt(0) === '<' && s.charAt(s.length - 1) === '>') urlPart = s.slice(1, -1);
    else {
      var sp = s.search(/[ \t]/);
      if (sp > 0) {
        var rest = s.slice(sp).trim(), q = rest.charAt(0);
        if (rest.length >= 2 && (q === '"' || q === "'") && rest.charAt(rest.length - 1) === q) {
          urlPart = s.slice(0, sp); linkTitle = rest.slice(1, -1);
        }
      }
    }
    var href = safeLinkHref(urlPart);
    return href ? { href: href, title: linkTitle } : null;
  }

  function appendInline(parent, text, depth, inLink) {
    var n = text.length;
    if (!n) return;
    if (depth > 4) { parent.appendChild(document.createTextNode(text)); return; }
    var buf = '', i = 0, dead = {}, noParenLineEnd = -1;
    function flush() { if (buf) { parent.appendChild(document.createTextNode(buf)); buf = ''; } }
    function findBackticks(from, tk) {
      var key = '`' + tk;
      if (dead[key]) return -1;
      for (var j = from; j < n;) {
        if (text.charAt(j) === '`') {
          var run = 1;
          while (j + run < n && text.charAt(j + run) === '`') run++;
          if (run === tk) return j;
          j += run;
        } else j++;
      }
      dead[key] = true; return -1;
    }
    function findDelim(from, delim, validClose) {
      if (dead[delim]) return -1;
      for (var dlen = delim.length, j = from; j <= n - dlen; j++) {
        var c = text.charAt(j);
        if (c === '\\') { j++; continue; }
        if (c === '`') {
          var tk = 1;
          while (j + tk < n && text.charAt(j + tk) === '`') tk++;
          var endTk = tk <= 3 ? findBackticks(j + tk, tk) : -1;
          j = (endTk >= 0 ? endTk + tk : j + tk) - 1;
          continue;
        }
        if (text.slice(j, j + dlen) === delim) {
          if (dlen === 1 && (delim === '*' || delim === '_') && j + 1 < n && text.charAt(j + 1) === delim) { j++; continue; }
          if (delim === '**') { while (j + 2 < n && text.charAt(j + 2) === '*') j++; }
          if (!validClose || validClose(j)) return j;
        }
      }
      dead[delim] = true; return -1;
    }

    while (i < n) {
      var ch = text.charAt(i);
      if (ch === '\n') { flush(); parent.appendChild(document.createElement('br')); i++; continue; }
      if (ch === '\\' && i + 1 < n && /[\\`*_{}\[\]()#+\-.!~|<>]/.test(text.charAt(i + 1))) { buf += text.charAt(i + 1); i += 2; continue; }
      if (ch === '`') {
        var ticks = 1;
        while (i + ticks < n && text.charAt(i + ticks) === '`') ticks++;
        var closeTick = ticks <= 3 ? findBackticks(i + ticks, ticks) : -1;
        if (closeTick >= 0) {
          flush();
          var rawCode = text.slice(i + ticks, closeTick).replace(/\n/g, ' ');
          if (rawCode.length >= 2 && rawCode.charAt(0) === ' ' && rawCode.charAt(rawCode.length - 1) === ' ' && /[^ ]/.test(rawCode)) rawCode = rawCode.slice(1, -1);
          parent.appendChild(el('code', { text: rawCode }));
          i = closeTick + ticks; continue;
        }
        buf += text.slice(i, i + ticks); i += ticks; continue;
      }
      if (ch === '[' && !inLink) {
        var lb = i + 1, closeB = -1;
        while (lb < n) {
          var lc = text.charAt(lb);
          if (lc === '\n' || lc === '[') break;
          if (lc === '\\') { lb += 2; continue; }
          if (lc === '`') {
            var ltk = 1;
            while (lb + ltk < n && text.charAt(lb + ltk) === '`') ltk++;
            var lend = ltk <= 3 ? findBackticks(lb + ltk, ltk) : -1;
            lb = lend >= 0 ? lend + ltk : lb + ltk; continue;
          }
          if (lc === ']') { closeB = lb; break; }
          lb++;
        }
        if (closeB > i + 1 && closeB + 1 < n && text.charAt(closeB + 1) === '(' && closeB + 2 > noParenLineEnd) {
          var kp = closeB + 2, parens = 0, closeP = -1, hitNl = false;
          while (kp < n && kp - (closeB + 2) <= 2048) {
            var pc = text.charAt(kp);
            if (pc === '\n') { hitNl = true; break; }
            if (pc === '\\' && kp + 1 < n) { kp += 2; continue; }
            if (pc === '(') parens++;
            else if (pc === ')') { if (parens === 0) { closeP = kp; break; } parens--; }
            kp++;
          }
          if (closeP < 0 && !hitNl && kp >= n) noParenLineEnd = n;
          if (closeP > closeB + 2) {
            var dest = parseLinkDest(text.slice(closeB + 2, closeP));
            if (dest) {
              flush();
              var aAttrs = { href: dest.href, target: '_blank', rel: 'noopener noreferrer' };
              if (dest.title) aAttrs.title = dest.title;
              var linkNode = el('a', aAttrs);
              appendInline(linkNode, text.slice(i + 1, closeB), depth + 1, true);
              parent.appendChild(linkNode); i = closeP + 1; continue;
            }
          }
        }
        buf += '['; i++; continue;
      }
      if (ch === '~' && text.charAt(i + 1) === '~') {
        var trun = 2;
        while (i + trun < n && text.charAt(i + trun) === '~') trun++;
        if (trun === 2 && !isSpaceCh(text.charAt(i + 2))) {
          var endDel = findDelim(i + 2, '~~', function (p) { return !isSpaceCh(text.charAt(p - 1)); });
          if (endDel > i + 2) {
            flush(); var delNode = el('del');
            appendInline(delNode, text.slice(i + 2, endDel), depth + 1, inLink);
            parent.appendChild(delNode); i = endDel + 2; continue;
          }
        }
        buf += text.slice(i, i + trun); i += trun; continue;
      }
      if (ch === '*' || ch === '_') {
        var mrun = 1;
        while (i + mrun < n && text.charAt(i + mrun) === ch) mrun++;
        if (mrun >= 4) { buf += text.slice(i, i + mrun); i += mrun; continue; }
        var wordOkOpen = ch !== '_' || !isWordCh(i > 0 ? text.charAt(i - 1) : '');
        if ((mrun === 2 || mrun === 3) && wordOkOpen && i + 2 < n && !isSpaceCh(text.charAt(i + 2))) {
          var endStrong = findDelim(i + 2, ch + ch, function (p) {
            return !isSpaceCh(text.charAt(p - 1)) && (ch !== '_' || !isWordCh(text.charAt(p + 2)));
          });
          if (endStrong > i + 2) {
            flush(); var stNode = el('strong');
            appendInline(stNode, text.slice(i + 2, endStrong), depth + 1, inLink);
            parent.appendChild(stNode); i = endStrong + 2; continue;
          }
        }
        if (mrun === 1 && wordOkOpen && i + 1 < n && !isSpaceCh(text.charAt(i + 1))) {
          var endEm = findDelim(i + 1, ch, function (p) {
            return !isSpaceCh(text.charAt(p - 1)) && (ch !== '_' || !isWordCh(text.charAt(p + 1)));
          });
          if (endEm > i + 1) {
            flush(); var emNode = el('em');
            appendInline(emNode, text.slice(i + 1, endEm), depth + 1, inLink);
            parent.appendChild(emNode); i = endEm + 1; continue;
          }
        }
        buf += text.slice(i, i + mrun); i += mrun; continue;
      }
      buf += ch; i++;
    }
    flush();
  }

  function isHrLine(line) {
    var m = /^ {0,3}([-*_])[ \t\-*_]*$/.exec(line);
    if (!m) return false;
    var c = m[1], s = line.replace(/[ \t]/g, '');
    if (s.length < 3) return false;
    for (var i = 0; i < s.length; i++) if (s.charAt(i) !== c) return false;
    return true;
  }
  function matchFenceOpen(line) {
    var m = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line);
    if (!m || (m[1].charAt(0) === '`' && m[2].indexOf('`') >= 0)) return null;
    var lang = m[2].trim().split(/\s+/)[0] || '';
    return { ch: m[1].charAt(0), len: m[1].length, lang: /^[A-Za-z0-9_+#.-]{1,24}$/.test(lang) ? lang : '' };
  }
  function isFenceClose(line, fc, flen) {
    var m = /^ {0,3}(`{3,}|~{3,})[ \t]*$/.exec(line);
    return !!(m && m[1].charAt(0) === fc && m[1].length >= flen);
  }
  function matchHeading(line) {
    var m = /^ {0,3}(#{1,6})(?:[ \t]+(.*))?$/.exec(line);
    return m ? { level: m[1].length, text: (m[2] || '').replace(/[ \t]+#+[ \t]*$/, '').trim() } : null;
  }
  function matchListLine(line) {
    if (isHrLine(line)) return null;
    var mu = /^( {0,6})[-*+][ \t]+(.*)$/.exec(line);
    if (mu) return { type: 'ul', indent: mu[1].length, start: 1, text: mu[2] };
    var mo = /^( {0,6})(\d{1,9})[.)][ \t]+(.*)$/.exec(line);
    return mo ? { type: 'ol', indent: mo[1].length, start: parseInt(mo[2], 10), text: mo[3] } : null;
  }
  function splitPipeRow(line) {
    var s = line.trim();
    if (s.charAt(0) === '|') s = s.slice(1);
    if (s.length && s.charAt(s.length - 1) === '|' && s.charAt(s.length - 2) !== '\\') s = s.slice(0, -1);
    var cells = [], cur = '';
    for (var i = 0; i < s.length; i++) {
      if (s.charAt(i) === '\\' && i + 1 < s.length && s.charAt(i + 1) === '|') { cur += '|'; i++; }
      else if (s.charAt(i) === '|') { cells.push(cur.trim()); cur = ''; }
      else cur += s.charAt(i);
    }
    cells.push(cur.trim()); return cells;
  }
  function parseTableSpec(lines, idx) {
    if (idx + 1 >= lines.length) return null;
    var hLine = lines[idx], sLine = lines[idx + 1];
    if (hLine.indexOf('|') < 0 || sLine.indexOf('|') < 0 || sLine.indexOf('-') < 0) return null;
    var heads = splitPipeRow(hLine), seps = splitPipeRow(sLine);
    if (!heads.length || heads.length !== seps.length || heads.length > 16) return null;
    if (hLine.trim().charAt(0) !== '|' && heads.length < 2) return null;
    var aligns = [];
    for (var i = 0; i < seps.length; i++) {
      var c = seps[i];
      if (!/^:?-{3,}:?$/.test(c)) return null;
      var l = c.charAt(0) === ':', r = c.charAt(c.length - 1) === ':';
      aligns.push(l && r ? 'center' : (r ? 'right' : (l ? 'left' : '')));
    }
    return { heads: heads, aligns: aligns };
  }
  function startsSpecialBlock(lines, idx) {
    var l = lines[idx];
    return !!(matchFenceOpen(l) || isHrLine(l) || matchHeading(l) || /^ {0,3}>/.test(l) || matchListLine(l) || parseTableSpec(lines, idx));
  }

  function renderBlocks(container, lines, blockDepth) {
    for (var li = 0, total = lines.length; li < total;) {
      var line = lines[li];
      if (!line.trim()) { li++; continue; }
      var fence = matchFenceOpen(line);
      if (fence) {
        li++; var codeLines = [];
        while (li < total && !isFenceClose(lines[li], fence.ch, fence.len)) codeLines.push(lines[li++]);
        if (li < total) li++;
        var preAttrs = { class: 'pc-pre' };
        if (fence.lang) preAttrs['data-lang'] = fence.lang;
        container.appendChild(el('pre', preAttrs, [el('code', { class: 'pc-code', text: codeLines.join('\n') })]));
        continue;
      }
      if (isHrLine(line)) { container.appendChild(el('hr')); li++; continue; }
      var hd = matchHeading(line);
      if (hd) {
        var hNode = el(hd.level <= 2 ? 'h3' : 'h4');
        appendInline(hNode, hd.text, 0, false); container.appendChild(hNode); li++; continue;
      }
      if (/^ {0,3}>/.test(line)) {
        var qLines = [];
        while (li < total && /^ {0,3}>/.test(lines[li])) qLines.push(lines[li++].replace(/^ {0,3}> ?/, ''));
        var bq = el('blockquote');
        if (blockDepth < 3) renderBlocks(bq, qLines, blockDepth + 1);
        else { var qp = el('p'); appendInline(qp, qLines.join('\n'), 0, false); bq.appendChild(qp); }
        container.appendChild(bq); continue;
      }
      var tbl = parseTableSpec(lines, li);
      if (tbl) {
        li += 2; var trHead = el('tr'), tbody = el('tbody');
        tbl.heads.forEach(function (hTxt, ci) {
          var th = el('th', tbl.aligns[ci] ? { 'data-align': tbl.aligns[ci] } : null);
          appendInline(th, hTxt, 0, false); trHead.appendChild(th);
        });
        while (li < total && lines[li].trim() && lines[li].indexOf('|') >= 0 &&
               !matchFenceOpen(lines[li]) && !isHrLine(lines[li]) && !matchHeading(lines[li]) && !/^ {0,3}>/.test(lines[li])) {
          var cells = splitPipeRow(lines[li++]), tr = el('tr');
          for (var ci = 0; ci < tbl.heads.length; ci++) {
            var td = el('td', tbl.aligns[ci] ? { 'data-align': tbl.aligns[ci] } : null);
            appendInline(td, ci < cells.length ? cells[ci] : '', 0, false); tr.appendChild(td);
          }
          tbody.appendChild(tr);
        }
        container.appendChild(el('div', { class: 'pc-table-wrap' }, [el('table', null, [el('thead', null, [trHead]), tbody])]));
        continue;
      }
      var firstItem = matchListLine(line);
      if (firstItem) {
        var listTag = firstItem.type, baseIndent = firstItem.indent;
        var listEl = el(listTag, (listTag === 'ol' && firstItem.start !== 1) ? { start: String(firstItem.start) } : null);
        while (li < total) {
          var curItem = matchListLine(lines[li]);
          if (!curItem || curItem.type !== listTag || curItem.indent !== baseIndent) break;
          var itemLines = [curItem.text], hasSub = false; li++;
          while (li < total) {
            var cl = lines[li];
            if (!cl.trim()) {
              var nb = li + 1;
              while (nb < total && !lines[nb].trim()) nb++;
              if (nb >= total) break;
              var nextItem = matchListLine(lines[nb]);
              if (nextItem && nextItem.indent === baseIndent && nextItem.type === listTag) { li = nb; break; }
              if (/^ */.exec(lines[nb])[0].length >= baseIndent + 2) {
                while (li < nb) { itemLines.push(''); li++; }
                hasSub = true; continue;
              }
              break;
            }
            var subItem = matchListLine(cl);
            if (subItem) {
              if (subItem.indent >= baseIndent + 2) { itemLines.push(cl.slice(Math.min(cl.length, baseIndent + 2))); hasSub = true; li++; continue; }
              break;
            }
            if (/^ */.exec(cl)[0].length >= baseIndent + 2) {
              var stripped = cl.slice(baseIndent + 2);
              itemLines.push(stripped);
              if (matchFenceOpen(stripped) || isHrLine(stripped) || matchHeading(stripped) || /^ {0,3}>/.test(stripped)) hasSub = true;
              li++; continue;
            }
            break;
          }
          var liNode = el('li');
          if (hasSub && blockDepth < 3) renderBlocks(liNode, itemLines, blockDepth + 1);
          else appendInline(liNode, itemLines.join('\n'), 0, false);
          listEl.appendChild(liNode);
        }
        container.appendChild(listEl); continue;
      }
      var pLines = [lines[li++]];
      while (li < total && lines[li].trim() && !startsSpecialBlock(lines, li)) pLines.push(lines[li++]);
      var pNode = el('p'); appendInline(pNode, pLines.join('\n'), 0, false); container.appendChild(pNode);
    }
  }

  function renderMarkdownBubble(rawText) {
    var b = el('div', { class: 'pc-bubble pc-md' }), src = typeof rawText === 'string' ? rawText : String(rawText || '');
    renderBlocks(b, src.replace(/\r\n?/g, '\n').split('\n'), 0);
    if (!b.firstChild) b.textContent = src;
    return b;
  }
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
          var bubble = own ? el('div', { class: 'pc-bubble', text: msg.text }) : renderMarkdownBubble(msg.text);
          msgList.appendChild(el('div', { class: 'pc-msg ' + (own ? 'pc-msg-owner' : 'pc-msg-wolt') }, [
            el('div', { class: 'pc-author', text: own ? 'You' : (emoji + ' ' + title) }),
            bubble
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
