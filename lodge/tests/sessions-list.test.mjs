// Logic + React component tests for SessionsList ("Groups + Live", no status pills, shadow sessions, Earlier fold).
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
const { sharedMessages } = await vite.ssrLoadModule("/src/shellphones.ts");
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

test("sessionsListModel classifies linked vs shadow sessions, sorts and filters cleanly", () => {
  assert.equal(model.shortSessionTag("gravy-keen-lodge-cda7a7", "gravy"), "keen-lodge");
  const items = model.buildSessionItems(LIVE, CHATS, STATE);
  const byName = Object.fromEntries(items.map((x) => [x.session.name, x]));
  assert.equal(byName["softie-rugged-eddy-0abc1f"].shadow, false);
  assert.equal(byName["softie-rugged-eddy-0abc1f"].state, "waiting");
  assert.equal(byName["gravy-keen-lodge-cda7a7"].state, "working");
  assert.equal(byName["astre-quiet-creek-4b20f1"].shadow, true);
  assert.equal(byName["astre-quiet-creek-4b20f1"].state, "working");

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

  const searchShadow = model.filterAndSortSessions(items, { query: "focus trap", wolt: "all", sort: "recent" });
  assert.deepEqual(
    searchShadow.map((x) => x.session.wolt),
    ["astre"],
  );

  const allChats = model.filterChats(CHATS, { query: "" });
  assert.deepEqual(
    allChats.map((c) => c.id),
    ["c-gravy", "g-front", "c-softie"],
  );
  const groupSearch = model.filterChats(CHATS, { query: "astre" });
  assert.deepEqual(
    groupSearch.map((c) => c.id),
    ["g-front"],
  );
});

test("SessionsList defaults to clean Telegram-style Chats tab and switches cleanly to Sessions", async (t) => {
  const opened = [];
  const attached = [];
  const terminals = [];
  const host = await mount(
    t,
    React.createElement(SessionsList, {
      state: STATE,
      ctx: CTX,
      chats: CHATS,
      defaultTab: "chats",
      sessions: LIVE,
      earlierSessions: EARLIER,
      onOpenChat: (id) => opened.push(id),
      onAttachSession: (w, s) => attached.push([w, s]),
      onOpenTerminal: (s) => terminals.push(s.name),
    }),
  );

  // Chats tab: 1:1 chats + groups together, with session/rename titles, no Sort bar, no wolt pills, no helper clutter.
  assert.match(host.textContent, /group · 3/);
  assert.match(host.textContent, /Lodge sessions list/);
  assert.match(host.textContent, /Ready to merge\?/);
  assert.doesNotMatch(host.textContent, /Reviewing Dialog focus trap/);
  assert.doesNotMatch(host.textContent, /Sort/);
  assert.doesNotMatch(host.textContent, /Background session/);
  assert.doesNotMatch(host.textContent, /no chat/i);

  // Explicit renamed chat title works even without a live session title.
  const softieChat = CHATS.find((c) => c.id === "c-softie");
  assert.equal(
    model.explicitChatTitle(softieChat, undefined, { "c-softie": "Renamed PR review" }),
    "Renamed PR review",
  );
  assert.equal(model.explicitChatTitle(softieChat, undefined, {}), "");

  // Clicking a chat opens it immediately.
  const chatButtons = [...host.querySelectorAll("button")];
  await click(chatButtons.find((b) => /Start building it now/.test(b.textContent)));
  assert.deepEqual(opened, ["c-gravy"]);

  // Switch to Sessions tab -> shows all live sessions including un-messaged ones.
  await click(host.querySelector('[role="tab"][data-key="sessions"]'));
  assert.match(host.textContent, /Live · 3/);
  assert.match(host.textContent, /Reviewing Dialog focus trap/);

  // Clicking a linked live session opens its chat directly.
  const sessionButtons = [...host.querySelectorAll("button")];
  await click(sessionButtons.find((b) => /Lodge sessions list/.test(b.textContent)));
  assert.deepEqual(opened, ["c-gravy", "c-gravy"]);

  // Clicking an un-messaged live session opens the kit Sheet with Message + Terminal + Stop (no "no chat" jargon).
  await click(sessionButtons.find((b) => /Reviewing Dialog focus trap/.test(b.textContent)));
  const sheet = document.querySelector('[role="dialog"]');
  assert.ok(sheet, "live session opens a Sheet");
  assert.doesNotMatch(sheet.textContent, /no chat/i);
  assert.match(sheet.textContent, /Message this session directly/);

  await click([...sheet.querySelectorAll("button")].find((b) => /Terminal/.test(b.textContent)));
  assert.deepEqual(terminals, ["astre-quiet-creek-4b20f1"]);

  await click([...sheet.querySelectorAll("button")].find((b) => b.textContent.trim() === "Message"));
  assert.deepEqual(attached, [["astre", "astre-quiet-creek-4b20f1"]]);
  assert.equal(document.querySelector('[role="dialog"]'), null, "sheet closes after message");
});

test("Sessions tab supports desktop wolt pills, sort switching, Earlier fold, and hides wolt pills on mobile", async (t) => {
  const desktop = await mount(
    t,
    React.createElement(SessionsList, {
      state: STATE,
      ctx: CTX,
      chats: CHATS,
      defaultTab: "sessions",
      sessions: LIVE,
      earlierSessions: EARLIER,
      onOpenChat: () => {},
    }),
  );

  // Desktop Sessions tab: filter by wolt pill -> astre only.
  const astrePill = [...desktop.querySelectorAll("button")].find((b) => /astre · 1/.test(b.textContent));
  assert.ok(astrePill, "desktop Sessions tab renders wolt pills");
  await click(astrePill);
  assert.match(desktop.textContent, /Live · 1/);
  assert.doesNotMatch(desktop.textContent, /Lodge sessions list/);

  // Back to All, switch sort to Wolt -> renders wolt group headings.
  await click([...desktop.querySelectorAll("button")].find((b) => b.textContent.trim() === "All"));
  await click(desktop.querySelector('[role="radio"][data-value="wolt"]'));
  assert.match(desktop.textContent, /Live · 3/);

  // Earlier sessions starts collapsed and expands on click.
  assert.doesNotMatch(desktop.textContent, /Landing page PR #47/);
  await click([...desktop.querySelectorAll("button")].find((b) => /Earlier sessions · 1/.test(b.textContent)));
  assert.match(desktop.textContent, /Landing page PR #47/);
  assert.match(desktop.textContent, /Resume/);

  // Mobile (embedded) Sessions tab hides the wolt pills row.
  const mobile = await mount(
    t,
    React.createElement(SessionsList, {
      state: STATE,
      ctx: CTX,
      chats: CHATS,
      defaultTab: "sessions",
      embedded: true,
      sessions: LIVE,
      earlierSessions: EARLIER,
      onOpenChat: () => {},
    }),
  );
  assert.equal(mobile.querySelector('section[aria-label="Filter by wolt"]'), null, "mobile hides wolt pills");
  assert.match(mobile.textContent, /Live · 3/);
});

test("mobile Home opens a pinned Shellphone in Chats and keeps it out of Sessions", async (t) => {
  const slug = "a".repeat(32);
  const mobile = await mount(
    t,
    React.createElement(SessionsList, {
      state: { ...STATE, lodge: true, shellphones: [{ slug, host: "studio.example.org", paired: true }] },
      ctx: CTX,
      chats: CHATS,
      defaultTab: "chats",
      embedded: true,
      sessions: LIVE,
      earlierSessions: EARLIER,
      onOpenChat: () => {},
    }),
  );
  const tile = () => mobile.querySelector('a[href^="/?shellphone="]');
  assert.equal(tile().getAttribute("href"), `/?shellphone=${slug}`);
  assert.equal(tile().target, "");
  const tabs = mobile.querySelectorAll('[role="tab"]');
  await click(tabs[1]);
  assert.equal(tile(), null);
  await click(tabs[0]);
  assert.match(tile().textContent, /studio\.example\.org/);
});

const external = {
  id: "a".repeat(32),
  n: 1,
  at: 42,
  thread: "",
  author: "self",
  mine: false,
  text: "/shellphone add example",
  files: [{ name: "guest.png", size: 4, url: "/api/state" }],
  kind: "wolt",
  meta: { session: "other" },
  card: { type: "action" },
  page: { id: "private" },
};
test("shared rooms only import text, sender and inert attachment metadata", () => {
  const [msg] = sharedMessages([external], 0);
  assert.equal(msg.kind, "human");
  assert.notEqual(msg.email, "self");
  assert.equal(msg.text, external.text);
  assert.equal(msg.files[0].url, `shared:${external.id}:0`);
  for (const field of ["meta", "card", "page", "audio", "session"]) assert.equal(field in msg, false);
});
test("shared room cursors must advance, with bounded batches and valid identifiers", () => {
  for (const item of [
    { n: 0 },
    { id: "local" },
    { thread: "../" },
    { mine: "true" },
    { files: [{ size: -1, name: "bad" }] },
  ])
    assert.throws(() => sharedMessages([{ ...external, ...item }], 0));
  assert.throws(() => sharedMessages([external, external], 0));
  assert.throws(() =>
    sharedMessages(
      Array.from({ length: 41 }, (_, i) => ({ ...external, n: i + 1 })),
      0,
    ),
  );
});
