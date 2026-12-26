// Component tests for ChatSessionBar, ChatContinuationFooter, ChatStatusFooter, and NewSessionModelSheet.
import assert from "node:assert/strict";
import test from "node:test";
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
  "CSS",
];
for (const key of GLOBALS) {
  if (!(key in dom.window)) continue;
  Object.defineProperty(globalThis, key, {
    value:
      typeof dom.window[key] === "function" && key === "getComputedStyle"
        ? dom.window[key].bind(dom.window)
        : dom.window[key],
    configurable: true,
  });
}
if (!globalThis.CSS) globalThis.CSS = { escape: (s) => s.replace(/[^\w-]/g, "\\$&") };
if (!globalThis.window.matchMedia) {
  globalThis.window.matchMedia = () => ({
    matches: false,
    media: "",
    onchange: null,
    addListener: () => {},
    removeListener: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
    dispatchEvent: () => false,
  });
}
globalThis.addEventListener = dom.window.addEventListener.bind(dom.window);
globalThis.removeEventListener = dom.window.removeEventListener.bind(dom.window);
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const { createRoot } = await import("react-dom/client");
const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const { ChatSessionBar, ChatContinuationFooter, ChatStatusFooter, isReadOnlyChat } =
  await vite.ssrLoadModule("/src/ChatSessionBar.tsx");
const { NewSessionModelSheet } = await vite.ssrLoadModule("/src/NewSessionModelSheet.tsx");
const { GroupSeatsBar } = await vite.ssrLoadModule("/src/GroupSeatsBar.tsx");
await vite.close();

async function mount(t, element) {
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => root.render(element));
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });
  return host;
}

async function click(el) {
  await act(async () => el.dispatchEvent(new MouseEvent("click", { bubbles: true })));
}

const BASE_STATE = {
  title: "lodge",
  me: "owner@example.com",
  lodge: true,
  members: {
    people: [{ email: "owner@example.com", name: "owner", color: "#b85c38" }],
    wolts: [
      { wolt: "gravy", creature: "beaver", owner: "owner@example.com", harness: "antigravity", model: "gemini-4-neon" },
    ],
  },
  working: {},
  working_in: {},
  sessions: { t2: "gravy-silty-brook-5ba864" },
  session_info: {
    t2: { status: "running", openable: true, harness: "antigravity", model: "gemini-4-neon" },
  },
  continued_from: { t2: { thread: "t1", session: "gravy-old-dam-111111" } },
  continued_in: { t2: [{ thread: "t3", session: "gravy-next-creek-222222" }] },
  seen: {},
  tabs: [],
};

test("ChatSessionBar renders bound session, model pill, two-way continuation links, and actions", async (t) => {
  const opened = [];
  let newClicks = 0;
  let termClicks = 0;
  const host = await mount(
    t,
    React.createElement(
      React.Fragment,
      null,
      React.createElement(ChatSessionBar, {
        thread: "t2",
        wolt: "gravy",
        session: "gravy-silty-brook-5ba864",
        state: BASE_STATE,
        onTerminal: () => {
          termClicks++;
        },
        onNewSession: () => {
          newClicks++;
        },
        onOpenThread: (id) => opened.push(id),
      }),
      React.createElement(ChatContinuationFooter, {
        thread: "t2",
        wolt: "gravy",
        state: BASE_STATE,
        onOpenThread: (id) => opened.push(id),
      }),
    ),
  );

  assert.match(host.textContent, /silty-brook/);
  assert.match(host.textContent, /live/);
  assert.match(host.textContent, /gemini-4-neon/);
  assert.match(host.textContent, /Continued from/);
  assert.match(host.textContent, /old-dam/);
  assert.match(host.textContent, /Continued in/);
  assert.match(host.textContent, /next-creek/);

  await click(host.querySelector('button[aria-label="Open terminal"]'));
  assert.equal(termClicks, 1);

  // the model is told, not a button; a new chat is in the chat's menu
  assert.equal(
    [...host.querySelectorAll("button")].find((b) => /gemini-4-neon/.test(b.textContent)),
    undefined,
  );
  await click(host.querySelector('button[aria-label="More for this chat"]'));
  await click(
    [...document.querySelectorAll("[data-chat-session-menu] button")].find((b) =>
      /New chat with gravy/.test(b.textContent),
    ),
  );
  assert.equal(newClicks, 1);

  await click([...host.querySelectorAll("button")].find((b) => /old-dam/.test(b.textContent)));
  await click([...host.querySelectorAll("button")].find((b) => /next-creek/.test(b.textContent)));
  assert.deepEqual(opened, ["t1", "t3"]);
});

test("ChatStatusFooter handles frozen, ended, unconfirmed, 409 conflict draft, and stopped openable states", async (t) => {
  const started = [];

  // Frozen -> read-only banner + New chat carrying continuedFrom
  const frozenState = { ...BASE_STATE, frozen: { t2: "duplicate" } };
  assert.equal(isReadOnlyChat("t2", frozenState), true);
  const frozenHost = await mount(
    t,
    React.createElement(ChatStatusFooter, {
      thread: "t2",
      wolt: "gravy",
      session: "gravy-silty-brook-5ba864",
      state: frozenState,
      onNewChat: (opts) => started.push(opts),
    }),
  );
  assert.match(frozenHost.textContent, /History only/);
  await click([...frozenHost.querySelectorAll("button")].find((b) => /New chat/.test(b.textContent)));
  assert.deepEqual(started, [{ wolt: "gravy", continuedFrom: "t2" }]);

  // 409 conflict draft -> carries unsent text to new chat
  const conflictHost = await mount(
    t,
    React.createElement(ChatStatusFooter, {
      thread: "t2",
      wolt: "gravy",
      session: "gravy-silty-brook-5ba864",
      state: BASE_STATE,
      conflict: {
        thread: "t2",
        wolt: "gravy",
        text: "Please keep this draft",
        reason: "This session ended before your message landed.",
      },
      onNewChat: (opts) => started.push(opts),
    }),
  );
  assert.match(conflictHost.textContent, /Please keep this draft/);
  await click([...conflictHost.querySelectorAll("button")].find((b) => /Send in new chat/.test(b.textContent)));
  assert.deepEqual(started[1], { wolt: "gravy", continuedFrom: "t2", text: "Please keep this draft" });

  // Stopped & orphaned openable -> Resume bar; openable=false -> no Resume bar
  for (const status of ["stopped", "resting", "orphaned"]) {
    const resumableState = {
      ...BASE_STATE,
      session_info: { t2: { status, openable: true } },
    };
    assert.equal(isReadOnlyChat("t2", resumableState), false);
    const resumableHost = await mount(
      t,
      React.createElement(ChatStatusFooter, {
        thread: "t2",
        wolt: "gravy",
        session: "gravy-silty-brook-5ba864",
        state: resumableState,
        onNewChat: () => {},
      }),
    );
    assert.match(resumableHost.textContent, /Resume/, `${status} with openable=true shows Resume`);
  }

  const unopenableState = {
    ...BASE_STATE,
    session_info: { t2: { status: "orphaned", openable: false } },
  };
  const unopenableHost = await mount(
    t,
    React.createElement(ChatStatusFooter, {
      thread: "t2",
      wolt: "gravy",
      session: "gravy-silty-brook-5ba864",
      state: unopenableState,
      onNewChat: () => {},
    }),
  );
  assert.equal(unopenableHost.textContent.trim(), "");
});

test("NewSessionModelSheet loads /api/harnesses and posts engine/model to /api/sessions/new", async (t) => {
  const requests = [];
  const origFetch = globalThis.fetch;
  t.after(() => {
    globalThis.fetch = origFetch;
  });
  globalThis.fetch = async (url, init) => {
    requests.push({ url: String(url), method: init?.method || "GET", body: init?.body ? JSON.parse(init.body) : null });
    if (String(url) === "/api/harnesses") {
      return new Response(
        JSON.stringify({
          default: "claude",
          harnesses: [
            {
              id: "claude",
              label: "Claude Code",
              emoji: "",
              icon: "",
              freeform_model: false,
              experimental: false,
              catalog: [
                { id: "sonnet", label: "Sonnet" },
                { id: "opus", label: "Opus" },
              ],
              models: { beaver: "sonnet" },
            },
            {
              id: "antigravity",
              label: "Antigravity",
              emoji: "",
              icon: "",
              freeform_model: false,
              experimental: true,
              catalog: [{ id: "gemini-4-neon", label: "Gemini 4 Neon" }],
              models: { beaver: "gemini-4-neon" },
            },
          ],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }
    if (String(url) === "/api/sessions/new") {
      return new Response(
        JSON.stringify({
          ok: true,
          thread: "t99",
          wolt: "gravy",
          session: "gravy-brand-new-999999",
          continued_from: "t2",
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    }
    return new Response("{}", { status: 404 });
  };

  const created = [];
  let closed = false;
  await mount(
    t,
    React.createElement(NewSessionModelSheet, {
      wolt: "gravy",
      woltObj: BASE_STATE.members.wolts[0],
      fromThread: "t2",
      fromSession: "gravy-silty-brook-5ba864",
      onCreated: (res) => created.push(res),
      onClose: () => {
        closed = true;
      },
    }),
  );

  // Wait a microtask tick for fetchHarnesses to resolve.
  await act(async () => {
    await Promise.resolve();
  });

  const dialog = document.querySelector('[role="dialog"]');
  assert.ok(dialog, "NewSessionModelSheet renders in a Sheet dialog");
  assert.match(dialog.textContent, /silty-brook/);
  assert.match(dialog.textContent, /Claude Code/);

  // Pick Claude Code -> Opus -> Start new session
  await click([...dialog.querySelectorAll("button")].find((b) => /Claude Code/.test(b.textContent)));
  await click([...dialog.querySelectorAll("button")].find((b) => /Opus/.test(b.textContent)));
  await click([...dialog.querySelectorAll("button")].find((b) => /Start new session/.test(b.textContent)));

  const post = requests.find((r) => r.url === "/api/sessions/new");
  assert.ok(post, "posted to /api/sessions/new");
  assert.deepEqual(post.body, { wolt: "gravy", thread: "t2", harness: "claude", model: "opus" });
  assert.deepEqual(created, [{ thread: "t99", wolt: "gravy", session: "gravy-brand-new-999999" }]);
  assert.equal(closed, true);
});

test("ChatSessionBar, bare, is cells of the chat's own head: no band, and its line opens the menu", async (t) => {
  const host = await mount(
    t,
    React.createElement(ChatSessionBar, {
      thread: "t2",
      wolt: "gravy",
      session: "gravy-silty-brook-5ba864",
      state: BASE_STATE,
      bare: true,
      extra: React.createElement("span", { "data-extra": "" }, "pane"),
      onTerminal: () => {},
      onNewSession: () => {},
      onOpenThread: () => {},
    }),
  );
  const bar = host.querySelector("[data-chat-session-bar]");
  assert.ok(bar, "the line is there");
  assert.equal(bar.parentElement.className, "contents", "no band of its own");
  assert.match(bar.textContent, /silty-brook/);
  assert.ok(host.querySelector("[data-extra]"), "the extra button is drawn");
  assert.equal(
    host.querySelector('button[aria-label="More for this chat"]'),
    null,
    "no second way in: the line is the menu",
  );
  const line = host.querySelector('button[aria-label^="Session "]');
  assert.ok(line, "the session's line is a button");
  assert.equal(line.getAttribute("aria-haspopup"), "dialog", "and it opens the menu");
});

test("ChatSessionBar, bare with the chat's name: the name, the wolt and the session are one thing to tap", async (t) => {
  const opened = [];
  const host = await mount(
    t,
    React.createElement(ChatSessionBar, {
      thread: "t2",
      wolt: "gravy",
      session: "gravy-silty-brook-5ba864",
      state: BASE_STATE,
      bare: true,
      name: "Fixing the dam",
      onNewSession: () => {},
      onOpenThread: (id) => opened.push(id),
    }),
  );
  const line = host.querySelector('button[aria-label^="Session "]');
  assert.match(line.textContent, /Fixing the dam/, "the chat's name is part of the button");
  assert.match(line.textContent, /gravy/, "the wolt is named");
  assert.match(line.textContent, /silty-brook · gemini-4-neon/, "the dot says live: no word for it on the line");
  assert.match(line.getAttribute("aria-label"), /live/, "but it is still said to a screen reader");
  assert.equal(line.getAttribute("aria-haspopup"), "dialog");
  // the whole strip leads back, not only the name in it
  const strip = host.querySelector("[data-continued-from]");
  assert.equal(strip.tagName, "BUTTON");
  await click(strip);
  assert.deepEqual(opened, ["t1"]);
});

test("GroupSeatsBar shows a group's seats on one line, and its card gives each live wolt its own terminal", async (t) => {
  const state = {
    ...BASE_STATE,
    groups: { g1: { gid: "g1", lead: "gravy", members: ["gravy", "softie"], closed: false } },
    working_in: { gravy: ["g1"] },
  };
  const sessions = [
    {
      name: "gravy-silty-brook-5ba864",
      wolt: "gravy",
      title: "",
      summary: "",
      at: 1,
      terminal: "",
      status: "running",
      model: "gemini-4-neon",
      groups: ["g1"],
    },
    {
      name: "softie-rugged-bank-57ae20",
      wolt: "softie",
      title: "",
      summary: "",
      at: 1,
      terminal: "",
      status: "stopped",
      group: "g1",
    },
    {
      name: "softie-other-chat-aaaaaa",
      wolt: "softie",
      title: "",
      summary: "",
      at: 1,
      terminal: "",
      status: "running",
      chat: "t9",
    },
  ];
  const opened = [];
  let renames = 0;
  const host = await mount(
    t,
    React.createElement(GroupSeatsBar, {
      thread: "g1",
      state,
      sessions,
      onTerminal: (wolt, session) => opened.push([wolt, session.name]),
      onRename: () => {
        renames++;
      },
    }),
  );
  const line = host.querySelector("[data-group-seats-bar] button");
  assert.match(line.textContent, /gravy/);
  assert.match(line.textContent, /softie/);
  assert.match(line.textContent, /1 live/, "a wolt's session in another chat is not this group's seat");
  await click(line);
  const card = document.querySelector("[data-group-seats-card]");
  assert.ok(card, "the card opens");
  assert.match(card.querySelector('[data-seat="gravy"]').textContent, /silty-brook/);
  assert.match(card.querySelector('[data-seat="gravy"]').textContent, /working/);
  assert.match(card.querySelector('[data-seat="softie"]').textContent, /stopped/);
  assert.equal(card.querySelector('[data-seat="softie"] button'), null, "no terminal for a seat that is not running");
  await click(card.querySelector('[data-seat="gravy"] button[aria-label="Open gravy\'s terminal"]'));
  assert.deepEqual(opened, [["gravy", "gravy-silty-brook-5ba864"]]);
  await click(line);
  await click(
    [...document.querySelectorAll("[data-group-seats-card] button")].find((b) =>
      /Rename this chat/.test(b.textContent),
    ),
  );
  assert.equal(renames, 1);
});

test("GroupSeatsBar, for the owner: a paused wolt is told apart, and pausing and bringing back call the lodge", async (t) => {
  const calls = [];
  const realFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    calls.push([String(url), JSON.parse(init.body)]);
    return new Response(JSON.stringify({ ok: true }), { status: 200, headers: { "Content-Type": "application/json" } });
  };
  t.after(() => {
    globalThis.fetch = realFetch;
  });
  const state = {
    ...BASE_STATE,
    members: {
      ...BASE_STATE.members,
      wolts: [
        ...BASE_STATE.members.wolts,
        { wolt: "softie", creature: "raccoon" },
        { wolt: "astre", creature: "otter" },
      ],
    },
    groups: { g1: { gid: "g1", lead: "gravy", members: ["gravy", "softie"], closed: false } },
    who: { g1: { gravy: "paused", softie: "in" } },
  };
  const sessions = [
    {
      name: "gravy-silty-brook-5ba864",
      wolt: "gravy",
      title: "",
      summary: "",
      at: 1,
      terminal: "",
      status: "running",
      groups: ["g1"],
    },
    {
      name: "softie-rugged-bank-57ae20",
      wolt: "softie",
      title: "",
      summary: "",
      at: 1,
      terminal: "",
      status: "running",
      groups: ["g1"],
    },
  ];
  const host = await mount(t, React.createElement(GroupSeatsBar, { thread: "g1", state, sessions, controls: true }));
  const line = host.querySelector("[data-group-seats-bar] button");
  assert.match(line.textContent, /1 live/, "a paused wolt does not count as live here");
  assert.match(line.textContent, /1 paused/);
  await click(line);
  const card = () => document.querySelector("[data-group-seats-card]");
  assert.match(card().querySelector('[data-seat="gravy"]').textContent, /paused here/);
  await click(card().querySelector('button[aria-label="Bring gravy back"]'));
  await click(card().querySelector('button[aria-label="Pause softie in this chat"]'));
  assert.ok(
    ![...card().querySelectorAll("button")].some((b) => /Add a wolt/.test(b.textContent)),
    "adding is not offered",
  );
  assert.deepEqual(calls, [
    ["/api/groups/pause", { thread: "g1", wolt: "gravy", paused: false }],
    ["/api/groups/pause", { thread: "g1", wolt: "softie", paused: true }],
  ]);
});

test("GroupSeatsBar: a pause still on its way keeps its button off, whatever another row does meanwhile", async (t) => {
  const waiting = [];
  const realFetch = globalThis.fetch;
  globalThis.fetch = () =>
    new Promise((done) => {
      waiting.push(() =>
        done(
          new Response(JSON.stringify({ ok: true }), { status: 200, headers: { "Content-Type": "application/json" } }),
        ),
      );
    });
  t.after(() => {
    globalThis.fetch = realFetch;
  });
  const state = {
    ...BASE_STATE,
    members: { ...BASE_STATE.members, wolts: [...BASE_STATE.members.wolts, { wolt: "softie", creature: "raccoon" }] },
    groups: { g1: { gid: "g1", lead: "gravy", members: ["gravy", "softie"], closed: false } },
    who: { g1: { gravy: "in", softie: "in" } },
  };
  const host = await mount(
    t,
    React.createElement(GroupSeatsBar, { thread: "g1", state, sessions: [], controls: true }),
  );
  await click(host.querySelector("[data-group-seats-bar] button"));
  const button = (w) => document.querySelector(`[data-group-seats-card] button[aria-label="Pause ${w} in this chat"]`);
  await click(button("gravy"));
  await click(button("softie"));
  assert.ok(button("gravy").disabled && button("softie").disabled, "both calls are out");
  await act(async () => {
    waiting[1]();
    await new Promise((r) => setTimeout(r, 0));
  });
  assert.ok(button("gravy").disabled, "gravy's own call is not back yet");
  assert.ok(!button("softie").disabled);
  await act(async () => {
    waiting[0]();
    await new Promise((r) => setTimeout(r, 0));
  });
  assert.ok(!button("gravy").disabled);
});

test("ChatStatusFooter: a stopped session the lodge could not wake says so, and offers Resume beside a new chat", async (t) => {
  const state = {
    ...BASE_STATE,
    ended: { t1: true },
    session_info: { t1: { status: "stopped", openable: true, auto_resumable: false } },
  };
  const host = await mount(
    t,
    React.createElement(ChatStatusFooter, {
      thread: "t1",
      wolt: "gravy",
      session: "gravy-a",
      state,
      onNewChat: () => {},
    }),
  );
  const foot = host.querySelector("[data-readonly-footer]");
  assert.match(foot.textContent, /did not wake by itself/);
  const words = [...foot.querySelectorAll("button")].map((b) => b.textContent.trim());
  assert.deepEqual(words, ["Resume", "New chat"]);
});
