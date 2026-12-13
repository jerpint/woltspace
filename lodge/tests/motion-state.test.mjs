import { test } from "node:test";
import { execFileSync } from "node:child_process";

// Node 22.12 supports type stripping behind a flag; later Node 22 releases enable it by default.
test("motion eligibility and honest send handoff", () => {
  execFileSync(
    process.execPath,
    [
      "--experimental-strip-types",
      "--input-type=module",
      "-e",
      `
    import assert from 'node:assert/strict';
    import { incomingMotionEligible as eligible, markSentMotion, takeSentMotion } from './src/sentMotion.ts';
    import { sendHandoff as handoff } from './src/sendHandoff.ts';
    let now = Date.now;
    try {
      Date.now = () => 1000; markSentMotion('fresh');
      assert.equal(takeSentMotion('fresh'), true); assert.equal(takeSentMotion('fresh'), false);
      markSentMotion('late'); Date.now = () => 6001; assert.equal(takeSentMotion('late'), false);
    } finally { Date.now = now; }
    const opts = { initialized: true, visible: true, after: 10, me: 'me', now: 100 };
    const msg = { n: 11, at: 99, kind: 'wolt' };
    assert.equal(eligible(msg, opts), true);
    for (const x of [{ initialized: false }, { visible: false }, { after: 11 }]) assert.equal(eligible(msg, {...opts, ...x}), false);
    for (const x of [{ at: 90 }, { at: 101 }, { kind: 'patch' }, { kind: 'activity' }, { kind: 'wolt', meta: { note: 'session' } }, { kind: 'human', email: 'me' }]) assert.equal(eligible({...msg, ...x}, opts), false);
    assert.equal(eligible({...msg, kind: 'human', email: 'you'}, opts), true);
    const p = { cid: 'one', kind: 'human', email: 'me', pending: true };
    assert.deepEqual(handoff('', p, 'me'), { pendingId: 'one', phase: 'sending' });
    assert.equal(handoff('one', {...p, pending: false}, 'me').phase, 'sent');
    assert.equal(handoff('one', {...p, pending: false, failed: true}, 'me').phase, '');
    assert.equal(handoff('', {...p, pending: false}, 'me').phase, '');
    assert.equal(handoff('one', {...p, kind: 'wolt'}, 'me').phase, '');
    assert.equal(handoff('one', {...p, email: 'other'}, 'me').phase, '');
  `,
    ],
    { cwd: new URL("..", import.meta.url), stdio: "pipe" },
  );
});
