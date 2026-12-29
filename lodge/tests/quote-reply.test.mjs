// Replying to quoted words: the message that gets sent, and the message box that collects the quotes.
import assert from "node:assert/strict";
import test from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { createServer } from "vite";
import { MAX_QUOTE, clipQuote, composeQuoted, hasAnswer, occurrence, previewText, readQuoted } from "../src/quotes.js";

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "https://lodge.example/" });
for (const key of [
  "window",
  "document",
  "navigator",
  "Element",
  "HTMLElement",
  "Node",
  "Event",
  "MouseEvent",
  "localStorage",
  "location",
])
  Object.defineProperty(globalThis, key, { value: dom.window[key], configurable: true });
globalThis.requestAnimationFrame = (f) => setTimeout(f);
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
dom.window.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} });
const { createRoot } = await import("react-dom/client");
const vite = await createServer({
  server: { middlewareMode: true, hmr: false, watch: null },
  appType: "custom",
  logLevel: "error",
});
const { Composer } = await vite.ssrLoadModule("/src/Composer.tsx");
const store = await vite.ssrLoadModule("/src/quoteStore.ts");
await vite.close();

const quote = (text, more) => ({ id: text, text, answer: "", n: 1, at: 0, occurrence: 0, ...more });

test("one quote is answered by the message box", () => {
  assert.equal(
    composeQuoted([quote("line one\n\nline two")], " yes "),
    'Quote: "line one\n   \n   line two"\nReply: yes',
  );
});

test("several quotes go in reading order, each with its answer, then anything else", () => {
  const later = quote("second", { n: 2, answer: "b" });
  const first = quote("first", { answer: "a", occurrence: 2 });
  assert.equal(
    composeQuoted([later, first], "also"),
    '[2 quote replies]\n\n1. Quote: "first" (occurrence 2)\n   Reply: a\n\n2. Quote: "second"\n   Reply: b\n\nAlso: also',
  );
});

test("a sent reply is read back for the chat, and look-alikes are left as they are", () => {
  const one = quote('say "hi"\n\nReply: not mine', { answer: "sure\n\nAlso: still the answer" });
  const two = quote("second", { n: 2, occurrence: 3, answer: "no" });
  for (const [quotes, rest] of [
    [[one], ""],
    [[one, two], "and\nthen"],
    [[quote("bare"), two], ""],
  ]) {
    const sent = composeQuoted(quotes, rest);
    const read = readQuoted(sent);
    assert.deepEqual(
      read.quotes.map((q) => [q.text, q.answer, q.occurrence]),
      quotes.map((q) => [q.text, q.answer, q.occurrence]),
    );
    assert.equal(read.also, rest);
  }
  assert.equal(previewText(composeQuoted([quote("x", { answer: "a" }), two], "b")), "a · no · b");
  for (const typed of ['Quote: "unfinished', 'Quote: "x"\nmore words', "[2 quote replies]\nhello", "plain"]) {
    assert.equal(readQuoted(typed), null);
    assert.equal(previewText(typed), typed);
  }
});

test("a bare quote is nothing to send, and a long one is cut", () => {
  assert.equal(hasAnswer([quote("x")], "  "), false);
  assert.equal(hasAnswer([quote("x", { answer: "y" })], ""), true);
  assert.equal(clipQuote("a".repeat(MAX_QUOTE + 50)).length, MAX_QUOTE + 1);
  assert.equal(occurrence("run it, then run it", "", "then"), 0);
  assert.equal(occurrence("run it, then run it", "run it, then ", "run it"), 2);
});

async function box(t, sent) {
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const props = { draft: "t1", quoteFrom: "t1", wolts: [], me: "o@x", onText: (s) => sent.push(s) };
  await act(async () => root.render(React.createElement(Composer, { ...props, onFiles() {}, onMic() {} })));
  t.after(async () => {
    await act(async () => root.unmount());
    store.clearQuotes("t1");
    host.remove();
  });
  return host;
}

async function type(el, value) {
  const set = Object.getOwnPropertyDescriptor(dom.window.HTMLTextAreaElement.prototype, "value").set;
  await act(async () => {
    set.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
    await new Promise((done) => setTimeout(done, 5));
  });
}

const press = (el) => act(async () => el.dispatchEvent(new MouseEvent("click", { bubbles: true })));

test("a chat takes quotes only while its message box is on screen", async (t) => {
  assert.equal(store.canQuote("t1"), false);
  await box(t, []);
  assert.equal(store.canQuote("t1"), true);
});

test("two quotes get a field each and are sent as one message", async (t) => {
  const sent = [];
  const host = await box(t, sent);
  await act(async () => {
    store.addQuote("t1", 2, "second point");
    store.addQuote("t1", 1, "first point");
  });
  const fields = host.querySelectorAll("textarea[data-answer]");
  assert.equal(fields.length, 2);
  assert.equal(host.querySelector('[aria-label="Send"]'), null);
  await type(fields[0], "agreed");
  await type(fields[1], "not this one");
  await press(host.querySelector('[aria-label="Send"]'));
  assert.deepEqual(sent, [
    '[2 quote replies]\n\n1. Quote: "first point"\n   Reply: agreed\n\n2. Quote: "second point"\n   Reply: not this one',
  ]);
  assert.equal(host.querySelectorAll("[data-pending-quote]").length, 0);
});

test("what you typed for one quote moves to its field when a second joins", async (t) => {
  const host = await box(t, []);
  await act(async () => {
    store.addQuote("t1", 1, "first");
  });
  await type(host.querySelector("textarea"), "about the first");
  await act(async () => {
    store.addQuote("t1", 2, "second");
  });
  assert.equal(host.querySelector("textarea[data-answer]").value, "about the first");
});

test("removing down to one quote moves its answer into the message box", async (t) => {
  const host = await box(t, []);
  await act(async () => {
    store.addQuote("t1", 1, "keep");
    store.addQuote("t1", 2, "drop");
  });
  await type(host.querySelector("textarea[data-answer]"), "typed already");
  await press(host.querySelectorAll('[aria-label="Remove quote"]')[1]);
  assert.equal(host.querySelector("textarea[data-answer]"), null);
  assert.equal(host.querySelector("textarea").value, "typed already");
});
