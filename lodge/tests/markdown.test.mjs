// Chat markdown: real markdown becomes blocks, anything else stays exactly the text typed.
//   node --test web/tests/markdown.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { parse, inline } from "../src/mdparse.js";

const plain = (t) => {
  const b = parse(t);
  assert.equal(b.length, 1);
  assert.equal(b[0].k, "text");
  return b[0].i;
};
const flat = (nodes) =>
  nodes
    .map((n) =>
      n.t === "s"
        ? n.v
        : n.t === "at"
          ? "@" + n.name
          : n.t === "code"
            ? "`" + n.v + "`"
            : `<${n.t}>${flat(n.c)}</${n.t}>`,
    )
    .join("");

test("text that is not markdown is not mangled", () => {
  for (const t of [
    "a single * star",
    "snake_case_names and _snake_case_names_",
    "2 * 3 * 4",
    "a | b lone pipe",
    "| just a pipe",
    "#hashtag is not a heading",
    "/usr/local/bin/foo_bar.py and ~/x/y",
    "3 * 4 = 12 and 5*6",
    "line one\n\nline two\n",
    "<b>html</b> <script>x()</script>",
    "[x](javascript:alert(1)) and [y](ftp://z)",
    "a ~ b ~ c",
    "email me @nobody",
  ]) {
    assert.ok(
      plain(t).every((n) => n.t === "s" || n.t === "at"),
      t,
    );
    assert.equal(flat(plain(t)), t);
  }
});

test("inline: what Words did, plus italic, strike and links", () => {
  assert.equal(
    flat(inline("see https://a.com/x, and **bold** `c` @sam")),
    "see <a>https://a.com/x</a>, and <b>bold</b> `c` @sam",
  );
  assert.equal(flat(inline("*it* and _it_ and ~~gone~~")), "<i>it</i> and <i>it</i> and <d>gone</d>");
  assert.deepEqual(inline("[docs](https://a.com/p?q=1)")[0], {
    t: "a",
    href: "https://a.com/p?q=1",
    c: [{ t: "s", v: "docs" }],
  });
  assert.equal(
    inline("[bad](javascript:x)").some((n) => n.t === "a"),
    false,
  );
  assert.equal(
    inline("foo@bar.com").some((n) => n.t === "at"),
    false,
  );
});

test("blocks: heading, list with nesting, ordered, quote, rule, code, table", () => {
  const b = parse(
    "# Title\n\nintro\n\n- a\n  - a1\n- b\n\n3. x\n4. y\n\n> quoted\n\n---\n\n```js\nlet a = 1;\n```\n\n| h1 | h2 |\n|:--|--:|\n| 1 | 2 |\n| 3 |",
  );
  assert.deepEqual(
    b.map((x) => x.k),
    ["h", "text", "list", "list", "quote", "hr", "code", "table"],
  );
  assert.equal(b[0].n, 1);
  assert.equal(b[2].items.length, 2);
  assert.equal(b[2].items[0].kids.items.length, 1);
  assert.equal(b[3].ordered && b[3].start, 3);
  assert.equal(b[4].b[0].k, "text");
  assert.deepEqual([b[6].lang, b[6].s], ["js", "let a = 1;"]);
  assert.deepEqual(b[7].align, ["left", "right"]);
  assert.equal(b[7].rows.length, 2);
  assert.equal(b[7].rows[1].length, 2);
});

test("an unclosed fence and a header without a delimiter row stay text", () => {
  assert.equal(parse("```\nnever closed").length, 1);
  assert.equal(parse("a | b\nc | d").length, 1);
});
