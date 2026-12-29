import assert from 'node:assert/strict';
import { test } from 'node:test';
import { convert, link } from './sync.mjs';

const published = ['updates', 'testing'];

test('links: published pages, the rest of the repository, and outside', () => {
  assert.equal(link('updates.md', published), '/updates/');
  assert.equal(link('testing.md#keep-out', published), '/testing/#keep-out');
  assert.equal(link('digging-v0.md', published), 'https://github.com/jerpint/woltspace/blob/main/docs/digging-v0.md');
  assert.equal(link('../README.md#for-agents', published), 'https://github.com/jerpint/woltspace/blob/main/README.md#for-agents');
  for (const same of ['https://example.com/a.md', '#here', 'mailto:a@example.com']) assert.equal(link(same, published), same);
});

test('the first heading becomes the title and code is left alone', () => {
  const { name, text } = convert('x', '# A `b` page\n\nSee [updates](updates.md).\n\n```md\n[u](updates.md)\n```\n\nInline `[u](updates.md)`.\n', published);
  assert.equal(name, 'x.md');
  assert.match(text, /^---\ntitle: "A b page"\ndescription: "See updates\."\n/);
  assert.match(text, /See \[updates\]\(\/updates\/\)/);
  assert.match(text, /```md\n\[u\]\(updates\.md\)\n```/);
  assert.match(text, /Inline `\[u\]\(updates\.md\)`/);
  assert.doesNotMatch(text, /^# /m);
});

test('a picture is copied along, and a page with no title is refused', () => {
  assert.deepEqual(convert('x', '# X\n\n![a](images/a.png)\n', published).images, ['images/a.png']);
  assert.throws(() => convert('x', 'no title\n', published), /must start with/);
});

test('the carousel marker makes an MDX page', () => {
  const { name, text } = convert('x', '# X\n\nHi.\n\n<!-- docs-site: phone carousel -->\n', published);
  assert.equal(name, 'x.mdx');
  assert.match(text, /<Carousel \/>/);
});

test("GitHub's note box becomes the site's", () => {
  const { text } = convert('x', '# X\n\n> [!NOTE]\n> Keep [this](updates.md).\n\nNext.\n', published);
  assert.match(text, /:::note\[🪵\]\nKeep \[this\]\(\/updates\/\)\.\n:::\n\nNext\./);
});
