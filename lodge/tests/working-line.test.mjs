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
  "PointerEvent",
  "KeyboardEvent",
  "FocusEvent",
  "CustomEvent",
  "MutationObserver",
  "NodeFilter",
  "DocumentFragment",
  "DOMParser",
  "SVGElement",
]) {
  if (dom.window[key]) {
    Object.defineProperty(globalThis, key, { value: dom.window[key], configurable: true });
  }
}
if (!globalThis.PointerEvent) {
  globalThis.PointerEvent = dom.window.MouseEvent;
  window.PointerEvent = dom.window.MouseEvent;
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
Element.prototype.setPointerCapture ??= () => {};
Element.prototype.releasePointerCapture ??= () => {};
URL.createObjectURL ??= () => "blob:mock";
URL.revokeObjectURL ??= () => {};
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
  if (url.pathname === "/api/sessions") return new Response(JSON.stringify({ sessions: mockState.seats || [] }));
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

// a tap on the working line: where the terminal can be framed it opens a peek first, and "dive in" goes all the way
async function dive(row) {
  await click(row);
  const go = [...document.querySelectorAll('[role="dialog"] button')].find((b) => b.textContent === "dive in >_");
  if (go) await click(go);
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
  assert.equal(row.getAttribute("aria-label"), "alpha is working: peek at its terminal");
  assert.doesNotMatch(row.textContent, /peek/, "the peek is what a tap does; the row needs no label for it");
  await click(row);
  const look = document.querySelector('iframe[title="alpha\'s terminal, a peek"]');
  assert.ok(look, "a tap opens the small window first");
  assert.equal(look.getAttribute("tabindex"), "-1", "to look at, not to type in");
  assert.equal(phone.querySelector('iframe[title="alpha\'s terminal"]'), null, "the full terminal is one more step");
  await click(document.querySelector('[role="dialog"] button[aria-label="Close"]'));
  assert.equal(document.querySelector('[role="dialog"] iframe'), null, "closing leaves you in the chat");
  await dive(row);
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
  await dive(dockRow);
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
  await dive(row);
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
  await dive(phoneRow);
  assert.equal(windowOpened.length, 0);
  const frame = phone.querySelector('iframe[title="alpha\'s terminal"]');
  assert.ok(frame);
  assert.equal(frame.getAttribute("src"), "https://lodge.example/tui?session=alpha-reborn-oak-777777&view=terminal");

  // Dock (1280px): real dockTerm() from Dock.tsx -> terminalFor() opens alpha-reborn-oak-777777
  const dock = await mountAt(t, 1280, silentMoveState);
  const dockRow = dock.querySelector(".gnaw-row");
  assert.ok(dockRow);
  assert.equal(dockRow.tagName, "BUTTON");
  await dive(dockRow);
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
  await dive(row);
  assert.equal(windowOpened.length, 0, "does not open a second new browser tab at the public URL");
  const frame = host.querySelector('iframe[title="alpha\'s terminal"]');
  assert.ok(frame);
  assert.equal(frame.getAttribute("src"), "https://lodge.example/tui?session=alpha-live-birch-333333&view=terminal");
});

test("the working line's box takes the width of its words, and follows them when they change", async (t) => {
  // jsdom lays nothing out: the box is as wide as its text is long
  const proto = dom.window.HTMLElement.prototype;
  const real = proto.getBoundingClientRect;
  proto.getBoundingClientRect = function () {
    return { width: this.textContent.length * 8, height: 0, top: 0, left: 0, right: 0, bottom: 0 };
  };
  t.after(() => {
    proto.getBoundingClientRect = real;
  });
  const host = await mountAt(t, 390);
  const box = host.querySelector(".gnaw-row").parentElement;
  const fits = () => `${box.textContent.length * 8}px`;
  assert.equal(box.style.width, fits());
  await act(async () => {
    host.querySelector(".gnaw-row .lore").textContent = "alpha: a much longer line of lore than the one before it";
    await new Promise((r) => setTimeout(r, 10));
  });
  assert.equal(box.style.width, fits());
});

const groupChat = {
  working: { alpha: true },
  working_in: { alpha: ["g1"] },
  groups: { g1: { gid: "g1", lead: "alpha", members: ["alpha", "beta"], closed: false } },
  who: { g1: { alpha: "in", beta: "in" } },
  messages: [{ id: "g1", n: 1, at: 100, kind: "human", email: me, text: "team sync", title: "team sync" }],
};
const seat = { wolt: "alpha", name: "alpha-group-seat-444444", status: "running", group: "g1", groups: ["g1"] };

test("group chat: the working line peeks at that wolt's own session in this chat", async (t) => {
  const host = await mountAt(t, 390, { ...groupChat, seats: [seat] }, "g1");
  const row = host.querySelector(".gnaw-row");
  assert.equal(row.tagName, "BUTTON");
  await click(row);
  const look = document.querySelector('iframe[title="alpha\'s terminal, a peek"]');
  assert.equal(look.getAttribute("src"), "https://lodge.example/tui?session=alpha-group-seat-444444&view=terminal");
  await click(document.querySelector('[role="dialog"] button[aria-label="Close"]'));
  await dive(row);
  const full = host.querySelector('iframe[title="alpha\'s terminal"]');
  assert.equal(full.getAttribute("src"), "https://lodge.example/tui?session=alpha-group-seat-444444&view=terminal");
});

test("group chat: a wolt with no running session there opens nothing", async (t) => {
  const host = await mountAt(t, 390, { ...groupChat, seats: [{ ...seat, status: "stopped" }] }, "g1");
  await click(host.querySelector(".gnaw-row"));
  assert.equal(document.querySelector('[role="dialog"] iframe'), null);
  assert.equal(windowOpened.length, 0);
});

test("state 4 (a group with no terminal here, other wolt, and no terminal): stays a plain div with no visual or tap change", async (t) => {
  // a room that can't frame a terminal: the group's working line is as it was
  const groupHost = await mountAt(t, 390, { ...groupChat, terminal_here: false }, "g1");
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

test("real Dock map popup: tapping the working line turns the popup to its terminal face (or new window when unframed) and keeps the map", async (t) => {
  const viteReal = await createServer({
    plugins: [
      {
        name: "stub-pixi-world",
        enforce: "pre",
        resolveId(source, importer) {
          if (source.endsWith(".css")) return "\0empty-css";
          if (source === "./map/world" && importer?.endsWith("/LodgeMap.tsx")) return "\0stub-world";
        },
        load(id) {
          if (id === "\0empty-css") return "export default '';";
          if (id === "\0stub-world")
            return `export async function mountWorld(el, onPick) {
              return {
                update(wolts) {
                  el.innerHTML = '';
                  for (const w of wolts) {
                    const b = el.ownerDocument.createElement('button');
                    b.type = 'button';
                    b.setAttribute('data-map-wolt', w.name);
                    b.textContent = w.name;
                    b.addEventListener('click', () => onPick(w.name));
                    el.append(b);
                  }
                },
                lodge() {},
                fit() {},
                night() {},
                destroy() { el.innerHTML = ''; },
              };
            }`;
        },
      },
    ],
    server: { middlewareMode: true, hmr: false, watch: null },
    appType: "custom",
    logLevel: "error",
  });
  t.after(async () => {
    await viteReal.close();
  });
  await viteReal.ssrLoadModule("/src/Dock.tsx");
  const { App: RealApp } = await viteReal.ssrLoadModule("/src/App.tsx");

  // 1) Framed terminal in map popup: turns popup to terminal face and keeps map visible
  viewportWidth = 1280;
  windowOpened.length = 0;
  localStorage.clear();
  window.history.replaceState(null, "", "/#c=c1");
  mockState = makeState({ sessions: { c1: "alpha-quiet-brook-111111" } });

  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });
  await act(async () => {
    root.render(React.createElement(RealApp));
    await new Promise((r) => setTimeout(r, 90));
  });
  assert.ok(host.querySelector(".lodge-dock"), "mounted real Dock");

  // Open the map from the Dock rail, then tap alpha on the map to open the chat popup (.map-pop)
  await click(host.querySelector('[aria-label="The lodge map"]'));
  for (let i = 0; i < 20 && !host.querySelector('[data-map-wolt="alpha"]'); i++) {
    await act(async () => {
      await new Promise((r) => setTimeout(r, 25));
    });
  }
  await click(host.querySelector('[data-map-wolt="alpha"]'));
  const popup = host.querySelector(".map-pop");
  assert.ok(popup, "map chat popup opened over the map");
  assert.equal(popup.querySelector('iframe[title="alpha\'s terminal"]'), null, "popup starts on chat face");

  const popRow = popup.querySelector(".gnaw-row");
  assert.ok(popRow, "working line rendered inside map popup");
  assert.equal(popRow.tagName, "BUTTON");
  await dive(popRow);

  assert.equal(windowOpened.length, 0, "framed terminal does not open a browser tab");
  assert.ok(host.querySelector('[data-map-wolt="alpha"]'), "map stays on screen underneath popup");
  assert.ok(host.querySelector(".map-pop"), "map popup stays open");
  const popFrame = host.querySelector('.map-pop iframe[title="alpha\'s terminal"]');
  assert.ok(popFrame, "map popup turns to its own terminal face");
  assert.equal(
    popFrame.getAttribute("src"),
    "https://lodge.example/tui?session=alpha-quiet-brook-111111&view=terminal",
  );
  const termRadio = [...host.querySelectorAll('.map-pop [role="radio"]')].find(
    (b) => b.textContent?.trim() === "terminal",
  );
  assert.equal(termRadio?.getAttribute("aria-checked"), "true", "popup FaceSwitch slid to terminal");
  assert.equal(
    host.querySelectorAll('iframe[title="alpha\'s terminal"]').length,
    1,
    "background chat tab was not flipped behind the map",
  );
  // Leaving the map shows the normal chat tab still on chat, where tapping its working line flips that tab to terminal.
  await click(host.querySelector('[aria-label="Messages"]'));
  assert.equal(host.querySelector(".map-pop"), null, "map closed when returning to Messages");
  assert.equal(host.querySelector('iframe[title="alpha\'s terminal"]'), null, "chat tab stayed on chat face");
  await dive(host.querySelector(".gnaw-row"));
  assert.ok(host.querySelector('iframe[title="alpha\'s terminal"]'), "chat tab tap still flips chat tab to terminal");

  // 2) Unframeable terminal in map popup (term.frame empty): opens in browser window and keeps map & popup
  await act(async () => root.unmount());
  windowOpened.length = 0;
  localStorage.clear();
  window.history.replaceState(null, "", "/#c=c1");
  mockState = makeState({
    terminal_here: false,
    sessions: { c1: "alpha-ext-999999" },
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
        text: "Working externally.",
        meta: { session: "alpha-ext-999999" },
        terminal: "https://public.lodge.example/tui?session=alpha-ext-999999",
      },
    ],
  });
  const root2 = createRoot(host);
  t.after(async () => {
    await act(async () => root2.unmount());
  });
  await act(async () => {
    root2.render(React.createElement(RealApp));
    await new Promise((r) => setTimeout(r, 90));
  });
  await click(host.querySelector('[aria-label="The lodge map"]'));
  for (let i = 0; i < 20 && !host.querySelector('[data-map-wolt="alpha"]'); i++) {
    await act(async () => {
      await new Promise((r) => setTimeout(r, 25));
    });
  }
  await click(host.querySelector('[data-map-wolt="alpha"]'));
  const popup2 = host.querySelector(".map-pop");
  assert.ok(popup2);
  await dive(popup2.querySelector(".gnaw-row"));
  assert.equal(windowOpened.length, 1, "unframed terminal opens in new browser window");
  assert.equal(windowOpened[0].url, "https://public.lodge.example/tui?session=alpha-ext-999999");
  assert.ok(host.querySelector('[data-map-wolt="alpha"]'), "map stays on screen");
  assert.ok(host.querySelector(".map-pop"), "map popup stays open");
});
