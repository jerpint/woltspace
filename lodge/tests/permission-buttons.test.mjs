// A wolt's first choice is filled in as its pick; Allow and Deny are drawn alike.
import test from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { createServer } from "vite";

const dom = new JSDOM("<!doctype html><html><body></body></html>", {
  url: "https://lodge.example/",
});
for (const key of [
  "window",
  "document",
  "navigator",
  "HTMLElement",
  "Element",
  "Node",
  "Event",
  "localStorage",
  "location",
  "MutationObserver",
])
  Object.defineProperty(globalThis, key, {
    value: dom.window[key],
    configurable: true,
  });
globalThis.getComputedStyle = dom.window.getComputedStyle.bind(dom.window);
globalThis.addEventListener = dom.window.addEventListener.bind(dom.window);
globalThis.removeEventListener = dom.window.removeEventListener.bind(dom.window);
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const { createRoot } = await import("react-dom/client");
const vite = await createServer({
  server: { middlewareMode: true },
  appType: "custom",
  logLevel: "error",
});
const { Message } = await vite.ssrLoadModule("/src/Message.tsx");
await vite.close();

async function choices(t, text) {
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const m = { id: "m1", n: 1, kind: "wolt", wolt: "w", text, ts: 0 };
  const ctx = {
    me: "a@b.c",
    all: [m],
    wolts: [],
    people: [],
    seen: {},
    view: () => {},
    sayIn: () => {},
    person: () => ({}),
    reactions: () => [],
    replies: () => [],
  };
  await act(async () => root.render(React.createElement(Message, { m, ctx })));
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });
  return [...host.querySelectorAll('[aria-label="Choices"] button')].map((b) => b.getAttribute("style"));
}

test("a wolt's first choice is filled in as its pick", async (t) => {
  const [first, second] = await choices(t, "Which?\nbuttons: merge it | wait");
  assert.notEqual(first, second);
});

test("Allow and Deny are drawn alike", async (t) => {
  const code = "\u200b\u200c\u200d\u2060\u200b\u200c\u200d\u2060";
  const [allow, deny] = await choices(t, `Permission needed: Bash\nbuttons: Allow${code} | Deny${code}`);
  assert.equal(allow, deny);
});
