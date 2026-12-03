import {attachComposer} from './teams-composer.js';

const directory = document.getElementById('team-directory');
const guide = document.getElementById('teams-guide');
const title = document.querySelector('.teams-page h1');
const rows = document.getElementById('directory-rows');
const status = document.getElementById('directory-status');
const retry = document.getElementById('directory-retry');
let request;

function clearDirectory() {
  request?.abort();
  request = null;
  rows.replaceChildren();
  retry.hidden = true;
  guide.hidden = true;
  directory.hidden = false;
  title.textContent = 'Lodge teams';
  status.textContent = 'Loading teams…';
}

function teamRow({team_id, name, lead}) {
  if (!Number.isSafeInteger(team_id) || typeof name !== 'string' ||
      (lead !== null && typeof lead !== 'string')) {
    throw new Error('Invalid team row');
  }
  const row = document.createElement('li');
  row.className = 'ds-panel teams-card';
  row.dataset.teamId = team_id;
  const heading = document.createElement('h2');
  heading.className = 'ds-panel-title';
  heading.textContent = name;
  const detail = document.createElement('p');
  detail.className = 'ds-page-description';
  if (lead === null) detail.classList.add('teams-warning');
  detail.textContent = lead === null ? 'No active team lead' : 'Lead · ' + lead;
  row.append(heading, detail);
  attachComposer(row, team_id, name);
  return row;
}

async function loadDirectory() {
  if (document.hidden || request) return;
  request = new AbortController();
  const {signal} = request;
  try {
    const response = await fetch('/api/teams/directory', {cache: 'no-store', signal});
    if (signal.aborted) return;
    if (response.status === 404) {
      title.textContent = 'Teams';
      directory.hidden = true;
      guide.hidden = false;
      return;
    }
    if (!response.ok) throw new Error('Directory unavailable');
    const {teams} = await response.json();
    if (signal.aborted) return;
    const list = document.createDocumentFragment();
    for (const team of teams) list.append(teamRow(team));
    rows.replaceChildren(list);
    status.textContent = teams.length ? '' : 'No teams in this lodge';
  } catch {
    if (signal.aborted) return;
    status.textContent = 'Couldn’t load lodge teams.';
    retry.hidden = false;
  }
}

if (directory) {
  retry.addEventListener('click', () => {
    clearDirectory();
    loadDirectory();
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) clearDirectory();
    else loadDirectory();
  });
  window.addEventListener('pagehide', clearDirectory);
  window.addEventListener('pageshow', loadDirectory);
  clearDirectory();
  loadDirectory();
}
