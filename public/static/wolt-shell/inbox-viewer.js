/* The lodge inbox viewer: the owner's read-only look at mail still waiting.
 *
 * The message list on the lodge's Inbox page; the filter starts on all wolts.
 * It only reads GET /inbox/messages: no fetch, ack, release or wake.
 * Mail text only ever goes in as textContent.
 */
(function () {
  if (window.__woltInbox) return;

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
  function get(url) {
    return fetch(url, { cache: 'no-store' }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (r.status === 404 && d.error === 'inbox_disabled') return null;
        if (!r.ok) throw new Error(d.error || 'HTTP ' + r.status);
        return d;
      });
    });
  }

  // The list: filter, Load more, Refresh. The page's cards set the filter ('' = all wolts).
  function page(box) {
    var filter = '', names = [], next = null, gen = 0;
    var select = el('select', { class: 'ds-select', 'aria-label': 'Whose inbox',
      onchange: function () { filter = select.value; load(false); } });
    var status = el('p', { class: 'wi-status', role: 'status' });
    var list = el('ol', { class: 'wi-list' });
    var more = el('button', { type: 'button', class: 'wi-button', text: 'Load more', onclick: function () { load(true); } });
    box.append(el('div', { class: 'wi-bar' }, [select,
      el('button', { type: 'button', class: 'wi-button', text: 'Refresh', onclick: function () { load(false); } })]),
    status, list, more);

    function options() {
      var all = filter && names.indexOf(filter) < 0 ? names.concat([filter]) : names;
      select.replaceChildren(el('option', { value: '', text: 'All wolts' }));
      all.forEach(function (n) { select.append(el('option', { value: n, text: n })); });
      select.value = filter;
    }
    function row(m) {
      var who = m.sender_wolt
        ? el('a', { class: 'wi-sender', href: '/wolt/' + encodeURIComponent(m.sender_wolt) + '/site/', text: m.sender })
        : el('b', { class: 'wi-sender', text: m.sender });
      var at = new Date(m.at * 1000);
      return el('li', { class: 'wi-row' }, [
        el('div', { class: 'wi-meta' }, [who,
          el('span', { text: (m.human ? 'human' : 'agent') + ' · ' + (m.state === 'claimed' ? 'being read' : m.state) }),
          el('time', { datetime: at.toISOString(), text: at.toLocaleString() })]),
        el('pre', { class: 'wi-text', text: m.text })]);
    }
    function load(append) {
      var mine = ++gen, q = new URLSearchParams();  // a later load wins; an older answer is dropped
      if (filter) q.set('wolt', filter);
      if (append) q.set('before', next);
      else { list.replaceChildren(); next = null; }
      more.hidden = true;
      status.textContent = 'Loading…';
      get('/inbox/messages?' + q).then(function (d) {
        if (mine !== gen) return;
        if (d === null) { status.textContent = 'The inbox is off in this lodge.'; return; }
        d.messages.forEach(function (m) { list.append(row(m)); });
        next = d.next;
        more.hidden = next === null;
        status.textContent = list.children.length ? '' : 'Nothing waiting.';
      }).catch(function (e) {
        if (mine === gen) status.textContent = 'Could not read the messages (' + e.message + ').';
      });
    }
    options();
    load(false);
    return {
      setWolts: function (list) {  // a poll that changes nothing leaves an open select alone
        if (list.join('\n') !== names.join('\n')) { names = list; options(); }
      },
      setFilter: function (n) { filter = n; options(); load(false); }
    };
  }

  window.__woltInbox = { page: page };
})();
