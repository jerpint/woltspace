export function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

export function link(text, hash, className = '') {
  const node = element('a', className, text);
  node.href = hash;
  return node;
}

export function button(text, className, action) {
  const node = element('button', className, text);
  node.type = 'button';
  node.addEventListener('click', action);
  return node;
}

export async function api(path, signal, body) {
  const options = {signal, cache: 'no-store', redirect: 'error'};
  if (body !== undefined) Object.assign(options, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
  });
  const response = await fetch('/api/teams/' + path, options);
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}));
    throw Object.assign(new Error('Request failed'), {status: response.status, detail});
  }
  return response.json();
}

export function unavailable(error) {
  return [401, 403, 404].includes(error.status);
}

export function avatar(name) {
  const mark = element('span', 'team-avatar', Array.from(name.trim())[0]?.toUpperCase() || '·');
  mark.setAttribute('aria-hidden', 'true');
  return mark;
}

export function roster(team) {
  const box = element('section', 'team-roster');
  const members = team.members;
  if (!Array.isArray(members) || !members.some(member => member.role === 'lead')) {
    const label = team.lead === null ? 'No active team lead' : 'Lead · ' + team.lead;
    box.append(element('p', team.lead === null ? 'teams-warning' : 'ds-page-description', label));
  }
  if (members === undefined) return box;
  const heading = element('h3', 'roster-title', 'Members');
  heading.append(element('span', 'team-count', members.length));
  box.append(heading);
  if (!members.length) {
    box.append(element('p', 'ds-page-description', 'No active members'));
    return box;
  }
  const list = element('ul', 'member-list');
  list.setAttribute('aria-label', 'Members of ' + team.name);
  for (const {wolt, role} of members) {
    if (typeof wolt !== 'string' || !['lead', 'member'].includes(role)) throw new Error('Invalid member');
    const row = element('li', 'member-row');
    row.append(avatar(wolt), element('strong', '', wolt),
      element('span', role === 'lead' ? 'role-lead' : 'role-member', role === 'lead' ? 'Lead' : 'Member'));
    list.append(row);
  }
  box.append(list);
  return box;
}

export function landscape(node, id) {
  node.style.setProperty('--scene-position', ['0%', '50%', '100%'][(id - 1) % 3]);
}

export function mirrorList(mirrors, teamId, unlink) {
  const box = element('section', 'team-box mirrors');
  box.append(element('h3', '', 'Private mirrors'));
  for (const provider of ['telegram', 'slack']) {
    const binding = mirrors.find(item => item.provider === provider);
    const name = provider === 'telegram' ? 'Telegram' : 'Slack';
    const row = element('div', 'mirror-row');
    const info = element('div');
    info.append(element('strong', '', name), element('small', '', binding?.linked === true
      ? (provider === 'telegram' ? 'Linked · Private bot chat' : 'Linked · Owner DM')
      : binding?.linked === false ? 'Unlinked' : 'Unavailable'));
    row.append(info);
    if (binding?.linked === true && unlink) {
      const control = button('Unlink', 'btn team-action', () => unlink(provider, control));
      control.setAttribute('aria-label', 'Unlink ' + name);
      row.append(control);
    }
    if (unlink && binding?.linked === false) {
      const command = (provider === 'telegram' ? '/team_room ' : '!team_room ') + teamId;
      const hint = element('p', 'team-hint', provider === 'telegram' ? 'In your private bot chat, send ' : 'In your owner DM, send ');
      hint.append(element('code', '', command));
      info.append(hint);
    }
    box.append(row);
  }
  if (unlink) box.append(element('p', 'team-hint', 'Reply to a mirrored post in its private chat to continue the room thread.'));
  return box;
}
