// Shimmering "working" line (Gnaw in App.tsx): follows opener.ts terminalFor() and opens
// via openTerminal(..., "chat") across no-reply-yet, switched-session, already-replied,
// group-chat, other-wolt, and no-terminal states.
import assert from "node:assert/strict";
import test from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { createServer } from "vite";

const dom = new JSDOM(
  '<!doctype html><html><head><meta http-equiv="Content-Security-Policy" content="frame-src \'self\'"></head><body></body></html>',
  { url: "https://lodge.example/" },
);
for (const key of [
  "window",
  "document",
  "navigator",
  "location",
  "history",
  "localStorage",
  "HTMLElement",
  "HTMLInputElement",
  "HTMLTextAreaElement",
  "HTMLIFrameElement",
  "Element",
  "Node",
  "NodeList",
  "HTMLCollection",
  "Event",
  "MouseEvent",
  "KeyboardEvent",
  "FocusEvent",
  "CustomEvent",
  "MutationObserver",
  "NodeFilter",
  "DocumentFragment",
]) {
  Object.defineProperty(globalThis, key, { value: dom.window[key], configurable: true });
}
Object.defineProperty(globalThis, "getComputedStyle", {
  value: dom.window.getComputedStyle.bind(dom.window),
  configurable: true,
});
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
delete dom.window.ontouchstart;
globalThis.visualViewport = null;
window.scrollTo = () => {};
Element.prototype.scrollTo = () => {};
Element.prototype.scrollIntoView = () => {};
globalThis.addEventListener = window.addEventListener.bind(window);
globalThis.removeEventListener = window.removeEventListener.bind(window);
globalThis.requestAnimationFrame = (f) => setTimeout(f, 0);
globalThis.cancelAnimationFrame = clearTimeout;
const realSetTimeout = globalThis.setTimeout;
globalThis.setTimeout = (fn, ms, ...args) => {
  const id = realSetTimeout(fn, ms, ...args);
  if ((ms ?? 0) >= 1000) id?.unref?.();
  return id;
};
window.setTimeout = globalThis.setTimeout;

let viewportWidth = 390;
window.matchMedia = (query) => ({
  matches: /min-width:\s*(\d+)/.test(query) ? viewportWidth >= Number(query.match(/min-width:\s*(\d+)/)[1]) : false,
  media: query,
  addEventListener() {},
  removeEventListener() {},
});
Object.defineProperty(window, "innerWidth", {
  get: () => viewportWidth,
  configurable: true,
});
globalThis.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
};
globalThis.IntersectionObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

const windowOpened = [];
window.open = (url, target, features) => {
  windowOpened.push({ url, target, features });
  return null;
};

globalThis.indexedDB = {
  open() {
    const req = { result: null, onupgradeneeded: null, onsuccess: null, onerror: null };
    const store = {
      put(val) {
        const r = { result: val.cid, onsuccess: null, onerror: null };
        queueMicrotask(() => r.onsuccess?.());
        return r;
      },
      delete() {
        const r = { result: undefined, onsuccess: null, onerror: null };
        queueMicrotask(() => r.onsuccess?.());
        return r;
      },
      getAll() {
        const r = { result: [], onsuccess: null, onerror: null };
        queueMicrotask(() => r.onsuccess?.());
        return r;
      },
    };
    req.result = {
      createObjectStore: () => store,
      transaction: () => ({ objectStore: () => store }),
    };
    queueMicrotask(() => {
      req.onupgradeneeded?.();
      req.onsuccess?.();
    });
    return req;
  },
};

const me = "pal@example.com";
const baseWolts = [
  { wolt: "alpha", creature: "raccoon", owner: me },
  { wolt: "beta", creature: "beaver", owner: me },
];

let mockState = null;
const dockOpened = [];

globalThis.fetch = async (input) => {
  const raw = typeof input === "string" ? input : input.url;
  const url = new URL(raw, "https://lodge.example");
  if (url.pathname === "/api/state") {
    const after = Number(url.searchParams.get("after") || "0");
    return new Response(
      JSON.stringify({
        ...mockState,
        messages: (mockState.messages || []).filter((m) => m.n > after),
      }),
      { status: 200, headers: { "content-type": "application/json" } },
    );
  }
  return new Response(JSON.stringify({ ok: true }), {
    status: 200,
    headers: { "content-type": "application/json" },
  });
};

const { createRoot } = await import("react-dom/client");
const vite = await createServer({
  plugins: [
    {
      name: "test-dock",
      enforce: "pre",
      resolveId(source, importer) {
        if (source.endsWith(".css")) return "\0empty-css";
        if (source === "./Dock" && importer?.endsWith("/App.tsx")) return "\0test-dock";
      },
      load(id) {
        if (id === "\0empty-css") return "export default '';";
        if (id === "\0test-dock")
          return `import React, { useEffect } from 'react';
import { ChatView } from '/src/App.tsx';
import { dockTerm } from '/src/Dock.tsx';
export default function Dock(d) {
  useEffect(() => {
    d.bridge.current = {
      open(s, from) {
        const c = d.chats.find((x) => x.id === s.thread);
        const term = c ? dockTerm(d, c) : { link: '', frame: '' };
        globalThis.__recordDockOpen?.({ s, from, term });
      },
      watch() {},
    };
    return () => { d.bridge.current = null; };
  }, [d]);
  const cur = d.chats.find((c) => c.id === d.thread);
  return React.createElement(
    "div",
    { "data-test-dock": "" },
    d.chats.map((c) =>
      React.createElement("button", { key: c.id, type: "button", onClick: () => d.onActive(c.id) }, c.last.text),
    ),
    cur
      ? React.createElement(ChatView, {
          list: [cur.root, ...(d.replies.get(cur.id) || [])],
          ctx: d.ctx,
          state: d.state,
          stick: { current: () => {} },
          place: cur.id,
        })
      : null,
    d.overlays,
  );
}`;
      },
    },
  ],
  server: { middlewareMode: true, hmr: false, watch: null },
  appType: "custom",
  logLevel: "error",
});
globalThis.__recordDockOpen = (entry) => dockOpened.push(entry);
const { App } = await vite.ssrLoadModule("/src/App.tsx");
await vite.ssrLoadModule("/src/Dock.tsx");

test.after(async () => {
  await vite.close();
  dom.window.close();
});

function makeState(overrides = {}) {
  return {
    title: "lodge",
    me,
    host: me,
    lodge: true,
    terminal_here: true,
    members: {
      people: [{ email: me, name: "Pal", color: "#b85c38" }],
      wolts: baseWolts,
    },
    working: { alpha: true },
    working_in: { alpha: ["c1"] },
    seen: {},
    tabs: [],
    names: {},
    groups: {},
    pages: {},
    reactions: {},
    sessions: {},
    who: { c1: { alpha: "in" } },
    who_default: "out",
    messages: [{ id: "c1", n: 1, at: 100, kind: "human", email: me, text: "check the build" }],
    ...overrides,
  };
}

async function mountAt(t, width, stateOverrides, chatId = "c1") {
  viewportWidth = width;
  windowOpened.length = 0;
  dockOpened.length = 0;
  localStorage.clear();
  window.history.replaceState(null, "", chatId ? `/#c=${chatId}` : "/");
  mockState = makeState(stateOverrides);
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => {
    root.render(React.createElement(App));
    await new Promise((r) => setTimeout(r, 80));
  });
  await act(async () => {
    await new Promise((r) => setTimeout(r, 80));
  });
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });
  return host;
}

async function click(el) {
  assert.ok(el, "expected element to click");
  await act(async () => {
    el.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await new Promise((r) => setTimeout(r, 30));
  });
}

test("state 1 (no reply yet): working line is tappable and opens the bound session's terminal over the chat and on the dock", async (t) => {
  // Phone: bound in state.sessions before any wolt reply or notice message exists
  const phone = await mountAt(t, 390, {
    sessions: { c1: "alpha-quiet-brook-111111" },
  });
  const row = phone.querySelector(".gnaw-row");
  assert.ok(row, "expected working line in chat");
  assert.equal(row.tagName, "BUTTON", "working line renders as a button, not a plain div or new-tab link");
  assert.equal(row.getAttribute("aria-label"), "alpha is working: open its terminal");
  await click(row);
  assert.equal(windowOpened.length, 0, "does not open a new browser tab");
  const frame = phone.querySelector('iframe[title="alpha\'s terminal"]');
  assert.ok(frame, "opens framed terminal overlay on phone");
  assert.equal(frame.getAttribute("src"), "https://lodge.example/tui?session=alpha-quiet-brook-111111&view=terminal");

  // Dock: opens in the chat's tab via opener.ts ("chat")
  const dock = await mountAt(t, 1280, {
    sessions: { c1: "alpha-quiet-brook-111111" },
  });
  const dockRow = dock.querySelector(".gnaw-row");
  assert.ok(dockRow);
  assert.equal(dockRow.tagName, "BUTTON");
  await click(dockRow);
  assert.equal(windowOpened.length, 0);
  assert.equal(dockOpened.length, 1);
  assert.deepEqual(dockOpened[0].s, { kind: "terminal", wolt: "alpha", thread: "c1" });
  assert.equal(dockOpened[0].from, "chat");
  assert.equal(dockOpened[0].term.frame, "https://lodge.example/tui?session=alpha-quiet-brook-111111&view=terminal");
});

test("state 2 (session switched, no reply yet): working line opens the new session's terminal and never the old one", async (t) => {
  const host = await mountAt(t, 390, {
    sessions: { c1: "alpha-fresh-pine-222222" },
    messages: [
      { id: "c1", n: 1, at: 100, kind: "human", email: me, text: "check the build" },
      {
        id: "m1",
        n: 2,
        at: 110,
        kind: "wolt",
        wolt: "alpha",
        creature: "raccoon",
        owner: me,
        thread: "c1",
        text: "First pass done.",
        meta: { session: "alpha-older-creek-000000" },
        terminal: "https://public.lodge.example/tui?session=alpha-older-creek-000000",
      },
      {
        id: "m2",
        n: 3,
        at: 120,
        kind: "wolt",
        wolt: "alpha",
        creature: "raccoon",
        owner: me,
        thread: "c1",
        text: "Now talking to alpha-fresh-pine-222222",
        meta: { note: "switch", session: "alpha-fresh-pine-222222" },
      },
    ],
  });
  const row = host.querySelector(".gnaw-row");
  assert.ok(row);
  assert.equal(row.tagName, "BUTTON", "switched session with no reply yet is tappable");
  await click(row);
  assert.equal(windowOpened.length, 0);
  const frame = host.querySelector('iframe[title="alpha\'s terminal"]');
  assert.ok(frame);
  assert.equal(
    frame.getAttribute("src"),
    "https://lodge.example/tui?session=alpha-fresh-pine-222222&view=terminal",
    "frames the newly switched session, never the previous session",
  );
});

test("messages name an old dead session while state.sessions names the new one (no switch line): new session opens on phone and through real Dock.tsx dockTerm", async (t) => {
  const silentMoveState = {
    sessions: { c1: "alpha-reborn-oak-777777" },
    messages: [
      { id: "c1", n: 1, at: 100, kind: "human", email: me, text: "check the build", session: "alpha-dead-elm-000000" },
      {
        id: "m1",
        n: 2,
        at: 110,
        kind: "wolt",
        wolt: "alpha",
        creature: "raccoon",
        owner: me,
        thread: "c1",
        text: "Earlier reply before session died.",
        meta: { session: "alpha-dead-elm-000000" },
        terminal: "https://public.lodge.example/tui?session=alpha-dead-elm-000000",
      },
    ],
  };

  // Phone (390px): state.sessions wins over m1's meta.session and root.session
  const phone = await mountAt(t, 390, silentMoveState);
  const phoneRow = phone.querySelector(".gnaw-row");
  assert.ok(phoneRow);
  assert.equal(phoneRow.tagName, "BUTTON");
  await click(phoneRow);
  assert.equal(windowOpened.length, 0);
  const frame = phone.querySelector('iframe[title="alpha\'s terminal"]');
  assert.ok(frame);
  assert.equal(frame.getAttribute("src"), "https://lodge.example/tui?session=alpha-reborn-oak-777777&view=terminal");

  // Dock (1280px): real dockTerm() from Dock.tsx -> terminalFor() opens alpha-reborn-oak-777777
  const dock = await mountAt(t, 1280, silentMoveState);
  const dockRow = dock.querySelector(".gnaw-row");
  assert.ok(dockRow);
  assert.equal(dockRow.tagName, "BUTTON");
  await click(dockRow);
  assert.equal(windowOpened.length, 0);
  assert.equal(dockOpened.length, 1);
  assert.deepEqual(dockOpened[0].s, { kind: "terminal", wolt: "alpha", thread: "c1" });
  assert.equal(dockOpened[0].from, "chat");
  assert.equal(dockOpened[0].term.frame, "https://lodge.example/tui?session=alpha-reborn-oak-777777&view=terminal");
});

test("state 3 (already replied): working line opens in-app via openTerminal instead of a new browser tab", async (t) => {
  const host = await mountAt(t, 390, {
    sessions: { c1: "alpha-live-birch-333333" },
    messages: [
      { id: "c1", n: 1, at: 100, kind: "human", email: me, text: "check the build" },
      {
        id: "m1",
        n: 2,
        at: 110,
        kind: "wolt",
        wolt: "alpha",
        creature: "raccoon",
        owner: me,
        thread: "c1",
        text: "Looking into it now.",
        meta: { session: "alpha-live-birch-333333" },
        terminal: "https://public.lodge.example/tui?session=alpha-live-birch-333333",
      },
    ],
  });
  const row = host.querySelector(".gnaw-row");
  assert.ok(row);
  assert.equal(row.tagName, "BUTTON", "no longer renders an <a target='_blank'>");
  assert.equal(row.getAttribute("href"), null);
  await click(row);
  assert.equal(windowOpened.length, 0, "does not open a second new browser tab at the public URL");
  const frame = host.querySelector('iframe[title="alpha\'s terminal"]');
  assert.ok(frame);
  assert.equal(frame.getAttribute("src"), "https://lodge.example/tui?session=alpha-live-birch-333333&view=terminal");
});

test("state 4 (group chat, other wolt, and no terminal): stays a plain div with no visual or tap change", async (t) => {
  // Group chat: plain div, nothing opens
  const groupHost = await mountAt(
    t,
    390,
    {
      working: { alpha: true },
      working_in: { alpha: ["g1"] },
      groups: { g1: { gid: "g1", lead: "alpha", members: ["alpha", "beta"], closed: false } },
      who: { g1: { alpha: "in", beta: "in" } },
      sessions: { g1: "alpha-group-slot-444444" },
      messages: [{ id: "g1", n: 1, at: 100, kind: "human", email: me, text: "team sync", title: "team sync" }],
    },
    "g1",
  );
  const groupRow = groupHost.querySelector(".gnaw-row");
  assert.ok(groupRow, "expected working line in group chat");
  assert.equal(groupRow.tagName, "DIV", "group chat working line stays a plain div");
  assert.equal(groupRow.getAttribute("data-tap"), null);
  assert.ok(!groupRow.className.includes("cursor-pointer"));
  await click(groupRow);
  assert.equal(windowOpened.length, 0);
  assert.equal(groupHost.querySelector("iframe"), null);

  // One-wolt chat with no terminal yet + another wolt that is not this chat's wolt
  const plainHost = await mountAt(t, 390, {
    working: { alpha: true, beta: true },
    working_in: undefined,
    sessions: {},
  });
  const rows = [...plainHost.querySelectorAll(".gnaw-row")];
  assert.equal(rows.length, 2);
  for (const r of rows) {
    assert.equal(r.tagName, "DIV", "no terminal or other wolt stays a plain div");
    assert.equal(r.getAttribute("data-tap"), null);
    assert.ok(!r.className.includes("cursor-pointer"));
  }
});
