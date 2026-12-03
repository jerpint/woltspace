import {api, avatar, button, element} from './teams-view.js';

const modes = new Map([['quiet', 'Quiet'], ['lead', 'Wake lead'], ['selected', 'Selected'], ['team', 'Whole team']]);

const drafts = new Map();

function receipt(post) {
  if (post.mode === 'quiet') return 'Posted quietly';
  const n = post.queued;
  const audience = post.mode === 'lead' ? 'Report to team lead · ' : '';
  const received = Array.isArray(post.received) ? post.received.filter(name => typeof name === 'string') : [];
  if (received.length === n && n) return audience + 'Received by ' + received.join(', ');
  const queued = 'Queued for ' + n + (n === 1 ? ' member' : ' members');
  return audience + queued + (received.length ? ' · Received by ' + received.join(', ') : '');
}

function timeline(posts, reply) {
  const list = element('ol', 'team-posts');
  list.setAttribute('aria-label', 'Room posts');
  const entries = new Map();
  for (const post of posts) {
    const row = element('li', 'team-post');
    const article = element('article');
    const heading = element('header', 'post-meta');
    const date = new Date(post.created_at * 1000);
    const time = element('time', '', date.toLocaleString(undefined, {dateStyle: 'medium', timeStyle: 'short'}));
    time.dateTime = date.toISOString();
    heading.append(avatar(post.author), element('strong', '', post.author), time);
    const meta = element('footer', 'post-meta');
    meta.append(element('span', '', receipt(post)), element('span', '', post.source),
      button('Reply', 'text-action', () => reply(post)));
    article.append(heading, element('p', 'post-text', post.text), meta);
    row.append(article);
    const parent = entries.get(post.parent_id);
    if (parent) {
      let children = parent.lastElementChild;
      if (children.tagName !== 'OL') {
        children = element('ol', 'team-replies');
        parent.append(children);
      }
      children.append(row);
    } else list.append(row);
    entries.set(post.id, row);
  }
  return posts.length ? list : element('p', 'team-hint', 'Start the first conversation.');
}

// The notice for a post the lodge refused for sure, so its draft unlocks; null when the
// answer leaves the post's fate open. A retry can still be refused for sure by the cap:
// the room looks the post up before it counts recipients, so nothing was posted.
export function refusal(error, retrying) {
  const cap = error.status === 409 && error.detail?.reason === 'too_many_members';
  if (retrying && !cap || ![404, 409, 422].includes(error.status)) return null;
  return cap ? 'Post refused: it would wake more than ' + error.detail.limit + ' wolts. Pick fewer members.'
    : 'Post refused. Check the team and your message before sending again.';
}

function validPost(post) {
  return post && Number.isSafeInteger(post.id) && Number.isFinite(post.created_at) &&
    typeof post.text === 'string' && typeof post.author === 'string' &&
    typeof post.source === 'string' && modes.has(post.mode) && Number.isSafeInteger(post.queued) && post.queued >= 0;
}

export function renderRoom(panel, team, {posts, members}, signal, readOnly, reload) {
  if (!Array.isArray(posts) || !posts.every(validPost) || !Array.isArray(members)) throw new Error('Invalid room');
  const id = team.team_id;
  const storageKey = 'woltspace.teams.room.pending.' + id;
  const room = element('section', 'team-box room');
  const heading = element('header', 'timeline-heading');
  heading.append(element('h2', '', 'Room timeline'), button('Refresh', 'text-action', reload));
  const stream = element('div');
  const form = element('form', 'room-compose');
  const context = element('div', 'reply-context');
  const field = element('textarea');
  field.rows = 3;
  field.required = true;
  field.setAttribute('aria-label', 'Message ' + team.name);
  field.placeholder = 'Message ' + team.name + '…';
  const choices = element('fieldset', 'room-modes');
  choices.append(element('legend', '', 'Delivery'));
  const picks = element('fieldset', 'room-picks');
  picks.append(element('legend', '', 'Choose members'));
  const audience = element('p', 'team-hint');
  const send = element('button', 'btn teams-link', 'Send');
  send.type = 'submit';
  const notice = element('p', 'team-hint');
  notice.setAttribute('role', 'status');
  const abandon = button('Start a separate message', 'text-action', () => {
    if (window.confirm('This post may already be saved. Start a separate message?')) {
      sessionStorage.removeItem(storageKey);
      pending = null;
      field.value = '';
      parentId = null;
      notice.textContent = '';
      update();
    }
  });
  form.append(context, field, choices, picks, audience, send, abandon, notice);
  room.append(heading, stream, form);
  panel.append(room);

  let pending, parentId = null, mode = 'lead', busy = false, storageError = false;
  const draft = drafts.get(id);
  const selected = new Set(draft?.selected);
  if (draft) {
    field.value = draft.text;
    mode = draft.mode;
    parentId = draft.parentId;
  }
  try {
    pending = JSON.parse(sessionStorage.getItem(storageKey));
    if (pending) {
      if (pending.team_id !== id || !Array.isArray(pending.selected) || !modes.has(pending.mode) ||
          typeof pending.text !== 'string' || !/^[a-f0-9]{32}$/.test(pending.submission_id)) throw new Error();
      parentId = pending.parent_id;
      mode = pending.mode;
      field.value = pending.text;
      selected.clear();
      pending.selected.forEach(value => selected.add(value));
      notice.textContent = 'Post status unknown. Retry the same post to confirm.';
    }
  } catch {
    storageError = true;
    notice.textContent = 'Check tab storage before posting.';
  }

  for (const [value, label] of modes) {
    const control = button(label, 'delivery-mode', () => { mode = value; update(); });
    control.dataset.mode = value;
    choices.append(control);
  }
  for (const member of members) {
    const option = element('label', 'member-choice');
    const input = element('input');
    input.type = 'checkbox';
    input.checked = selected.has(member.mailbox_id);
    input.addEventListener('change', () => {
      if (input.checked) selected.add(member.mailbox_id);
      else selected.delete(member.mailbox_id);
      update();
    });
    option.append(input, document.createTextNode(member.wolt));
    picks.append(option);
  }
  function update() {
    const locked = Boolean(pending || busy || storageError);
    if (!locked) {
      if (field.value || parentId !== null || selected.size || mode !== 'lead') {
        drafts.set(id, {text: field.value, parentId, mode, selected: [...selected]});
      } else drafts.delete(id);
    }
    field.readOnly = locked;
    choices.disabled = picks.disabled = locked;
    picks.hidden = mode !== 'selected';
    for (const control of choices.querySelectorAll('button')) {
      control.setAttribute('aria-pressed', control.dataset.mode === mode);
    }
    const lead = members.find(m => m.role === 'lead');
    const recipients = members.filter(m => selected.has(m.mailbox_id));
    audience.textContent = {
      quiet: 'Room history only · no wakes',
      lead: lead ? 'Goes to the active lead · ' + lead.wolt : 'No active team lead',
      selected: recipients.length ? 'Selected · ' + recipients.map(m => m.wolt).join(', ') : 'Choose who receives inbox mail.',
      team: 'Goes to the active members at send time.',
    }[mode];
    const canSend = mode === 'quiet' || (mode === 'lead' && lead) ||
      (mode === 'selected' && recipients.length) || (mode === 'team' && members.length);
    send.disabled = storageError || busy || (!pending && (!field.value.trim() || !canSend));
    send.textContent = busy ? 'Sending…' : pending ? 'Retry same post' : 'Send';
    abandon.hidden = !pending || busy || storageError;
    context.replaceChildren();
    if (parentId !== null) {
      const parent = posts.find(post => post.id === parentId);
      context.append(element('span', '', parent ? 'Reply to ' + parent.author : 'Reply to earlier post'));
      if (!locked) context.append(button('Cancel reply', 'text-action', () => { parentId = null; update(); }));
    }
    for (const action of stream.querySelectorAll('button')) action.disabled = locked;
  }
  function showPosts() {
    stream.replaceChildren(timeline(posts, post => {
      parentId = post.id;
      update();
      field.focus();
    }));
  }

  field.addEventListener('input', update);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (send.disabled) return;
    const retrying = Boolean(pending);
    if (!pending) {
      const body = {team_id: id, submission_id: Array.from(crypto.getRandomValues(new Uint8Array(16)),
        byte => byte.toString(16).padStart(2, '0')).join(''), text: field.value,
        mode, parent_id: parentId, selected: mode === 'selected' ? [...selected] : []};
      try { sessionStorage.setItem(storageKey, JSON.stringify(body)); }
      catch { notice.textContent = 'Tab storage is unavailable. Your post has not been sent.'; return; }
      pending = body;
    }
    busy = true;
    update();
    try {
      const {post} = await api('room', signal, pending);
      if (!validPost(post)) throw new Error('Missing receipt');
      if (signal.aborted) return;
      sessionStorage.removeItem(storageKey);
      pending = null;
      if (!posts.some(p => p.id === post.id)) posts.push(post);
      parentId = null;
      field.value = '';
      mode = 'lead';
      selected.clear();
      picks.querySelectorAll('input').forEach(input => { input.checked = false; });
      showPosts();
      notice.textContent = receipt(post);
    } catch (error) {
      if (signal.aborted) return;
      if (error.status === 401 || error.status === 403) { readOnly(); return; }
      const refused = refusal(error, retrying);
      if (refused) {
        sessionStorage.removeItem(storageKey);
        pending = null;
        notice.textContent = refused;
      } else notice.textContent = 'Post status unknown. Retry the same post to confirm.';
    } finally {
      busy = false;
      if (!signal.aborted) update();
    }
  });
  showPosts();
  update();
}
