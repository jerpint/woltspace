// An acked receipt is kept this long after its ack (inbox.RETAIN_SECONDS), an unacked one
// until acked. The tab offers Retry same send one day less, inside that window.
export const replayDays = 30;
const retryWindow = (replayDays - 1) * 24 * 60 * 60 * 1000;
const states = new Map();
let selectedId;
let openForm;
let openToggle;

function storageKey(id) {
  return 'woltspace.teams.pending.' + id;
}

function teamState(id) {
  if (!states.has(id)) states.set(id, {draft: '', pending: null, busy: false, notice: ''});
  const state = states.get(id);
  if (!state.busy) {
    try {
      const saved = JSON.parse(sessionStorage.getItem(storageKey(id)));
      if (saved && (saved.body?.team_id !== id || typeof saved.body.text !== 'string' ||
          !/^[0-9a-f]{32}$/.test(saved.body.submission_id) || !Number.isFinite(saved.started))) {
        throw new Error('Invalid saved submission');
      }
      state.pending = saved;
      state.storageError = false;
    } catch {
      state.storageError = true;
    }
  }
  return state;
}

function canRetry(pending) {
  const age = Date.now() - pending.started;
  return age >= 0 && age < retryWindow;
}

function submissionId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)),
    byte => byte.toString(16).padStart(2, '0')).join('');
}

function updateForm(id, name, state) {
  state.toggle.textContent = state.pending ? 'Pending message' : 'Message team';
  if (id !== selectedId || !openForm) return;
  const field = openForm.elements.namedItem('team-message-text');
  const send = openForm.querySelector('[type=submit]');
  const pending = state.pending;
  const expired = pending && !canRetry(pending);
  field.value = pending ? pending.body.text : state.draft;
  field.readOnly = Boolean(pending);
  send.textContent = state.busy ? 'Sending…' : pending ? 'Retry same send' : 'Send to ' + name;
  send.disabled = state.storageError || state.busy || expired || !field.value.trim();
  openForm.querySelector('[data-new]').hidden = !pending || state.busy;
  openForm.querySelector('[role=status]').textContent = state.storageError
    ? 'Couldn’t read pending submissions. Check tab storage before sending.'
    : expired
    ? 'Queue status unknown. The retry window has ended. Check with the team before starting another message.'
    : state.notice || (pending && !state.busy ? 'Queue status unknown. Retry in this tab will queue this message if the first attempt did not.' : '');
}

const reasons = {
  mailbox_pending: 'its inbox is full', mailbox_bytes: 'its inbox is full',
  pending: 'the lodge inbox is full', pending_bytes: 'the lodge inbox is full', keys: 'the lodge inbox is full',
  no_mailbox: 'its inbox is closed', conflict: 'an earlier message conflicts',
};

// Every member by name: who has the message queued, and who did not and why.
function perMember(members) {
  const queued = members.filter(m => m.queued).map(m => m.wolt);
  const missed = members.filter(m => !m.queued).map(m => m.wolt + ' (' + (reasons[m.reason] || m.reason) + ')');
  return [queued.length ? 'Queued for ' + queued.join(', ') + '.' : '',
    missed.length ? 'Not queued for ' + missed.join(', ') + '.' : ''].filter(Boolean).join(' ');
}

async function submit(id, name, state) {
  if (state.busy || state.storageError) return;
  const previous = state.pending;
  if (previous && !canRetry(previous)) {
    updateForm(id, name, state);
    return;
  }
  if (!previous && !state.draft.trim()) return;
  const pending = previous || {
    started: Date.now(),
    body: {team_id: id, text: state.draft, submission_id: submissionId()},
  };
  try {
    // Record the exact submission before the request can reach the server.
    sessionStorage.setItem(storageKey(id), JSON.stringify(pending));
  } catch {
    state.notice = 'Couldn’t save the submission in this tab. Try again when tab storage is available.';
    updateForm(id, name, state);
    return;
  }
  state.busy = true;
  state.pending = pending;
  state.notice = '';
  updateForm(id, name, state);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 30000);
  try {
    let detail;
    const response = await fetch('/api/teams/message', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(pending.body), signal: controller.signal,
    });
    if (response.status === 200) {
      const {queued, members} = await response.json();
      if (!Number.isSafeInteger(queued) || queued < 1) throw new Error('Invalid receipt');
      sessionStorage.removeItem(storageKey(id));
      state.pending = null;
      state.draft = '';
      state.notice = name + ' · ' + (Array.isArray(members) ? perMember(members)
        : 'Queued for ' + queued + (queued === 1 ? ' member.' : ' members.')
          + ' Per-member results aren’t available for this send.');
    } else if (response.status === 409 && (detail = await response.json().catch(() => ({}))) &&
               (detail.error === 'send_refused' || !previous)) {
      // Nothing was queued under this submission (a first send that had queued any would
      // replay as 200): say why, member by member when the lodge says so. The draft stays.
      sessionStorage.removeItem(storageKey(id));
      state.draft = pending.body.text;
      state.pending = null;
      state.notice = detail.reason === 'too_many_members'
        ? 'Send refused: ' + name + ' has ' + detail.members + ' members and one send wakes at most '
          + detail.limit + '. Your draft is saved here.'
        : Array.isArray(detail.members)
        ? 'Send refused. ' + perMember(detail.members) + ' Your draft is saved here.'
        : 'Send refused. Your draft is saved here.';
    } else if (!previous && [404, 422].includes(response.status)) {
      sessionStorage.removeItem(storageKey(id));
      state.pending = null;
      state.notice = {404: 'Team messaging is unavailable.',
        422: 'Invalid message. Check the text and try again.'}[response.status];
    } else {
      throw new Error('Unconfirmed submission');
    }
  } catch {
    state.notice = 'Queue status unknown. Retry in this tab will queue this message if the first attempt did not.';
  } finally {
    clearTimeout(timer);
    state.busy = false;
    updateForm(id, name, state);
  }
}

export function attachComposer(row, id, name) {
  const state = teamState(id);
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'btn team-compose-toggle';
  toggle.textContent = state.pending ? 'Pending message' : 'Message team';
  toggle.setAttribute('aria-label', 'Message team · ' + name);
  toggle.setAttribute('aria-expanded', 'false');
  state.toggle = toggle;
  row.append(toggle);

  function open(focus) {
    openForm?.remove();
    openToggle?.setAttribute('aria-expanded', 'false');
    selectedId = id;
    openToggle = toggle;
    toggle.setAttribute('aria-expanded', 'true');
    const form = document.getElementById('team-composer').content.firstElementChild.cloneNode(true);
    openForm = form;
    form.querySelector('label').textContent = 'Message to ' + name;
    const field = form.querySelector('textarea');
    field.addEventListener('input', () => {
      if (state.storageError || state.pending) return;
      state.draft = field.value;
      state.notice = '';
      form.querySelector('[role=status]').textContent = '';
      form.querySelector('[type=submit]').disabled = !field.value.trim();
    });
    form.addEventListener('submit', event => {
      event.preventDefault();
      submit(id, name, state);
    });
    form.querySelector('[data-new]').addEventListener('click', () => {
      if (state.busy || !state.pending) return;
      if (!window.confirm('The previous message may already be queued. Start a separate message?')) return;
      sessionStorage.removeItem(storageKey(id));
      state.pending = null;
      state.draft = '';
      state.notice = '';
      updateForm(id, name, state);
      field.focus();
    });
    row.append(form);
    updateForm(id, name, state);
    if (focus) field.focus();
  }

  toggle.addEventListener('click', () => {
    if (openToggle === toggle && selectedId === id) {
      openForm.remove();
      openForm = null;
      selectedId = undefined;
      toggle.setAttribute('aria-expanded', 'false');
    } else {
      open(true);
    }
  });
  if (selectedId === id) open(false);
}
