import { test } from 'node:test';
import assert from 'node:assert/strict';
import { refusal } from '../public/static/teams-room.js';

const cap = {status: 409, detail: {error: 'room_refused', reason: 'too_many_members', limit: 8}};

test('a retry refused by the wake cap unlocks the draft and names the cap', () => {
  assert.equal(refusal(cap, true), 'Post refused: it would wake more than 8 wolts. Pick fewer members.');
  assert.equal(refusal(cap, false), refusal(cap, true));
});

test('any other refusal of a retry leaves the post unknown', () => {
  for (const status of [404, 409, 422, 503]) {
    assert.equal(refusal({status, detail: {error: 'room_refused'}}, true), null);
  }
  assert.equal(refusal({status: 409, detail: {error: 'conflict'}}, false),
    'Post refused. Check the team and your message before sending again.');
  assert.equal(refusal({status: 503, detail: {}}, false), null);
});
