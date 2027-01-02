// Logic + React component tests for unified SessionsList (All / Live / Groups, direct session open, Earlier fold).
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
const model = await vite.ssrLoadModule("/src/sessionsListModel.ts");
const { chatsByWolt } = await vite.ssrLoadModule("/src/Home.tsx");
const { SessionsList } = await vite.ssrLoadModule("/src/SessionsList.tsx");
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

async function setInput(input, value) {
  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
  await act(async () => {
    setter.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

const NOW = 1_700_000_000;
const CHATS = [
  {
    id: "g-front",
    root: { id: "g-front", n: 1, at: NOW - 300, kind: "human", text: "Lodge Frontend" },
    last: { id: "m-g2", n: 2, at: NOW - 120, kind: "wolt", wolt: "softie", text: "Dialog PR ready" },
    wolt: "",
    group: ["softie", "gravy", "astre"],
    fresh: true,
    unread: 1,
  },
  {
    id: "c-softie",
    root: { id: "c-softie", n: 3, at: NOW - 500, kind: "human", text: "PR #762" },
    last: { id: "m-s2", n: 4, at: NOW - 240, kind: "wolt", wolt: "softie", text: "Ready to merge?" },
    wolt: "softie",
    tag: "rugged-eddy",
    fresh: true,
    unread: 1,
  },
  {
    id: "c-gravy",
    root: { id: "c-gravy", n: 5, at: NOW - 400, kind: "human", text: "Sessions UX" },
    last: { id: "m-gr2", n: 6, at: NOW - 60, kind: "human", text: "Start building it now" },
    wolt: "gravy",
    tag: "keen-lodge",
    fresh: false,
    unread: 0,
  },
  {
    id: "c-gravy-old",
    root: { id: "c-gravy-old", n: 7, at: NOW - 900, kind: "human", text: "Old frozen chat" },
    last: { id: "m-gr3", n: 8, at: NOW - 800, kind: "wolt", wolt: "gravy", text: "Old history" },
    wolt: "gravy",
    tag: "old-dam",
    fresh: false,
    unread: 0,
  },
];

const LIVE = [
  {
    name: "softie-rugged-eddy-0abc1f",
    wolt: "softie",
    title: "PR #762 standard parts",
    summary: "",
    at: NOW - 240,
    terminal: "https://lodge.example/tui?session=softie-rugged-eddy-0abc1f",
    harness: "claude",
    model: "opus-5.5",
    chat: "c-softie",
    status: "running",
    openable: true,
    adapter: "phone",
  },
  {
    name: "gravy-keen-lodge-cda7a7",
    wolt: "gravy",
    title: "Lodge sessions list",
    summary: "",
    at: NOW - 60,
    terminal: "https://lodge.example/tui?session=gravy-keen-lodge-cda7a7",
    harness: "antigravity",
    model: "gemini-4-neon",
    chat: "c-gravy",
    status: "running",
    openable: true,
    adapter: "phone",
  },
  {
    name: "astre-quiet-creek-4b20f1",
    wolt: "astre",
    title: "Reviewing Dialog focus trap",
    summary: "",
    at: NOW - 180,
    terminal: "https://lodge.example/tui?session=astre-quiet-creek-4b20f1",
    harness: "codex",
    model: "gpt-6",
    status: "running",
    openable: true,
    adapter: "cli",
  },
];

const EARLIER = [
  {
    name: "gravy-muddy-dam-37c3a9",
    wolt: "gravy",
    title: "Landing page PR #47",
    summary: "",
    at: NOW - 86_400,
    terminal: "",
    harness: "antigravity",
    model: "gemini-4-neon",
    status: "stopped",
    openable: true,
  },
  {
    name: "astre-wolf-run-9911aa",
    wolt: "astre",
    title: "Nightly wolf digest",
    summary: "",
    at: NOW - 90_000,
    terminal: "",
    status: "completed",
    openable: false,
    adapter: "wolf",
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
      { wolt: "gravy", creature: "beaver", owner: "owner@example.com" },
      { wolt: "astre", creature: "raccoon", owner: "owner@example.com" },
    ],
  },
  working: { gravy: true, astre: true },
  working_in: { gravy: ["c-gravy"] },
  sessions: {
    "c-softie": "softie-rugged-eddy-0abc1f",
    "c-gravy": "gravy-keen-lodge-cda7a7",
  },
  session_info: {
    "c-softie": { status: "running", openable: true },
    "c-gravy": { status: "running", openable: true },
  },
  frozen: { "c-gravy-old": "duplicate" },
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

test("sessionsListModel classifies linked vs background sessions, lifecycles, and preferred wolt chat", () => {
  assert.equal(model.shortSessionTag("gravy-keen-lodge-cda7a7", "gravy"), "keen-lodge");
  const items = model.buildSessionItems(LIVE, CHATS, STATE);
  const byName = Object.fromEntries(items.map((x) => [x.session.name, x]));
  assert.equal(byName["softie-rugged-eddy-0abc1f"].shadow, false);
  assert.equal(byName["softie-rugged-eddy-0abc1f"].state, "waiting");
  assert.equal(byName["gravy-keen-lodge-cda7a7"].state, "working");
  assert.equal(byName["astre-quiet-creek-4b20f1"].shadow, true);
  assert.equal(byName["astre-quiet-creek-4b20f1"].state, "working");

  // chatLifecycle distinguishes frozen/ended/unconfirmed/live/stopped
  const frozenChat = CHATS.find((c) => c.id === "c-gravy-old");
  const liveGravy = CHATS.find((c) => c.id === "c-gravy");
  assert.equal(model.chatLifecycle(frozenChat, undefined, STATE), "frozen");
  assert.equal(model.chatLifecycle(liveGravy, byName["gravy-keen-lodge-cda7a7"], STATE), "working");
  assert.equal(model.chatLifecycle(liveGravy, undefined, { ...STATE, ended: { "c-gravy": "reaped" } }), "ended");
  assert.equal(
    model.chatLifecycle(liveGravy, undefined, { ...STATE, unconfirmed: { "c-gravy": true } }),
    "unconfirmed",
  );
  assert.equal(
    model.chatLifecycle(liveGravy, undefined, {
      ...STATE,
      session_info: { "c-gravy": { status: "orphaned", openable: true } },
    }),
    "stopped",
  );

  // pickPreferredWoltChat skips frozen/ended/unconfirmed and prefers live
  assert.equal(model.pickPreferredWoltChat("gravy", CHATS, STATE)?.id, "c-gravy");
  assert.equal(model.pickPreferredWoltChat("gravy", [frozenChat], STATE), undefined);

  const byRecent = model.filterAndSortSessions(items, { query: "", wolt: "all", sort: "recent" });
  assert.deepEqual(
    byRecent.map((x) => x.session.wolt),
    ["gravy", "astre", "softie"],
  );

  const byStatus = model.filterAndSortSessions(items, { query: "", wolt: "all", sort: "status" });
  assert.deepEqual(
    byStatus.map((x) => x.session.wolt),
    ["softie", "gravy", "astre"],
  );

  const byWolt = model.filterAndSortSessions(items, { query: "", wolt: "all", sort: "wolt" });
  assert.deepEqual(
    byWolt.map((x) => x.session.wolt),
    ["astre", "gravy", "softie"],
  );

  const searchShadow = model.filterAndSortSessions(items, { query: "cli", wolt: "all", sort: "recent" });
  assert.deepEqual(
    searchShadow.map((x) => x.session.wolt),
    ["astre"],
  );

  const allChats = model.filterChats(CHATS, { query: "" });
  assert.deepEqual(
    allChats.map((c) => c.id),
    ["c-gravy", "g-front", "c-softie", "c-gravy-old"],
  );
  assert.equal(model.cleanChatPreview("New session: moss-sturdy-dam-c649f1"), "");
  assert.equal(
    model.cleanChatPreview("pebble is working in its terminal. What you write here reaches the same session."),
    "",
  );
  assert.equal(model.cleanChatPreview("Hello world"), "Hello world");
});

test("SessionsList renders single-scroll Active + Recent, no live-only switch, clean previews, and direct open", async (t) => {
  localStorage.removeItem("lodge-list-recent-open"); // each test starts as a first visit: Recent folded
  localStorage.setItem("lodge-list-audience", "all");
  t.after(() => localStorage.removeItem("lodge-list-audience"));
  const openedChats = [];
  const openedSessions = [];
  const chatsWithSystemPreview = [
    ...CHATS,
    {
      id: "c-new-notice",
      root: {
        id: "c-new-notice",
        n: 9,
        at: NOW - 50,
        kind: "wolt",
        wolt: "gravy",
        text: "New session: gravy-quiet-pond-123456",
      },
      last: {
        id: "c-new-notice",
        n: 9,
        at: NOW - 50,
        kind: "wolt",
        wolt: "gravy",
        text: "New session: gravy-quiet-pond-123456",
      },
      wolt: "gravy",
      tag: "quiet-pond",
      fresh: false,
      unread: 0,
    },
  ];
  const host = await mount(
    t,
    React.createElement(SessionsList, {
      state: STATE,
      ctx: CTX,
      chats: chatsWithSystemPreview,
      sessions: LIVE,
      earlierSessions: EARLIER,
      onOpenChat: (id) => openedChats.push(id),
      onOpenSession: (w, s) => openedSessions.push([w, s]),
    }),
  );

  // Recent is a fold that starts closed, on the desk as on a phone; there is no switch that hides it.
  const recentFold = host.querySelector('section[aria-label="Recent"]').querySelector("button[aria-expanded]");
  assert.equal(recentFold.getAttribute("aria-expanded"), "false");
  await click(recentFold);
  assert.equal(
    [...host.querySelectorAll("button")].find((b) => (b.getAttribute("aria-label") || "").startsWith("Live only")),
    undefined,
  );
  // Zero tabs, zero refresh button, zero Background section, zero adapter pill clutter.
  assert.equal(host.querySelector('[role="tab"]'), null, "no tab switcher");
  assert.equal(host.querySelector('button[aria-label="Refresh sessions"]'), null, "no manual refresh button");
  assert.doesNotMatch(host.textContent, /Background/i);
  assert.doesNotMatch(host.textContent, /New session: gravy-quiet-pond-123456/);
  assert.match(host.textContent, /No messages yet/);

  // Two clean sections: Active (3 live sessions incl. unlinked astre) and Recent (stopped group + frozen + stopped).
  const activeSec = host.querySelector('section[aria-label="Active"]');
  const recentSec = host.querySelector('section[aria-label="Recent"]');
  assert.ok(activeSec, "Active section rendered");
  assert.ok(recentSec, "Recent section rendered");
  assert.match(activeSec.textContent, /Lodge sessions list/);
  assert.match(activeSec.textContent, /Ready to merge\?/);
  assert.match(activeSec.textContent, /Reviewing Dialog focus trap/);
  assert.match(recentSec.textContent, /Lodge Frontend/);
  assert.doesNotMatch(recentSec.textContent, /group · 3/);
  assert.match(recentSec.textContent, /history/);

  // Explicit renamed chat title works even without a live session title.
  const softieChat = CHATS.find((c) => c.id === "c-softie");
  assert.equal(
    model.explicitChatTitle(softieChat, undefined, { "c-softie": "Renamed PR review" }),
    "Renamed PR review",
  );
  assert.equal(model.explicitChatTitle(softieChat, undefined, {}), "");
  // One rule: your rename beats the title the wolt gave its session; without a rename the session's title is the name.
  const titledLive = { session: { title: "What the wolt calls it" } };
  assert.equal(model.explicitChatTitle(softieChat, titledLive, { "c-softie": "My own name" }), "My own name");
  assert.equal(model.explicitChatTitle(softieChat, titledLive, {}), "What the wolt calls it");

  // Clicking a linked active chat opens it directly.
  const buttons = [...host.querySelectorAll("button")];
  await click(buttons.find((b) => /Start building it now/.test(b.textContent)));
  assert.deepEqual(openedChats, ["c-gravy"]);

  // Clicking an unlinked active session calls onOpenSession directly (no modal!).
  await click(buttons.find((b) => /Reviewing Dialog focus trap/.test(b.textContent)));
  assert.deepEqual(openedSessions, [["astre", "astre-quiet-creek-4b20f1"]]);
  assert.equal(document.querySelector('[role="dialog"]'), null, "no modal dialog opened");

  assert.equal(
    [...host.querySelectorAll("button")].find((b) => b.textContent.trim() === "Earlier"),
    undefined,
    "no Earlier fold: what is over is in Recent",
  );
  assert.match(host.textContent, /Nightly wolf digest/);
  const resumeButtons = [...host.querySelectorAll("button")].filter((b) => b.textContent.trim() === "Resume");
  assert.equal(resumeButtons.length, 1, "only openable earlier session renders Resume");

  // Tapping an earlier session row opens its 1:1 chat directly.
  await click([...host.querySelectorAll("button")].find((b) => /Nightly wolf digest/.test(b.textContent)));
  assert.deepEqual(openedSessions[1], ["astre", "astre-wolf-run-9911aa"]);
});

test("group-seat sessions stay hidden as ghost rows while open group with live seats appears in Active", async (t) => {
  const liveWithGroupSeats = [
    ...LIVE,
    {
      name: "softie-seat-one-111111",
      wolt: "softie",
      title: "",
      summary: "",
      at: NOW - 10,
      terminal: "",
      status: "running",
      openable: true,
      group: "g-front",
      groups: ["g-front"],
    },
    {
      name: "gravy-seat-two-222222",
      wolt: "gravy",
      title: "",
      summary: "",
      at: NOW - 15,
      terminal: "",
      status: "running",
      openable: true,
      group: "g-front",
      groups: ["g-front"],
    },
  ];
  const earlierWithGroupSeat = [
    ...EARLIER,
    {
      name: "softie-old-seat-333333",
      wolt: "softie",
      title: "Old group seat",
      summary: "",
      at: NOW - 100_000,
      terminal: "",
      status: "stopped",
      openable: true,
      group: "g-front",
      groups: ["g-front"],
    },
  ];
  const host = await mount(
    t,
    React.createElement(SessionsList, {
      state: {
        ...STATE,
        groups: { "g-front": { gid: "g1", lead: "softie", members: ["softie", "gravy", "astre"], closed: false } },
      },
      ctx: CTX,
      chats: CHATS,
      sessions: liveWithGroupSeats,
      earlierSessions: earlierWithGroupSeat,
      onOpenChat: () => {},
      onOpenSession: () => {},
    }),
  );

  const activeSec = host.querySelector('section[aria-label="Active"]');
  const recentSec = host.querySelector('section[aria-label="Recent"]');
  assert.ok(activeSec, "Active section rendered");
  // Group appears in Active, NOT Recent, and its member seat sessions do NOT leak as ghost rows.
  assert.match(activeSec.textContent, /Lodge Frontend/);
  assert.doesNotMatch(activeSec.textContent, /seat-one/);
  assert.doesNotMatch(activeSec.textContent, /seat-two/);
  assert.doesNotMatch(recentSec?.textContent || "", /Lodge Frontend/);

  // A group's seat that is over is not a row either.
  assert.doesNotMatch(host.textContent, /Old group seat/);
});

test("SessionsList on a phone (embedded) keeps Recent folded until it is tapped, and unfolds it for a search", async (t) => {
  localStorage.removeItem("lodge-list-recent-open"); // each test starts as a first visit: Recent folded
  const host = await mount(
    t,
    React.createElement(SessionsList, {
      state: STATE,
      ctx: CTX,
      chats: CHATS,
      sessions: LIVE,
      earlierSessions: [],
      embedded: true,
      onOpenChat: () => {},
    }),
  );
  const recent = host.querySelector('section[aria-label="Recent"]');
  assert.ok(recent, "Recent section rendered");
  const fold = recent.querySelector("button[aria-expanded]");
  assert.equal(fold.getAttribute("aria-expanded"), "false");
  assert.equal(recent.querySelectorAll("button").length, 1, "only the fold itself, no rows");
  await click(fold);
  assert.equal(fold.getAttribute("aria-expanded"), "true");
  assert.ok(recent.querySelectorAll("button").length > 1, "rows shown once unfolded");
});

const NEUTRAL_STATE = {
  title: "lodge",
  me: "owner@example.com",
  lodge: true,
  members: {
    people: [{ email: "owner@example.com", name: "owner", color: "#b85c38" }],
    wolts: [
      { wolt: "maple", creature: "otter", owner: "owner@example.com" },
      { wolt: "cedar", creature: "beaver", owner: "owner@example.com" },
      { wolt: "fern", creature: "raccoon", owner: "owner@example.com" },
    ],
  },
  working: { maple: true, cedar: true, fern: true },
  working_in: { maple: ["c-maple"] },
  sessions: {
    "c-maple": "maple-bright-brook-101010",
    "c-peek-live": "fern-worker-run-202020",
  },
  session_info: {
    "c-maple": { status: "running", openable: true },
    "c-peek-live": { status: "running", openable: true },
    "c-maple-old": { status: "stopped", openable: true },
    "c-peek-old": { status: "stopped", openable: true },
  },
  seen: {},
  tabs: [],
};

const NEUTRAL_CTX = {
  me: NEUTRAL_STATE.me,
  person: () => NEUTRAL_STATE.members.people[0],
  wolts: NEUTRAL_STATE.members.wolts,
  people: NEUTRAL_STATE.members.people,
  seen: {},
  all: [],
  view: () => {},
  retry: () => {},
};

test("chatsByWolt marks human chats, groups, proactive notifies, and Chat Mirror prompts human:true while terminal peek stubs stay human:false", () => {
  const roots = [
    { id: "t-human", n: 1, at: NOW - 100, kind: "human", email: "owner@example.com", text: "Plan the release" },
    { id: "t-group", n: 2, at: NOW - 90, kind: "wolt", wolt: "maple", text: "Sprint sync", meta: { note: "lodge" } },
    {
      id: "t-notify",
      n: 3,
      at: NOW - 80,
      kind: "wolt",
      wolt: "cedar",
      text: "Morning summary ready",
      meta: { via: "notify (message)" },
    },
    {
      id: "t-mirror-perm",
      n: 4,
      at: NOW - 70,
      kind: "wolt",
      wolt: "maple",
      text: "maple is working in its terminal.",
      meta: { via: "lodge phone", note: "lodge", session: "maple-task-111111" },
    },
    {
      id: "t-mirror-q",
      n: 6,
      at: NOW - 60,
      kind: "wolt",
      wolt: "cedar",
      text: "cedar is working in its terminal.",
      meta: { via: "lodge phone", note: "lodge", session: "cedar-task-222222" },
    },
    {
      id: "t-peek",
      n: 8,
      at: NOW - 50,
      kind: "wolt",
      wolt: "fern",
      text: "fern is working in its terminal.",
      meta: { via: "lodge phone", note: "lodge", session: "fern-worker-333333" },
    },
  ];
  const replies = new Map([
    [
      "t-mirror-perm",
      [
        {
          id: "m-perm",
          n: 5,
          at: NOW - 40,
          kind: "wolt",
          wolt: "maple",
          thread: "t-mirror-perm",
          text: "Permission needed: Bash\nbuttons: Allow | Deny",
          meta: { via: "notify (terminal)", session: "maple-task-111111" },
        },
      ],
    ],
    [
      "t-mirror-q",
      [
        {
          id: "m-q",
          n: 7,
          at: NOW - 30,
          kind: "wolt",
          wolt: "cedar",
          thread: "t-mirror-q",
          text: "Which target should we deploy?",
          meta: { via: "notify (terminal)", session: "cedar-task-222222", push: "question" },
          question: {
            code: "0123456789abcdef",
            state: "open",
            questions: [{ question: "Which target?", options: [{ label: "Staging" }] }],
          },
        },
      ],
    ],
  ]);
  const state = {
    ...NEUTRAL_STATE,
    who: { "t-human": { maple: "in" } },
    groups: { "t-group": { gid: "g1", lead: "maple", members: ["maple", "cedar"], closed: false } },
  };
  const seen = { "t-peek": 8 };
  const built = Object.fromEntries(chatsByWolt(roots, replies, state, seen).map((c) => [c.id, c]));

  assert.equal(built["t-human"].human, true);
  assert.equal(built["t-group"].human, true);
  assert.equal(built["t-notify"].human, true);
  assert.equal(built["t-mirror-perm"].human, true);
  assert.equal(built["t-mirror-perm"].fresh, true);
  assert.equal(built["t-mirror-q"].human, true);
  assert.equal(built["t-mirror-q"].fresh, true);
  assert.equal(built["t-peek"].human, false);
  assert.equal(built["t-peek"].fresh, false);

  // Auto-promotion: once the background stub sends a real reply or notify, human flips to true.
  const promotedReplies = new Map(replies);
  promotedReplies.set("t-peek", [
    {
      id: "m-peek-notify",
      n: 9,
      at: NOW - 10,
      kind: "wolt",
      wolt: "fern",
      thread: "t-peek",
      text: "Finished the audit",
      meta: { via: "notify (message)" },
    },
  ]);
  const promoted = Object.fromEntries(chatsByWolt(roots, promotedReplies, state, seen).map((c) => [c.id, c]));
  assert.equal(promoted["t-peek"].human, true);
});

test("SessionsList defaults to For you, counts hidden active background work, guards current chat, bypasses filter on search, and syncs All across mounts", async (t) => {
  localStorage.removeItem("lodge-list-recent-open");
  localStorage.removeItem("lodge-list-audience");
  t.after(() => localStorage.removeItem("lodge-list-audience"));

  const chats = [
    {
      id: "c-maple",
      root: { id: "c-maple", n: 1, at: NOW - 300, kind: "human", text: "Design review" },
      last: { id: "m-1", n: 2, at: NOW - 40, kind: "wolt", wolt: "maple", text: "Updated layout tokens" },
      wolt: "maple",
      tag: "bright-brook",
      fresh: false,
      human: true,
      unread: 0,
    },
    {
      id: "c-peek-live",
      root: {
        id: "c-peek-live",
        n: 3,
        at: NOW - 120,
        kind: "wolt",
        wolt: "fern",
        text: "fern is working in its terminal.",
        meta: { note: "lodge" },
      },
      last: {
        id: "c-peek-live",
        n: 3,
        at: NOW - 120,
        kind: "wolt",
        wolt: "fern",
        text: "fern is working in its terminal.",
        meta: { note: "lodge" },
      },
      wolt: "fern",
      tag: "worker-run",
      fresh: false,
      human: false,
      unread: 0,
    },
    {
      id: "c-maple-old",
      root: { id: "c-maple-old", n: 4, at: NOW - 2_000, kind: "human", text: "Yesterday notes" },
      last: { id: "m-4", n: 5, at: NOW - 1_800, kind: "wolt", wolt: "maple", text: "Saved summary" },
      wolt: "maple",
      tag: "calm-pine",
      fresh: false,
      human: true,
      unread: 0,
    },
    {
      id: "c-peek-old",
      root: {
        id: "c-peek-old",
        n: 6,
        at: NOW - 3_000,
        kind: "wolt",
        wolt: "cedar",
        text: "cedar was working in its terminal.",
        meta: { note: "lodge" },
      },
      last: {
        id: "c-peek-old",
        n: 6,
        at: NOW - 3_000,
        kind: "wolt",
        wolt: "cedar",
        text: "cedar was working in its terminal.",
        meta: { note: "lodge" },
      },
      wolt: "cedar",
      tag: "quiet-ridge",
      fresh: false,
      human: false,
      unread: 0,
    },
  ];

  const live = [
    {
      name: "maple-bright-brook-101010",
      wolt: "maple",
      title: "Design review",
      summary: "",
      at: NOW - 40,
      terminal: "",
      chat: "c-maple",
      status: "running",
      openable: true,
      adapter: "phone",
    },
    {
      name: "fern-worker-run-202020",
      wolt: "fern",
      title: "Subagent indexing task",
      summary: "",
      at: NOW - 120,
      terminal: "",
      chat: "c-peek-live",
      status: "running",
      openable: true,
      adapter: "cli",
    },
    {
      name: "cedar-cron-check-303030",
      wolt: "cedar",
      title: "Hourly health check",
      summary: "",
      at: NOW - 80,
      terminal: "",
      status: "running",
      openable: true,
      adapter: "wolf",
    },
    {
      name: "fern-listener-404040",
      wolt: "fern",
      title: "Room listener loop",
      summary: "",
      at: NOW - 90,
      terminal: "",
      status: "running",
      openable: true,
      adapter: "cli",
    },
  ];

  const earlier = [
    {
      name: "cedar-nightly-505050",
      wolt: "cedar",
      title: "Nightly backup sweep",
      summary: "",
      at: NOW - 80_000,
      terminal: "",
      status: "completed",
      openable: false,
      adapter: "wolf",
    },
  ];

  const desk = await mount(
    t,
    React.createElement(SessionsList, {
      state: NEUTRAL_STATE,
      ctx: NEUTRAL_CTX,
      chats,
      sessions: live,
      earlierSessions: earlier,
      tiles: true,
      onOpenChat: () => {},
      onOpenSession: () => {},
    }),
  );
  const phone = await mount(
    t,
    React.createElement(SessionsList, {
      state: NEUTRAL_STATE,
      ctx: NEUTRAL_CTX,
      chats,
      sessions: live,
      earlierSessions: earlier,
      embedded: true,
      onOpenChat: () => {},
      onOpenSession: () => {},
    }),
  );

  const forYouBtn = desk.querySelector('[role="radio"][data-value="human"]');
  const allBtn = desk.querySelector('[role="radio"][data-value="all"]');
  assert.equal(forYouBtn.getAttribute("aria-checked"), "true");
  assert.match(desk.textContent, /3 background/);

  const activeSec = desk.querySelector('section[aria-label="Active"]');
  assert.match(activeSec.textContent, /Updated layout tokens/);
  assert.doesNotMatch(activeSec.textContent, /Subagent indexing task/);
  assert.doesNotMatch(activeSec.textContent, /Hourly health check/);
  assert.doesNotMatch(activeSec.textContent, /Room listener loop/);

  // Collapsed rail mirrors post-filter Active (only 1 human chat tile).
  const railTiles = desk.querySelector("[data-chat-tiles]").querySelectorAll("button");
  assert.equal(railTiles.length, 1);

  // Recent counts only the 1 human recent chat; stopped peek stub + earlier cron are hidden.
  const recentFold = desk.querySelector('section[aria-label="Recent"] button[aria-expanded]');
  assert.match(recentFold.textContent, /Recent\s*1/);

  // Guard: viewing a human:false chat (current === chat.id) keeps it visible in Active and tiles.
  const guarded = await mount(
    t,
    React.createElement(SessionsList, {
      state: NEUTRAL_STATE,
      ctx: NEUTRAL_CTX,
      chats,
      current: "c-peek-live",
      sessions: live,
      earlierSessions: earlier,
      tiles: true,
      onOpenChat: () => {},
    }),
  );
  assert.match(guarded.querySelector('section[aria-label="Active"]').textContent, /Subagent indexing task/);
  assert.match(guarded.textContent, /2 background/);
  assert.equal(guarded.querySelector("[data-chat-tiles]").querySelectorAll("button").length, 2);

  // Non-empty search searches across ALL sessions without flipping the For you switch.
  const searchInput = desk.querySelector("input[data-chat-search]");
  await setInput(searchInput, "Nightly backup");
  assert.equal(forYouBtn.getAttribute("aria-checked"), "true");
  assert.match(desk.textContent, /Nightly backup sweep/);
  await setInput(searchInput, "");
  assert.doesNotMatch(desk.textContent, /Nightly backup sweep/);

  // Clicking All persists to localStorage and syncs phone mount via CustomEvent.
  await click(allBtn);
  assert.equal(localStorage.getItem("lodge-list-audience"), "all");
  assert.equal(allBtn.getAttribute("aria-checked"), "true");
  assert.equal(phone.querySelector('[role="radio"][data-value="all"]').getAttribute("aria-checked"), "true");
  assert.doesNotMatch(desk.textContent, /3 background/);
  assert.match(desk.querySelector('section[aria-label="Active"]').textContent, /Hourly health check/);
  assert.equal(desk.querySelector("[data-chat-tiles]").querySelectorAll("button").length, 4);

  // Even if localStorage.setItem throws while stale "all" remains stored, CustomEvent.detail syncs both mounts to "human".
  const storageProto = Object.getPrototypeOf(localStorage);
  const origSetItem = storageProto.setItem;
  storageProto.setItem = () => {
    throw new Error("QuotaExceededError");
  };
  try {
    await click(forYouBtn);
    assert.equal(localStorage.getItem("lodge-list-audience"), "all");
    assert.equal(forYouBtn.getAttribute("aria-checked"), "true");
    assert.equal(phone.querySelector('[role="radio"][data-value="human"]').getAttribute("aria-checked"), "true");
  } finally {
    storageProto.setItem = origSetItem;
  }
});

test("For you keeps linked Chat Mirror prompts in Active + tiles, and keeps failed jobs in Recent without capping behind LOOSE_SHOWN", async (t) => {
  localStorage.removeItem("lodge-list-recent-open");
  localStorage.removeItem("lodge-list-audience");
  t.after(() => localStorage.removeItem("lodge-list-audience"));

  assert.equal(model.isFailedStatus("failed"), true);
  assert.equal(model.isFailedStatus("resume_failed"), false);

  const mirrorRoots = [
    {
      id: "c-mirror-perm",
      n: 1,
      at: NOW - 300,
      kind: "wolt",
      wolt: "maple",
      text: "maple is working in its terminal.",
      meta: { via: "lodge phone", note: "lodge", session: "maple-deploy-222222" },
    },
    {
      id: "c-failed-stub",
      n: 3,
      at: NOW - 600,
      kind: "wolt",
      wolt: "cedar",
      text: "cedar was working in its terminal.",
      meta: { via: "lodge phone", note: "lodge", session: "cedar-broken-job-999999" },
    },
  ];
  const mirrorReplies = new Map([
    [
      "c-mirror-perm",
      [
        {
          id: "m-perm-card",
          n: 2,
          at: NOW - 30,
          kind: "wolt",
          wolt: "maple",
          thread: "c-mirror-perm",
          text: "Permission needed: Bash\nbuttons: Allow | Deny",
          meta: { via: "notify (terminal)", session: "maple-deploy-222222" },
        },
      ],
    ],
  ]);
  const stateWithFailed = {
    ...NEUTRAL_STATE,
    sessions: { "c-mirror-perm": "maple-deploy-222222" },
    ended: { "c-failed-stub": "failed" },
    session_info: {
      "c-mirror-perm": { status: "running", openable: true },
      "c-failed-stub": { status: "failed", title: "Failed migration stub" },
    },
  };
  const chats = chatsByWolt(mirrorRoots, mirrorReplies, stateWithFailed, { "c-failed-stub": 3 });

  const live = [
    {
      name: "fern-quiet-worker-111111",
      wolt: "fern",
      title: "Quiet background indexer",
      summary: "",
      at: NOW - 50,
      terminal: "",
      status: "running",
      openable: true,
      adapter: "cli",
    },
    {
      name: "maple-deploy-222222",
      wolt: "maple",
      title: "Waiting for deploy approval",
      summary: "",
      at: NOW - 30,
      terminal: "",
      chat: "c-mirror-perm",
      status: "running",
      openable: true,
      adapter: "cli",
    },
  ];
  // 4 failed earlierSessions (> LOOSE_SHOWN = 3) + 4 completed/stopped earlierSessions:
  // failed jobs always arrive via earlierSessions (never live), stay strictly in Recent, and never hide behind LOOSE_SHOWN.
  const earlier = [
    {
      name: "maple-ok-cron-100001",
      wolt: "maple",
      title: "Completed routine tidy 1",
      summary: "",
      at: NOW - 1_000,
      terminal: "",
      status: "completed",
      openable: false,
      adapter: "wolf",
    },
    {
      name: "maple-ok-cron-100002",
      wolt: "maple",
      title: "Completed routine tidy 2",
      summary: "",
      at: NOW - 2_000,
      terminal: "",
      status: "completed",
      openable: false,
      adapter: "wolf",
    },
    {
      name: "maple-ok-cron-100003",
      wolt: "maple",
      title: "Completed routine tidy 3",
      summary: "",
      at: NOW - 3_000,
      terminal: "",
      status: "completed",
      openable: false,
      adapter: "wolf",
    },
    {
      name: "maple-ok-cron-100004",
      wolt: "maple",
      title: "Completed routine tidy 4",
      summary: "",
      at: NOW - 3_500,
      terminal: "",
      status: "completed",
      openable: false,
      adapter: "wolf",
    },
    {
      name: "fern-failed-cron-444401",
      wolt: "fern",
      title: "Failed nightly export 1",
      summary: "",
      at: NOW - 4_000,
      terminal: "",
      status: "failed",
      openable: true,
      adapter: "wolf",
    },
    {
      name: "fern-failed-cron-444402",
      wolt: "fern",
      title: "Failed nightly export 2",
      summary: "",
      at: NOW - 4_100,
      terminal: "",
      status: "failed",
      openable: true,
      adapter: "wolf",
    },
    {
      name: "cedar-failed-cron-444403",
      wolt: "cedar",
      title: "Failed schema check 3",
      summary: "",
      at: NOW - 4_200,
      terminal: "",
      status: "failed",
      openable: true,
      adapter: "wolf",
    },
    {
      name: "maple-failed-cron-444404",
      wolt: "maple",
      title: "Failed backup verify 4",
      summary: "",
      at: NOW - 4_300,
      terminal: "",
      status: "failed",
      openable: true,
      adapter: "wolf",
    },
  ];

  const host = await mount(
    t,
    React.createElement(SessionsList, {
      state: stateWithFailed,
      ctx: NEUTRAL_CTX,
      chats,
      sessions: live,
      earlierSessions: earlier,
      tiles: true,
      onOpenChat: () => {},
      onOpenSession: () => {},
    }),
  );

  // Active has ONLY the running linked Chat Mirror prompt (never stopped/failed rows); collapsed rail has 1 tile.
  assert.match(host.textContent, /1 background/);
  const activeSec = host.querySelector('section[aria-label="Active"]');
  assert.doesNotMatch(activeSec.textContent, /Quiet background indexer/);
  assert.match(activeSec.textContent, /Waiting for deploy approval/);
  assert.doesNotMatch(activeSec.textContent, /Failed nightly export/);
  assert.doesNotMatch(activeSec.textContent, /Failed migration stub/);
  assert.equal(host.querySelector("[data-chat-tiles]").querySelectorAll("button").length, 1);

  // Unfolding Recent in For you shows the failed stub chat + all 4 failed earlierSessions (uncapped by LOOSE_SHOWN = 3).
  const recentFold = host.querySelector('section[aria-label="Recent"] button[aria-expanded]');
  assert.match(recentFold.textContent, /Recent\s*5/);
  await click(recentFold);
  const recentSec = host.querySelector('section[aria-label="Recent"]');
  assert.match(recentSec.textContent, /Failed migration stub/);
  assert.match(recentSec.textContent, /Failed nightly export 1/);
  assert.match(recentSec.textContent, /Failed nightly export 2/);
  assert.match(recentSec.textContent, /Failed schema check 3/);
  assert.match(recentSec.textContent, /Failed backup verify 4/);
  assert.doesNotMatch(recentSec.textContent, /more without a chat/);
  assert.doesNotMatch(recentSec.textContent, /Completed routine tidy/);

  // Switching to All still keeps all 4 failed earlierSessions visible above/alongside the 3 cap, with 1 completed folded.
  await click(host.querySelector('[role="radio"][data-value="all"]'));
  assert.match(recentSec.textContent, /Completed routine tidy 1/);
  assert.match(recentSec.textContent, /Completed routine tidy 3/);
  assert.doesNotMatch(recentSec.textContent, /Completed routine tidy 4/);
  assert.match(recentSec.textContent, /Failed backup verify 4/);
  assert.match(recentSec.textContent, /1 more without a chat/);
});

test("For you shows a chatless live session while a dialog waits in its terminal, and hides it again after", async (t) => {
  localStorage.removeItem("lodge-list-audience");
  t.after(() => localStorage.removeItem("lodge-list-audience"));
  const session = (name, waiting) => ({
    name,
    wolt: "fern",
    title: `Job ${name}`,
    summary: "",
    at: NOW - 20,
    terminal: "",
    status: "running",
    ...(waiting ? { waiting } : {}),
  });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  t.after(() => act(async () => root.unmount()));
  const show = (waiting, chats = []) =>
    act(async () =>
      root.render(
        React.createElement(SessionsList, {
          state: { ...NEUTRAL_STATE, working: {} },
          ctx: NEUTRAL_CTX,
          chats,
          sessions: [session("fern-blocked-111111", waiting), session("fern-quiet-222222")],
          earlierSessions: [],
          tiles: true,
          onOpenChat: () => {},
          onOpenSession: () => {},
        }),
      ),
    );

  await show(true);
  const rows = host.querySelector('section[aria-label="Active"]').querySelectorAll("button");
  assert.equal(rows.length, 1);
  assert.match(rows[0].textContent, /Job fern-blocked-111111.*waiting on you/);
  const tiles = host.querySelectorAll("[data-chat-tiles] button");
  assert.equal(tiles.length, 1);
  assert.match(tiles[0].getAttribute("aria-label"), /fern-blocked-111111: waiting on you/);
  assert.match(host.textContent, /1 background/);

  // Opening it makes a chat with only the lodge's own line in it: the dialog is still up, so it stays.
  const line = { id: "c-stub", n: 1, at: NOW, kind: "wolt", wolt: "fern", text: "fern is working in its terminal." };
  const stub = { id: "c-stub", wolt: "fern", tag: "blocked", fresh: false, human: false, root: line, last: line };
  await show(true, [stub]);
  assert.equal(host.querySelectorAll('section[aria-label="Active"] button').length, 1);
  assert.match(host.querySelector("[data-chat-tiles] button").getAttribute("aria-label"), /waiting on you/);
  assert.match(host.textContent, /1 background/);

  await show(false, [stub]);
  assert.equal(host.querySelector('section[aria-label="Active"]'), null);
  assert.equal(host.querySelectorAll("[data-chat-tiles] button").length, 0);
  assert.match(host.textContent, /2 background/);

  // A linked chat speaks for itself: after a tap the flag is still up while the wolt already works on.
  const chat = { id: "c1", wolt: "fern", fresh: false, last: { kind: "wolt", at: NOW }, root: {} };
  const linked = { ...session("fern-linked-333333", true), chat: "c1" };
  const state = { working: {}, working_in: { fern: ["c1"] }, sessions: {} };
  assert.equal(model.buildSessionItems([linked], [chat], state)[0].state, "working");
  const ended = model.buildSessionItems([session("fern-old-444444", true)], [], state, { earlier: true });
  assert.equal(ended[0].state, "stopped");
});

test("SessionsList shows honest background empty-state copy when only background sessions run", async (t) => {
  localStorage.removeItem("lodge-list-audience");
  t.after(() => localStorage.removeItem("lodge-list-audience"));

  const host = await mount(
    t,
    React.createElement(SessionsList, {
      state: NEUTRAL_STATE,
      ctx: NEUTRAL_CTX,
      chats: [],
      sessions: [
        {
          name: "fern-cron-111111",
          wolt: "fern",
          title: "Background sync",
          summary: "",
          at: NOW - 20,
          terminal: "",
          status: "running",
          openable: true,
          adapter: "wolf",
        },
      ],
      earlierSessions: [],
      onHello: async () => {},
      onOpenChat: () => {},
      onOpenSession: () => {},
    }),
  );

  assert.doesNotMatch(host.textContent, /No chats yet\./);
  assert.match(host.textContent, /No chats for you right now · 1 running in background\./);
  const showAll = [...host.querySelectorAll("button")].find((b) => /Show all sessions/.test(b.textContent));
  assert.ok(showAll);
  await click(showAll);
  assert.match(host.querySelector('section[aria-label="Active"]').textContent, /Background sync/);
});
