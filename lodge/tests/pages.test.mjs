// A page's frame document and the order of its board's changes.
//   node --test web/tests/pages.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { POLICY, after, look, sealed } from "../src/pages.js";

test("the policy comes first, before the helper and the agent's own markup", () => {
  const doc = sealed("<!DOCTYPE html><html><head><script>evil()</script></head><body>hi</body></html>");
  assert.ok(doc.startsWith("<!doctype html>"), "our doctype, not the page's");
  const csp = doc.indexOf("Content-Security-Policy"),
    helper = doc.indexOf("window.shellphone"),
    page = doc.indexOf("evil()");
  assert.ok(csp > 0 && csp < helper && helper < page);
  assert.equal(doc.match(/<!doctype/gi).length, 1, "the page's own doctype is dropped");
});

test("the policy shuts every way out: no addresses for scripts, fetches, pictures, fonts or forms", () => {
  assert.match(POLICY, /default-src 'none'/);
  assert.match(POLICY, /form-action 'none'/);
  assert.match(POLICY, /base-uri 'none'/);
  for (const part of POLICY.split(";")) assert.doesNotMatch(part, /https?:|\*/, part);
});

test("a page without markup still gets a working frame", () => {
  assert.match(sealed(""), /window\.shellphone/);
  assert.match(sealed(undefined), /window\.shellphone/);
});

test("only changes not seen yet, in the room's order, once each", () => {
  const have = [
    { n: 1, op: "a" },
    { n: 2, op: "b" },
  ];
  const got = [{ n: 4, op: "d" }, { n: 2, op: "b" }, { n: 3, op: "c" }, { n: 4, op: "d" }, null, { op: "no n" }];
  assert.deepEqual(
    after(have, got).map((c) => c.n),
    [3, 4],
  );
  assert.deepEqual(after([], undefined), []);
});

test("WebRTC is closed both ways, before the helper and the page", () => {
  assert.match(POLICY, /webrtc 'block'/);
  const doc = sealed("<script>page()</script>");
  const lock = doc.indexOf("RTCPeerConnection"),
    csp = doc.indexOf("Content-Security-Policy");
  assert.ok(
    csp < lock && lock < doc.indexOf("window.shellphone") && doc.indexOf("window.shellphone") < doc.indexOf("page()"),
  );
  assert.match(doc, /x-dns-prefetch-control" content="off"/);
});

const page = (v, n, extra = {}) => ({
  v,
  title: "Plan",
  by: "becky",
  html: `<p>v${v}</p>`,
  changes: Array.from({ length: n }, (_, i) => ({ n: i + 1, op: i })),
  ...extra,
});
const room = (answers) => {
  const asked = [];
  return {
    asked,
    get: async (after, v) => {
      asked.push([after, v]);
      return answers.shift();
    },
  };
};

test("first look: the page and its whole board", async () => {
  const r = room([page(1, 2)]);
  const out = await look({ v: 0, changes: [] }, r.get);
  assert.equal(out.page.v, 1);
  assert.equal(out.page.changes.length, 2);
  assert.deepEqual(r.asked, [[0, 0]]);
});

test("the room out of reach is not the page gone, and nothing is lost", async () => {
  assert.deepEqual(await look({ v: 0, changes: [] }, room([null]).get), { error: "unreachable" });
  assert.deepEqual(await look({ v: 0, changes: [] }, room(["missing"]).get), { error: "missing" });
});

test("a new version swaps in only with its whole board: a failed second look keeps the old one", async () => {
  const cur = { v: 1, html: "<p>v1</p>", changes: page(1, 3).changes };
  const failed = room([{ ...page(2, 0), changes: [] }, null]);
  assert.deepEqual(await look(cur, failed.get), { error: "unreachable" });
  assert.deepEqual(
    failed.asked,
    [
      [3, 1],
      [0, 2],
    ],
    "asked from the old board, then the whole new one",
  );
  const ok = await look(cur, room([{ ...page(2, 0), changes: [] }, page(2, 4)]).get);
  assert.equal(ok.page.v, 2);
  assert.equal(ok.page.changes.length, 4, "the whole board, not just what came after the old one");
});

test("same version: only the changes not seen yet", async () => {
  const cur = { v: 1, changes: page(1, 2).changes };
  const r = room([
    {
      v: 1,
      changes: [
        { n: 2, op: 1 },
        { n: 3, op: 2 },
      ],
    },
  ]);
  const out = await look(cur, r.get);
  assert.deepEqual(
    out.fresh.map((c) => c.n),
    [3],
  );
  assert.deepEqual(r.asked, [[2, 1]]);
});

test("frame changes are paced across a rolling second and recover afterward", async () => {
  const { changeGate } = await import("../src/pages.js");
  let now = 0;
  const accept = changeGate("p", () => now);
  for (let i = 0; i < 5; i++) assert.ok(accept({ i }));
  now = 999;
  assert.equal(accept({ i: 5 }), null);
  now = 1000;
  assert.ok(accept({ i: 6 }));
});

test("unserializable and oversized frame changes are dropped without spending the allowance", async () => {
  const { changeGate } = await import("../src/pages.js");
  const accept = changeGate("p", () => 0),
    cycle = {};
  cycle.self = cycle;
  for (const op of [1n, cycle, undefined, "x".repeat(5000)]) assert.equal(accept(op), null);
  for (let i = 0; i < 5; i++) assert.ok(accept({ i }));
});

test("a board's answer is plain words of a sane length, and nothing else is one", async () => {
  const { sayOf } = await import("../src/pages.js");
  assert.equal(sayOf({ type: "say", text: "  Deploy  " }), "Deploy");
  assert.equal(sayOf({ type: "say", text: "↩ Ship it?\nYes" }), "↩ Ship it?\nYes"); // a quoted question keeps its line break
  assert.equal(sayOf({ type: "say", text: "a\u0000b\u0007c" }), "abc");
  for (const bad of [
    null,
    {},
    { type: "link", text: "x" },
    { type: "say" },
    { type: "say", text: 5 },
    { type: "say", text: "   " },
    { type: "say", text: "x".repeat(501) },
  ])
    assert.equal(sayOf(bad), "");
});

import { goOf, sealedSite } from "../src/pages.js";

test("a site page is sealed like any page, and says which page it is for its links", () => {
  const doc = sealedSite("<!DOCTYPE html><p>hi <a href='plans/a.html'>a</a></p>", "notes/index.html");
  assert.ok(doc.indexOf("Content-Security-Policy") < doc.indexOf("<p>hi"));
  assert.ok(doc.includes(POLICY));
  assert.ok(doc.includes('"https://x.invalid/notes/index.html"'));
  assert.ok(!/<!doctype html>[\s\S]*<!doctype/i.test(doc));
});

test("a page name can't break out of the script it is written into", () => {
  const doc = sealedSite("<p>x</p>", 'a"</script><script>alert(1)//.html');
  assert.ok(!doc.includes("</script><script>alert(1)"));
});

test("only a plain page of the same site is somewhere to go", () => {
  assert.equal(goOf({ type: "go", path: "plans/a.html" }), "plans/a.html");
  assert.equal(goOf({ type: "go", path: "" }), "index.html");
  assert.equal(goOf({ type: "go", path: "plans/" }), "plans/index.html");
  for (const bad of [
    "../x.html",
    "a/../../x.html",
    "/etc/passwd",
    ".hidden.html",
    "a.txt",
    "a.html?x=1",
    "a b.html",
    "x".repeat(300) + ".html",
    "a//b.html",
    "%2e%2e/x.html",
  ])
    assert.equal(goOf({ type: "go", path: bad }), "", bad);
  assert.equal(goOf({ type: "link", path: "a.html" }), "");
  assert.equal(goOf({ type: "go", path: 7 }), "");
  assert.equal(goOf(null), "");
});

import { otherOrigin } from "../src/pages.js";

test("a trusted site is framed only from a place that is truly another than the page", () => {
  const here = "https://phone.example.com";
  assert.equal(otherOrigin("https://lodge.example.com", here), "https://lodge.example.com");
  assert.equal(otherOrigin("https://lodge.example.com:8443", here), "https://lodge.example.com:8443");
  for (const same of [
    "https://phone.example.com",
    "https://phone.example.com:443",
    "https://PHONE.example.com",
    "https://phone.example.com/",
  ])
    assert.equal(otherOrigin(same, here), "", same); // the page's own place, however it is written
  for (const bad of [
    "http://lodge.example.com",
    "https://lodge.example.com/site",
    "https://lodge.example.com?x",
    "javascript:alert(1)",
    "data:text/html,x",
    "//lodge.example.com",
    "lodge.example.com",
    "",
    undefined,
    "https://",
  ])
    assert.equal(otherOrigin(bad, here), "", String(bad));
  assert.equal(otherOrigin("https://lodge.example.com", "https://lodge.example.com"), "");
});
