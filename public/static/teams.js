import {attachComposer} from './teams-composer.js';
import {api, button, element, landscape, link, mirrorList, roster, unavailable} from './teams-view.js';
import {renderRoom} from './teams-room.js';
import {renderSettings} from './teams-settings.js';

const directory = document.getElementById('team-directory');
const guide = document.getElementById('teams-guide');
const detail = document.getElementById('team-detail');
const title = document.querySelector('.teams-page h1');
const header = title.closest('header');
const rows = document.getElementById('directory-rows');
const status = document.getElementById('directory-status');
const retry = document.getElementById('directory-retry');
let request;

function clearDirectory() {
  request?.abort();
  request = null;
  rows.replaceChildren();
  detail.replaceChildren();
  detail.hidden = true;
  header.querySelector('a')?.remove();
  document.getElementById('team-shortcuts')?.remove();
  header.hidden = false;
  retry.hidden = true;
  guide.hidden = true;
  directory.hidden = false;
  title.textContent = 'Lodge teams';
  status.textContent = 'Loading teams…';
}

function teamRow(team) {
  const {team_id, name, lead} = team;
  if (!Number.isSafeInteger(team_id) || team_id < 1 || typeof name !== 'string' ||
      (lead !== null && typeof lead !== 'string')) throw new Error('Invalid team row');
  const row = element('li', 'ds-panel teams-card');
  row.dataset.teamId = team_id;
  landscape(row, team_id);
  const heading = element('h2', 'ds-panel-title');
  heading.append(link(name, '#room/' + team_id));
  row.append(heading, roster(team));
  attachComposer(row, team_id, name);
  return row;
}

function shortcuts(teams) {
  if (!teams.length) return;
  const nav = element('nav', 'team-shortcuts');
  nav.id = 'team-shortcuts';
  nav.setAttribute('aria-label', 'Lodge teams');
  nav.append(element('div', 'sidebar-section-label', 'Lodge teams'));
  for (const team of teams) {
    const item = link(team.name, '#room/' + team.team_id, 'sidebar-nav-item');
    if (location.hash.endsWith('/' + team.team_id)) item.setAttribute('aria-current', 'page');
    item.addEventListener('click', () => window.closeSidebar?.());
    nav.append(item);
  }
  document.querySelector('.sidebar-scroll')?.prepend(nav);
}

function roomHeader(team, settings) {
  const hero = element('header', 'team-hero');
  landscape(hero, team.team_id);
  hero.append(link('← Lodge teams', '#teams'), element('h1', 'ds-page-title', team.name));
  const tabs = element('nav', 'team-tabs');
  tabs.setAttribute('aria-label', 'Team views');
  const room = link('Room', '#room/' + team.team_id);
  const edit = link('Team settings', '#settings/' + team.team_id);
  (settings ? edit : room).setAttribute('aria-current', 'page');
  tabs.append(room, edit);
  detail.append(hero, tabs);
  return edit;
}

async function render(team, view, signal) {
  directory.hidden = true;
  header.hidden = true;
  detail.hidden = false;
  const edit = team && roomHeader(team, view === 'settings');
  if (!team) detail.append(link('← Lodge teams', '#teams'), element('h1', 'ds-page-title', 'Create team'));
  const id = team?.team_id;
  const query = id ? '?team_id=' + id : '';
  const panel = element('div', 'team-content');
  detail.append(panel);
  function readOnly() {
    if (signal.aborted) return;
    edit?.remove();
    panel.classList.remove('room-columns');
    panel.replaceChildren(element('p', 'team-hint', 'Room history and team settings require verified owner access.'));
    if (team) panel.append(roster(team));
  }
  try {
    if (view === 'new' || view === 'settings') {
      const saved = await api('settings' + query, signal);
      if (!signal.aborted) renderSettings(panel, saved, id, signal, reload, readOnly);
    } else {
      const data = await api('room' + query, signal);
      if (signal.aborted) return;
      const side = element('aside', 'team-side');
      const members = element('div', 'team-box');
      members.append(roster({...team, members: data.members}));
      side.append(members);
      panel.classList.add('room-columns');
      renderRoom(panel, team, data, signal, readOnly, reload);
      panel.append(side);
      try {
        const settings = await api('settings' + query, signal);
        if (!signal.aborted) {
          const mirrors = mirrorList(settings.mirrors, id);
          mirrors.append(link('Manage links →', '#settings/' + id));
          side.append(mirrors);
        }
      } catch (error) {
        if (signal.aborted) return;
        if ([401, 403].includes(error.status)) readOnly();
        else side.append(element('p', 'team-hint', 'Mirror status unavailable.'));
      }
    }
  } catch (error) {
    if (signal.aborted) return;
    if (unavailable(error)) readOnly();
    else panel.replaceChildren(element('p', '', 'Couldn’t load this team view.'), button('Retry', 'btn team-action', reload));
  }
}

async function loadDirectory() {
  if (document.hidden || request) return;
  request = new AbortController();
  const {signal} = request;
  try {
    const {teams} = await api('directory', signal);
    if (signal.aborted) return;
    const list = document.createDocumentFragment();
    for (const team of teams) list.append(teamRow(team));
    rows.replaceChildren(list);
    status.textContent = teams.length ? '' : 'No teams in this lodge';
    shortcuts(teams);
    const match = /^#(room|settings)\/(\d+)$/.exec(location.hash);
    const team = match && teams.find(t => t.team_id === Number(match[2]));
    if (team || location.hash === '#new') {
      await render(team, team ? match[1] : 'new', signal);
    } else {
      try {
        await api('settings', signal);
        if (!signal.aborted) {
          header.append(link('+ Create team', '#new', 'btn teams-link'));
        }
      } catch (error) {
        if (!signal.aborted && !unavailable(error)) status.textContent = 'Team setup is unavailable.';
      }
    }
  } catch (error) {
    if (signal.aborted) return;
    if (error.status === 404) {
      title.textContent = 'Teams';
      directory.hidden = true;
      guide.hidden = false;
    } else {
      status.textContent = 'Couldn’t load lodge teams.';
      retry.hidden = false;
    }
  }
}

function reload() {
  clearDirectory();
  loadDirectory();
}

if (directory) {
  retry.addEventListener('click', reload);
  window.addEventListener('hashchange', () => {
    window.scrollTo(0, 0);
    reload();
  });
  document.addEventListener('visibilitychange', () => document.hidden ? clearDirectory() : loadDirectory());
  window.addEventListener('pagehide', clearDirectory);
  window.addEventListener('pageshow', loadDirectory);
  reload();
}
