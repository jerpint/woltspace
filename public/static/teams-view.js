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

