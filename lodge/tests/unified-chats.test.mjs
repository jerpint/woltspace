// Unit + React component tests for Chats mode (per-wolt unified threads) alongside per-session mode.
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
const unified = await vite.ssrLoadModule("/src/unifiedChats.ts");
const sessionsModel = await vite.ssrLoadModule("/src/sessionsListModel.ts");
const { SessionsList } = await vite.ssrLoadModule("/src/SessionsList.tsx");
const { WoltSessionStrip, WoltTargetBar, SessionDividerPill } =
  await vite.ssrLoadModule("/src/UnifiedChatControls.tsx");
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

const NOW = 1_700_000_000;

const CHATS = [
  {
    id: "c-softie-1",
    root: { id: "c-softie-1", n: 10, at: NOW - 300, kind: "human", text: "Check PR #169" },
    last: { id: "m-s1-2", n: 15, at: NOW - 20, kind: "wolt", wolt: "softie", text: "Review of #169 is mostly green" },
    wolt: "softie",
    tag: "bold-creek",
    fresh: true,
    unread: 2,
  },
  {
    id: "c-softie-2",
    root: { id: "c-softie-2", n: 11, at: NOW - 250, kind: "wolt", wolt: "softie", text: "Sasha PR reviews" },
    last: { id: "m-s2-2", n: 13, at: NOW - 50, kind: "human", text: "TLDR voice note please" },
    wolt: "softie",
    tag: "soggy-hollow",
    fresh: false,
    unread: 0,
  },
  {
    id: "c-softie-old",
    root: { id: "c-softie-old", n: 2, at: NOW - 90_000, kind: "human", text: "Old theme audit" },
    last: { id: "m-s3-2", n: 3, at: NOW - 89_000, kind: "wolt", wolt: "softie", text: "All tokens pass" },
    wolt: "softie",
    tag: "calm-cedar",
    fresh: false,
    unread: 0,
  },
  {
    id: "g-shellphone",
    root: {
      id: "g-shellphone",
      n: 12,
      at: NOW - 100,
      kind: "human",
      text: "Native Shellphones",
      title: "Native Shellphones",
    },
    last: { id: "m-g-2", n: 14, at: NOW - 40, kind: "wolt", wolt: "softie", text: "@astre agreed" },
    wolt: "",
    group: ["softie", "astre"],
    fresh: true,
    unread: 1,
  },
  {
    id: "c-snowbird-1",
    root: { id: "c-snowbird-1", n: 8, at: NOW - 3600, kind: "human", text: "Puerto Escondido" },
    last: { id: "m-sn-2", n: 9, at: NOW - 3500, kind: "wolt", wolt: "snowbird", text: "Direct booking link" },
    wolt: "snowbird",
    tag: "bold-willow",
    fresh: false,
    unread: 0,
  },
];

const REPLIES = new Map([
  [
    "c-softie-1",
    [{ id: "m-s1-2", n: 15, at: NOW - 20, kind: "wolt", wolt: "softie", text: "Review of #169 is mostly green" }],
  ],
  ["c-softie-2", [{ id: "m-s2-2", n: 13, at: NOW - 50, kind: "human", text: "TLDR voice note please" }]],
  ["c-softie-old", [{ id: "m-s3-2", n: 3, at: NOW - 89_000, kind: "wolt", wolt: "softie", text: "All tokens pass" }]],
  ["g-shellphone", [{ id: "m-g-2", n: 14, at: NOW - 40, kind: "wolt", wolt: "softie", text: "@astre agreed" }]],
  [
    "c-snowbird-1",
    [{ id: "m-sn-2", n: 9, at: NOW - 3500, kind: "wolt", wolt: "snowbird", text: "Direct booking link" }],
  ],
]);

const LIVE = [
  {
    name: "softie-bold-creek-111111",
    wolt: "softie",
    title: "Hosted shellphone: finish it",
    summary: "",
    at: NOW - 20,
    terminal: "",
    chat: "c-softie-1",
    status: "running",
    openable: true,
  },
  {
    name: "softie-soggy-hollow-222222",
    wolt: "softie",
    title: "Sasha PR reviews",
    summary: "",
    at: NOW - 50,
    terminal: "",
    chat: "c-softie-2",
    status: "running",
    openable: true,
  },
  {
    name: "softie-group-seat-333333",
    wolt: "softie",
    title: "",
    summary: "",
    at: NOW - 40,
    terminal: "",
    group: "g-shellphone",
    groups: ["g-shellphone"],
    status: "running",
    openable: true,
  },
  {
    name: "snowbird-bold-willow-444444",
    wolt: "snowbird",
    title: "Puerto Escondido: flight + stay",
    summary: "",
    at: NOW - 3500,
    terminal: "",
    chat: "c-snowbird-1",
    status: "running",
    openable: true,
  },
];

const STATE = {
  title: "lodge",
  me: "owner@example.com",
  lodge: true,
  members: {
    people: [{ email: "owner@example.com", name: "owner", color: "#b85c38" }],
    wolts: [
      { wolt: "softie", creature: "otter", owner: "owner@example.com" },
      { wolt: "snowbird", creature: "raccoon", owner: "owner@example.com" },
      { wolt: "astre", creature: "raccoon", owner: "owner@example.com" },
    ],
  },
  working: { softie: true },
  working_in: { softie: ["c-softie-1"] },
  sessions: {
    "c-softie-1": "softie-bold-creek-111111",
    "c-softie-2": "softie-soggy-hollow-222222",
    "c-softie-old": "softie-calm-cedar-555555",
    "c-snowbird-1": "snowbird-bold-willow-444444",
  },
  session_info: {
    "c-softie-1": { status: "running", openable: true, title: "Hosted shellphone: finish it" },
    "c-softie-2": { status: "running", openable: true, title: "Sasha PR reviews" },
    "c-softie-old": { status: "stopped", openable: true, title: "Theme tokens audit" },
    "c-snowbird-1": { status: "running", openable: true, title: "Puerto Escondido: flight + stay" },
  },
  groups: {
    "g-shellphone": { gid: "g1", lead: "softie", members: ["softie", "astre"], closed: false },
  },
  seen: {},
  tabs: [],
};

const CTX = {
  me: STATE.me,
  person: () => STATE.members.people[0],
  wolts: STATE.members.wolts,
  people: STATE.members.people,
  seen: {},
  all: [],
  view: () => {},
  retry: () => {},
};

test("buildWoltChatGroups collapses direct 1:1 sessions by wolt and keeps groups separate", () => {
  const enrichedLive = sessionsModel.buildSessionItems(LIVE, CHATS, STATE);
  const liveByChatId = new Map(enrichedLive.filter((x) => x.chat).map((x) => [x.chat.id, x]));
  const liveByGroupId = sessionsModel.liveGroupsFromSessions(enrichedLive);
  const { active, recent } = sessionsModel.splitActiveAndRecent(
    CHATS,
    enrichedLive.filter((x) => x.shadow),
    liveByChatId,
    STATE,
    liveByGroupId,
  );

  const { activeEntries, recentEntries } = unified.buildWoltChatGroups(active, recent, STATE);

  // Active has 3 entries: softie (2 active collapsed), Native Shellphones (group untouched), snowbird (1 active).
  assert.equal(activeEntries.length, 3);
  assert.deepEqual(
    activeEntries.map((e) => (e.kind === "wolt" ? `wolt:${e.group.wolt}` : `group:${e.chat.id}`)),
    ["wolt:softie", "group:g-shellphone", "wolt:snowbird"],
  );

  const softie = activeEntries[0].group;
  assert.equal(softie.totalActive, 2);
  assert.equal(softie.unread, 2);
  assert.equal(softie.working, true);
  assert.equal(softie.topChat.id, "c-softie-1");
  // softie's stopped chat stays attached to softie and does not create a duplicate Recent entry.
  assert.equal(softie.recentChats.length, 1);
  assert.equal(softie.recentChats[0].id, "c-softie-old");
  assert.equal(recentEntries.length, 0);
});

test("buildUnifiedWoltTimeline merges direct messages in chronological order and excludes group messages", () => {
  const timeline = unified.buildUnifiedWoltTimeline("softie", CHATS, REPLIES, STATE);
  assert.deepEqual(
    timeline.messages.map((m) => m.n),
    [2, 3, 10, 11, 13, 15],
  );
  // Group messages (n=12, n=14) must never leak into softie's 1:1 unified thread.
  assert.equal(
    timeline.messages.some((m) => m.n === 12 || m.n === 14),
    false,
  );
  assert.equal(timeline.activeChats.length, 2);
  assert.equal(timeline.recentChats.length, 1);
  assert.equal(timeline.defaultTargetChatId, "c-softie-1");
  assert.equal(timeline.msgMeta.get("m-s2-2")?.chatId, "c-softie-2");
  assert.equal(timeline.msgMeta.get("m-s2-2")?.tag, "soggy-hollow");

  const unread = unified.unreadDirectChatsForWolt("softie", CHATS, REPLIES);
  assert.deepEqual(unread, [{ chatId: "c-softie-1", lastN: 15 }]);
});

test("SessionsList switches between Sessions and Chats mode, peeks sub-sessions, and keeps groups separate", async (t) => {
  localStorage.removeItem(unified.LIST_MODE_KEY);
  const openedChats = [];
  const openedWolts = [];

  const host = await mount(
    t,
    React.createElement(SessionsList, {
      state: STATE,
      ctx: CTX,
      chats: CHATS,
      sessions: LIVE,
      earlierSessions: [],
      onOpenChat: (id) => openedChats.push(id),
      onOpenWoltChat: (wolt, focus) => openedWolts.push([wolt, focus || null]),
    }),
  );

  // Starts in Sessions mode (default): shows both softie sessions separately.
  assert.match(host.textContent, /bold-creek/);
  assert.match(host.textContent, /soggy-hollow/);

  // Flip to Chats mode via the Sessions / Chats switch.
  const chatsRadio = host.querySelector('[role="radio"][data-value="chats"]');
  assert.ok(chatsRadio, "Chats mode switch option rendered");
  await click(chatsRadio);
  assert.equal(localStorage.getItem(unified.LIST_MODE_KEY), "chats");

  // Active section now has collapsed softie row (2 active badge), Native Shellphones group, and snowbird.
  const activeSec = host.querySelector('section[aria-label="Active"]');
  assert.match(activeSec.textContent, /softie/);
  assert.match(activeSec.textContent, /Native Shellphones/);
  assert.match(activeSec.textContent, /snowbird/);

  // Expanding softie's active badge reveals both sessions inline; tapping one focuses it.
  const expandBtn = host.querySelector('button[aria-label="2 active softie sessions"]');
  assert.ok(expandBtn, "multi-session wolt shows active count chip");
  await click(expandBtn);
  const subDrawer = host.querySelector('[data-wolt-sub-sessions="softie"]');
  assert.ok(subDrawer, "inline sub-session drawer opened");
  const soggySub = [...subDrawer.querySelectorAll("button")].find((b) => /soggy-hollow/.test(b.textContent));
  await click(soggySub);
  assert.deepEqual(openedWolts[0], ["softie", "c-softie-2"]);

  // Tapping softie row opens unified softie thread (focus = null).
  const softieMain = [...activeSec.querySelectorAll("button")].find((b) =>
    /Hosted shellphone: finish it/.test(b.textContent),
  );
  await click(softieMain);
  assert.deepEqual(openedWolts[1], ["softie", null]);

  // Tapping Native Shellphones opens the group chat via onOpenChat (not unified wolt).
  const groupBtn = [...activeSec.querySelectorAll("button")].find((b) => /Native Shellphones/.test(b.textContent));
  await click(groupBtn);
  assert.deepEqual(openedChats, ["g-shellphone"]);
});

test("WoltSessionStrip, WoltTargetBar, and SessionDividerPill handle focus, target switching, and single-session simplicity", async (t) => {
  const timeline = unified.buildUnifiedWoltTimeline("softie", CHATS, REPLIES, STATE);
  const focused = [];
  const targeted = [];
  let newClicked = 0;

  // Multi-session wolt renders strip + target bar + sheet.
  const host = await mount(
    t,
    React.createElement(
      "div",
      null,
      React.createElement(WoltSessionStrip, {
        wolt: "softie",
        activeChats: timeline.activeChats,
        recentChats: timeline.recentChats,
        focusChatId: null,
        state: STATE,
        replies: REPLIES,
        onSelectFocus: (id) => focused.push(id),
        onNewSession: () => {
          newClicked += 1;
        },
      }),
      React.createElement(SessionDividerPill, {
        meta: timeline.msgMeta.get("m-s2-2"),
        targeted: false,
        onPick: (id) => targeted.push(id),
      }),
      React.createElement(WoltTargetBar, {
        wolt: "softie",
        targetChatId: "c-softie-1",
        activeChats: timeline.activeChats,
        recentChats: timeline.recentChats,
        state: STATE,
        replies: REPLIES,
        onSelectTarget: (id) => targeted.push(id),
        onFocusSession: (id) => focused.push(id),
        onNewSession: () => {
          newClicked += 1;
        },
      }),
    ),
  );

  const strip = host.querySelector("[data-wolt-session-strip]");
  assert.ok(strip, "session strip shown for 2+ active sessions");
  assert.match(strip.textContent, /All/);
  assert.match(strip.textContent, /bold-creek/);
  assert.match(strip.textContent, /soggy-hollow/);

  // Tapping soggy-hollow chip focuses that session.
  await click([...strip.querySelectorAll("button")].find((b) => /soggy-hollow/.test(b.textContent)));
  assert.deepEqual(focused, ["c-softie-2"]);

  // Tapping divider pill switches composer target without bubble-reply.
  const dividerBtn = host.querySelector('[data-session-divider="c-softie-2"] button');
  await click(dividerBtn);
  assert.deepEqual(targeted, ["c-softie-2"]);

  // Tapping composer target bar opens the session picker sheet.
  const targetBar = host.querySelector("[data-wolt-target-bar]");
  assert.match(targetBar.textContent, /bold-creek/);
  await click(targetBar);
  const newOpt = [...document.querySelectorAll("button")].find((b) => /New softie session/.test(b.textContent));
  assert.ok(newOpt, "target sheet offers New session");
  await click(newOpt);
  assert.equal(newClicked, 1);

  // Single-session wolt (snowbird) hides both strip and target bar for minimal UI.
  const snowTimeline = unified.buildUnifiedWoltTimeline("snowbird", CHATS, REPLIES, STATE);
  const snowHost = await mount(
    t,
    React.createElement(
      "div",
      null,
      React.createElement(WoltSessionStrip, {
        wolt: "snowbird",
        activeChats: snowTimeline.activeChats,
        recentChats: snowTimeline.recentChats,
        focusChatId: null,
        state: STATE,
        replies: REPLIES,
        onSelectFocus: () => {},
        onNewSession: () => {},
      }),
      React.createElement(WoltTargetBar, {
        wolt: "snowbird",
        targetChatId: snowTimeline.defaultTargetChatId,
        activeChats: snowTimeline.activeChats,
        recentChats: snowTimeline.recentChats,
        state: STATE,
        replies: REPLIES,
        onSelectTarget: () => {},
        onFocusSession: () => {},
        onNewSession: () => {},
      }),
    ),
  );
  assert.equal(snowHost.querySelector("[data-wolt-session-strip]"), null, "strip hidden for single active session");
  assert.equal(snowHost.querySelector("[data-wolt-target-bar]"), null, "target bar hidden for single active session");
});
