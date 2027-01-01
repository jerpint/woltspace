import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';

const tuiSource = readFileSync(
  new URL('../templates/tui.html', import.meta.url),
  'utf8',
);

test('session page links home to the lodge', () => {
  assert.match(tuiSource, /<a class="tb-back tb-lodge" href="\/" title="Lodge" aria-label="Lodge">/);
  assert.match(tuiSource, /\.then\(s => \(s && s\.wolt\) \|\| guessedWolt\)/);
});

test('terminal opening checks only its session before attach or resume', () => {
  assert.match(tuiSource, /fetch\('\/sessions\/' \+ encodeURIComponent\(session\)\)/);
  assert.match(tuiSource, /s\.agent_alive === true/);
  assert.doesNotMatch(tuiSource, /fetch\('\/sessions'\)/);
  assert.match(tuiSource, /fetch\('\/sessions\/' \+ encodeURIComponent\(session\) \+ '\/resume'/);
});

async function runEnsureSessionAlive(record, resume = { ok: true, body: { status: 'running' } }) {
  const source = tuiSource.match(/async function ensureSessionAlive\(\) \{[\s\S]*?^  \}/m)?.[0];
  assert.ok(source, 'ensureSessionAlive function found');
  const calls = [];
  const context = {
    session: 'n00b-one',
    connectTUI: () => calls.push(['attach']),
    setStatus: (...args) => calls.push(['status', ...args]),
    encodeURIComponent,
    setTimeout: callback => { callback(); return 1; },
    fetch: async (url, options = {}) => {
      calls.push(['fetch', url, options.method || 'GET']);
      if (url.endsWith('/resume')) {
        if (resume.throw) throw new Error('resume request failed');
        return { ok: resume.ok, json: async () => resume.body };
      }
      return { ok: true, json: async () => record };
    },
  };
  await runInNewContext(`${source}; ensureSessionAlive()`, context);
  return calls;
}

test('terminal attaches to a running session with a live agent', async () => {
  const calls = await runEnsureSessionAlive({ status: 'running', agent_alive: true });
  assert.deepEqual(calls, [
    ['fetch', '/sessions/n00b-one', 'GET'],
    ['attach'],
  ]);
});

test('terminal resumes a tmux-alive session whose agent exited', async () => {
  const calls = await runEnsureSessionAlive({
    status: 'running', agent_alive: false, tmux_alive: true,
  });
  assert.deepEqual(calls, [
    ['fetch', '/sessions/n00b-one', 'GET'],
    ['status', 'connecting', 'resuming'],
    ['fetch', '/sessions/n00b-one/resume', 'POST'],
    ['attach'],
  ]);
});

test('terminal attaches to live tmux when resume fails', async () => {
  const calls = await runEnsureSessionAlive(
    { status: 'running', agent_alive: false, tmux_alive: true },
    { ok: false, body: { error: 'no conversation id' } },
  );
  assert.deepEqual(calls, [
    ['fetch', '/sessions/n00b-one', 'GET'],
    ['status', 'connecting', 'resuming'],
    ['fetch', '/sessions/n00b-one/resume', 'POST'],
    ['attach'],
  ]);
});

test('terminal reports resume failure when tmux is gone', async () => {
  const calls = await runEnsureSessionAlive(
    { status: 'orphaned', agent_alive: false, tmux_alive: false },
    { ok: false, body: { error: 'no conversation id' } },
  );
  assert.deepEqual(calls.at(-1), ['status', 'disconnected', 'resume failed']);
  assert.equal(calls.some(call => call[0] === 'attach'), false);
});

test('terminal attaches to live tmux when resume request throws', async () => {
  const calls = await runEnsureSessionAlive(
    { status: 'running', agent_alive: false, tmux_alive: true },
    { throw: true },
  );
  assert.deepEqual(calls.at(-1), ['attach']);
});

test('tui view=terminal shows the terminal alone and stops polling the view', () => {
  assert.match(tuiSource, /get\('view'\) === 'terminal'\) document\.body\.classList\.add\('bare'\)/);
  assert.match(tuiSource, /body\.bare #topbar, body\.bare #right, body\.bare #drag-handle \{ display: none; \}/);
  assert.match(tuiSource, /if \(!document\.body\.classList\.contains\('bare'\)\) \{[^}]*pollCurrent\(\);\s*setInterval\(pollCurrent, 2000\);/);
});

test('a bare terminal tells the page that frames it how its connection stands, only at its own address', () => {
  assert.match(tuiSource, /classList\.contains\('bare'\) && window\.parent !== window/);
  assert.match(tuiSource, /window\.parent\.postMessage\(\{ type: 'woltspace-terminal-status', session, state, text \}, location\.origin\)/);
});

test('the outside-link card gives way to the preview once the app runs, and not back', async () => {
  const source = /async function pollCurrent\(\) \{[\s\S]*?\n  \}/.exec(tuiSource)[0];
  const answers = [true, true, false, false, true].map(external => ({ url: 'http://localhost:4123/', external }));
  const poll = new Function('answers', 'shown', `
    let lastUrl = null, currentViewportMeta = null;
    const session = 's';
    const fetch = async () => ({ json: async () => answers.shift() });
    const loadView = url => { lastUrl = url; shown.push(currentViewportMeta.external); };
    ${source}
    return pollCurrent;
  `);
  const shown = [];
  const pollCurrent = poll(answers, shown);
  for (let i = 0; i < 5; i += 1) await pollCurrent();
  assert.deepEqual(shown, [true, false]);
});
