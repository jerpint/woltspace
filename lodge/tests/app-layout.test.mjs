import test from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { createServer } from "vite";

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "https://lodge.example/#c=c1" });
for (const key of [
  "window",
  "document",
  "navigator",
  "location",
  "history",
  "localStorage",
  "HTMLElement",
  "Node",
  "Event",
  "MouseEvent",
  "CustomEvent",
])
  Object.defineProperty(globalThis, key, { value: dom.window[key], configurable: true });
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
globalThis.visualViewport = null;
window.scrollTo = () => {};
globalThis.addEventListener = window.addEventListener.bind(window);
globalThis.removeEventListener = window.removeEventListener.bind(window);
globalThis.requestAnimationFrame = (f) => setTimeout(f, 0);
globalThis.cancelAnimationFrame = clearTimeout;
let width = 390;
window.matchMedia = (query) => ({
  matches: /min-width:\s*(\d+)/.test(query) ? width >= Number(query.match(/min-width:\s*(\d+)/)[1]) : false,
  media: query,
  addEventListener() {},
  removeEventListener() {},
});
globalThis.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
};
const me = "owner@example.com";
const state = {
  title: "lodge",
  me,
  host: me,
  lodge: true,
  members: {
    people: [{ email: me, name: "Owner", color: "#b85c38" }],
    wolts: [{ wolt: "rocky", creature: "raccoon", owner: me }],
  },
  working: {},
  seen: {},
  tabs: [],
  names: {},
  groups: {},
  pages: {},
  reactions: {},
  who: { c1: { rocky: "in" } },
  who_default: "out",
  messages: [
    { id: "c1", n: 1, at: 1, kind: "human", email: me, text: "First chat" },
    {
      id: "m1",
      n: 2,
      at: 2,
      kind: "wolt",
      wolt: "rocky",
      owner: me,
      text: "Here is a page",
      thread: "c1",
      page: { id: "pg1", title: "Plan", v: 1 },
    },
  ],
};
globalThis.fetch = async (url) => ({
  ok: true,
  status: 200,
  json: async () =>
    String(url).startsWith("/api/state")
      ? state
      : String(url).startsWith("/api/page")
        ? { v: 1, title: "Plan", html: "<p>plan</p>", changes: [] }
        : {},
  headers: new Headers(),
});
const { createRoot } = await import("react-dom/client");
const vite = await createServer({
  plugins: [
    {
      name: "test-dock",
      enforce: "pre",
      resolveId(source, importer) {
        if (source === "./Dock" && importer?.endsWith("/App.tsx")) return "\0test-dock";
      },
      load(id) {
        if (id === "\0test-dock")
          return `import React from 'react'; export default function Dock() { return React.createElement('div', {'data-test-dock': ''}); }`;
      },
    },
  ],
  server: { middlewareMode: true },
  appType: "custom",
  logLevel: "error",
});
const { App } = await vite.ssrLoadModule("/src/App.tsx");

async function render(w) {
  width = w;
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  try {
    await act(async () => {
      root.render(React.createElement(App));
      await new Promise((r) => setTimeout(r, 50));
    });
  } catch (e) {
    await act(async () => root.unmount());
    host.remove();
    throw e;
  }
  // The dock is lazy-loaded. Wait for its stand-in rather than assuming a fast runner.
  if (w >= 1100)
    for (let n = 0; n < 40 && !host.querySelector("[data-test-dock]"); n++)
      await act(async () => {
        await new Promise((r) => setTimeout(r, 50));
      });
  return {
    host,
    async close() {
      await act(async () => root.unmount());
      host.remove();
    },
  };
}
test.after(async () => {
  await vite.close();
  dom.window.close();
});

test("App chooses its phone, medium and dock layouts", async () => {
  for (const [w, hasBack, dock] of [
    [390, true, false],
    [1000, false, false],
    [1400, false, true],
  ]) {
    const app = await render(w);
    try {
      assert.equal(!!app.host.querySelector("[data-test-dock]"), dock, `dock at ${w}`);
      if (!dock) assert.equal(!!app.host.querySelector('[aria-label="Back to the chats"]'), hasBack, `back at ${w}`);
    } finally {
      await app.close();
    }
  }
});

async function click(el) {
  assert.ok(el, "expected control is present");
  await act(async () => el.dispatchEvent(new MouseEvent("click", { bubbles: true })));
}

test("the phone tray remembers its page across an App remount", async () => {
  let app = await render(390);
  try {
    await click(app.host.querySelector('[aria-label="What rocky shows you"]'));
    await click(app.host.querySelector('[role="tab"][title="Plan"]'));
    assert.equal(app.host.querySelector('[role="tab"][title="Plan"]').getAttribute("aria-selected"), "true");
    assert.equal(JSON.parse(localStorage.getItem("lodge-side")).c1.at, "p:pg1");
    await app.close();
    app = await render(390);
    await click(app.host.querySelector('[aria-label="What rocky shows you"]'));
    assert.equal(app.host.querySelector('[role="tab"][title="Plan"]').getAttribute("aria-selected"), "true");
  } finally {
    await app.close();
  }
});

test("on a phone the lodge's places sit along the bottom, and step aside for an open chat", async () => {
  const bar = (app) => app.host.querySelector("[data-places-bar]");
  let app = await render(390);
  try {
    assert.equal(!!bar(app), false, "an open chat has the whole screen");
    await click(app.host.querySelector('[aria-label="Back to the chats"]'));
    await act(async () => await new Promise((r) => setTimeout(r, 300)));
    assert.equal(!!bar(app), true, "back on the list, the bar is there");
    await click(bar(app).querySelector('[aria-label="Your wolts"]'));
    assert.match(app.host.textContent, /your wolts/);
    assert.equal(!!bar(app), true, "and it stays on the page it opened");
  } finally {
    await app.close();
  }
  app = await render(1000);
  try {
    assert.equal(!!bar(app), false, "a wider window has its own rail");
  } finally {
    await app.close();
  }
});
