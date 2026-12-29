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
dom.window.setTimeout = setTimeout; // so that clearTimeout knows its timers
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
const { Reactable } = await vite.ssrLoadModule("/src/React.tsx");
const { BACK_EDGE, REPLY_AT } = await vite.ssrLoadModule("/src/swipeReply.ts");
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

test("a quote says which wolt wrote it, so a group chat knows who is answered", () => {
  const pip = quote("Cache it", { by: "pip", answer: "yes" });
  const moss = quote("Drop it", { by: "moss", n: 2, answer: "no" });
  assert.equal(composeQuoted([pip], ""), 'Quote from pip: "Cache it"\nReply: yes');
  const sent = composeQuoted([pip, moss], "");
  assert.equal(
    sent,
    '[2 quote replies]\n\n1. Quote from pip: "Cache it"\n   Reply: yes\n\n2. Quote from moss: "Drop it"\n   Reply: no',
  );
  assert.deepEqual(
    readQuoted(sent).quotes.map((q) => q.by),
    ["pip", "moss"],
  );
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

// one finger over a wolt's message, inside a chat that has its own swipe (App.tsx, swipe back)
async function swipe(t, { from, to, down = 0, kind = "wolt" }) {
  const back = [];
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const m = { id: "m1", thread: "t1", n: 4, kind, wolt: "pip", text: "Shall I cache it?", at: 1 };
  const ctx = { react() {}, wolts: [], people: [], me: "o@x", all: [], seen: {} };
  const words = React.createElement("p", null, m.text);
  await act(async () =>
    root.render(
      React.createElement(
        "div",
        { onTouchStart: () => back.push("start") },
        React.createElement(Reactable, { m, ctx, mine: false }, words),
      ),
    ),
  );
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });
  const el = host.querySelector("p");
  const touch = (type, x, y) =>
    act(async () => {
      const e = new Event(type, { bubbles: true, cancelable: true });
      e.touches = type === "touchend" ? [] : [{ clientX: x, clientY: y }];
      el.dispatchEvent(e);
    });
  await touch("touchstart", from, 100);
  await touch("touchmove", from + (to - from) / 2, 100 + down / 2);
  await touch("touchmove", to, 100 + down);
  await touch("touchend");
  return back;
}
const far = BACK_EDGE + 20 + REPLY_AT;

test("swiping a wolt's message quotes it and goes to the message box, and the chat stays open", async (t) => {
  const host = await box(t, []);
  assert.deepEqual(await swipe(t, { from: BACK_EDGE + 10, to: far }), [], "the chat's swipe back never sees it");
  const [q] = store.quotesFor("t1");
  assert.deepEqual([q.text, q.by, q.n], ["Shall I cache it?", "pip", 4]);
  assert.match(host.querySelector("[data-pending-quote]").textContent, /pip/);
  assert.equal(document.activeElement, host.querySelector("textarea"));
});

test("a second swipe goes to that quote's own field", async (t) => {
  const host = await box(t, []);
  await act(async () => {
    store.addQuote("t1", 1, "first", "moss");
  });
  await swipe(t, { from: BACK_EDGE + 10, to: far });
  assert.equal(document.activeElement, host.querySelectorAll("textarea[data-answer]")[1]);
});

test("a swipe from the edge of the screen, and one on a person's message, are left to swipe back", async (t) => {
  await box(t, []);
  assert.deepEqual(await swipe(t, { from: BACK_EDGE - 1, to: far }), ["start"]);
  assert.deepEqual(await swipe(t, { from: BACK_EDGE + 10, to: far, kind: "human" }), ["start"]);
  assert.equal(store.quotesFor("t1").length, 0);
});

test("with no message box to quote into, the whole message still swipes back", async (t) => {
  assert.deepEqual(await swipe(t, { from: BACK_EDGE + 10, to: far }), ["start"]);
});

test("a short swipe, a scroll and a swipe to the left quote nothing", async (t) => {
  await box(t, []);
  await swipe(t, { from: BACK_EDGE + 10, to: BACK_EDGE + 40 });
  await swipe(t, { from: BACK_EDGE + 10, to: far, down: 200 });
  await swipe(t, { from: 300, to: 100 });
  assert.equal(store.quotesFor("t1").length, 0);
});
