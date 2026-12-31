// push.ts: the app asks the lodge for its notification key. No answer is not a "no": it asks again.
import test from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { createServer } from "vite";

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "https://lodge.example/" });
const GLOBALS = [
  "window",
  "document",
  "navigator",
  "HTMLElement",
  "Node",
  "Event",
  "MouseEvent",
  "localStorage",
  "Element",
  "KeyboardEvent",
  "CustomEvent",
  "FocusEvent",
  "MutationObserver",
  "NodeFilter",
  "getComputedStyle",
  "DocumentFragment",
  "location",
];
for (const key of GLOBALS)
  Object.defineProperty(globalThis, key, {
    value:
      typeof dom.window[key] === "function" && key === "getComputedStyle"
        ? dom.window[key].bind(dom.window)
        : dom.window[key],
    configurable: true,
  });
globalThis.addEventListener = dom.window.addEventListener.bind(dom.window);
globalThis.removeEventListener = dom.window.removeEventListener.bind(dom.window);
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

// a phone that can take notifications, with none asked for yet
Object.defineProperty(dom.window.navigator, "serviceWorker", {
  value: { register: async () => ({}) },
  configurable: true,
});
dom.window.PushManager = function PushManager() {};
dom.window.Notification = { permission: "default" };
globalThis.Notification = dom.window.Notification;
let answers = [];
let asked = 0;
globalThis.fetch = async (url) => {
  assert.equal(String(url), "/api/push");
  asked++;
  const next = answers.shift();
  if (next === "down") throw new TypeError("Failed to fetch");
  return { ok: next.status === 200, status: next.status, json: async () => next.body };
};

const { createRoot } = await import("react-dom/client");
const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const { usePush, RETRY_AFTER } = await vite.ssrLoadModule("/src/push.ts");
await vite.close();

function Bell() {
  return React.createElement("p", null, usePush(() => {}).state);
}
async function mount(t) {
  asked = 0;
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => root.render(React.createElement(Bell)));
  await settle();
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });
  return host;
}
// let the promises of one ask run out (the timers are held still)
const settle = () =>
  act(async () => {
    for (let i = 0; i < 20; i++) await Promise.resolve();
  });
const wait = async (t, ms) => {
  await act(async () => t.mock.timers.tick(ms));
  await settle();
};

test("a lodge that gives no answer is asked again, and its answer then counts", async (t) => {
  answers = [{ status: 502, body: { error: "not running" } }, "down", { status: 200, body: { key: "BGtl" } }];
  const host = await mount(t);
  assert.equal(host.textContent, "off"); // nothing known yet: never "this lodge can't"
  await wait(t, RETRY_AFTER[0]);
  assert.equal(asked, 2);
  assert.equal(host.textContent, "off");
  await wait(t, RETRY_AFTER[1]);
  assert.equal(host.textContent, "ask");
  await wait(t, 600000);
  assert.equal(asked, 3); // answered: no more asks
});

test("a lodge that answers with no key can't send them, and is not asked again", async (t) => {
  answers = [{ status: 200, body: { key: "" } }];
  const host = await mount(t);
  assert.equal(host.textContent, "none");
  await wait(t, 600000);
  assert.equal(asked, 1);
});

test("after the last try it waits for the app to be looked at again", async (t) => {
  answers = [...RETRY_AFTER.map(() => "down"), "down", { status: 200, body: { key: "BGtl" } }];
  const host = await mount(t);
  for (const ms of RETRY_AFTER) await wait(t, ms);
  assert.equal(asked, RETRY_AFTER.length + 1);
  await wait(t, 600000);
  assert.equal(asked, RETRY_AFTER.length + 1);
  Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
  await act(async () => document.dispatchEvent(new dom.window.Event("visibilitychange")));
  await settle();
  assert.equal(host.textContent, "ask");
});
