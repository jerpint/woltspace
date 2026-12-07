import {api, avatar, button, element, link, mirrorList} from './teams-view.js';

export function renderSettings(panel, {team, options, mirrors}, id, signal, reload, readOnly) {
  if ((id ? team?.team_id !== id : team !== null) || !Array.isArray(options) || !Array.isArray(mirrors)) {
    throw new Error('Invalid team settings');
  }
  const form = element('form', 'team-settings');
  const fields = element('fieldset', 'team-box settings-fields');
  fields.append(element('legend', '', 'Roster'));
  const name = element('input');
  name.required = true;
  name.value = team?.name || '';
  const nameLabel = element('label', 'setting-field', 'Team name');
  nameLabel.append(name);
  const leadLabel = element('label', 'setting-field', 'Lead');
  const lead = element('select');
  lead.required = true;
  const placeholder = element('option', '', 'Choose an active member');
  placeholder.value = '';
  lead.append(placeholder);
  const current = team?.members || [];
  const activeLead = current.find(m => m.role === 'lead');
  const memberChoices = element('fieldset', 'settings-members');
  memberChoices.append(element('legend', '', 'Room members'));
  const boxes = new Map();
  for (const {mailbox_id, wolt} of options) {
    if (!Number.isSafeInteger(mailbox_id) || typeof wolt !== 'string') throw new Error('Invalid mailbox option');
    const choice = element('option', '', wolt);
    choice.value = mailbox_id;
    lead.append(choice);
    const label = element('label', 'member-row');
    const input = element('input');
    input.type = 'checkbox';
    input.checked = current.some(m => m.mailbox_id === mailbox_id);
    boxes.set(mailbox_id, input);
    label.append(avatar(wolt), element('strong', '', wolt), input);
    memberChoices.append(label);
  }
  lead.value = activeLead ? String(activeLead.mailbox_id) : '';
  leadLabel.append(lead);
  const warning = element('p', 'teams-warning', 'No active team lead. Choose a lead to save.');
  function updateLead() {
    const selected = Number(lead.value);
    for (const [mailbox, input] of boxes) {
      input.disabled = mailbox === selected;
      if (input.disabled) input.checked = true;
    }
    warning.hidden = !id || Boolean(lead.value);
  }
  lead.addEventListener('change', updateLead);
  updateLead();
  fields.append(nameLabel, leadLabel, warning, memberChoices);
  const links = element('div');
  const actions = element('div', 'settings-actions');
  const save = element('button', 'btn teams-link', id ? 'Save settings' : 'Create team');
  save.type = 'submit';
  save.disabled = options.length === 0;
  const notice = element('p', 'team-hint');
  notice.setAttribute('role', 'status');
  actions.append(save, link('Back', id ? '#room/' + id : '#teams'), notice);
  let saving = false;
  function lock(value) {
    saving = value;
    fields.disabled = value;
    save.disabled = value || !options.length;
    for (const control of links.querySelectorAll('button')) control.disabled = value;
  }
  function failure(error, unknown) {
    if (signal.aborted) return;
    if ([401, 403].includes(error.status)) { readOnly(); return; }
    if ([404, 409, 422].includes(error.status)) {
      notice.textContent = 'Change refused. Check the name, lead and current roster.';
      lock(false);
    } else {
      notice.replaceChildren(document.createTextNode(unknown + ' '), button('Reload saved state', 'text-action', reload));
    }
  }
  async function unlink(provider) {
    if (saving || !window.confirm('Unlink this private ' + provider + ' mirror?')) return;
    lock(true);
    try {
      const result = await api('mirror/unlink', signal, {team_id: id, provider});
      if (!Array.isArray(result.mirrors)) throw new Error();
      if (signal.aborted) return;
      links.replaceChildren(mirrorList(result.mirrors, id, unlink));
      notice.textContent = 'Mirror unlinked.';
      lock(false);
    } catch (error) { failure(error, 'Unlink status unknown.'); }
  }
  links.append(mirrorList(mirrors, id, id ? unlink : undefined));
  if (!id) links.append(element('p', 'team-hint', 'Create the team before linking a private chat.'));
  form.append(fields, links, actions);
  panel.replaceChildren(form);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (saving || !name.value.trim() || !lead.value) return;
    const body = {name: name.value.trim(), lead: Number(lead.value),
      members: [...boxes].filter(([, input]) => input.checked).map(([mailbox]) => mailbox)};
    if (id) body.team_id = id;
    lock(true);
    try {
      const saved = await api('settings', signal, body);
      if (signal.aborted) return;
      if (!Number.isSafeInteger(saved.team?.team_id) || (id && saved.team.team_id !== id)) throw new Error();
      if (!id) location.hash = '#room/' + saved.team.team_id;
      else {
        renderSettings(panel, saved, id, signal, reload, readOnly);
        panel.querySelector('[role=status]').textContent = 'Settings saved.';
        panel.parentElement.querySelector('.team-hero h1').textContent = saved.team.name;
        const shortcut = document.querySelector('#team-shortcuts a[href="#room/' + id + '"]');
        if (shortcut) shortcut.textContent = saved.team.name;
      }
    } catch (error) { failure(error, 'Save status unknown. Check the directory before trying again.'); }
  });
}
