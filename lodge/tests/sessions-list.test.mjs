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

test("SessionsList renders single-scroll Active + Recent, Live only switch, clean previews, and direct open", async (t) => {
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
      defaultLiveOnly: false,
      sessions: LIVE,
      earlierSessions: EARLIER,
      onOpenChat: (id) => openedChats.push(id),
      onOpenSession: (w, s) => openedSessions.push([w, s]),
    }),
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

  // Toggling "Live only" hides Recent and Earlier, keeping Active visible.
  const liveOnlyBtn = [...host.querySelectorAll("button")].find((b) =>
    (b.getAttribute("aria-label") || "").startsWith("Live only"),
  );
  assert.ok(liveOnlyBtn, "Live only switch present");
  await click(liveOnlyBtn);
  assert.ok(host.querySelector('section[aria-label="Active"]'), "Active stays visible");
  assert.equal(host.querySelector('section[aria-label="Recent"]'), null, "Recent hidden when Live only is on");
  assert.doesNotMatch(host.textContent, /Earlier/);

  // Turning "Live only" back off restores Recent and Earlier fold; only openable earlier session gets Resume.
  await click(liveOnlyBtn);
  assert.ok(host.querySelector('section[aria-label="Recent"]'), "Recent restored");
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
      defaultLiveOnly: false,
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
  const host = await mount(
    t,
    React.createElement(SessionsList, {
      state: STATE,
      ctx: CTX,
      chats: CHATS,
      sessions: LIVE,
      earlierSessions: [],
      embedded: true,
      defaultLiveOnly: false,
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
