(() => {
  const root = document.getElementById('wolt-page');
  if (!root) return;
  const name = root.dataset.woltName;
  document.body.dataset.wolt = name;
  const config = JSON.parse(document.getElementById('wolt-config').textContent || '{}');
  const body = root.querySelector('[data-body]');
  let sessions = [], apps = [], crons = [], memory = {}, manifest = {}, harnesses = { default: 'claude', harnesses: [] };
  let tab = new URLSearchParams(location.search).get('tab') || 'overview';

  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const link = (text, href, cls = '') => { const a = el('a', cls, text); a.href = href; return a; };
  const fetchJSON = async (url, fallback) => { try { const r = await fetch(url); return r.ok ? await r.json() : fallback; } catch { return fallback; } };
  const time = ts => new Date(ts * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  const day = ts => { const d = new Date(ts * 1000), now = new Date(), yesterday = new Date(Date.now() - 86400e3); return d.toDateString() === now.toDateString() ? 'Today' : d.toDateString() === yesterday.toDateString() ? 'Yesterday' : d.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' }); };
  const effective = () => { const id = config.harness || harnesses.default || 'claude'; const h = (harnesses.harnesses || []).find(x => x.id === id) || {}; return { id, model: config.model || woltDefaultModel(config, { ...h, id }) }; };

  function renderHeader() {
    const eng = effective(), own = sessions.filter(s => s.wolt === name).sort((a,b) => (b.last_activity || b.created_at || 0) - (a.last_activity || a.created_at || 0));
    const online = own.filter(sessionIsOnline);
    const avatar = root.querySelector('[data-avatar]');
    const sprite = woltSpriteAvatar(config.type || 'rodent', 44);
    if (sprite) avatar.innerHTML = sprite; else avatar.textContent = woltEmoji(config);
    root.querySelector('[data-name]').textContent = config.display_name || name;
    const last = own.length ? (own[0].last_activity || own[0].created_at || 0) : 0;
    root.querySelector('[data-meta]').textContent = `${config.type || 'rodent'} · ${eng.id}${eng.model ? ` · ${eng.model}` : ''} · ${woltStateText({ online, last })}`;
    root.querySelector('[data-role]').textContent = (manifest.wolt || {}).description || config.description || (manifest.wolt || {}).role || config.role || '';
    const resume = root.querySelector('[data-resume]');
    if (own[0]) { resume.hidden = false; resume.href = `/tui?session=${encodeURIComponent(own[0].name)}`; resume.title = own[0].title || own[0].name; }
    root.querySelector('[data-new]').onclick = () => startSession(name);
    renderNewMenu();
  }

  function closeNewMenu() {
    const menu = root.querySelector('[data-new-menu]');
    const pick = root.querySelector('[data-new-pick]');
    if (!menu || !pick) return;
    menu.hidden = true;
    pick.setAttribute('aria-expanded', 'false');
  }

  function renderNewMenu() {
    const menu = root.querySelector('[data-new-menu]');
    const pick = root.querySelector('[data-new-pick]');
    if (!menu || !pick) return;
    const eng = effective();
    const list = harnesses.harnesses || [];
    const iconOf = h => typeof engineIcon === 'function' ? engineIcon(h) : el('span', 'engine-emoji', h.emoji || '');
    const defaultModelFor = h => (h && h.id === eng.id && eng.model) ? eng.model : (typeof woltDefaultModel === 'function' ? woltDefaultModel(config, h) : (h?.catalog?.[0]?.id || ''));
    const initialHarness = list.find(h => h.id === eng.id) || list[0] || { id: eng.id };
    let chosenHarness = initialHarness.id;
    let chosenModel = defaultModelFor(initialHarness);

    menu.replaceChildren();
    const head = el('div', 'wolt-new-head');
    head.append(el('span', 'wolt-new-title', 'New session'), el('span', 'wolt-new-note', `default stays ${eng.id}${eng.model ? `/${eng.model}` : ''}`));
    menu.appendChild(head);

    // Harness picker — reuses the create-wolt .engine-menu dropdown pattern.
    const hField = el('div', 'modal-field wolt-new-field');
    hField.appendChild(el('label', 'modal-label', 'Harness'));
    const hWrap = el('div', 'engine-menu');
    const hTrigger = el('button', 'modal-input engine-menu-trigger');
    hTrigger.type = 'button';
    hTrigger.setAttribute('aria-haspopup', 'listbox');
    hTrigger.setAttribute('aria-expanded', 'false');
    const hList = el('div', 'engine-menu-list');
    hList.setAttribute('role', 'listbox');
    hList.setAttribute('aria-label', 'Harness');
    hList.hidden = true;
    hWrap.append(hTrigger, hList);
    hField.appendChild(hWrap);

    // Model picker — select for catalog engines, input + suggestions for freeform engines.
    const mField = el('div', 'modal-field wolt-new-field');
    mField.appendChild(el('label', 'modal-label', 'Model'));
    const mSlot = el('div');
    mField.appendChild(mSlot);

    const status = el('p', 'wolt-new-error', '');
    status.hidden = true;
    const submit = el('button', 'btn btn-primary wolt-new-submit', 'Start session');
    submit.type = 'button';

    const renderTrigger = () => {
      const h = list.find(x => x.id === chosenHarness) || { id: chosenHarness, label: chosenHarness };
      const parts = [iconOf(h), el('span', 'engine-menu-label', h.label || h.id)];
      if (h.experimental) parts.push(el('small', 'engine-menu-tag', 'experimental'));
      parts.push(el('span', 'engine-menu-chevron', '▾'));
      hTrigger.replaceChildren(...parts);
      hList.querySelectorAll('.engine-menu-option').forEach(opt => {
        const sel = opt.dataset.id === chosenHarness;
        opt.classList.toggle('selected', sel);
        opt.setAttribute('aria-selected', sel ? 'true' : 'false');
      });
    };

    const renderModelControl = () => {
      const h = list.find(x => x.id === chosenHarness) || {};
      const catalog = h.catalog || [];
      mSlot.replaceChildren();
      if (!h.freeform_model && catalog.length) {
        const sel = el('select', 'modal-input');
        sel.setAttribute('aria-label', 'Model');
        catalog.forEach(m => {
          const opt = el('option', '', m.label || m.id);
          opt.value = m.id;
          if (m.id === chosenModel) opt.selected = true;
          sel.appendChild(opt);
        });
        if (!catalog.some(m => m.id === chosenModel)) chosenModel = sel.value;
        sel.onchange = () => { chosenModel = sel.value; };
        mSlot.appendChild(sel);
      } else {
        const listId = `wolt-new-models-${name}`;
        const input = el('input', 'modal-input');
        input.type = 'text';
        input.value = chosenModel;
        input.placeholder = defaultModelFor(h) || 'provider/model';
        input.setAttribute('aria-label', 'Model');
        if (catalog.length) {
          input.setAttribute('list', listId);
          const dl = el('datalist');
          dl.id = listId;
          catalog.forEach(m => { const opt = el('option'); opt.value = m.id; opt.label = m.label || m.id; dl.appendChild(opt); });
          mSlot.appendChild(dl);
        }
        input.oninput = () => { chosenModel = input.value.trim(); };
        mSlot.appendChild(input);
      }
    };

    hList.replaceChildren(...list.map(h => {
      const opt = el('button', 'engine-menu-option');
      opt.type = 'button';
      opt.setAttribute('role', 'option');
      opt.dataset.id = h.id;
      opt.append(iconOf(h), el('span', 'engine-menu-label', h.label || h.id));
      if (h.id === eng.id) opt.appendChild(el('small', 'engine-menu-note', 'wolt default'));
      if (h.experimental) opt.appendChild(el('small', 'engine-menu-tag', 'experimental'));
      opt.onclick = () => {
        chosenHarness = h.id;
        chosenModel = defaultModelFor(h);
        hList.hidden = true;
        hTrigger.setAttribute('aria-expanded', 'false');
        renderTrigger();
        renderModelControl();
        hTrigger.focus();
      };
      return opt;
    }));

    hTrigger.onclick = event => {
      event.stopPropagation();
      const open = hList.hidden;
      hList.hidden = !open;
      hTrigger.setAttribute('aria-expanded', String(open));
      if (open) {
        const cur = hList.querySelector('.engine-menu-option.selected') || hList.querySelector('.engine-menu-option');
        if (cur) cur.focus();
      }
    };
    menu.onclick = event => {
      if (!hWrap.contains(event.target) && !hList.hidden) {
        hList.hidden = true;
        hTrigger.setAttribute('aria-expanded', 'false');
      }
    };

    submit.onclick = () => {
      status.hidden = true;
      submit.disabled = true;
      const opts = { harness: chosenHarness, onError: msg => { status.textContent = msg; status.hidden = false; submit.disabled = false; } };
      if (chosenModel) opts.model = chosenModel;
      startSession(name, opts);
    };

    renderTrigger();
    renderModelControl();
    menu.append(hField, mField, submit, status);
  }

  const pickBtn = root.querySelector('[data-new-pick]');
  if (pickBtn) {
    pickBtn.onclick = event => {
      event.stopPropagation();
      const menu = root.querySelector('[data-new-menu]');
      const opening = menu.hidden;
      if (opening) renderNewMenu();
      menu.hidden = !opening;
      pickBtn.setAttribute('aria-expanded', String(opening));
    };
    document.addEventListener('click', event => {
      const split = root.querySelector('[data-new-split]');
      if (split && !split.contains(event.target)) closeNewMenu();
    });
    document.addEventListener('keydown', event => {
      if (event.key !== 'Escape') return;
      const openList = root.querySelector('[data-new-menu] .engine-menu-list:not([hidden])');
      if (openList) {
        openList.hidden = true;
        const trig = root.querySelector('[data-new-menu] .engine-menu-trigger');
        if (trig) { trig.setAttribute('aria-expanded', 'false'); trig.focus(); }
        return;
      }
      closeNewMenu();
    });
  }

  function panel(title) { const p = el('section', 'wolt-card-panel'); p.appendChild(el('div', 'wolt-colhead', title)); return p; }
  function kv(left, right, href = '') { const row = href ? link('', href, 'wolt-kv') : el('div', 'wolt-kv'); row.append(el('span', '', left), el('b', '', right)); return row; }

  function renderOverview() {
    const wrap = el('div', 'wolt-overview'), main = el('section', 'wolt-main'), side = el('aside', 'wolt-side');
    const own = sessions.filter(s => s.wolt === name).sort((a,b) => (b.last_activity || b.created_at || 0) - (a.last_activity || a.created_at || 0));
    main.appendChild(el('div', 'wolt-colhead', `Sessions · ${sessionTotals[name] ?? own.length}`));
    let currentDay = '', list;
    own.slice(0,60).forEach(s => {
      const stamp = s.last_activity || s.created_at || 0, group = day(stamp);
      if (group !== currentDay) { currentDay = group; main.appendChild(el('div', 'wolt-day', group)); list = el('div', 'wolt-session-list'); main.appendChild(list); }
      list.appendChild(sessionRow(s, { timeFormatter: time }));
    });
    if (!own.length) main.appendChild(el('div', 'wolt-quiet', 'No sessions yet — say hi.'));
    const wolf = panel(`Wolves · ${crons.filter(c => c.wolt === name).length}`);
    const wc = crons.filter(c => c.wolt === name); wc.forEach(c => wolf.appendChild(kv(`🐺 ${c.prompt || c.name || 'scheduled wake-up'}`, c.next_run ? new Date(c.next_run).toLocaleString([], {weekday:'short',hour:'numeric',minute:'2-digit'}) : 'scheduled'))); wolf.appendChild(link(wc.length ? 'Manage ›' : 'Schedule one ›', '/wolves', 'wolt-link'));
    const app = panel(`Apps · ${apps.filter(a => a.keeper === name).length}`); const kept = apps.filter(a => a.keeper === name); kept.forEach(a => app.appendChild(kv(`${a.emoji || '🪓'} ${a.name}`, a.running ? 'running' : 'stopped', a.url || `/?view=apps`))); if (!kept.length) app.appendChild(el('div','wolt-quiet','No apps yet.'));
    const eng = effective(), settings = panel('Settings'); settings.append(kv('Engine', eng.id), kv('Model', eng.model || 'tier default')); const change = el('button','wolt-link','Change ›'); change.onclick = () => switchTab('settings'); settings.appendChild(change);
    side.append(wolf, app, settings); wrap.append(main, side); body.replaceChildren(wrap);
  }

  function memorySection(title, text, note = '') { const d = el('details','wolt-memory'); const s = el('summary','', title + (note ? ` · ${note}` : '')); const c = el('div','wolt-memory-content', text || '_empty_'); d.append(s,c); return d; }
  function renderAbout() { const box = el('div','wolt-about'); const description = (manifest.wolt || {}).description || config.description; if (description) box.appendChild(el('p','wolt-lede',description)); box.append(memorySection('Identity',(memory.identity || '').replace(/^# .*\n+/,'')), el('div','wolt-colhead','Memory'), memorySection('Context',memory.context, memory.context_lines ? `${memory.context_lines} lines` : ''), memorySection('Learnings',memory.learnings,memory.learnings_lines ? `${memory.learnings_lines} lines` : ''), memorySection('Archive',(memory.archive || []).join('\n'),`${(memory.archive || []).length} files`)); body.replaceChildren(box); }
  async function saveSettings(patch, status) {
    status.textContent = 'Saving…';
    try {
      const response = await fetch(`/wolts/${encodeURIComponent(name)}/settings`, {
        method: 'PATCH', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(patch),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || 'Could not save settings.');
      config.harness = data.configured.harness || '';
      config.model = data.configured.model || '';
      const renamed = 'display_name' in patch;
      if (renamed) {
        config.display_name = data.display_name || '';
        document.title = `${config.display_name || name} · Woltspace`;
        if (typeof loadWolts === 'function') loadWolts();  // the sidebar shows the name too
      }
      renderHeader();
      renderSettings(renamed ? 'Renamed' : 'Saved · applies from the next session');
    } catch (error) {
      status.textContent = error.message;
      status.classList.add('error');
    }
  }
  function choiceGroup(label, choices, selected, onChoose) {
    const section = el('section','wolt-choice-section'), title = el('div','wolt-colhead',label), pills = el('div','wolt-choices');
    choices.forEach(choice => { const button = el('button',`wolt-choice${choice.id === selected ? ' active' : ''}`,choice.label); if (choice.icon) { const icon = el('span','engine-icon'); icon.style.setProperty('--engine-icon',`url("${choice.icon}")`); icon.setAttribute('aria-hidden','true'); button.prepend(icon); } button.type='button'; button.onclick=()=>onChoose(choice.id); pills.appendChild(button); });
    section.append(title,pills); return section;
  }
  function renderSettings(message = 'Changes apply from the next session.') {
    const box = el('div','wolt-card-panel'), eng = effective(), status = el('p','wolt-settings-status',message);
    const rename = el('form','wolt-model-form wolt-rename-form'), nameInput = el('input','wolt-model-input');
    nameInput.type='text'; nameInput.maxLength=40; nameInput.value=config.display_name || name;
    nameInput.setAttribute('aria-label','Name'); nameInput.autocomplete='off'; nameInput.spellcheck=false;
    const renameSave = el('button','wolt-choice','Rename'); renameSave.type='submit';
    rename.onsubmit=event=>{event.preventDefault();saveSettings({display_name:nameInput.value.trim()},status);};
    rename.append(nameInput,renameSave); box.appendChild(rename);
    box.appendChild(el('p','wolt-rename-note',`Folder and address stay ${name}.`));
    const engines = (harnesses.harnesses || []).map(h => ({id:h.id,icon:h.icon,label:`${h.icon ? '' : `${h.emoji || ''} `}${h.label}`.trim()+(h.experimental?' · experimental':'')}));
    box.appendChild(choiceGroup('Engine',engines,eng.id,id=>saveSettings({harness:id},status)));
    const selected = (harnesses.harnesses || []).find(h=>h.id===eng.id) || {};
    const models = (selected.catalog || []).map(model=>({id:model.id,label:model.label || model.id}));
    box.appendChild(choiceGroup('Model',models,eng.model,id=>saveSettings({model:id},status)));
    box.appendChild(el('p','wolt-rename-note','Effort and other engine settings: ask your wolt.'));
    if (selected.freeform_model) {
      const freeform = el('form','wolt-model-form'), input = el('input','wolt-model-input');
      input.type='text'; input.placeholder='provider/model'; input.value=eng.model || '';
      input.setAttribute('aria-label','Custom provider/model');
      const save = el('button','wolt-choice','Save model'); save.type='submit';
      freeform.onsubmit=event=>{event.preventDefault();const model=input.value.trim();if(model)saveSettings({model},status);};
      freeform.append(input,save); box.appendChild(freeform);
    }
    const creature=el('div','wolt-setting');creature.append(el('b','','Creature'),el('span','',`${config.type || 'rodent'} · permanent`));box.append(creature,status);body.replaceChildren(box);
  }
  function renderSite() { const wrap=el('div');const bar=el('div','wolt-sitebar');bar.append(el('span','',`${name}'s site`),link('⤢ Expand',`/wolt/${encodeURIComponent(name)}/site/`,'btn btn-ghost'));const frame=el('iframe','wolt-site');frame.src=`/wolt/${encodeURIComponent(name)}/site/`;frame.title=`${name}'s site`;wrap.append(bar,frame);body.replaceChildren(wrap); }
  function switchTab(next) { tab = ['overview','about','settings','site'].includes(next) ? next : 'overview'; root.querySelectorAll('[data-tab]').forEach(b => b.classList.toggle('active',b.dataset.tab===tab)); history.replaceState(null,'',`/w/${encodeURIComponent(name)}${tab==='overview'?'':`?tab=${tab}`}`); ({overview:renderOverview,about:renderAbout,settings:renderSettings,site:renderSite}[tab])(); }
  root.querySelectorAll('[data-tab]').forEach(b => b.onclick=()=>switchTab(b.dataset.tab));

  Promise.all([fetchJSON('/sessions?view=lodge',{sessions:[],totals:{}}),fetchJSON('/apps',[]),fetchJSON('/wolf/crons',{crons:[]}),fetchJSON(`/wolt/${encodeURIComponent(name)}/_/memory.json`,{}),fetchJSON(`/wolt/${encodeURIComponent(name)}/_/manifest.json`,{}),fetchJSON('/harnesses',{default:'claude',harnesses:[]})]).then(values => { const sessionPayload=values[0]; sessions=sessionPayload.sessions || []; sessionTotals=sessionPayload.totals || {}; allSessions=sessions; apps=values[1]; crons = values[2].crons || []; memory=values[3];manifest=values[4];harnesses=values[5]; renderHeader();renderSidebarWolts();switchTab(tab); });
})();
