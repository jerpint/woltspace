import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';

// The lodge pages' shared helpers, from the real sprites.js.
const source = readFileSync(new URL('../public/static/sprites.js', import.meta.url), 'utf8');
const context = {};
runInNewContext(`${source}\nthis.h = { woltEmoji, woltBaseType, woltSpriteAvatar, RODENT_TYPES };`, context);
const { woltEmoji, woltBaseType, woltSpriteAvatar, RODENT_TYPES } = context.h;

test('a built-in wolt keeps its emoji, whatever the lodge sends', () => {
  assert.equal(woltEmoji({ type: 'raccoon', emoji: '⭐' }), '🦝');
  assert.equal(woltEmoji({ type: 'beaver' }), '🦫');
  assert.equal(woltEmoji(undefined), '🦫');
});

test('a custom creature shows its own emoji and behaves like its size', () => {
  const astre = { type: 'star', emoji: '⭐', base_type: 'raccoon' };
  assert.equal(woltEmoji(astre), '⭐');
  assert.equal(woltSpriteAvatar(astre.type, 20), null); // no pixel art: the emoji stands in
  assert.ok(RODENT_TYPES.has(woltBaseType(astre)));
  assert.equal(woltBaseType({ type: 'otter' }), 'otter');
});

// The model pages show for a wolt must be the one its session gets:
// its pin, else its creature's model on that engine, else its size's default.
const codex = { id: 'codex', models: { raccoon: 'gpt-5.5', otter: 'gpt-5.6-luna' },
  catalog: [{ id: 'gpt-5.5' }, { id: 'gpt-5.6-luna' }, { id: 'gpt-6-astra' }] };
const { woltDefaultModel } = (() => {
  const c = {};
  runInNewContext(`${source}\nthis.f = { woltDefaultModel };`, c);
  return c.f;
})();
const star = { type: 'star', base_type: 'raccoon', harness: 'codex', creature_models: { codex: 'gpt-6-astra' } };
const quick = { type: 'quick', base_type: 'otter', harness: 'codex', creature_models: {} };

test('an unpinned custom creature shows its own model, else its size default', () => {
  assert.equal(woltDefaultModel(star, codex), 'gpt-6-astra');
  assert.equal(woltDefaultModel(quick, codex), 'gpt-5.6-luna');
  assert.equal(woltDefaultModel({ ...star, creature_models: { codex: 'gone' } }, codex), 'gpt-5.5');
  assert.equal(woltDefaultModel({ type: 'beaver' }, { ...codex, models: { beaver: 'b' } }), 'b');
  const opencode = { id: 'opencode', freeform_model: true, models: { raccoon: 'openai/gpt-4o' }, catalog: [] };
  const own = { ...star, creature_models: { opencode: 'custom-provider/custom-model' } };
  assert.equal(woltDefaultModel(own, opencode), 'custom-provider/custom-model');
});
