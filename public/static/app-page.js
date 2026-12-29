(async function () {
  const root = document.getElementById('app-page'), name = root.dataset.appName;
  const base = `/apps/${encodeURIComponent(name)}`;
  const NO_TUNNEL_NOTE = "Cloudflare access isn't set up yet. Ask a wolt: set up phone access for my lodge.";
  const SHARING_OFF_NOTE = 'Public access is switched off on this lodge. Ask a wolt: turn on public app links.';
  let statusNote = '', warnNote = '', showInvite = false, showFix = false, draftGuest = '';
  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  };
  async function api(path, options) {
    const r = await fetch(path, options), data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
    return data;
  }
  function button(text, cls, fn) {
    const b = el('button', ('tool-button ' + (cls || '')).trim(), text);
    b.type = 'button';
    b.onclick = fn;
    return b;
  }
  function tagBadge(text, tone) {
    const s = el('span', `access-tag sm ${tone}`);
    if (tone === 'warn' || tone === 'ok') {
      const icon = el('i', 'tag-glyph', tone === 'warn' ? '⚠' : '✓');
      icon.setAttribute('aria-hidden', 'true');
      s.append(icon);
    }
    s.append(el('span', '', text));
    return s;
  }
  function tagToggle(text, on, tone, fn) {
    const b = el('button', `access-tag ${tone}`);
    b.type = 'button';
    b.setAttribute('aria-pressed', String(Boolean(on)));
    if (tone === 'warn' || on) {
      const icon = el('i', 'tag-glyph', tone === 'warn' ? '⚠' : '✓');
      icon.setAttribute('aria-hidden', 'true');
      b.append(icon);
    }
    b.append(el('span', '', text));
    b.onclick = fn;
    return b;
  }
  function row(label, value, mono = false) {
    const r = el('div', 'detail-row');
    r.append(el('span', '', label), el(mono ? 'code' : 'span', '', value || '—'));
    return r;
  }
  function guestNames(shares, guests) {
    return shares.length ? shares.join(', ') : `${guests} saved ${guests === 1 ? 'guest' : 'guests'}`;
  }
  function signInIssue(status, ready) {
    const st = status || 'unset';
    if (st === 'invalid') {
      return {
        label: 'Sign-in damaged',
        cardTag: 'Sign-in damaged',
        fix: 'Your sign-in setting is damaged; on this computer, ask a wolt to repair it.',
      };
    }
    if (st === 'pending') {
      return {
        label: 'Confirm sign-in',
        cardTag: 'Cloudflare · 1 step',
        fix: "Open your Lodge at its Cloudflare address and sign in within 10 minutes to confirm it's you.",
      };
    }
    if (st === 'expired') {
      return {
        label: '1 step left',
        cardTag: 'Cloudflare · 1 step',
        fix: "Sign-in wasn't confirmed in time — ask a wolt: finish my app sign-in setup.",
      };
    }
    if (st === 'unset' || !ready) {
      return {
        label: '1 step left',
        cardTag: 'Cloudflare · 1 step',
        fix: 'To open apps from bookmarks or share them, ask a wolt: finish my app sign-in setup.',
      };
    }
    return null;
  }
  function appIssue(app) {
    const cf = Boolean(app.cloudflare_on || app.sharing);
    if (!app.tunnel_domain || !cf) return null;
    if (app.access_status === 'invalid') return signInIssue(app.access_status, app.access_ready);
    if (app.dns_ok === false) {
      return {
        label: 'No address yet',
        cardTag: 'No address yet',
        fix: 'This app has no Cloudflare web address yet — ask a wolt to set up app web addresses.',
      };
    }
    return signInIssue(app.access_status, app.access_ready);
  }
  function cardTags(app) {
    const cf = Boolean(app.cloudflare_on || app.sharing);
    const ts = Boolean(app.tailnet_on);
    if (!cf && !ts) return [{ text: 'Local only', tone: 'local' }];
    const shares = Array.isArray(app.shares) ? app.shares : [];
    const guests = shares.length || app.guests || 0;
    const out = [];
    if (cf) {
      if (app.sharing) out.push({ text: 'Public', tone: 'public' });
      else if (guests > 0) out.push({ text: `Shared · ${guests}`, tone: 'ok' });
      else out.push({ text: 'Private', tone: 'ok' });
      const issue = appIssue(app);
      out.push(issue ? { text: issue.cardTag, tone: 'warn' } : { text: 'Cloudflare', tone: 'ok' });
    }
    if (ts) out.push({ text: 'Tailscale', tone: 'ok' });
    return out;
  }
  async function run(fn) {
    statusNote = '';
    warnNote = '';
    try {
      const res = await fn();
      if (res && res.warning) warnNote = String(res.warning);
    } catch (e) {
      statusNote = e.message;
    }
    await load();
  }
  const postJson = (path, body) => api(path, {
    method: 'POST',
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const putShares = (body) => api(`${base}/shares`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  async function load() {
    try {
      const [app, wolts] = await Promise.all([api(base), api('/wolts')]);
      root.replaceChildren();
      const cf = Boolean(app.cloudflare_on || app.sharing);
      const ts = Boolean(app.tailnet_on);
      const localOnly = !cf && !ts;
      const shares = Array.isArray(app.shares) ? app.shares : [];
      const guests = shares.length || app.guests || 0;
      const names = guestNames(shares, guests);
      const port = app.configured_port || app.port;
      const issue = appIssue(app);
      const isPrivate = cf && !app.sharing && guests === 0;
      const isShared = cf && !app.sharing && guests > 0;
      const isPublic = Boolean(app.sharing);

      const back = el('a', 'app-back', '‹ All apps');
      back.href = '/?view=apps';
      root.append(back);

      const header = el('header', 'detail-header'), identity = el('div', 'detail-identity');
      identity.append(el('div', 'detail-emoji', app.emoji || '🪓'));
      const titles = el('div');
      const sub = el('div', 'main-subtitle tag-subline');
      sub.append(el('span', '', app.running ? '● running' : '○ stopped'));
      cardTags(app).forEach((t) => sub.append(tagBadge(t.text, t.tone)));
      titles.append(
        el('h1', 'main-title', app.name),
        sub,
        el('p', '', app.description || '')
      );
      identity.append(titles);
      header.append(identity);

      const acts = el('div', 'detail-actions');
      if (app.running) {
        const open = el('a', 'tool-button primary', 'Open ↗');
        open.href = app.url;
        acts.append(open, button('■ Stop', 'danger', () => run(() => postJson(`${base}/stop`))), button('↻ Restart', '', () => run(() => postJson(`${base}/restart`))));
      } else if (app.start) {
        acts.append(button('▶ Start', 'primary', () => run(() => postJson(`${base}/start`))));
      }
      header.append(acts);
      root.append(header);

      const grid = el('div', 'detail-grid'), sharing = el('section', 'detail-card');
      const cardHead = el('div', 'access-head');
      cardHead.append(el('h2', '', 'Access'));
      if (issue) {
        const stepBtn = el('button', 'access-tag sm warn');
        stepBtn.type = 'button';
        stepBtn.setAttribute('aria-expanded', String(showFix));
        const ic = el('i', 'tag-glyph', '⚠');
        ic.setAttribute('aria-hidden', 'true');
        stepBtn.append(ic, el('span', '', issue.label), el('span', '', showFix ? '▴' : '▾'));
        stepBtn.onclick = () => { showFix = !showFix; load(); };
        cardHead.append(stepBtn);
      }
      sharing.append(cardHead);

      if (issue && showFix) {
        sharing.append(el('p', 'reach-fix', issue.fix));
      }

      const groups = el('div', 'tag-groups');
      const whereRow = el('div', 'tag-group-row');
      whereRow.append(el('span', 'tag-group-label', 'Where'));
      const wherePills = el('div', 'reach-pills');
      wherePills.append(
        tagToggle('Cloudflare', cf, cf ? (issue ? 'warn' : 'ok') : 'off', () => {
          if (cf) {
            run(() => postJson(`${base}/cloudflare`, { on: false }));
          } else if (!app.tunnel_domain) {
            statusNote = NO_TUNNEL_NOTE;
            load();
          } else {
            const msg = guests > 0
              ? `Turn on Cloudflare access for ${app.name}? (${guests} saved guest${guests === 1 ? '' : 's'}${shares.length ? ': ' + names : ''} will regain access right away.)`
              : `Make ${app.name} reachable at its Cloudflare address for whoever can open this Lodge?`;
            if (confirm(msg)) run(() => postJson(`${base}/cloudflare`, { on: true }));
          }
        }),
        tagToggle('Tailscale', ts, ts ? 'ok' : 'off', () => {
          if (ts) {
            run(() => postJson(`${base}/tailnet`, { on: false }));
          } else {
            const p = port ? `:${port}` : 'its port';
            if (confirm(`Anyone on your Tailscale network can open ${app.name} at ${p} without signing in (apps on the same Tailscale name share cookies). Turn on Tailscale?`)) {
              run(() => postJson(`${base}/tailnet`, { on: true }));
            }
          }
        }),
        tagToggle('Local only', localOnly, localOnly ? 'local' : 'off', () => {
          if (!localOnly) run(async () => {
            const res = await Promise.allSettled([
              postJson(`${base}/cloudflare`, { on: false }),
              postJson(`${base}/tailnet`, { on: false }),
            ]);
            const fail = res.find((r) => r.status === 'rejected');
            if (fail) throw fail.reason;
          });
        })
      );
      whereRow.append(wherePills);

      const whoRow = el('div', cf ? 'tag-group-row' : 'tag-group-row dim');
      whoRow.append(el('span', 'tag-group-label', 'Who'));
      const whoPills = el('div', 'reach-pills');
      whoPills.append(
        tagToggle('Private', isPrivate, isPrivate ? 'ok' : 'off', () => {
          if (!cf) {
            if (!app.tunnel_domain) { statusNote = NO_TUNNEL_NOTE; load(); return; }
            const msg = guests > 0
              ? `Make ${app.name} reachable on Cloudflare for only you, and remove ${names}?`
              : `Make ${app.name} reachable on Cloudflare for whoever can open this Lodge?`;
            if (confirm(msg)) {
              run(async () => {
                if (guests > 0) await putShares({ shares: [] });
                return postJson(`${base}/cloudflare`, { on: true });
              });
            }
            return;
          }
          if (guests > 0) {
            if (confirm(`Remove ${names} so only you can open ${app.name}?`)) {
              run(async () => {
                if (app.sharing) await postJson(`${base}/unshare`);
                return putShares({ shares: [] });
              });
            }
            return;
          }
          if (app.sharing) {
            run(() => postJson(`${base}/unshare`));
          }
        }),
        tagToggle(guests > 0 ? `Shared · ${guests}` : 'Shared', isShared, isShared ? 'ok' : 'off', () => {
          if (!app.tunnel_domain) { statusNote = NO_TUNNEL_NOTE; load(); return; }
          if (!cf) {
            const msg = guests > 0
              ? `Turn on Cloudflare access for ${app.name}? (${guests} saved guest${guests === 1 ? '' : 's'}${shares.length ? ': ' + names : ''} will regain access right away.)`
              : `Turn on Cloudflare access for ${app.name} so you can share it?`;
            if (confirm(msg)) {
              showInvite = true;
              run(() => postJson(`${base}/cloudflare`, { on: true }));
            }
            return;
          }
          if (!app.access_ready) {
            showFix = true;
            load();
            return;
          }
          if (app.sharing) {
            showInvite = true;
            run(() => postJson(`${base}/unshare`));
            return;
          }
          showInvite = !showInvite;
          load();
        }),
        tagToggle('Public', isPublic, isPublic ? 'public' : 'off', () => {
          if (app.sharing) {
            run(() => postJson(`${base}/unshare`));
          } else if (app.sharing_enabled === false) {
            statusNote = SHARING_OFF_NOTE;
            load();
          } else if (!app.running) {
            statusNote = 'Start the app first to make it public.';
            load();
          } else {
            const guestExtra = !cf && guests > 0
              ? `\n\nTurning Cloudflare back on also lets ${guests} saved guest${guests === 1 ? '' : 's'}${shares.length ? ' (' + names + ')' : ''} back in, even after public access ends.`
              : '';
            const extra = app.tunnel_domain ? '\n\nNote: if your domain asks everyone to sign in at Cloudflare, visitors will still see that sign-in.' : '';
            if (confirm(`Anyone with the link will be able to open ${app.name}.${guestExtra}${extra}`)) {
              run(async () => {
                if (!cf) await postJson(`${base}/cloudflare`, { on: true });
                return postJson(`${base}/share`);
              });
            }
          }
        })
      );
      whoRow.append(whoPills);
      groups.append(whereRow, whoRow);
      sharing.append(groups);

      if (warnNote) sharing.append(el('div', 'reach-fix', warnNote));
      if (statusNote) sharing.append(el('div', 'reach-error', statusNote));

      if (!cf && guests > 0) {
        const paused = el('div', 'reach-sub');
        paused.append(el('span', 'guest-chip', `${guests} saved guest${guests === 1 ? '' : 's'} paused`));
        sharing.append(paused);
      }

      if (cf && isPublic) {
        const linkRow = el('div', 'reach-sub reach-link-row');
        const link = el('a', 'detail-mono', app.tunnel_url || app.app_url || '');
        link.href = link.textContent;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        linkRow.append(link, button('End link', '', () => run(() => postJson(`${base}/unshare`))));
        sharing.append(linkRow);
      }

      if (cf && !app.sharing && (guests > 0 || (showInvite && app.access_ready))) {
        const inv = el('div', 'reach-invites');
        if (shares.length > 0) {
          const head = el('div', 'reach-invites-head');
          const chips = el('div', 'guest-chips');
          shares.forEach((entry) => {
            const chip = el('span', 'guest-chip');
            const rm = el('button', '', '×');
            rm.type = 'button';
            rm.setAttribute('aria-label', `Remove ${entry}`);
            rm.onclick = () => run(() => putShares({ remove: entry }));
            chip.append(el('span', '', entry), rm);
            chips.append(chip);
          });
          head.append(chips);
          if (app.access_ready) {
            head.append(button('Sync', '', () => run(() => putShares({ sync: true }))));
          }
          inv.append(head);
        }
        if (app.access_ready) {
          const form = el('form', 'invite-form');
          const input = el('input');
          input.type = 'text';
          input.placeholder = 'sam@example.com or @team.org';
          input.value = draftGuest;
          input.setAttribute('aria-label', 'Invite email or @domain');
          input.oninput = () => { draftGuest = input.value; };
          form.onsubmit = (e) => {
            e.preventDefault();
            const who = input.value.trim();
            if (!who) return;
            draftGuest = '';
            run(() => putShares({ add: who }));
          };
          const submit = el('button', 'tool-button primary', 'Invite');
          submit.type = 'submit';
          form.append(input, submit);
          inv.append(form);
        }
        sharing.append(inv);
      }
      grid.append(sharing);

      const side = el('div', 'detail-side'), where = el('section', 'detail-card');
      where.append(el('h2', '', 'Where it lives'), row('In the lodge', app.url, true));
      const cfAddr = app.tunnel_url || (cf && app.app_url) || '';
      if (cfAddr) {
        const cfRow = el('div', 'detail-row');
        const cfLink = el('a', 'detail-mono', cfAddr);
        cfLink.href = app.sharing || app.access_ready ? cfAddr : app.url;
        cfLink.target = '_blank';
        cfLink.rel = 'noopener noreferrer';
        cfRow.append(el('span', '', 'Cloudflare'), cfLink);
        where.append(cfRow);
      } else {
        where.append(row('Cloudflare', 'off', true));
      }
      if (ts && port) where.append(row('Tailscale port', `:${port}`, true));
      side.append(where);

      const keep = el('section', 'detail-card');
      keep.append(el('h2', '', 'Kept by'));
      const kr = el('div', 'keeper-row');
      kr.append(el('strong', '', app.keeper || 'unassigned'));
      const select = el('select');
      select.append(new Option('Change keeper…', ''));
      wolts.filter((w) => ['raccoon', 'rodent', 'beaver', 'otter'].includes(w.type) && (w.name || w.dir) !== app.keeper).forEach((w) => select.append(new Option(w.name || w.dir, w.name || w.dir)));
      select.onchange = async () => {
        if (!select.value) return;
        run(() => api(base, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ keeper: select.value }) }));
      };
      kr.append(select);
      keep.append(kr);
      const ask = button(`💬 Ask ${app.keeper || 'keeper'} about it`, '', async () => {
        const r = await postJson('/sessions/new/lodge', { wolt: app.keeper, prompt: `Help me with the ${app.name} app.` });
        location.href = '/tui?session=' + encodeURIComponent(r.name);
      });
      const logs = button('▤ Logs', '', () => window.WoltspaceTerminal?.openLogs(app.name));
      const bar = el('div', 'detail-actions');
      bar.append(ask, logs);
      keep.append(bar);
      side.append(keep);

      const stack = [app.stack, port ? `port ${port}` : ''].filter(Boolean).join(' · ') || '—';
      const runCard = el('section', 'detail-card');
      runCard.append(el('h2', '', 'How it runs'), row('Start', app.start, true), row('Install', app.install, true), row('Stack', stack, false), row('Source', app.source || 'local', true));
      side.append(runCard);
      grid.append(side);
      root.append(grid);
    } catch (e) {
      root.replaceChildren(el('p', '', e.message));
    }
  }
  await load();
})();
